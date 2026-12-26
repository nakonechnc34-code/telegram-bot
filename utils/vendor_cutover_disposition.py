"""Owner-approved suppression of one exact expired, never-attempted recovery batch.

No source or provider call, no automatic transition, no deletion or new claim.
The existing terminal suppressed state retains the observation witness; existing
immutable recovery receipts and route/claim history are never changed.
"""
from datetime import timedelta,timezone
from hashlib import sha256
import hmac
import os
from uuid import UUID

from psycopg2.extras import RealDictCursor
from utils import vendor_observation_transport as obs
from utils import vendor_observation_territories as territorial
from utils import vendor_cutover_quarantine as quarantine
from utils import vendor_cutover_recovery_wire as recovery
from utils import vendor_periodic_stage as health
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_review as review
from utils import vendor_periodic_intake as auto
from utils import vendor_deferred_comment as deferred
from utils.yandex_collector_contract import stable_hash

FLAG="WOKKER_VENDOR_CUTOVER_DISPOSE"
SEEN=quarantine.SEEN
RECEIPTS=quarantine.RECEIPTS
CLAIMS=quarantine.CLAIMS
ALERTS="wokker_vendor_reviews.order_observation_alert_claim"


def enabled():
    return os.getenv(FLAG)=="1"


def stopped():
    return (enabled() and obs._review_cutover()
            and all(os.getenv(name)!="1" for name in (
                "WOKKER_VENDOR_CUTOVER_RECOVERY_SEND",
                auto.PREFIX+"AUTO_PREPARE",auto.PREFIX+"ORDER_ALERTS",auto.PREFIX+"AUTO_DISPATCH")))


def decision(cur,cfg,uid,b,mapping,names,allowed,ident,stamp):
    feed=obs._feed(cur)
    obs.check_feed(feed,uid,cfg,obs.expected_scope(mapping,cfg[4]))
    if feed["display_day"]>=stamp.astimezone(health.MOSCOW).date():raise obs.Reject
    plan=territorial.routing(cur,b,allowed)
    if plan is None:raise obs.Reject
    routes=auto.route_digest(cur,cfg,b,names,allowed)
    second=plan["secondary"]["binding"]
    cur.execute("SELECT * FROM "+RECEIPTS+" WHERE receipt_id=%s FOR UPDATE",(ident,))
    r=cur.fetchone()
    if (not r or r["owner_id"]!=uid or tuple(str(r[x]) for x in ("generation","binding_revision","mapping_revision"))!=cfg[:3]
            or str(r["second_revision"])!=str(second["revision"])
            or r["activation_at"]!=second["activated_at"]
            or r["feed_observed_at"]!=feed["observed_at"] or r["route_sha256"]!=routes
            or not feed["observed_at"]<=r["authorized_at"]<r["until"]<=stamp
            or r["until"]-r["authorized_at"]>timedelta(minutes=30)
            or any(r[x] is not None for x in ("send_started_at","send_digest","send_snapshot_sha256","send_proof_sha256"))
            or not 1<=r["pending_count"]<=199):raise obs.Reject
    cur.execute("SELECT 1 FROM "+RECEIPTS+" WHERE owner_id=%s AND until>%s LIMIT 1",(uid,stamp))
    if cur.fetchone():raise obs.Reject
    legacy=obs._legacy_counts(cur,uid)
    if legacy["pending"] or legacy["uncertain"] or deferred.any_pending(cur):raise obs.Reject
    excluded=quarantine.hashes(cur,cfg,uid)
    cur.execute("SELECT 1 FROM "+SEEN+" WHERE state IN('attempted','unconfirmed') AND NOT(observation_hash=ANY(%s::text[])) LIMIT 1",(excluded,))
    if cur.fetchone():raise obs.Reject
    cur.execute("SELECT 1 FROM "+CLAIMS+" WHERE receipt_id=%s LIMIT 1",(ident,))
    if cur.fetchone():raise obs.Reject
    cur.execute("SELECT * FROM "+SEEN+" WHERE state='pending' ORDER BY observation_hash LIMIT 200 FOR UPDATE")
    rows=cur.fetchall()
    if len(rows)!=r["pending_count"]:raise obs.Reject
    items=[];ids=[];counts={"primary":0,"secondary":0}
    for row in rows:
        point=row["restaurant_key"];order=row["order_number"]
        if (row["first_seen"]!=feed["observed_at"] or row["display_day"]!=feed["display_day"]
                or not row["visible"] or row["receipt"] is not None or not obs.v.valid_order_number(order)
                or point not in mapping or stable_hash(cfg[4],"vendor",mapping[point],"all-order-observation:"+order)!=row["observation_hash"]):
            raise obs.Reject
        route=territorial.pinned(cur,plan,b,allowed,row)
        if route is None:raise obs.Reject
        target=territorial.destination(route)
        ids.append(row["observation_hash"])
        items.append({"restaurant_key":point,"visible_order_number":order,
                      "display_group_day":row["display_day"].isoformat(),"rating":row["rating"],
                      "binding_revision":target["binding_revision"]})
        counts["primary" if target["binding_revision"]==str(b["revision"]) else "secondary"]+=1
    cur.execute("SELECT 1 FROM "+CLAIMS+" WHERE observation_hash=ANY(%s::text[]) UNION ALL SELECT 1 FROM "+ALERTS+" WHERE observation_hash=ANY(%s::text[]) LIMIT 1",(ids,ids))
    if cur.fetchone():raise obs.Reject
    iso=lambda x:x.astimezone(timezone.utc).isoformat()
    raw=recovery.canonical({"version":recovery.VERSION,"receipt":ident,"epoch":str(r["epoch"]),
         "not_before":iso(r["authorized_at"]),"until":iso(r["until"]),
         "feed_observed_at":iso(feed["observed_at"]),"pins":list(cfg[:3]),
         "route_sha256":routes,"items":sorted(items,key=recovery.order.key)})
    manifest_sha=sha256(raw).hexdigest()
    if not hmac.compare_digest(manifest_sha,r["manifest_sha256"]):raise obs.Reject
    evidence=[uid,list(cfg[:3]),ident,manifest_sha,routes,ids,counts,feed["display_day"].isoformat()]
    digest=hmac.new(cfg[4],b"vendor-cutover-suppress-v1\x00"+wire.encode(evidence),sha256).hexdigest()
    return ids,{"ready":True,"pending":len(ids),**counts,"day":feed["display_day"].isoformat(),"decision_digest":digest}


def action(key,uid,operation,ident,expected=None,clock=None):
    obs.v.verify_identity(key,uid)
    if (type(ident) is not str or str(UUID(ident))!=ident
            or operation not in ("dispose_preview","dispose_commit")
            or (operation=="dispose_commit" and (type(expected) is not str or not wire.HASH.fullmatch(expected)))):
        raise ValueError
    if not stopped():raise obs.v.Conflict
    clock=clock or review._now
    try:
        with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
            cfg=obs.config()
            owner,b,mapping,names,allowed=obs.locked_context(cur,cfg)
            obs.v.actor(cur,key,uid)
            if owner!=uid or not stopped():raise obs.Reject
            ids,result=decision(cur,cfg,uid,b,mapping,names,allowed,ident,clock())
            if not stopped() or obs.config()!=cfg:raise obs.Reject
            if operation=="dispose_preview":return result
            review._digest(expected,result["decision_digest"])
            cur.execute("UPDATE "+SEEN+" SET state='suppressed',order_number=NULL WHERE observation_hash=ANY(%s::text[]) AND state='pending' AND receipt IS NULL AND order_number IS NOT NULL",(ids,))
            if cur.rowcount!=len(ids) or not stopped() or obs.config()!=cfg:raise obs.Reject
            obs.v.actor(cur,key,uid)
            return {"state":"closed_without_send","closed":len(ids)}
    except (obs.Reject,auto.Blocked):raise obs.v.Conflict from None
