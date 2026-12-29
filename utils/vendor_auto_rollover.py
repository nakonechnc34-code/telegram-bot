"""Opt-in automatic adjacent-day intake of proven first-observed current orders.

All normal route/claim/partial-proof guards remain mandatory. A missing proof
or discontinuity preserves the prior feed; the manual first-day review remains
necessary. No historical publication claim, no replay, no new sender path.
"""
import asyncio
from datetime import timedelta
from hashlib import sha256
import hmac
import os
from psycopg2.extras import RealDictCursor
from utils import vendor_periodic_stage as health
from utils import vendor_periodic_intake as auto
from utils import vendor_partial_order_proof as partial
from utils import vendor_order_alert_proof as proof
from utils import vendor_order_alert_sender as sender
from utils import vendor_observation_transport as obs
from utils import vendor_observation_territories as territorial
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as peer
from utils import vendor_reverse_snapshot_review as review
from utils.yandex_ui_poll import vendor_all_order_window


def enabled():return partial.rollover_enabled()


def checked(initial,permit,stamp):
    return (enabled() and partial.enabled() and os.getenv("WOKKER_VENDOR_CUTOVER_RECOVERY_SEND")!="1"
            and sender.authorized(initial,permit,stamp))


def plan(cur,cfg,uid,b,mapping,names,points,feed,routes,p,snapshot,initial,permit,stamp,proofs=None):
    if not checked(initial,permit,stamp):raise auto.Blocked("configuration_changed")
    deferred_permit=auto.deferred_missing_permit(initial,stamp)
    gate=(deferred_permit,routes) if deferred_permit is not None else None
    result,_=review.plan_locked(cur,cfg,uid,b,mapping,points,p,feed,snapshot.observation,stamp,
                                  reviewed_quarantine=True,reviewed_deferred=True,reviewed_hold=True,missing_deferred_gate=gate)
    if not result["day_transition"] or not result["unseen_current_potentially_eligible"]:
        return None
    day=stamp.astimezone(health.MOSCOW).date();at=p["observed_at"]
    def reject():raise auto.Blocked("rollover_requires_owner_review")
    if (not result["rollover_ready"] or result["changed"] or result.get("missing_deferred_rollover",0)
            or feed["display_day"]+timedelta(days=1)!=day
            or p["window"][1]!=day.isoformat() or not permit[1]<=feed["observed_at"]<at<=stamp
            or at-feed["observed_at"]>timedelta(minutes=15)):
        reject()
    territory=territorial.routing(cur,b,points)
    if territory is None or auto.route_digest(cur,cfg,b,names,points)!=routes:reject()
    # Yesterday's previously visible current-day orders must survive unchanged.
    cur.execute("SELECT observation_hash,restaurant_key,display_day,rating FROM wokker_vendor_reviews.order_observation_seen WHERE visible AND display_day=%s",(feed["display_day"],))
    if any(p["order_observations"].get(x["observation_hash"])!=(x["restaurant_key"],x["display_day"].isoformat(),x["rating"]) for x in cur.fetchall()):reject()
    cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_cutover_recovery') AS relation")
    if not cur.fetchone()["relation"]:reject()
    cur.execute("SELECT 1 FROM wokker_vendor_reviews.order_observation_cutover_recovery WHERE owner_id=%s AND until>%s LIMIT 1",(uid,stamp))
    if cur.fetchone():reject()
    cur.execute("SELECT observation_hash FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=ANY(%s::text[])",(list(p["order_observations"]),))
    seen={x["observation_hash"] for x in cur.fetchall()}
    candidates=[]
    from utils.yandex_collector_contract import stable_hash
    for card in snapshot.observation["rows"]:
        ident=stable_hash(cfg[4],"vendor",card["source_key"],"all-order-observation:"+card["visible_order_number"])
        if ident in seen or card["display_group_day"]!=day.isoformat():continue
        route=territorial.choose(territory,b,points,card["restaurant_key"],card["rating"],at)
        if route is None:continue
        if proofs is not None:
            item=proofs.get(proof.key(card))
            if (not item or proof.witness(item)!=proof.witness(card)
                    or not feed["observed_at"]<health.timestamp(item["first_seen"])<=at):
                reject()
        candidates.append([ident,territorial.destination(route)])
    candidates.sort(key=lambda x:x[0])
    count=len(candidates)
    if count!=result["unseen_current_potentially_eligible"] or not 1<=count<=199:reject()
    evidence={"source":snapshot.digest,"decision":result["decision_digest"],"route":routes,
              "epoch":permit[0],"permission_start":permit[1].isoformat(),"permission_end":permit[2].isoformat(),
              "candidates":candidates}
    return count,hmac.new(cfg[4],b"vendor-auto-adjacent-day-v1\x00"+wire.encode(evidence),sha256).hexdigest()


def preview(initial,snapshot,permit,stamp,proofs=None):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,uid,b,mapping,names,points,feed,routes=auto.locked(cur,initial,stamp)
        p=vendor_all_order_window(mapping,snapshot.observation,stamp,cfg[4])
        return plan(cur,cfg,uid,b,mapping,names,points,feed,routes,p,snapshot,initial,permit,stamp,proofs)


def stage(initial,snapshot,raw,raw_proof,permit,expected,clock):
    stamp=clock()
    proofs=sender.validate_proofs(raw_proof,snapshot,raw,permit,stamp)
    deferred_permit=auto.deferred_missing_permit(initial,stamp)
    def authorize(cur):
        from utils import vendor_worker_runtime as runtime
        runtime.fence(cur)
        when=clock()
        if not checked(initial,permit,when) or auto.deferred_missing_permit(initial,when)!=deferred_permit:return False
        obs.r.owner_current(cur,initial[1])
        return checked(initial,permit,clock())
    def prepare(cur,cfg,uid,b,mapping,points,p,feed,observation,now):
        if uid!=initial[1] or not authorize(cur):raise obs.Reject
        cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY key")
        names={x["key"]:x["name"] for x in cur.fetchall()}
        routes=auto.route_digest(cur,cfg,b,names,points)
        actual=plan(cur,cfg,uid,b,mapping,names,points,feed,routes,p,snapshot,initial,permit,now,proofs)
        if not actual:raise auto.Blocked("rollover_requires_owner_review")
        count,digest=actual
        review._digest(expected,digest)
        cur.execute("SELECT count(*) AS n FROM "+auto.TABLE)
        if cur.fetchone()["n"]>=auto.MAX_RECEIPTS:raise auto.Blocked("auto_receipt_capacity")
        cur.execute("SELECT 1 FROM "+auto.TABLE+" WHERE snapshot_sha256=%s OR (generation=%s AND binding_revision=%s AND mapping_revision=%s AND observed_at=%s)",(snapshot.digest,*cfg[:3],p["observed_at"]))
        if cur.fetchone():raise auto.Blocked("exact_receipt_mismatch")
        cur.execute("UPDATE "+auto.TABLE+" SET state='superseded_unconfirmed' WHERE owner_id=%s AND generation=%s AND binding_revision=%s AND mapping_revision=%s AND state='prepared' AND observed_at<%s",
                    (uid,*cfg[:3],p["observed_at"]))
        cur.execute("INSERT INTO "+auto.TABLE+" (snapshot_sha256,owner_id,generation,binding_revision,mapping_revision,display_day,observed_at,route_sha256,kind,queued,prepared_at,state) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'current',%s,%s,'prepared')",
                    (snapshot.digest,uid,*cfg[:3],p["window"][1],p["observed_at"],routes,count,now))
        return count
    result=obs.ingest_reviewed_rollover_current(auto.header(),snapshot.observation,snapshot.pins,prepare,authorize,stamp,reviewed_hold=True)
    if result!={"state":"accepted"}:raise auto.Blocked("intake_unconfirmed")


async def maybe_stage(initial,ctx,snapshot,raw,permit,clock):
    if not enabled():return False
    if permit is None or not checked(initial,permit,clock()):raise auto.Blocked("order_alert_permission_required")
    previewed=await asyncio.to_thread(preview,initial,snapshot,permit,clock())
    if previewed is None:return False
    # mTLS lease and complete proof are required before the new-day DB transition.
    # No read of provider or additional source refresh here.
    raw_proof=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",proof.PATH)
    await asyncio.to_thread(stage,initial,snapshot,raw,raw_proof,permit,previewed[1],clock)
    return True
