"""Automatic preparation of permitted, staged *order observations*, not reviews.

No provider access and no automatic Telegram dispatch. Existing #649/#651
transaction, exact pins, frozen routing, global claim identity and owner-visible
comment attestation remain authoritative. The separate receipt records only
the exact accepted wire digest, not a notification delivery.
"""
import asyncio
from contextvars import ContextVar
from datetime import datetime,timezone
from hashlib import sha256
import hmac
import logging
import os

from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor
from utils import vendor_periodic_receiver as periodic
from utils import vendor_periodic_stage as health
from utils import vendor_order_standing_grant as standing
from utils import vendor_visibility_tombstones as missing
from utils.vendor_private_poll import poll_interval
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as peer
from utils import vendor_reverse_snapshot_review as review
from utils import vendor_observation_transport as obs
from utils import vendor_attempted_hold as hold
from utils import vendor_observation_territories as territorial
from utils.yandex_ui_poll import vendor_all_order_window

PREFIX=periodic.PREFIX
TABLE="wokker_vendor_reviews.order_observation_auto_receipt"
LOG=logging.getLogger(__name__)
MAX_RECEIPTS=200000
DEFERRED_MISSING_FLAG=PREFIX+"DEFERRED_MISSING"
LAST_RUN=None
# Fixed diagnostic phases only. No raw response, IDs, exception text or secrets.
_PHASE=ContextVar("vendor_intake_phase",default="configuration")
_PHASES={"configuration","health_get","health_decode","snapshot_get","snapshot_parse","stale_refresh_check","stale_proof_get","stale_refresh","resume_old","drain_old","prior_ack_check","rollover","inspect","prepare","resume_new","drain_new","ack_ready","ack_revalidate","ack_post","ack_mark"}


def phase(value):
    if value in _PHASES:_PHASE.set(value)


def failure_category(exc):
    if isinstance(exc,Blocked):return "blocked"
    if isinstance(exc,obs.Reject):return "db_rejected"
    if isinstance(exc,wire.PullError):
        code=str(exc)
        return code if code in {"invalid_response","transport_unconfirmed","invalid_body","invalid_pins","invalid_observation","config_changed","ingest_unconfirmed","ack_unconfirmed"} else "pull_error"
    if isinstance(exc,health.Stop):return "source_validation_rejected"
    if isinstance(exc,DatabaseError):return "database_error"
    if isinstance(exc,ValueError):return "value_unverified"
    if isinstance(exc,OSError):return "os_error"
    return "unexpected"


def failure_diagnostic(exc):
    current=_PHASE.get()
    return (current if current in _PHASES else "configuration",failure_category(exc))

# The guarded worker runs cycle() as a separate task. ContextVar updates stay
# in that child, so capture the phase before the exception unwinds across it.
# Admission/finalization errors have a separate phase and cannot borrow a
# previously caught child exception's location.
_SQLSTATES=frozenset({"08000","08001","08003","08004","08006","08007","08P01",
    "22000","22001","22003","22007","22008","22012","22P02",
    "23502","23503","23505","23514","23P01","25P02","40001","40P01",
    "42501","42P01","42703","42883","53300","55000","55P03",
    "57014","57P01","57P02","57P03"})


def failure_sqlstate(exc):
    if not isinstance(exc,DatabaseError):return "not_database"
    code=exc.pgcode
    return code if type(code) is str and code in _SQLSTATES else "unknown"


class WorkerDiagnostic:
    def __init__(self):
        self.phase="worker_admission"
        self.error=None
        self.error_phase=None

    async def capture(self,runner):
        self.phase="worker_finalize"
        # Ensure a cycle that fails before its first phase starts at config.
        phase("configuration")
        try:return await runner()
        except Exception as exc:
            self.error=exc
            self.error_phase=failure_diagnostic(exc)[0]
            raise

    def describe(self,exc):
        current=self.error_phase if self.error is exc else self.phase
        return current,failure_category(exc),failure_sqlstate(exc)


class Blocked(RuntimeError):pass



# Amvera rejected a long setting name; accept short canonical names while
# preserving old deployments. Explicit disagreement (including empty) denies.
_SHORT={"AUTO_PREPARE_SOURCE_ALLOWED":"PREP_SOURCE_OK",
        "AUTO_PREPARE_OWNER_ID":"PREP_OWNER_ID",
        "AUTO_PREPARE_BINDING":"PREP_BINDING"}


def setting(name):
    old=PREFIX+name;new=PREFIX+_SHORT[name]
    if old in os.environ and new in os.environ and os.environ[old]!=os.environ[new]:
        raise Blocked("configuration_changed")
    return os.environ.get(new,os.environ.get(old))


def missing_mode():
    try:return missing.enabled() and standing.enabled()
    except ValueError:raise Blocked("order_alert_permission_required") from None


def deferred_missing_permit(initial,stamp):
    """Default OFF; only the already-authorized standing partial source."""
    if os.getenv(DEFERRED_MISSING_FLAG)!="1":return None
    if not missing_mode():raise Blocked("order_alert_permission_required")
    from utils import vendor_order_alert_sender as sender
    permit=sender.config(stamp)
    if not sender.authorized(initial,permit,stamp):raise Blocked("order_alert_permission_required")
    return permit


def status_pins():
    try:return setting("AUTO_PREPARE_OWNER_ID"),setting("AUTO_PREPARE_BINDING")
    except Blocked:return None,None

def config():
    if os.getenv(PREFIX+"AUTO_PREPARE")!="1":return None
    if os.getenv(PREFIX+"AUTO_DISPATCH")=="1":raise Blocked("review_identity_and_comment_contract_unverified")
    if (missing.enabled() or os.getenv(DEFERRED_MISSING_FLAG)=="1") and not missing_mode():raise Blocked("order_alert_permission_required")
    from utils import vendor_partial_order_proof as partial
    if partial.rollover_enabled() and (not partial.enabled() or os.getenv(PREFIX+"ORDER_ALERTS")!="1"):
        raise Blocked("order_alert_permission_required")
    if setting("AUTO_PREPARE_SOURCE_ALLOWED")!="1":raise Blocked("source_permission_required")
    initial,prefix=periodic.review_context()
    if initial is None or prefix!=PREFIX:raise Blocked("periodic_transport_not_ready")
    if (setting("AUTO_PREPARE_BINDING")!=initial.pins[1]
            or not obs.v.owner() or setting("AUTO_PREPARE_OWNER_ID")!=str(obs.v.owner())):
        raise Blocked("owner_binding_not_ready")
    if not obs._review_cutover() or not review._current_enabled():
        raise Blocked("review_mode_not_ready")
    return initial,obs.v.owner()


def authorized(initial):
    try:return config()==initial
    except Blocked:return False


def header():
    return "WokkerVendorObservation "+os.environ[PREFIX+"TOKEN"]


def route_digest(cur,cfg,b,names,allowed,*,reviewed_rollover=None):
    plan=territorial.routing(cur,b,allowed)
    # This first automatic intake is explicitly for both configured territories.
    # Do not silently drop newly active/unassigned points or broaden a target.
    if plan is None or set.union(*(x["points"] for x in plan.values()))!=set(names):
        raise Blocked("territory_coverage_incomplete")
    import json
    raw=json.dumps(territorial.evidence(plan),sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
    digest=hmac.new(cfg[4],b"vendor-auto-route-v1\x00"+raw,sha256).hexdigest()
    try:
        if reviewed_rollover is None:
            scoped=standing.enabled()
        else:
            # Only the paused, owner-reviewed rollover may bridge the READ
            # flag; the ordinary runtime always uses the unchanged guard.
            from utils import vendor_rollover_queue as rollover
            scoped=rollover.reviewed_standing_enabled(*reviewed_rollover)
        if scoped and not hmac.compare_digest(digest,standing.expected_route()):
            raise Blocked("order_alert_route_unverified")
    except ValueError:raise Blocked("order_alert_permission_required") from None
    return digest


def locked(cur,initial,stamp):
    from utils import vendor_worker_runtime as runtime
    runtime.fence(cur)
    cfg=obs.config()
    obs.authenticate(header(),cfg)
    if cfg[:3]!=initial[0].pins or not authorized(initial):raise Blocked("configuration_changed")
    uid,b,mapping,names,allowed=obs.locked_context(cur,cfg)
    if uid!=initial[1] or not authorized(initial):raise Blocked("configuration_changed")
    feed=obs._feed(cur)
    if not feed:raise Blocked("initial_silent_baseline_required")
    obs.check_feed(feed,uid,cfg,obs.expected_scope(mapping,cfg[4]))
    digest=route_digest(cur,cfg,b,names,allowed)
    cur.execute("SELECT to_regclass(%s) AS relation",(TABLE,))
    if not cur.fetchone()["relation"]:raise Blocked("auto_receipt_schema_missing")
    return cfg,uid,b,mapping,names,allowed,feed,digest


def current_receipt(cur,uid,cfg,feed):
    cur.execute("SELECT * FROM "+TABLE+""" WHERE owner_id=%s AND generation=%s AND binding_revision=%s
               AND mapping_revision=%s AND observed_at=%s FOR UPDATE""",(uid,*cfg[:3],feed["observed_at"]))
    return cur.fetchone()


def clear(cur,uid,*,missing_deferred_gate=None,b=None,allowed=None):
    from utils import vendor_cutover_quarantine as quarantine
    cfg=obs.config();excluded=hold.automatic_hashes(cur,cfg,uid)
    from utils import vendor_deferred_comment as deferred
    records=deferred.records(cur,cfg,uid)
    waiting=list(records)
    legacy=obs._legacy_counts(cur,uid)
    cur.execute("SELECT count(*) FILTER(WHERE state='pending' AND NOT(observation_hash=ANY(%s::text[]))) AS pending,count(*) FILTER(WHERE state IN('attempted','unconfirmed') AND NOT(observation_hash=ANY(%s::text[]))) AS uncertain FROM wokker_vendor_reviews.order_observation_seen",(waiting,excluded))
    counts=cur.fetchone()
    if legacy["uncertain"] or counts["uncertain"]:raise Blocked("delivery_uncertain")
    if legacy["pending"] or counts["pending"]:raise Blocked("comment_attestation_pending")
    if missing_deferred_gate is not None:
        permit,routes=missing_deferred_gate
        cur.execute("SELECT * FROM "+deferred.SEEN+" WHERE state='pending' AND NOT visible AND observation_hash=ANY(%s::text[]) ORDER BY observation_hash",(waiting,))
        saved={x["observation_hash"]:x for x in cur.fetchall()}
        deferred.missing_witnesses(cur,b,allowed,territorial.routing(cur,b,allowed),saved,records,set(saved),routes,permit[0])


def decision(cur,cfg,uid,b,mapping,allowed,feed,snapshot,stamp,*,missing_deferred_gate=None):
    p=vendor_all_order_window(mapping,snapshot.observation,stamp,cfg[4])
    result,_=review.plan_locked(cur,cfg,uid,b,mapping,allowed,p,feed,snapshot.observation,stamp,reviewed_quarantine=True,reviewed_deferred=True,reviewed_hold=True,missing_deferred_gate=missing_deferred_gate)
    return result


def mode(result,*,deferred_gate=False):
    if result["uncertain"] or result["legacy_uncertain"]:raise Blocked("delivery_uncertain")
    if result["pending_total"] or result["legacy_pending"]:raise Blocked("comment_attestation_pending")
    if result["exact_replay"] and result["rollover_ready"]:return "exact"
    if result["day_transition"]:
        if deferred_gate and result.get("missing_deferred_rollover",0):raise Blocked("rollover_requires_owner_review")
        if result["changed"]:raise Blocked("observation_changed")
        # Date groups aren't publication timestamps: never silently swallow
        # unseen eligible present-day observations on an automatic rollover.
        if result["unseen_current_potentially_eligible"]:raise Blocked("rollover_requires_owner_review")
        if result["rollover_ready"]:return "rollover"
    if result["current_step"] and result["current_intake_ready"]:
        if result["changed"]:raise Blocked("observation_changed")
        verified_missing=result.get("missing_terminal",0)+result.get("missing_held",0)
        if deferred_gate:verified_missing+=result.get("missing_deferred",0)
        if result["not_visible_now"] and (not missing_mode() or verified_missing!=result["not_visible_now"]):
            raise Blocked("observation_changed")
        return "current"
    raise Blocked("source_snapshot_not_ready")


def inspect(initial,snapshot,stamp):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,mapping,names,allowed,feed,routes=locked(cur,initial,stamp)
        permit=deferred_missing_permit(initial,stamp)
        gate=(permit,routes) if permit is not None else None
        result=decision(cur,cfg,uid,b,mapping,allowed,feed,snapshot,stamp,missing_deferred_gate=gate)
        kind=mode(result,deferred_gate=permit is not None)
        if kind=="exact":
            existing=current_receipt(cur,uid,cfg,feed)
            if not existing:raise Blocked("manual_snapshot_wait")
            if existing["snapshot_sha256"]!=snapshot.digest or existing["route_sha256"]!=routes:
                raise Blocked("exact_receipt_mismatch")
        return kind,result["decision_digest"]


def prepare(initial,snapshot,kind,expected,stamp):
    """Existing ingest transaction inserts receipt and pending rows atomically."""
    if kind not in ("current","rollover"):raise Blocked("source_snapshot_not_ready")
    expected_route=None
    missing_gate=missing_mode()
    deferred_permit=deferred_missing_permit(initial,stamp)
    def authorize(cur):
        from utils import vendor_worker_runtime as runtime
        runtime.fence(cur)
        if (not authorized(initial) or missing_mode()!=missing_gate
                or deferred_missing_permit(initial,stamp)!=deferred_permit):return False
        obs.r.owner_current(cur,initial[1])
        if expected_route is not None:
            cfg=obs.config()
            owner,b,mapping,names,allowed=obs.locked_context(cur,cfg)
            if owner!=initial[1] or route_digest(cur,cfg,b,names,allowed)!=expected_route:return False
        return authorized(initial)
    def authorize_snapshot(cur,cfg,uid,b,mapping,allowed,p,feed,raw,now):
        nonlocal expected_route
        from utils import vendor_worker_runtime as runtime
        runtime.fence(cur)
        if not authorized(initial) or uid!=initial[1]:raise Blocked("configuration_changed")
        # No human session or attestation is manufactured here. The explicit
        # automatic order-observation preparation gate is separate.
        cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY key")
        names={x["key"]:x["name"] for x in cur.fetchall()}
        routes=route_digest(cur,cfg,b,names,allowed)
        expected_route=routes
        gate=(deferred_permit,routes) if deferred_permit is not None else None
        result,_=review.plan_locked(cur,cfg,uid,b,mapping,allowed,p,feed,raw,now,reviewed_quarantine=True,reviewed_deferred=True,reviewed_hold=True,missing_deferred_gate=gate)
        review._digest(expected,result["decision_digest"])
        if mode(result,deferred_gate=deferred_permit is not None)!=kind:raise Blocked("source_snapshot_not_ready")
        # A concurrent/previous receipt for the same timestamp must be exact.
        cur.execute("SELECT count(*) AS n FROM "+TABLE)
        if cur.fetchone()["n"]>=MAX_RECEIPTS:raise Blocked("auto_receipt_capacity")
        cur.execute("SELECT 1 FROM "+TABLE+" WHERE snapshot_sha256=%s OR (generation=%s AND binding_revision=%s AND mapping_revision=%s AND observed_at=%s)",(snapshot.digest,*cfg[:3],p["observed_at"]))
        if cur.fetchone():raise Blocked("exact_receipt_mismatch")
        # Past committed preparations with no provider ACK confirmation stay
        # terminal unconfirmed; never call them acknowledged/sent.
        cur.execute("UPDATE "+TABLE+""" SET state='superseded_unconfirmed' WHERE owner_id=%s AND generation=%s
                    AND binding_revision=%s AND mapping_revision=%s AND state='prepared' AND observed_at<%s""",
                    (uid,*cfg[:3],p["observed_at"]))
        cur.execute("INSERT INTO "+TABLE+""" (snapshot_sha256,owner_id,generation,binding_revision,mapping_revision,
                    display_day,observed_at,route_sha256,kind,queued,prepared_at,state)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'prepared')""",
                    (snapshot.digest,uid,*cfg[:3],p["window"][1],p["observed_at"],routes,kind,result["new_to_send"] if kind=="current" else 0,now))
        return True
    ingest=obs.ingest_reviewed_current if kind=="current" else obs.ingest_reviewed_rollover
    result=ingest(header(),snapshot.observation,snapshot.pins,authorize_snapshot,authorize,stamp,reviewed_quarantine=True,reviewed_deferred=True,reviewed_hold=True)
    if result!={"state":"accepted"}:raise Blocked("intake_unconfirmed")


def ack_ready(initial,expected,stamp,*,empty=False):
    """No provider call under DB lock. Only own exact durable drained receipt."""
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,mapping,names,allowed,feed,routes=locked(cur,initial,stamp)
        obs._check_fresh(feed,stamp)
        permit=deferred_missing_permit(initial,stamp)
        gate=(permit,routes) if permit is not None else None
        clear(cur,uid,missing_deferred_gate=gate,b=b,allowed=allowed)
        receipt=current_receipt(cur,uid,cfg,feed)
        if not receipt:
            if empty:return None
            raise Blocked("manual_snapshot_wait")
        if (receipt["route_sha256"]!=routes or receipt["display_day"]!=feed["display_day"]
                or receipt["state"] not in ("prepared","acknowledged")
                or (expected is not None and receipt["snapshot_sha256"]!=expected)):
            raise Blocked("exact_receipt_mismatch")
        if empty and receipt["state"]=="acknowledged":return None
        return receipt["snapshot_sha256"]


def mark_ack(initial,digest,stamp):
    """Called only after exact peer ACK; crash/lost response stays prepared."""
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,mapping,names,allowed,feed,routes=locked(cur,initial,stamp)
        cur.execute("SELECT * FROM "+TABLE+" WHERE snapshot_sha256=%s FOR UPDATE",(digest,))
        receipt=cur.fetchone()
        if (not receipt or receipt["owner_id"]!=uid or tuple(str(receipt[k]) for k in ("generation","binding_revision","mapping_revision"))!=cfg[:3]
                or receipt["route_sha256"]!=routes or not authorized(initial)):raise Blocked("configuration_changed")
        if receipt["state"]!="acknowledged":
            cur.execute("UPDATE "+TABLE+" SET state='acknowledged',acknowledged_at=%s WHERE snapshot_sha256=%s AND state IN('prepared','superseded_unconfirmed')",(stamp,digest))


CHECKING_ALIGNMENT_FLAG=PREFIX+"CHECKING_ALIGN"


class _ConfirmedSourceChecking(Exception):
    """A fixed ready-to-poll-health result, never a delivery retry."""


def checking_alignment_permitted(initial,stamp,permit=None):
    if (os.getenv(CHECKING_ALIGNMENT_FLAG)!="1"
            or any(os.getenv(PREFIX+k)!="1" for k in ("FAST_PULL","ORDER_ALERTS","ORDER_SOURCE_OK","PARTIAL_PROOF"))):
        return False
    from utils import vendor_order_alert_sender as sender
    try:
        if not standing.enabled():return False
        current=sender.config(stamp)
        return (permit is None or permit==current) and sender.authorized(initial,current,stamp)
    except (Blocked,ValueError):return False


async def checking_exchange(initial,ctx,method,path,clock,body=None,max_body=wire.MAX_BODY,*,permit=None,drained=False):
    """Only before a new claim, or after exact drained ACK readiness.

    Never used for a post-claim proof or provider outcome. One exact private
    HTTP409 can trigger one health-only GET. The original request is never
    retried, and only explicit authenticated checking uses existing 30s poll.
    """
    from utils import vendor_order_alert_proof as ordinary_proof
    if (drained and (method,path)!=("POST",wire.ACK_PATH)) or (
            not drained and (method,path) not in (("GET",wire.GET_PATH),("GET",ordinary_proof.PATH))):
        raise ValueError("unqualified_alignment_path")
    try:
        if body is None:return await peer._exchange(initial[0].address,peer.PORT,ctx,method,path,max_body=max_body)
        return await peer._exchange(initial[0].address,peer.PORT,ctx,method,path,body,max_body=max_body)
    except wire.PeerConflict as original:
        if not checking_alignment_permitted(initial,clock(),permit):raise
        try:
            raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",health.HEALTH_PATH,max_body=4096)
            h=health.valid_health(raw,clock())
            checking=(h["state"]=="checking" and h["reason"]=="checking"
                      and checking_alignment_permitted(initial,clock(),permit))
        except (wire.PullError,health.Stop,ValueError,OSError):checking=False
        if not checking:raise original from None
        raise _ConfirmedSourceChecking from None


async def confirm_ack(initial,ctx,digest,clock):
    # Revalidate the exact drained receipt and live owner again immediately
    # before the provider-side transfer receipt; never hold DB lock over TLS.
    phase("ack_revalidate")
    if await asyncio.to_thread(ack_ready,initial,digest,clock())!=digest:raise Blocked("exact_receipt_mismatch")
    if not authorized(initial):raise Blocked("configuration_changed")
    phase("ack_post")
    reply=await checking_exchange(initial,ctx,"POST",wire.ACK_PATH,clock,wire.encode({"sha256":digest}),max_body=128,drained=True)
    if reply!=wire.ACK_BODY or not authorized(initial):raise Blocked("ack_unconfirmed")
    phase("ack_mark")
    await asyncio.to_thread(mark_ack,initial,digest,clock())


async def cycle(clock=health.now):
    try:return await _cycle(clock)
    except _ConfirmedSourceChecking:return "source_checking"


async def _cycle(clock):
    """Real mTLS pull; optional separate order-only alert path is OFF by default."""
    phase("configuration")
    initial=config()
    if initial is None:return "disabled"
    if not authorized(initial):raise Blocked("configuration_changed")
    from utils import vendor_order_alert_sender as order_alerts
    permit=order_alerts.config(clock()) if order_alerts.enabled() else None
    ctx=periodic.client_context(PREFIX)
    phase("health_get")
    raw_health=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",health.HEALTH_PATH,max_body=4096)
    phase("health_decode")
    h=health.valid_health(raw_health,clock())
    if h["state"]=="checking":return "source_checking"
    if h["state"]!="healthy":raise Blocked("source_not_healthy")
    if not authorized(initial):raise Blocked("configuration_changed")
    phase("snapshot_get")
    raw=await checking_exchange(initial,ctx,"GET",wire.GET_PATH,clock,permit=permit)
    if not authorized(initial):raise Blocked("configuration_changed")
    if raw==wire.EMPTY_BODY:
        # The source may have applied the exact ACK before a response was
        # lost. Retry only the own durable drained digest; peer idempotently
        # confirms its exact receipt or rejects it. Never infer ACK from empty.
        phase("ack_ready")
        digest=await asyncio.to_thread(ack_ready,initial,None,clock(),empty=True)
        if digest is None:return "empty"
    else:
        phase("snapshot_parse")
        snapshot=wire.parse(raw,initial[0].pins)
        # A lost/unavailable proof can leave a prepared receipt pending when
        # the source lease expires. Do not retry the old lease forever or
        # discard its queue. Re-certify every exact unclaimed pending using
        # the independently fresh, pinned lease before normal current intake.
        phase("stale_refresh_check")
        if permit and await asyncio.to_thread(order_alerts.stale_refresh_needed,initial,snapshot,permit,clock()):
            phase("stale_proof_get")
            raw_proof=await checking_exchange(initial,ctx,"GET",order_alerts.proof.PATH,clock,permit=permit)
            phase("stale_refresh")
            refreshed=await asyncio.to_thread(order_alerts.defer_stale_refresh,initial,snapshot,raw,raw_proof,permit,clock)
            LOG.info("Vendor stale pending refreshed: %d",refreshed)
        phase("resume_old")
        if permit and await asyncio.to_thread(order_alerts.resume,initial,snapshot,permit,clock()):
            phase("drain_old")
            await order_alerts.drain(initial,ctx,snapshot,raw,permit,clock)
            phase("ack_ready")
            digest=await asyncio.to_thread(ack_ready,initial,snapshot.digest,clock())
            await confirm_ack(initial,ctx,digest,clock)
            return "snapshot_acknowledged"
        # If a newer staged snapshot became available after an ACK response
        # was lost, retry the old exact drained receipt first. Peer may
        # confirm its durable old marker even while serving a newer lease.
        phase("prior_ack_check")
        try:prior=await asyncio.to_thread(ack_ready,initial,None,clock(),empty=True)
        except obs.Reject:prior=None # old freshness expired; no ACK inferred
        if prior and prior!=snapshot.digest:
            try:await confirm_ack(initial,ctx,prior,clock)
            except wire.PullError:pass # not proved; next commit may supersede unconfirmed
        if not authorized(initial):raise Blocked("configuration_changed")
        from utils import vendor_auto_rollover as rollover
        phase("rollover")
        staged=await rollover.maybe_stage(initial,ctx,snapshot,raw,permit,clock) if rollover.enabled() else False
        if not staged:
            phase("inspect")
            kind,expected=await asyncio.to_thread(inspect,initial,snapshot,clock())
            if kind!="exact":
                phase("prepare")
                await asyncio.to_thread(prepare,initial,snapshot,kind,expected,clock())
        phase("resume_new")
        if permit and await asyncio.to_thread(order_alerts.resume,initial,snapshot,permit,clock()):
            phase("drain_new")
            await order_alerts.drain(initial,ctx,snapshot,raw,permit,clock)
        # New pending order observations stay leased/unacknowledged; manual
        # comment proof or a future genuinely verified source contract is
        # still required. No historical replay, no automatic dispatch.
        phase("ack_ready")
        try:
            digest=await asyncio.to_thread(ack_ready,initial,snapshot.digest,clock())
        except Blocked as exc:
            if str(exc)=="comment_attestation_pending":return "prepared_waiting_comment"
            raise
    await confirm_ack(initial,ctx,digest,clock)
    return "snapshot_acknowledged"


async def run(*,execution="inline"):
    # Separate startup opt-in. mTLS polls only our protected staging listener,
    # never the source provider. Optional order-alert sender uses durable claims;
    # a later fresh source snapshot may be rechecked, never retry a claim.
    global LAST_RUN
    from utils import vendor_worker_runtime as runtime
    if runtime.mode()!=execution:return
    await asyncio.sleep(10)
    while os.getenv(PREFIX+"AUTO_PREPARE")=="1" and runtime.mode()==execution:
        started=asyncio.get_running_loop().time();result=None
        diagnostic=WorkerDiagnostic()
        try:
            result=await runtime.guarded_cycle(execution,lambda:diagnostic.capture(cycle))
            LOG.info("Vendor automatic intake: %s",result)
        except asyncio.CancelledError:raise
        except runtime.Denied:
            result="worker_admission_blocked";LOG.warning("Vendor automatic intake: %s",result)
        except Blocked as exc:
            result=str(exc);LOG.warning("Vendor automatic intake: %s",result)
            LOG.warning("Vendor intake diagnostic: phase=%s category=%s sqlstate=%s",*diagnostic.describe(exc))
        except Exception as exc:
            result="unavailable_or_unconfirmed";LOG.warning("Vendor automatic intake: %s",result)
            LOG.warning("Vendor intake diagnostic: phase=%s category=%s sqlstate=%s",*diagnostic.describe(exc))
        LAST_RUN=(*status_pins(),health.now(),result)
        diagnostic=None # do not retain exception/traceback while sleeping
        await asyncio.sleep(max(1,poll_interval(result)-(asyncio.get_running_loop().time()-started)))


def owner_status(key,uid):
    """Read-only aggregate result from current queue and immutable receipt."""
    from utils import vendor_order_alert_sender as order_alerts
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        obs.v.actor(cur,key,uid)
        result={"automatic_order_alerts":order_alerts.enabled(), "enabled":os.getenv(PREFIX+"AUTO_PREPARE")=="1","automatic_review_dispatch":False,
                "pending":None,"uncertain":None,"last_prepared":None,"last_acknowledged":None,"last_attempt":None,"last_result":None,"state":"off"}
        from utils import vendor_worker_runtime as runtime
        if runtime.mode()=="external":
            try:result["external_worker"]=runtime.owner_status(cur,uid)
            except runtime.Denied:result["external_worker"]=None
        if not result["enabled"]:return result
        loop=LAST_RUN
        if loop and loop[0]==str(uid) and loop[1]==status_pins()[1]:
            result["last_attempt"]=loop[2].isoformat()
            result["last_result"]=loop[3] if health.now()-loop[2]<=health.MAX_AGE else "worker_status_stale"
        try:initial=config()
        except Blocked as exc:result["state"]=str(exc);return result
        if initial is None or initial[1]!=uid:return result
        try:
            cfg,owner,b,mapping,names,allowed,feed,routes=locked(cur,initial,health.now())
        except Blocked as exc:result["state"]=str(exc);return result
        except (obs.Reject,obs.v.Conflict,obs.r.Conflict):
            result["state"]="context_not_ready";return result
        cur.execute("SELECT count(*) FILTER(WHERE state='pending') AS pending,count(*) FILTER(WHERE state IN('attempted','unconfirmed')) AS uncertain FROM wokker_vendor_reviews.order_observation_seen")
        result.update(cur.fetchone())
        legacy=obs._legacy_counts(cur,uid)
        result["pending"]+=legacy["pending"];result["uncertain"]+=legacy["uncertain"]
        from utils import vendor_cutover_quarantine as quarantine
        from utils import vendor_ordinary_quarantine as ordinary
        if quarantine.enabled() or ordinary.enabled():
            result["quarantined"]=len(quarantine.hashes(cur,cfg,uid))
        if hold.enabled():result["held_unknown"]=len(hold.hashes(cur,cfg,uid))
        from utils import vendor_terminal_unknown as terminal
        if terminal.enabled():result["auto_terminal_unknown"]=len(terminal.hashes(cur,cfg,uid))
        unresolved=result["uncertain"]-result.get("quarantined",0)-result.get("held_unknown",0)-result.get("auto_terminal_unknown",0)
        from utils import vendor_deferred_comment as deferred
        if deferred.enabled():
            waiting=deferred.hashes(cur,cfg,uid)
            result["deferred"]=len(waiting)
            cur.execute("SELECT count(*) AS n FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=ANY(%s::text[]) AND display_day<%s",(waiting,health.now().astimezone(obs.v.MOSCOW).date()))
            result["deferred_expired"]=cur.fetchone()["n"]
            cur.execute("SELECT count(*) AS n FROM "+deferred.SEEN+" WHERE observation_hash=ANY(%s::text[]) AND NOT visible",(waiting,))
            result["deferred_not_visible"]=cur.fetchone()["n"]
        active_pending=result["pending"]-result.get("deferred",0)
        cur.execute("SELECT max(observed_at) AS prepared,max(acknowledged_at) AS ack FROM "+TABLE+" WHERE owner_id=%s AND generation=%s AND binding_revision=%s AND mapping_revision=%s",(owner,*cfg[:3]))
        last=cur.fetchone()
        result["last_prepared"]=last["prepared"].isoformat() if last["prepared"] else None
        result["last_acknowledged"]=last["ack"].isoformat() if last["ack"] else None
        result["state"]="delivery_uncertain" if unresolved else "comment_attestation_pending" if active_pending else "comment_deferred" if result.get("deferred",0) else "waiting_for_fresh_snapshot"
        if not active_pending and not unresolved and feed["display_day"]!=health.now().astimezone(obs.v.MOSCOW).date():result["state"]="rollover_check_required"
        obs.v.actor(cur,key,uid)
        return result
