"""Independent durable feed guard for recurring display groups (OFF by default).

No publication timestamp inference, source acquisition or sender. A transition
may alter only a terminal visible identity's group label. Any missing current
identity, changed rating/point or pending moved identity keeps the old feed.
"""
from datetime import timedelta
from utils import vendor_periodic_stage as health
from utils import vendor_partial_order_proof as partial
from utils import vendor_order_alert_sender as sender
from utils import vendor_observation_transport as obs
from utils import vendor_observation_territories as territorial
from utils import vendor_cutover_quarantine as quarantine
from utils.yandex_collector_contract import stable_hash


def classify(cur,cfg,uid,feed,p,initial,permit,stamp):
    if not partial.group_shift_enabled():return None
    from utils.vendor_periodic_intake import Blocked
    if permit is None or not partial.enabled() or not sender.authorized(initial,permit,stamp):
        raise Blocked("order_alert_permission_required")
    rows=p["order_observations"];old_day=feed["display_day"];old=old_day.isoformat()
    day=p["window"][1];at=p["observed_at"]
    if at==feed["observed_at"] and old==day:return {"moved":[],"fresh":[]}
    def reject():raise Blocked("observation_changed")
    cur.execute("""SELECT observation_hash,restaurant_key,display_day,rating,visible,state
        FROM wokker_vendor_reviews.order_observation_seen
        WHERE visible OR observation_hash=ANY(%s::text[]) ORDER BY observation_hash LIMIT 1000""",(sorted(rows),))
    saved={x["observation_hash"]:dict(x) for x in cur.fetchall()}
    if len(saved)>=1000:reject()
    fresh=set(rows)-saved.keys();visible={i for i,x in saved.items() if x["visible"]}
    moved=[]
    if any(rows[i][1]!=day for i in fresh):reject()
    if old!=day:
        # The previous window's oldest group is outside the new window. Every
        # prior current identity must remain and every overlap must be exact.
        if (old_day+timedelta(days=1)!=stamp.astimezone(health.MOSCOW).date()
                or not permit[1]<=feed["observed_at"]<at<=stamp<permit[2]
                or at-feed["observed_at"]>timedelta(minutes=15)
                or any(saved[i]["display_day"]!=old_day-timedelta(days=1) for i in visible-rows.keys())):reject()
    elif not visible<=rows.keys():reject()
    excluded=set(quarantine.hashes(cur,cfg,uid))
    for ident in saved.keys()&rows.keys():
        row=saved[ident];point,group,rating=rows[ident]
        if (row["restaurant_key"],row["display_day"].isoformat(),row["rating"])==(point,group,rating):continue
        if (old!=day or ident not in visible or row["display_day"].isoformat()!=day
                or group!=p["window"][0] or row["restaurant_key"]!=point or row["rating"]!=rating
                or (row["state"] not in ("baseline","sent","suppressed") and ident not in excluded)):
            reject()
        moved.append(ident)
    if moved and (not permit[1]<=feed["observed_at"]<at<=stamp<permit[2]
                  or at-feed["observed_at"]>timedelta(minutes=15)):reject()
    return {"moved":sorted(moved),"fresh":sorted(fresh)}


def verify_new(cur,cfg,b,points,feed,p,observation,group,proofs):
    """No new current alert is staged from historical or absent source proof."""
    from utils.vendor_periodic_intake import Blocked
    if not group or not group["moved"]:return
    if proofs is None:raise Blocked("order_alert_proof_unverified")
    plan=territorial.routing(cur,b,points)
    if plan is None:raise Blocked("territory_coverage_incomplete")
    fresh=set(group["fresh"])
    for row in observation["rows"]:
        ident=stable_hash(cfg[4],"vendor",row["source_key"],"all-order-observation:"+row["visible_order_number"])
        if ident not in fresh:continue
        if territorial.choose(plan,b,points,row["restaurant_key"],row["rating"],p["observed_at"]) is None:continue
        item=proofs.get(partial.key(row))
        if (not item or partial.witness(row)!=partial.witness(item)
                or not feed["observed_at"]<health.timestamp(item["first_seen"])<=p["observed_at"]):
            raise Blocked("order_alert_proof_unverified")
