"""Automatic *order-observation* notifications, not a verified feedback feed.

Only an owner-authorized current #653 receipt, exact source proof and immutable
territory route can enter the irreversible existing sender. No retries after
ambiguous provider response. No guest text persisted in the database.
"""
from datetime import timedelta
from hashlib import sha256
import asyncio
import hmac
import logging
import os
from uuid import UUID

from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor
from utils import vendor_periodic_stage as health
from utils import vendor_order_alert_proof as proof
from utils import vendor_order_standing_grant as standing
from utils import vendor_partial_order_proof as partial
from utils import vendor_deferred_comment as deferred
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as peer
from utils import vendor_observation_transport as obs
from utils import vendor_attempted_hold as hold
from utils import vendor_observation_territories as territorial

PREFIX="WOKKER_VENDOR_PERIODIC_"
TABLE="wokker_vendor_reviews.order_observation_alert_claim"
LOG=logging.getLogger(__name__)


def enabled():
    return os.getenv(PREFIX+"ORDER_ALERTS")=="1"


def config(stamp):
    from utils import vendor_periodic_intake as auto
    try:
        if (not enabled() or os.getenv(PREFIX+"ORDER_SOURCE_OK")!="1"
                or os.getenv(PREFIX+"AUTO_DISPATCH")=="1"):
            raise ValueError
        epoch=os.environ[PREFIX+"ORDER_EPOCH"]
        if str(UUID(epoch))!=epoch:raise ValueError
        v2=standing.enabled()
        scope_sha=os.getenv(standing.SCOPE_SHA)
        if v2:
            if standing.effective_epoch(scope_sha,standing.expected_route())!=epoch:raise ValueError
        elif scope_sha or os.getenv(standing.ROUTE_SHA):
            raise ValueError
        start=health.timestamp(os.environ[PREFIX+"ORDER_FROM"])
        end=health.timestamp(os.environ[PREFIX+"ORDER_UNTIL"])
        if not standing.window(start,end,stamp,v2):raise ValueError
        return epoch,start,end
    except Exception:raise auto.Blocked("order_alert_permission_required") from None


def authorized(initial,permit,stamp):
    from utils import vendor_periodic_intake as auto
    try:return auto.authorized(initial) and config(stamp)==permit and permit[2]<=initial[0].until
    except auto.Blocked:return False


def block(code):
    from utils.vendor_periodic_intake import Blocked
    raise Blocked(code)


def validate_proofs(raw,snapshot,raw_snapshot,permit,stamp):
    try:return (partial if partial.enabled() else proof).parse(raw,snapshot.observation,raw_snapshot,permit[0],stamp,permit[1])
    except health.Stop:block("order_alert_proof_unverified")


def _locked(cur,initial,snapshot,permit,stamp):
    from utils import vendor_periodic_intake as auto
    if not authorized(initial,permit,stamp):block("configuration_changed")
    cfg,uid,b,mapping,names,allowed,feed,routes=auto.locked(cur,initial,stamp)
    obs._check_fresh(feed,stamp)
    if (feed["observed_at"]!=health.timestamp(snapshot.observation["observed_at"])
            or feed["display_day"]!=stamp.astimezone(health.MOSCOW).date()
            or feed["observed_at"]<permit[1]):block("order_alert_exact_receipt_required")
    receipt=auto.current_receipt(cur,uid,cfg,feed)
    if (not receipt or receipt["snapshot_sha256"]!=snapshot.digest or receipt["route_sha256"]!=routes
            or receipt["kind"]!="current" or receipt["state"]!="prepared" or (not receipt["queued"] and not partial.enabled())):
        block("order_alert_exact_receipt_required")
    cur.execute("SELECT to_regclass(%s) AS relation",(TABLE,))
    if not cur.fetchone()["relation"]:block("order_alert_schema_missing")
    legacy=obs._legacy_counts(cur,uid)
    if legacy["pending"] or legacy["uncertain"]:block("comment_attestation_pending")
    plan=territorial.routing(cur,b,allowed)
    if plan is None:block("territory_coverage_incomplete")
    return cfg,uid,b,names,allowed,feed,routes,receipt,plan


def resume(initial,snapshot,permit,stamp):
    """Only our current receipt with unresolved pending can resume after restart."""
    from utils import vendor_periodic_intake as auto
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,mapping,names,allowed,feed,routes=auto.locked(cur,initial,stamp)
        if not authorized(initial,permit,stamp):block("configuration_changed")
        cur.execute("SELECT to_regclass(%s) AS relation",(TABLE,))
        if not cur.fetchone()["relation"]:block("order_alert_schema_missing")
        from utils import vendor_cutover_quarantine as quarantine
        excluded=hold.automatic_hashes(cur,cfg,uid)
        cur.execute("""SELECT count(*) FILTER(WHERE state='pending') AS pending,
                count(*) FILTER(WHERE state IN('attempted','unconfirmed') AND NOT(observation_hash=ANY(%s::text[]))) AS uncertain
                FROM wokker_vendor_reviews.order_observation_seen""",(excluded,))
        counts=cur.fetchone()
        if counts["uncertain"]:block("delivery_uncertain")
        waiting=deferred.hashes(cur,cfg,uid)
        active=counts["pending"]-len(waiting)
        if active<0:block("order_alert_exact_receipt_required")
        if not active:
            if not waiting or feed["observed_at"]!=health.timestamp(snapshot.observation["observed_at"]):return False
            cur.execute("SELECT 1 FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=ANY(%s::text[]) AND display_day=%s AND visible LIMIT 1",(waiting,feed["display_day"]))
            if not cur.fetchone():return False
            receipt=auto.current_receipt(cur,uid,cfg,feed)
            if not receipt or receipt["state"]!="prepared" or receipt["kind"]!="current":return False
        _locked(cur,initial,snapshot,permit,stamp)
        return True


def _digest(cfg,snapshot,item):
    return hmac.new(cfg[4],b"vendor-order-alert-claim-v1\x00"+snapshot.digest.encode()+b"\x00"+wire.encode(item),sha256).hexdigest()


def _item(row,proofs,feed,waiting=None):
    item=proofs.get((row["restaurant_key"],row["order_number"]))
    if (not item or item["rating"]!=row["rating"] or item["display_group_day"]!=row["display_day"].isoformat()
            or row["display_day"]!=feed["display_day"] or (waiting is None and row["first_seen"]!=feed["observed_at"])
            or not row["visible"] or not obs.v.valid_order_number(row["order_number"])):
        block("order_alert_proof_unverified")
    if waiting is not None and health.timestamp(item["first_seen"])!=waiting["source_first_seen"]:
        block("order_alert_proof_unverified")
    return item


def _fresh_deferred(item,waiting,feed):
    # A new raw-snapshot digest alone cannot turn a prior deferred proof into
    # a new observation. The source must have explicitly rechecked this exact
    # witness in the current complete snapshot, after the original hold.
    checked=health.timestamp(item["checked_at"])
    return checked==feed["observed_at"] and checked>waiting["checked_at"]


def stale_refresh_needed(initial,snapshot,permit,stamp):
    """Only a newer same-day lease can rescue an unclaimed old receipt."""
    from utils import vendor_periodic_intake as auto
    if not partial.enabled():return False
    at=health.timestamp(snapshot.observation["observed_at"])
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,mapping,names,allowed,feed,routes=auto.locked(cur,initial,stamp)
        if not authorized(initial,permit,stamp):block("configuration_changed")
        old=feed["observed_at"]
        if (at<=old or old>=stamp-timedelta(minutes=3,seconds=45)
                or feed["display_day"]!=stamp.astimezone(health.MOSCOW).date()):return False
        waiting=deferred.hashes(cur,cfg,uid)
        cur.execute("SELECT 1 FROM "+deferred.SEEN+" WHERE state='pending' AND NOT(observation_hash=ANY(%s::text[])) LIMIT 1",(waiting,))
        return cur.fetchone() is not None


def defer_stale_refresh(initial,snapshot,raw_snapshot,raw_proof,permit,clock):
    """Re-certify exact unclaimed pending against a fresh lease, never send.

    Origin receipt is the original queue creation; proof digest/checked_at
    refer to the independently re-read newer lease. The old lease cannot
    be used for a claim or ACK. Subsequent standard intake must still accept
    the newer full snapshot and re-fetch proof before any delivery.
    """
    from utils import vendor_periodic_intake as auto
    from utils import vendor_reverse_snapshot_review as review
    from utils import vendor_cutover_quarantine as quarantine
    stamp=clock()
    if not partial.enabled() or not authorized(initial,permit,stamp):block("configuration_changed")
    if wire.parse(raw_snapshot,initial[0].pins)!=snapshot:block("order_alert_proof_unverified")
    proofs=validate_proofs(raw_proof,snapshot,raw_snapshot,permit,stamp)
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,mapping,names,allowed,feed,routes=auto.locked(cur,initial,stamp)
        p=obs.vendor_all_order_window(mapping,snapshot.observation,stamp,cfg[4])
        old=feed["observed_at"];at=p["observed_at"]
        if (not authorized(initial,permit,stamp) or not permit[1]<=old<at<=stamp
                or old>=stamp-timedelta(minutes=3,seconds=45)
                or min(permit[2],initial[0].until)<=stamp+timedelta(seconds=75)
                or feed["display_day"]!=stamp.astimezone(health.MOSCOW).date()
                or p["window"][1]!=feed["display_day"].isoformat()):
            block("stale_refresh_requires_fresh_lease")
        receipt=auto.current_receipt(cur,uid,cfg,feed)
        if (not receipt or receipt["route_sha256"]!=routes or receipt["display_day"]!=feed["display_day"]
                or receipt["kind"]!="current" or receipt["state"]!="prepared" or not receipt["queued"]
                or receipt["snapshot_sha256"]==snapshot.digest):block("order_alert_exact_receipt_required")
        result,_=review.plan_locked(cur,cfg,uid,b,mapping,allowed,p,feed,snapshot.observation,stamp,
                                    reviewed_quarantine=True,reviewed_deferred=True,reviewed_hold=True)
        if (not result["current_step"] or result["changed"] or result["not_visible_now"]
                or result["uncertain"] or result["legacy_uncertain"] or result["legacy_pending"]
                or not result["pending_total"] or result["pending_current_recoverable"]!=result["pending_total"]):
            block("stale_refresh_exact_witness_required")
        waiting=deferred.records(cur,cfg,uid)
        excluded=hold.automatic_hashes(cur,cfg,uid)
        cur.execute("SELECT 1 FROM "+deferred.SEEN+" WHERE state IN('attempted','unconfirmed') AND NOT(observation_hash=ANY(%s::text[])) LIMIT 1",(excluded,))
        if cur.fetchone():block("delivery_uncertain")
        cur.execute("SELECT s.* FROM "+deferred.SEEN+" s WHERE s.state='pending' AND NOT(s.observation_hash=ANY(%s::text[])) ORDER BY s.first_seen,s.observation_hash LIMIT 200 FOR UPDATE",(list(waiting),))
        pending=cur.fetchall()
        if (not 0<len(pending)<200 or len(pending)>receipt["queued"]
                or len(pending)!=result["pending_total"]):block("order_alert_exact_receipt_required")
        plan=territorial.routing(cur,b,allowed)
        if plan is None:block("territory_coverage_incomplete")
        records=[]
        for row in pending:
            ident=row["observation_hash"]
            if row["first_seen"]!=old or row["receipt"] is not None:block("order_alert_exact_receipt_required")
            cur.execute("SELECT 1 FROM "+TABLE+" WHERE observation_hash=%s UNION ALL SELECT 1 FROM "+deferred.RECOVERY_CLAIMS+" WHERE observation_hash=%s LIMIT 1",(ident,ident))
            if cur.fetchone():block("delivery_uncertain")
            item=_item(row,proofs,feed)
            first=health.timestamp(item["first_seen"]);checked=health.timestamp(item["checked_at"])
            if not permit[1]<=first<=old<checked<=at:block("order_alert_proof_unverified")
            route=territorial.pinned(cur,plan,b,allowed,row)
            if route is None:block("order_alert_route_unverified")
            target=territorial.destination(route)
            # This hold can safely use a valid transfer lease even if it is
            # too late to claim. The normal sender will defer again rather
            # than send from a lease beyond the 225-second margin.
            reason=item["reason"] if item["state"]=="unverified" else "lease_margin"
            records.append((ident,receipt["snapshot_sha256"],permit[0],first,routes,target["binding_revision"],
                            _digest(cfg,snapshot,item),item["state"],reason,checked,stamp))
        if not authorized(initial,permit,clock()):block("configuration_changed")
        for record in records:
            cur.execute("INSERT INTO "+deferred.TABLE+""" (observation_hash,origin_snapshot_sha256,proof_epoch,source_first_seen,
                        route_sha256,binding_revision,proof_sha256,proof_state,reason,checked_at,deferred_at)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",record)
        if not authorized(initial,permit,clock()):block("configuration_changed")
        return len(records)


def claim_one(initial,snapshot,proofs,permit,stamp):
    """Durably record exact proof digest and irreversible attempted state together."""
    from utils import vendor_periodic_intake as auto
    require_fresh=auto.deferred_missing_permit(initial,stamp) is not None
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,names,allowed,feed,routes,receipt,plan=_locked(cur,initial,snapshot,permit,stamp)
        from utils import vendor_cutover_quarantine as quarantine
        excluded=hold.automatic_hashes(cur,cfg,uid)
        cur.execute("SELECT 1 FROM wokker_vendor_reviews.order_observation_seen WHERE state IN('attempted','unconfirmed') AND NOT(observation_hash=ANY(%s::text[])) LIMIT 1",(excluded,))
        if cur.fetchone():block("delivery_uncertain")
        waiting=deferred.records(cur,cfg,uid)
        if partial.enabled():
            # Only current unresolved comments are candidates. Earlier-day
            # records remain durably pending and visible in status, never replay.
            cur.execute("""SELECT * FROM wokker_vendor_reviews.order_observation_seen
                WHERE state='pending' AND (NOT(observation_hash=ANY(%s::text[])) OR (display_day=%s AND visible))
                ORDER BY first_seen,observation_hash LIMIT 200 FOR UPDATE""",(list(waiting),feed["display_day"]))
        else:
            cur.execute("SELECT * FROM wokker_vendor_reviews.order_observation_seen WHERE state='pending' ORDER BY first_seen,observation_hash LIMIT 200 FOR UPDATE")
        pending=cur.fetchall()
        if not pending:return None
        if len(pending)>=200 or sum(x["observation_hash"] not in waiting for x in pending)>receipt["queued"]:
            block("order_alert_exact_receipt_required")
        # Validate all fresh pending before any mutation or provider call.
        # Missing proof remains a batch blocker (e.g. pre-epoch current gap).
        # Only explicit unverified v2 evidence may become durable deferred.
        eligible=[];to_defer=[]
        for row in pending:
            earlier=waiting.get(row["observation_hash"])
            if earlier is not None:
                if earlier["route_sha256"]!=routes:block("order_alert_route_unverified")
                # No prior-epoch or absent proof is ever upgraded by inference.
                if str(earlier["proof_epoch"])!=permit[0] or (row["restaurant_key"],row["order_number"]) not in proofs:continue
            item=_item(row,proofs,feed,earlier)
            if earlier is not None and require_fresh and not _fresh_deferred(item,earlier,feed):continue
            route=territorial.pinned(cur,plan,b,allowed,row)
            if route is None:block("order_alert_route_unverified")
            target=territorial.destination(route)
            if earlier and str(earlier["binding_revision"])!=target["binding_revision"]:block("order_alert_route_unverified")
            if item["state"]=="unverified":
                if not partial.enabled():block("order_alert_proof_unverified")
                if earlier is None:to_defer.append((row,item,target,item["reason"]))
                continue
            if item["state"] not in ("visible","absent"):block("order_alert_proof_unverified")
            eligible.append((dict(row),item,target))
        margin_low=partial.enabled() and (health.timestamp(snapshot.observation["observed_at"])<stamp-timedelta(minutes=3,seconds=45)
                                    or min(permit[2],initial[0].until)<=stamp+timedelta(seconds=75))
        if margin_low:
            # Valid current evidence can still be durably held for a fresh
            # lease; no claim is attempted and no delivery is implied.
            to_defer.extend((row,item,target,"lease_margin") for row,item,target in eligible if row["observation_hash"] not in waiting)
        if not authorized(initial,permit,stamp):block("configuration_changed")
        for row,item,target,reason in to_defer:
            cur.execute("INSERT INTO "+deferred.TABLE+""" (observation_hash,origin_snapshot_sha256,proof_epoch,source_first_seen,
                        route_sha256,binding_revision,proof_sha256,proof_state,reason,checked_at,deferred_at)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(row["observation_hash"],snapshot.digest,permit[0],
                        health.timestamp(item["first_seen"]),routes,target["binding_revision"],_digest(cfg,snapshot,item),
                        item["state"],reason,health.timestamp(item["checked_at"]),stamp))
        if not eligible or margin_low:return None
        row,item,target=eligible[0];digest=_digest(cfg,snapshot,item)
        from utils import vendor_prior_day_fence as prior_fence
        prior_fence.guard(cur,row["observation_hash"])
        cur.execute("INSERT INTO "+TABLE+""" (observation_hash,snapshot_sha256,proof_epoch,proof_sha256,proof_state,
                    source_observed_at,route_sha256,binding_revision,claimed_at)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(row["observation_hash"],snapshot.digest,permit[0],digest,item["state"],
                    health.timestamp(item["first_seen"]),routes,target["binding_revision"],stamp))
        cur.execute("""UPDATE wokker_vendor_reviews.order_observation_seen SET state='attempted',order_number=NULL
                       WHERE observation_hash=%s AND state='pending'""",(row["observation_hash"],))
        if cur.rowcount!=1 or not authorized(initial,permit,stamp):
            block("configuration_changed")
        return row,target,digest,routes


# One committed claim may recover a known DB row-lock timeout only while
# provider I/O has provably not started in this live invocation. No token is
# persisted or revived on restart. A failed rollback is not retryable.
_PRE_SEND_LOCK_RETRY=object()
_MAX_PRE_SEND_LOCK_RETRIES=2
_PRE_SEND_LOCK_BACKOFF=0.25


class _PreSendLock(Exception):pass


def _authorize_delivery(cur,initial,snapshot,proofs,permit,claimed,stamp):
    row,target,digest,expected_routes=claimed
    cfg,uid,b,names,allowed,feed,routes,receipt,plan=_locked(cur,initial,snapshot,permit,stamp)
    if routes!=expected_routes:block("order_alert_route_unverified")
    earlier=deferred.records(cur,cfg,uid,pending=False,ident=row["observation_hash"]).get(row["observation_hash"])
    if earlier and (earlier["route_sha256"]!=routes or str(earlier["proof_epoch"])!=permit[0] or str(earlier["binding_revision"])!=target["binding_revision"]):block("order_alert_route_unverified")
    item=_item(row,proofs,feed,earlier)
    from utils import vendor_periodic_intake as auto
    if earlier is not None and auto.deferred_missing_permit(initial,stamp) is not None and not _fresh_deferred(item,earlier,feed):
        block("order_alert_proof_unverified")
    if item["state"] not in ("visible","absent"):block("order_alert_proof_unverified")
    if not hmac.compare_digest(_digest(cfg,snapshot,item),digest):block("order_alert_proof_unverified")
    cur.execute("SELECT * FROM "+TABLE+" WHERE observation_hash=%s",(row["observation_hash"],))
    claim=cur.fetchone()
    if (not claim or claim["snapshot_sha256"]!=snapshot.digest or str(claim["proof_epoch"])!=permit[0]
            or claim["proof_sha256"]!=digest or claim["route_sha256"]!=routes or str(claim["binding_revision"])!=target["binding_revision"]):
        block("order_alert_proof_unverified")
    cur.execute("SELECT * FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=%s FOR UPDATE",(row["observation_hash"],))
    actual=cur.fetchone()
    if not actual or dict(actual)!=dict(row,state="attempted",order_number=None):block("delivery_uncertain")
    route=territorial.pinned(cur,plan,b,allowed,row)
    if route is None or territorial.destination(route)!=target or not authorized(initial,permit,stamp):
        block("order_alert_route_unverified")
    hold.guard(cur,row["observation_hash"])
    return route,names,row,item


def deliver(initial,snapshot,proofs,permit,claimed,stamp,*,retry_clock=None):
    """Second independent authorization + exact source proof after committed claim."""
    provider_started=False
    try:
        with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
            try:
                route,names,row,item=_authorize_delivery(cur,initial,snapshot,proofs,permit,claimed,stamp)
            except DatabaseError as exc:
                if exc.pgcode!="55P03":raise
                # Escape the transaction before translating to the sentinel:
                # psycopg must roll back the failed SELECT/lock acquisition,
                # and no provider function has yet been called.
                raise _PreSendLock from None
            if retry_clock is not None and not _retry_margin(initial,snapshot,permit,retry_clock()):
                block("delivery_uncertain")
            provider_started=True
            result=obs.deliver_claimed(cur,route["binding"],names,row,item["comment"])
            from utils import vendor_terminal_unknown as terminal
            if result["state"]=="unconfirmed" and terminal.enabled():
                cfg=obs.config()
                if cfg[:3]!=initial[0].pins:raise obs.Reject
                terminal.record(cur,cfg,initial[1],snapshot,claimed,stamp)
                return "unconfirmed_isolated"
            return result["state"]
    except _PreSendLock:
        if provider_started:raise
        return _PRE_SEND_LOCK_RETRY


def _retry_margin(initial,snapshot,permit,stamp):
    # Reserve the original sender's 75-second transfer margin. Do not extend
    # a stale lease or grant, and never retry under a changed permission.
    return (authorized(initial,permit,stamp)
            and health.timestamp(snapshot.observation["observed_at"])>=stamp-timedelta(minutes=3,seconds=45)
            and min(permit[2],initial[0].until)>stamp+timedelta(seconds=75))


async def drain(initial,ctx,snapshot,raw_snapshot,permit,clock):
    """No provider call without a freshly fetched exact proof both before/after claim."""
    from utils import vendor_periodic_intake as auto
    while True:
        stamp=clock()
        if not authorized(initial,permit,stamp):block("configuration_changed")
        # Before any new durable claim only. The post-claim exchange below
        # must still fail closed, never align/retry an uncertain send.
        raw=await auto.checking_exchange(initial,ctx,"GET",proof.PATH,clock,permit=permit)
        proofs=validate_proofs(raw,snapshot,raw_snapshot,permit,clock())
        claimed=await asyncio.to_thread(claim_one,initial,snapshot,proofs,permit,clock())
        if claimed is None:return
        # A revoked grant or lost proof after claim leaves an uncertain attempt.
        # Only a proven pre-provider lock timeout permits bounded local
        # revalidation of the same claim (never re-claim or restart/replay).
        retries=0
        while True:
            if not authorized(initial,permit,clock()):block("configuration_changed")
            if retries and not _retry_margin(initial,snapshot,permit,clock()):block("delivery_uncertain")
            raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",proof.PATH)
            fresh=validate_proofs(raw,snapshot,raw_snapshot,permit,clock())
            stamp=clock()
            if retries and not _retry_margin(initial,snapshot,permit,stamp):block("delivery_uncertain")
            outcome=await asyncio.to_thread(deliver,initial,snapshot,fresh,permit,claimed,stamp,
                                            **({"retry_clock":clock} if retries else {}))
            if outcome is not _PRE_SEND_LOCK_RETRY:
                if outcome=="unconfirmed_isolated":
                    LOG.warning("Vendor terminal unknown isolated; no retry or receipt")
                elif outcome!="sent":block("delivery_uncertain")
                break
            if retries>=_MAX_PRE_SEND_LOCK_RETRIES or not _retry_margin(initial,snapshot,permit,clock()):
                block("delivery_uncertain")
            retries+=1
            LOG.info("Vendor order alert pre-send lock revalidation: %d",retries)
            await asyncio.sleep(_PRE_SEND_LOCK_BACKOFF)
