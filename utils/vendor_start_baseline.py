"""Owner-confirmed exact fresh starting baseline; never send visible history.

Two distinct protected, complete adjacent-day snapshots must have the same
normalized source set, prior durable state and route pins. The owner approves
the exact count and digest; any change rejects. Display grouping is not a
publication date. Existing historical identity/state/receipt/first_seen/rating
and route/claim records are not removed or repurposed.
"""
import asyncio
from datetime import timedelta
from hashlib import sha256
import os
from itertools import combinations

from psycopg2.extras import RealDictCursor
from utils import vendor_observation_transport as obs
from utils import vendor_observation_territories as territorial
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as peer
from utils import vendor_reverse_snapshot_review as review
from utils import vendor_periodic_receiver as periodic
from utils import vendor_periodic_intake as auto
from utils import vendor_periodic_stage as health
from utils import vendor_cutover_recovery as recovery
from utils import vendor_cutover_quarantine as quarantine
from utils import vendor_deferred_comment as deferred

FLAG="WOKKER_VENDOR_START_BASELINE"
MAX_CONFIRM_GAP=timedelta(minutes=6)
GROWTH_FLAG="WOKKER_VENDOR_START_BASELINE_GROWTH"
MAX_GROWTH=2
GROUP_SHIFT_FLAG="WOKKER_VENDOR_START_BASELINE_GROUP_SHIFT"
PRIOR_COUNT="WOKKER_VENDOR_START_BASELINE_PRIOR_COUNT"
PRIOR_SET="WOKKER_VENDOR_START_BASELINE_PRIOR_SET_SHA256"
MAX_NEW_CURRENT=10


def enabled():
    return os.getenv(FLAG)=="1"


def allowed(initial,stamp):
    return (enabled() and quarantine.enabled()
            and os.getenv(recovery.SEND)!="1" and recovery.authorized(initial,stamp))


def set_sha(snapshot,rows=None):
    x=snapshot.observation
    return sha256(wire.encode({"point_scope":x["point_scope"],"from_date":x["from_date"],
        "through_date":x["through_date"],"rows":sorted(x["rows"] if rows is None else rows,key=lambda r:(r["restaurant_key"],r["visible_order_number"]))})).hexdigest()

def exact_extras(snapshot,approved_count,approved_set,rows=None):
    """Bounded unique exclusion proof, never silent acceptance of added rows."""
    rows=snapshot.observation["rows"] if rows is None else rows
    delta=len(rows)-approved_count
    if delta==0:return [] if set_sha(snapshot,rows)==approved_set else None
    if os.getenv(GROWTH_FLAG)!="1" or not 1<=delta<=MAX_GROWTH or len(rows)>100:return None
    result=None
    for indices in combinations(range(len(rows)),delta):
        excluded=set(indices)
        if set_sha(snapshot,[r for i,r in enumerate(rows) if i not in excluded])==approved_set:
            if result is not None:return None
            result=[rows[i] for i in indices]
    return result

def split_approved(snapshot,approved_count,approved_set):
    """Prove exact previous group-only shift against separately approved prior SHA."""
    if os.getenv(GROUP_SHIFT_FLAG)!="1":
        extra=exact_extras(snapshot,approved_count,approved_set)
        return None if extra is None else (extra,[],None)
    current=snapshot.observation
    prior=[r for r in current["rows"] if r["display_group_day"]==current["from_date"]]
    new=[r for r in current["rows"] if r["display_group_day"]==current["through_date"]]
    if (len(prior)+len(new)!=len(current["rows"]) or len(new)>MAX_NEW_CURRENT
            or os.getenv(PRIOR_COUNT)!=str(len(prior))):return None
    original=[dict(r,display_group_day=current["through_date"]) for r in prior]
    prior_sha=set_sha(snapshot,original)
    if os.getenv(PRIOR_SET)!=prior_sha:return None
    excluded=exact_extras(snapshot,approved_count,approved_set,original)
    if excluded is None:return None
    closed_keys={(r["restaurant_key"],r["visible_order_number"]) for r in excluded}
    closed=[r for r in prior if (r["restaurant_key"],r["visible_order_number"]) in closed_keys]
    if len(closed)!=len(excluded) or len(closed)!=2:return None
    return new,closed,prior_sha


def decision(cur,cfg,uid,b,mapping,names,points,p,feed,snapshot,initial,stamp,
             first_at=None,first_wire=None,approved_count=None,approved_set=None):
    if not allowed(initial,stamp):raise obs.Reject
    obs.check_feed(feed,uid,cfg,p["scope"])
    day=stamp.astimezone(health.MOSCOW).date();at=p["observed_at"]
    # This is an adjacent-day explicit launch cutoff, not a reconstruction of
    # earlier missed days or a same-day reset of already running delivery.
    if (feed["display_day"]+timedelta(days=1)!=day or p["window"][1]!=day.isoformat()
            or not feed["observed_at"]<at<=stamp or not initial[2]<=at<initial[3]
            or stamp-feed["observed_at"]>timedelta(hours=24)):raise obs.Reject
    # The durable DB feed predates some renewed source grants. Only the exact
    # separately approved group-shift split can use that historical DB cutoff;
    # every source observation itself must still fall inside the current grant.
    # An ordinary baseline, arbitrary growth or mismatched prior anchor cannot
    # bridge a grant boundary. No permission is extended backwards.
    split=split_approved(snapshot,approved_count,approved_set)
    if feed["observed_at"]<initial[2] and (
            os.getenv(GROUP_SHIFT_FLAG)!="1" or split is None):raise obs.Reject
    plan=territorial.routing(cur,b,points)
    if plan is None:raise obs.Reject
    second=plan["secondary"]["binding"]
    if (not second["baseline_observed_at"] or not second["activated_at"]
            or not second["baseline_observed_at"]<feed["observed_at"] or at<=second["activated_at"]):
        raise obs.Reject
    routes=auto.route_digest(cur,cfg,b,names,points)
    legacy=obs._legacy_counts(cur,uid)
    if legacy["pending"] or legacy["uncertain"] or deferred.any_pending(cur):raise obs.Reject
    excluded=quarantine.hashes(cur,cfg,uid)
    cur.execute("SELECT observation_hash FROM wokker_vendor_reviews.order_observation_seen WHERE state IN('pending','attempted','unconfirmed') AND NOT(observation_hash=ANY(%s::text[])) LIMIT 1",(excluded,))
    if cur.fetchone():raise obs.Reject
    cur.execute("SELECT count(*) AS n FROM wokker_vendor_reviews.order_observation_seen WHERE state='pending'")
    if cur.fetchone()["n"]:raise obs.Reject
    cur.execute("SELECT to_regclass(%s) AS receipt,to_regclass(%s) AS recovery",(auto.TABLE,recovery.TABLE))
    if not all(cur.fetchone().values()):raise obs.Reject
    cur.execute("SELECT 1 FROM "+recovery.TABLE+" WHERE owner_id=%s AND until>%s LIMIT 1",(uid,stamp))
    if cur.fetchone():raise obs.Reject
    rows=p["order_observations"]
    if any(v[2] is None for v in rows.values()):raise obs.Reject
    cur.execute("""SELECT observation_hash,restaurant_key,display_day,rating,first_seen,visible,state,receipt,order_number
        FROM wokker_vendor_reviews.order_observation_seen WHERE visible OR observation_hash=ANY(%s::text[])
        OR state IN('pending','attempted','unconfirmed') ORDER BY observation_hash LIMIT %s FOR UPDATE""",(sorted(rows),review.MAX_WITNESSES))
    saved={x["observation_hash"]:dict(x) for x in cur.fetchall()}
    if len(saved)>=review.MAX_WITNESSES or any(x["order_number"] is not None for x in saved.values()):raise obs.Reject
    cur.execute("SELECT state,count(*) AS n FROM wokker_vendor_reviews.order_observation_seen GROUP BY state")
    counts={x["state"]:x["n"] for x in cur.fetchall()}
    if (sum(counts.values())+len(rows)>200000 or counts.get("pending",0)
            or counts.get("attempted",0)+counts.get("unconfirmed",0)!=len(excluded)):raise obs.Reject
    overlap=saved.keys()&rows.keys()
    group_only=other=0
    for ident in overlap:
        old=saved[ident];point,group,rating=rows[ident]
        if old["restaurant_key"]!=point or old["rating"]!=rating:other+=1
        elif old["display_day"].isoformat()!=group:group_only+=1
    # Existing group label is a mutable observation, never publication date.
    # Reject any point/rating change, even if an operator wants a new baseline.
    first_at=at if first_at is None else first_at
    first_wire=snapshot.digest if first_wire is None else first_wire
    fingerprint=set_sha(snapshot)
    anchor_matches=split is not None
    extras,closed,prior_sha=split or ([],[],None)
    pending_ids=[]
    extras_ready=True
    for row in extras or []:
        ident=obs.stable_hash(cfg[4],"vendor",row["source_key"],"all-order-observation:"+row["visible_order_number"])
        if (ident not in rows or ident in saved or rows[ident][1]!=day.isoformat()
                or territorial.choose(plan,b,points,rows[ident][0],rows[ident][2],at) is None):
            extras_ready=False
        else:pending_ids.append(ident)
    closed_ids=[]
    for row in closed:
        ident=obs.stable_hash(cfg[4],"vendor",row["source_key"],"all-order-observation:"+row["visible_order_number"])
        if ident not in rows or ident in saved or rows[ident][1]!=p["window"][0]:extras_ready=False
        else:closed_ids.append(ident)
    result={"ready":other==0 and anchor_matches and extras_ready,"anchor_matches":anchor_matches,
            "approved_count":approved_count,"approved_set_sha256":approved_set,
            "visible":len(rows),"pending_new":len(pending_ids),"closed_without_send":len(closed_ids),"prior_set_sha256":prior_sha,"already_seen":len(overlap),
            "unseen":len(rows)-len(overlap),"group_only_changed":group_only,
            "rating_or_restaurant_changed":other,"no_longer_visible":sum(x["visible"] and k not in rows for k,x in saved.items()),
            "sent_preserved":counts.get("sent",0),"suppressed_preserved":counts.get("suppressed",0),
            "quarantined_preserved":len(excluded),"day":day.isoformat(),
            "first_observed_at":first_at.isoformat(),"first_snapshot_sha256":first_wire,"set_sha256":fingerprint}
    evidence={"owner":uid,"pins":list(cfg[:3]),"route":routes,"scope":p["scope"],
              "epoch":initial[1],"permission_start":initial[2].isoformat(),"permission_end":initial[3].isoformat(),
              "prior":[feed["display_day"].isoformat(),feed["observed_at"].isoformat()],
              "counts":counts,"legacy":dict(legacy),"quarantine":sorted(excluded),
              "saved":[dict(x,first_seen=x["first_seen"].isoformat(),display_day=x["display_day"].isoformat())
                         for x in saved.values()],
              "pending_ids":sorted(pending_ids),"closed_ids":sorted(closed_ids),"result":result}
    result["decision_digest"]=recovery._digest(cfg,b"vendor-explicit-start-cutoff-v1",evidence)
    return routes,result,sorted(pending_ids),sorted(closed_ids)


def preview(key,uid,snapshot,initial,stamp,approved_set,approved_count):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,b,mapping,names,points,p,feed=review._context(cur,recovery.header(),key,uid,snapshot,stamp,
                lambda:allowed(initial,stamp))
        return decision(cur,cfg,uid,b,mapping,names,points,p,feed,snapshot,initial,stamp,approved_count=approved_count,approved_set=approved_set)[1]


def commit(key,uid,snapshot,initial,expected,first_at,first_wire,first_set,expected_count,clock):
    stamp=clock();staged={}
    at=health.timestamp(snapshot.observation["observed_at"])
    # Exact current cutoff only: no growth beyond the first approved set.
    if (not timedelta(seconds=15)<=at-first_at<=MAX_CONFIRM_GAP or snapshot.digest==first_wire
            or split_approved(snapshot,expected_count,first_set) is None
            or first_at.astimezone(health.MOSCOW).date()!=at.astimezone(health.MOSCOW).date()):raise obs.Reject
    def authorized(cur):
        obs.v.actor(cur,key,uid)
        return allowed(initial,clock())
    def prepare(cur,cfg,owner,b,mapping,points,p,feed,raw,now):
        if owner!=uid or not authorized(cur):raise obs.Reject
        cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY key")
        names={x["key"]:x["name"] for x in cur.fetchall()}
        routes,result,pending_ids,closed_ids=decision(cur,cfg,uid,b,mapping,names,points,p,feed,snapshot,initial,now,first_at,first_wire,expected_count,first_set)
        review._digest(expected,result["decision_digest"])
        if not result["ready"] or result["visible"]!=expected_count+len(pending_ids)+len(closed_ids):raise obs.Reject
        cur.execute("SELECT count(*) AS n FROM "+auto.TABLE)
        if cur.fetchone()["n"]>=auto.MAX_RECEIPTS:raise obs.Reject
        cur.execute("SELECT 1 FROM "+auto.TABLE+" WHERE snapshot_sha256=%s OR (generation=%s AND binding_revision=%s AND mapping_revision=%s AND observed_at=%s)",(snapshot.digest,*cfg[:3],p["observed_at"]))
        if cur.fetchone():raise obs.Reject
        cur.execute("UPDATE "+auto.TABLE+" SET state='superseded_unconfirmed' WHERE owner_id=%s AND generation=%s AND binding_revision=%s AND mapping_revision=%s AND state='prepared' AND observed_at<%s",
                    (uid,*cfg[:3],p["observed_at"]))
        cur.execute("INSERT INTO "+auto.TABLE+" (snapshot_sha256,owner_id,generation,binding_revision,mapping_revision,display_day,observed_at,route_sha256,kind,queued,prepared_at,state) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'prepared')",
                    (snapshot.digest,uid,*cfg[:3],p["window"][1],p["observed_at"],routes,"current" if pending_ids else "rollover",len(pending_ids),now))
        staged.update(result)
        return {"pending_ids":pending_ids,"closed_ids":closed_ids}
    result=obs.ingest_reviewed_start_cutoff(recovery.header(),snapshot.observation,snapshot.pins,prepare,authorized,stamp)
    if result!={"state":"accepted"} or not staged:raise obs.Reject
    return {"state":"starting_baseline_without_send","visible":staged["visible"],"unseen":staged["unseen"],
            "group_only_changed":staged["group_only_changed"],"cutoff_at":at.isoformat(),
            **({"pending_new":staged["pending_new"]} if staged["pending_new"] else {}),
            **({"closed_without_send":staged["closed_without_send"]} if staged["closed_without_send"] else {})}


async def remote(key,uid,operation,expected,first_at,first_wire,first_set,expected_count,clock):
    initial=recovery.context(clock())
    if not allowed(initial,clock()):raise obs.Reject
    ctx=periodic.client_context(periodic.PREFIX)
    raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",wire.GET_PATH)
    if raw==wire.EMPTY_BODY or not allowed(initial,clock()):raise obs.Reject
    snapshot=wire.parse(raw,initial[0].pins)
    if operation=="preview_start_baseline":
        return await asyncio.to_thread(preview,key,uid,snapshot,initial,clock(),first_set,expected_count)
    return await asyncio.to_thread(commit,key,uid,snapshot,initial,expected,first_at,first_wire,first_set,expected_count,clock)


def action(key,uid,operation,expected=None,first_at=None,first_wire=None,first_set=None,expected_count=None):
    obs.v.verify_identity(key,uid)
    if operation not in ("preview_start_baseline","commit_start_baseline"):raise ValueError
    if type(first_set) is not str or not wire.HASH.fullmatch(first_set) or type(expected_count) is not int or not 0<=expected_count<=199:raise ValueError
    if operation=="commit_start_baseline":
        if (any(type(x) is not str or not wire.HASH.fullmatch(x) for x in (expected,first_wire))
                or type(first_at) is not str):raise ValueError
        try:parsed=health.timestamp(first_at)
        except health.Stop:raise ValueError from None
        if parsed.isoformat()!=first_at:raise ValueError
        first_at=parsed
    try:return asyncio.run(remote(key,uid,operation,expected,first_at,first_wire,first_set,expected_count,review._now))
    except (obs.Reject,wire.PullError,ValueError,OSError,auto.Blocked):raise obs.v.Conflict from None
