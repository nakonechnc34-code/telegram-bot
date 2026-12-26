"""Automatic *order-observation* notifications, not a verified feedback feed.

Only an owner-authorized current #653 receipt, exact source proof and immutable
territory route can enter the irreversible existing sender. No retries after
ambiguous provider response. No guest text persisted in the database.
"""
from datetime import timedelta
from hashlib import sha256
import asyncio
import hmac
import os
from uuid import UUID

from psycopg2.extras import RealDictCursor
from utils import vendor_periodic_stage as health
from utils import vendor_order_alert_proof as proof
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as peer
from utils import vendor_observation_transport as obs
from utils import vendor_observation_territories as territorial

PREFIX="WOKKER_VENDOR_PERIODIC_"
TABLE="wokker_vendor_reviews.order_observation_alert_claim"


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
        start=health.timestamp(os.environ[PREFIX+"ORDER_FROM"])
        end=health.timestamp(os.environ[PREFIX+"ORDER_UNTIL"])
        if not start<=stamp<end or end-start>timedelta(days=1):raise ValueError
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
    try:return proof.parse(raw,snapshot.observation,raw_snapshot,permit[0],stamp,permit[1])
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
            or receipt["kind"]!="current" or receipt["state"]!="prepared" or not receipt["queued"]):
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
        excluded=quarantine.hashes(cur,cfg,uid)
        cur.execute("""SELECT count(*) FILTER(WHERE state='pending') AS pending,
                count(*) FILTER(WHERE state IN('attempted','unconfirmed') AND NOT(observation_hash=ANY(%s::text[]))) AS uncertain
                FROM wokker_vendor_reviews.order_observation_seen""",(excluded,))
        counts=cur.fetchone()
        if counts["uncertain"]:block("delivery_uncertain")
        if not counts["pending"]:return False
        _locked(cur,initial,snapshot,permit,stamp)
        return True


def _digest(cfg,snapshot,item):
    return hmac.new(cfg[4],b"vendor-order-alert-claim-v1\x00"+snapshot.digest.encode()+b"\x00"+wire.encode(item),sha256).hexdigest()


def _item(row,proofs,feed):
    item=proofs.get((row["restaurant_key"],row["order_number"]))
    if (not item or item["rating"]!=row["rating"] or item["display_group_day"]!=row["display_day"].isoformat()
            or row["display_day"]!=feed["display_day"] or row["first_seen"]!=feed["observed_at"]
            or not row["visible"] or not obs.v.valid_order_number(row["order_number"])):
        block("order_alert_proof_unverified")
    return item


def claim_one(initial,snapshot,proofs,permit,stamp):
    """Durably record exact proof digest and irreversible attempted state together."""
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,names,allowed,feed,routes,receipt,plan=_locked(cur,initial,snapshot,permit,stamp)
        from utils import vendor_cutover_quarantine as quarantine
        excluded=quarantine.hashes(cur,cfg,uid)
        cur.execute("SELECT 1 FROM wokker_vendor_reviews.order_observation_seen WHERE state IN('attempted','unconfirmed') AND NOT(observation_hash=ANY(%s::text[])) LIMIT 1",(excluded,))
        if cur.fetchone():block("delivery_uncertain")
        cur.execute("SELECT * FROM wokker_vendor_reviews.order_observation_seen WHERE state='pending' ORDER BY first_seen,observation_hash LIMIT 200 FOR UPDATE")
        pending=cur.fetchall()
        if not pending:return None
        if len(pending)>receipt["queued"]:block("order_alert_exact_receipt_required")
        # Validate all pending proof/route pairs before the first irreversible
        # claim. A missing proof is never interpreted as an absent comment.
        eligible=[]
        for row in pending:
            item=_item(row,proofs,feed)
            route=territorial.pinned(cur,plan,b,allowed,row)
            if route is None:block("order_alert_route_unverified")
            eligible.append((dict(row),item,territorial.destination(route)))
        row,item,target=eligible[0];digest=_digest(cfg,snapshot,item)
        cur.execute("INSERT INTO "+TABLE+""" (observation_hash,snapshot_sha256,proof_epoch,proof_sha256,proof_state,
                    source_observed_at,route_sha256,binding_revision,claimed_at)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(row["observation_hash"],snapshot.digest,permit[0],digest,item["state"],
                    health.timestamp(item["first_seen"]),routes,target["binding_revision"],stamp))
        cur.execute("""UPDATE wokker_vendor_reviews.order_observation_seen SET state='attempted',order_number=NULL
                       WHERE observation_hash=%s AND state='pending'""",(row["observation_hash"],))
        if cur.rowcount!=1 or not authorized(initial,permit,stamp):
            block("configuration_changed")
        return row,target,digest,routes


def deliver(initial,snapshot,proofs,permit,claimed,stamp):
    """Second independent authorization + exact source proof after committed claim."""
    row,target,digest,expected_routes=claimed
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,names,allowed,feed,routes,receipt,plan=_locked(cur,initial,snapshot,permit,stamp)
        if routes!=expected_routes:block("order_alert_route_unverified")
        item=_item(row,proofs,feed)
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
        result=obs.deliver_claimed(cur,route["binding"],names,row,item["comment"])
        return result["state"]


async def drain(initial,ctx,snapshot,raw_snapshot,permit,clock):
    """No provider call without a freshly fetched exact proof both before/after claim."""
    while True:
        stamp=clock()
        if not authorized(initial,permit,stamp):block("configuration_changed")
        raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",proof.PATH)
        proofs=validate_proofs(raw,snapshot,raw_snapshot,permit,clock())
        claimed=await asyncio.to_thread(claim_one,initial,snapshot,proofs,permit,clock())
        if claimed is None:return
        # A revoked grant or lost proof after claim leaves an uncertain attempt;
        # never retry or manufacture a provider result.
        raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",proof.PATH)
        fresh=validate_proofs(raw,snapshot,raw_snapshot,permit,clock())
        if await asyncio.to_thread(deliver,initial,snapshot,fresh,permit,claimed,clock())!="sent":
            block("delivery_uncertain")
