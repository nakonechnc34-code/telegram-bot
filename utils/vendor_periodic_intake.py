"""Automatic preparation of permitted, staged *order observations*, not reviews.

No provider access and no automatic Telegram dispatch. Existing #649/#651
transaction, exact pins, frozen routing, global claim identity and owner-visible
comment attestation remain authoritative. The separate receipt records only
the exact accepted wire digest, not a notification delivery.
"""
import asyncio
from datetime import datetime,timezone
from hashlib import sha256
import hmac
import logging
import os

from psycopg2.extras import RealDictCursor
from utils import vendor_periodic_receiver as periodic
from utils import vendor_periodic_stage as health
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as peer
from utils import vendor_reverse_snapshot_review as review
from utils import vendor_observation_transport as obs
from utils import vendor_observation_territories as territorial
from utils.yandex_ui_poll import vendor_all_order_window

PREFIX=periodic.PREFIX
TABLE="wokker_vendor_reviews.order_observation_auto_receipt"
LOG=logging.getLogger(__name__)
MAX_RECEIPTS=200000
LAST_RUN=None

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


def status_pins():
    try:return setting("AUTO_PREPARE_OWNER_ID"),setting("AUTO_PREPARE_BINDING")
    except Blocked:return None,None

def config():
    if os.getenv(PREFIX+"AUTO_PREPARE")!="1":return None
    if os.getenv(PREFIX+"AUTO_DISPATCH")=="1":raise Blocked("review_identity_and_comment_contract_unverified")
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


def route_digest(cur,cfg,b,names,allowed):
    plan=territorial.routing(cur,b,allowed)
    # This first automatic intake is explicitly for both configured territories.
    # Do not silently drop newly active/unassigned points or broaden a target.
    if plan is None or set.union(*(x["points"] for x in plan.values()))!=set(names):
        raise Blocked("territory_coverage_incomplete")
    import json
    raw=json.dumps(territorial.evidence(plan),sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
    return hmac.new(cfg[4],b"vendor-auto-route-v1\x00"+raw,sha256).hexdigest()


def locked(cur,initial,stamp):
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


def clear(cur,uid):
    from utils import vendor_cutover_quarantine as quarantine
    cfg=obs.config();excluded=quarantine.hashes(cur,cfg,uid)
    from utils import vendor_deferred_comment as deferred
    waiting=deferred.hashes(cur,cfg,uid)
    legacy=obs._legacy_counts(cur,uid)
    cur.execute("SELECT count(*) FILTER(WHERE state='pending' AND NOT(observation_hash=ANY(%s::text[]))) AS pending,count(*) FILTER(WHERE state IN('attempted','unconfirmed') AND NOT(observation_hash=ANY(%s::text[]))) AS uncertain FROM wokker_vendor_reviews.order_observation_seen",(waiting,excluded))
    counts=cur.fetchone()
    if legacy["uncertain"] or counts["uncertain"]:raise Blocked("delivery_uncertain")
    if legacy["pending"] or counts["pending"]:raise Blocked("comment_attestation_pending")


def decision(cur,cfg,uid,b,mapping,allowed,feed,snapshot,stamp):
    p=vendor_all_order_window(mapping,snapshot.observation,stamp,cfg[4])
    result,_=review.plan_locked(cur,cfg,uid,b,mapping,allowed,p,feed,snapshot.observation,stamp,reviewed_quarantine=True,reviewed_deferred=True)
    return result


def mode(result,group=None):
    if result["uncertain"] or result["legacy_uncertain"]:raise Blocked("delivery_uncertain")
    if result["pending_total"] or result["legacy_pending"]:raise Blocked("comment_attestation_pending")
    if result["exact_replay"] and result["rollover_ready"]:return "exact"
    if result["day_transition"]:
        if result["changed"]:raise Blocked("observation_changed")
        # Date groups aren't publication timestamps: never silently swallow
        # unseen eligible present-day observations on an automatic rollover.
        if result["unseen_current_potentially_eligible"]:raise Blocked("rollover_requires_owner_review")
        if result["rollover_ready"]:return "rollover"
    if result["current_step"] and result["current_intake_ready"]:
        moved=len(group["moved"]) if group else 0
        if result["changed"]!=moved or result["not_visible_now"]:raise Blocked("observation_changed")
        return "group_current" if moved else "current"
    raise Blocked("source_snapshot_not_ready")


def inspect(initial,snapshot,stamp,permit=None):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,mapping,names,allowed,feed,routes=locked(cur,initial,stamp)
        result=decision(cur,cfg,uid,b,mapping,allowed,feed,snapshot,stamp)
        from utils import vendor_group_transition as transition
        p=vendor_all_order_window(mapping,snapshot.observation,stamp,cfg[4])
        group=transition.classify(cur,cfg,uid,feed,p,initial,permit,stamp)
        kind=mode(result,group)
        if kind=="exact":
            existing=current_receipt(cur,uid,cfg,feed)
            if not existing:raise Blocked("manual_snapshot_wait")
            if existing["snapshot_sha256"]!=snapshot.digest or existing["route_sha256"]!=routes:
                raise Blocked("exact_receipt_mismatch")
        return kind,result["decision_digest"]


def prepare(initial,snapshot,kind,expected,stamp,permit=None,raw_proof=None,clock=health.now):
    """Existing ingest transaction inserts receipt and pending rows atomically."""
    if kind not in ("current","rollover","group_current"):raise Blocked("source_snapshot_not_ready")
    storage_kind="current" if kind=="group_current" else kind
    expected_route=None
    from utils import vendor_partial_order_proof as partial,vendor_order_alert_sender as sender
    group_enabled=partial.group_shift_enabled()
    def still_group_authorized():
        return (partial.group_shift_enabled()==group_enabled and
                (not group_enabled or (permit is not None and sender.authorized(initial,permit,clock()))))
    def authorize(cur):
        if not authorized(initial) or not still_group_authorized():return False
        obs.r.owner_current(cur,initial[1])
        if expected_route is not None:
            cfg=obs.config()
            owner,b,mapping,names,allowed=obs.locked_context(cur,cfg)
            if owner!=initial[1] or route_digest(cur,cfg,b,names,allowed)!=expected_route:return False
        return authorized(initial) and still_group_authorized()
    def authorize_snapshot(cur,cfg,uid,b,mapping,allowed,p,feed,raw,now):
        nonlocal expected_route
        if not authorized(initial) or not still_group_authorized() or uid!=initial[1]:raise Blocked("configuration_changed")
        # No human session or attestation is manufactured here. The explicit
        # automatic order-observation preparation gate is separate.
        cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY key")
        names={x["key"]:x["name"] for x in cur.fetchall()}
        routes=route_digest(cur,cfg,b,names,allowed)
        expected_route=routes
        result,_=review.plan_locked(cur,cfg,uid,b,mapping,allowed,p,feed,raw,now,reviewed_quarantine=True,reviewed_deferred=True)
        review._digest(expected,result["decision_digest"])
        from utils import vendor_group_transition as transition
        group=transition.classify(cur,cfg,uid,feed,p,initial,permit,now)
        if mode(result,group)!=kind:raise Blocked("source_snapshot_not_ready")
        if kind=="group_current":
            from utils import vendor_order_alert_sender as sender
            if raw_proof is None or group is None:raise Blocked("order_alert_proof_unverified")
            proofs=sender.validate_proofs(raw_proof,snapshot,wire.envelope(snapshot.pins,snapshot.observation),permit,now)
            transition.verify_new(cur,cfg,b,allowed,feed,p,raw,group,proofs)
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
                    (snapshot.digest,uid,*cfg[:3],p["window"][1],p["observed_at"],routes,storage_kind,result["new_to_send"] if storage_kind=="current" else 0,now))
        return True
    ingest=obs.ingest_reviewed_current if storage_kind=="current" else obs.ingest_reviewed_rollover
    result=ingest(header(),snapshot.observation,snapshot.pins,authorize_snapshot,authorize,stamp,reviewed_quarantine=True,reviewed_deferred=True)
    if result!={"state":"accepted"}:raise Blocked("intake_unconfirmed")


def ack_ready(initial,expected,stamp,*,empty=False):
    """No provider call under DB lock. Only own exact durable drained receipt."""
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,mapping,names,allowed,feed,routes=locked(cur,initial,stamp)
        obs._check_fresh(feed,stamp)
        clear(cur,uid)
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


async def confirm_ack(initial,ctx,digest,clock):
    # Revalidate the exact drained receipt and live owner again immediately
    # before the provider-side transfer receipt; never hold DB lock over TLS.
    if await asyncio.to_thread(ack_ready,initial,digest,clock())!=digest:raise Blocked("exact_receipt_mismatch")
    if not authorized(initial):raise Blocked("configuration_changed")
    reply=await peer._exchange(initial[0].address,peer.PORT,ctx,"POST",wire.ACK_PATH,wire.encode({"sha256":digest}),max_body=128)
    if reply!=wire.ACK_BODY or not authorized(initial):raise Blocked("ack_unconfirmed")
    await asyncio.to_thread(mark_ack,initial,digest,clock())


async def cycle(clock=health.now):
    """Real mTLS pull; optional separate order-only alert path is OFF by default."""
    initial=config()
    if initial is None:return "disabled"
    if not authorized(initial):raise Blocked("configuration_changed")
    from utils import vendor_order_alert_sender as order_alerts
    permit=order_alerts.config(clock()) if order_alerts.enabled() else None
    ctx=periodic.client_context(PREFIX)
    raw_health=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",health.HEALTH_PATH,max_body=4096)
    h=health.valid_health(raw_health,clock())
    if h["state"]=="checking":return "source_checking"
    if h["state"]!="healthy":raise Blocked("source_not_healthy")
    if not authorized(initial):raise Blocked("configuration_changed")
    raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",wire.GET_PATH)
    if not authorized(initial):raise Blocked("configuration_changed")
    if raw==wire.EMPTY_BODY:
        # The source may have applied the exact ACK before a response was
        # lost. Retry only the own durable drained digest; peer idempotently
        # confirms its exact receipt or rejects it. Never infer ACK from empty.
        digest=await asyncio.to_thread(ack_ready,initial,None,clock(),empty=True)
        if digest is None:return "empty"
    else:
        snapshot=wire.parse(raw,initial[0].pins)
        if permit and await asyncio.to_thread(order_alerts.resume,initial,snapshot,permit,clock()):
            await order_alerts.drain(initial,ctx,snapshot,raw,permit,clock)
            digest=await asyncio.to_thread(ack_ready,initial,snapshot.digest,clock())
            await confirm_ack(initial,ctx,digest,clock)
            return "snapshot_acknowledged"
        # If a newer staged snapshot became available after an ACK response
        # was lost, retry the old exact drained receipt first. Peer may
        # confirm its durable old marker even while serving a newer lease.
        try:prior=await asyncio.to_thread(ack_ready,initial,None,clock(),empty=True)
        except obs.Reject:prior=None # old freshness expired; no ACK inferred
        if prior and prior!=snapshot.digest:
            try:await confirm_ack(initial,ctx,prior,clock)
            except wire.PullError:pass # not proved; next commit may supersede unconfirmed
        if not authorized(initial):raise Blocked("configuration_changed")
        from utils import vendor_auto_rollover as rollover
        staged=await rollover.maybe_stage(initial,ctx,snapshot,raw,permit,clock) if rollover.enabled() else False
        if not staged:
            kind,expected=await asyncio.to_thread(inspect,initial,snapshot,clock(),permit)
            if kind!="exact":
                proof_raw=None
                if kind=="group_current":
                    from utils import vendor_order_alert_proof as order_proof
                    proof_raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",order_proof.PATH)
                await asyncio.to_thread(prepare,initial,snapshot,kind,expected,clock(),permit,proof_raw,clock)
        if permit and await asyncio.to_thread(order_alerts.resume,initial,snapshot,permit,clock()):
            await order_alerts.drain(initial,ctx,snapshot,raw,permit,clock)
        # New pending order observations stay leased/unacknowledged; manual
        # comment proof or a future genuinely verified source contract is
        # still required. No historical replay, no automatic dispatch.
        try:
            digest=await asyncio.to_thread(ack_ready,initial,snapshot.digest,clock())
        except Blocked as exc:
            if str(exc)=="comment_attestation_pending":return "prepared_waiting_comment"
            raise
    await confirm_ack(initial,ctx,digest,clock)
    return "snapshot_acknowledged"


async def run():
    # Separate startup opt-in. mTLS polls only our protected staging listener,
    # never the source provider. Optional order-alert sender uses durable claims;
    # a later fresh source snapshot may be rechecked, never retry a claim.
    global LAST_RUN
    await asyncio.sleep(10)
    while os.getenv(PREFIX+"AUTO_PREPARE")=="1":
        started=asyncio.get_running_loop().time();result=None
        try:
            result=await cycle()
            LOG.info("Vendor automatic intake: %s",result)
        except asyncio.CancelledError:raise
        except Blocked as exc:
            result=str(exc);LOG.warning("Vendor automatic intake: %s",result)
        except Exception:
            result="unavailable_or_unconfirmed";LOG.warning("Vendor automatic intake: %s",result)
        LAST_RUN=(*status_pins(),health.now(),result)
        await asyncio.sleep(max(1,(30 if result=="source_checking" else health.INTERVAL)-(asyncio.get_running_loop().time()-started)))


def owner_status(key,uid):
    """Read-only aggregate result from current queue and immutable receipt."""
    from utils import vendor_order_alert_sender as order_alerts
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        obs.v.actor(cur,key,uid)
        result={"automatic_order_alerts":order_alerts.enabled(), "enabled":os.getenv(PREFIX+"AUTO_PREPARE")=="1","automatic_review_dispatch":False,
                "pending":None,"uncertain":None,"last_prepared":None,"last_acknowledged":None,"last_attempt":None,"last_result":None,"state":"off"}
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
        if quarantine.enabled():
            result["quarantined"]=len(quarantine.hashes(cur,cfg,uid))
        unresolved=result["uncertain"]-result.get("quarantined",0)
        from utils import vendor_deferred_comment as deferred
        if deferred.enabled():
            waiting=deferred.hashes(cur,cfg,uid)
            result["deferred"]=len(waiting)
            cur.execute("SELECT count(*) AS n FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=ANY(%s::text[]) AND display_day<%s",(waiting,health.now().astimezone(obs.v.MOSCOW).date()))
            result["deferred_expired"]=cur.fetchone()["n"]
        active_pending=result["pending"]-result.get("deferred",0)
        cur.execute("SELECT max(observed_at) AS prepared,max(acknowledged_at) AS ack FROM "+TABLE+" WHERE owner_id=%s AND generation=%s AND binding_revision=%s AND mapping_revision=%s",(owner,*cfg[:3]))
        last=cur.fetchone()
        result["last_prepared"]=last["prepared"].isoformat() if last["prepared"] else None
        result["last_acknowledged"]=last["ack"].isoformat() if last["ack"] else None
        result["state"]="delivery_uncertain" if unresolved else "comment_attestation_pending" if active_pending else "comment_deferred" if result.get("deferred",0) else "waiting_for_fresh_snapshot"
        if not active_pending and not unresolved and feed["display_day"]!=health.now().astimezone(obs.v.MOSCOW).date():result["state"]="rollover_check_required"
        obs.v.actor(cur,key,uid)
        return result
