"""Owner-reviewed new-day gap staging, never a publication-time claim or send.

The first complete new-day snapshot may contain orders not in the durable prior
baseline. Preserve those exact current identities for independent comment proof,
instead of putting them into a silent baseline. Existing auto modes are unchanged.
"""
import asyncio
from datetime import timedelta
import os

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

FLAG="WOKKER_VENDOR_ROLLOVER_QUEUE"
MISSING_PRIOR_FLAG="WOKKER_VENDOR_ROLLOVER_REVIEWED_MISSING_PRIOR"
MAX_MISSING_PRIOR=10


def enabled():
    return os.getenv(FLAG)=="1"


def allowed(initial,stamp):
    return (enabled() and quarantine.enabled() and os.getenv(recovery.GAP)=="1"
            and os.getenv(recovery.SEND)!="1" and recovery.authorized(initial,stamp))


def decision(cur,cfg,uid,b,mapping,names,points,p,feed,snapshot,initial,stamp):
    if not allowed(initial,stamp):raise obs.Reject
    obs.check_feed(feed,uid,cfg,p["scope"])
    day=stamp.astimezone(health.MOSCOW).date()
    at=p["observed_at"]
    # One adjacent local date only, not a reconstruction of missed days.
    if (feed["display_day"]+timedelta(days=1)!=day
            or p["window"][1]!=day.isoformat()
            or not initial[2]<=feed["observed_at"]<at<=stamp
            or stamp-feed["observed_at"]>timedelta(hours=24)):raise obs.Reject
    plan=territorial.routing(cur,b,points)
    if plan is None:raise obs.Reject
    second=plan["secondary"]["binding"]
    if (not second["baseline_observed_at"] or not second["activated_at"]
            or not second["baseline_observed_at"]<feed["observed_at"] or at<=second["activated_at"]):
        raise obs.Reject
    routes=auto.route_digest(cur,cfg,b,names,points)
    result,_=review.plan_locked(cur,cfg,uid,b,mapping,points,p,feed,snapshot.observation,stamp,
                                  reviewed_quarantine=True,reviewed_deferred=True,reviewed_hold=True)
    if not result["day_transition"] or not result["rollover_ready"] or result["changed"]:raise obs.Reject
    # Prior current-day cards still fall within the new window. A disappearance
    # there is not explained by rolling off the oldest day.
    cur.execute("SELECT observation_hash,restaurant_key,display_day,rating,state,receipt,order_number FROM wokker_vendor_reviews.order_observation_seen WHERE visible AND display_day=%s ORDER BY observation_hash",(feed["display_day"],))
    prior=list(cur.fetchall())
    missing=[x for x in prior if x["observation_hash"] not in p["order_observations"]]
    if any(p["order_observations"][x["observation_hash"]]!=(x["restaurant_key"],x["display_day"].isoformat(),x["rating"]) for x in prior if x["observation_hash"] in p["order_observations"]):raise obs.Reject
    absence={"sent":0,"terminal":0,"deferred":0,"held":0}
    absence_witness=[]
    # Explicit reviewed exception, bounded to no more than ten absent prior-day
    # identities and never an empty overlap. Absence isn't a dispute or receipt.
    if missing:
        if (os.getenv(MISSING_PRIOR_FLAG)!="1" or len(missing)>MAX_MISSING_PRIOR
                or len(missing)>=len(prior) or result["unseen_previous"]):raise obs.Reject
        from utils import vendor_deferred_comment as deferred
        from utils import vendor_attempted_hold as hold
        records=deferred.records(cur,cfg,uid)
        held=set(hold.hashes(cur,cfg,uid))
        deferred_ids=set()
        saved={x["observation_hash"]:x for x in missing}
        routed_points=plan["primary"]["points"]|plan["secondary"]["points"]
        for row in missing:
            ident=row["observation_hash"]
            state=row["state"]
            if row["restaurant_key"] not in routed_points:raise obs.Reject
            if (state=="sent" and row["receipt"] is not None and row["receipt"]>0
                    and row["order_number"] is None and territorial.pinned(cur,plan,b,points,row) is not None):
                kind="sent"
            elif state in ("baseline","suppressed") and row["receipt"] is None and row["order_number"] is None:
                kind="terminal"
            elif state=="pending" and ident in records:
                deferred_ids.add(ident);kind="deferred"
            elif (state in ("attempted","unconfirmed") and ident in held
                    and row["receipt"] is None and row["order_number"] is None
                    and territorial.pinned(cur,plan,b,points,row) is not None):
                kind="held"
            else:raise obs.Reject
            absence[kind]+=1
            absence_witness.append([ident,kind])
        absence_witness.extend(deferred.missing_witnesses(cur,b,points,plan,saved,records,deferred_ids,routes,initial[1]))
    cur.execute("SELECT 1 FROM "+recovery.TABLE+" WHERE owner_id=%s AND until>%s LIMIT 1",(uid,stamp))
    if cur.fetchone():raise obs.Reject
    cur.execute("SELECT to_regclass(%s) AS relation",(auto.TABLE,))
    if not cur.fetchone()["relation"]:raise obs.Reject
    counts={"primary":0,"secondary":0}
    cur.execute("SELECT observation_hash FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=ANY(%s::text[])",(list(p["order_observations"]),))
    seen={x["observation_hash"] for x in cur.fetchall()}
    for ident,(point,group,rating) in p["order_observations"].items():
        if ident in seen or group!=day.isoformat():continue
        route=territorial.choose(plan,b,points,point,rating,at)
        if route is not None:counts["primary" if route is plan["primary"] else "secondary"]+=1
    count=sum(counts.values())
    if count!=result["unseen_current_potentially_eligible"]:raise obs.Reject
    evidence={"source":snapshot.digest,"decision":result["decision_digest"],"route":routes,
              "epoch":initial[1],"permission_start":initial[2].isoformat(),"permission_end":initial[3].isoformat(),
              "counts":counts,"day":day.isoformat(),"missing_prior_mode":os.getenv(MISSING_PRIOR_FLAG)=="1",
              "missing_prior":absence,"missing_prior_witnesses":absence_witness}
    digest=recovery._digest(cfg,b"vendor-rollover-stage-v1",evidence)
    return routes,{"ready":count>0,"pending":count,**counts,"day":day.isoformat(),"decision_digest":digest,"missing_prior":sum(absence.values()),"missing_prior_counts":absence}


def preview(key,uid,snapshot,initial,stamp):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,b,mapping,names,points,p,feed=review._context(cur,recovery.header(),key,uid,snapshot,stamp,
                lambda:allowed(initial,stamp))
        return decision(cur,cfg,uid,b,mapping,names,points,p,feed,snapshot,initial,stamp)[1]


def commit(key,uid,snapshot,initial,expected,clock):
    stamp=clock();staged={}
    def authorized(cur):
        obs.v.actor(cur,key,uid)
        return allowed(initial,clock())
    def prepare(cur,cfg,owner,b,mapping,points,p,feed,raw,now):
        if owner!=uid or not authorized(cur):raise obs.Reject
        cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY key")
        names={x["key"]:x["name"] for x in cur.fetchall()}
        routes,result=decision(cur,cfg,uid,b,mapping,names,points,p,feed,snapshot,initial,now)
        review._digest(expected,result["decision_digest"])
        if not result["ready"]:raise obs.Reject
        cur.execute("SELECT count(*) AS n FROM "+auto.TABLE)
        if cur.fetchone()["n"]>=auto.MAX_RECEIPTS:raise obs.Reject
        cur.execute("SELECT 1 FROM "+auto.TABLE+" WHERE snapshot_sha256=%s OR (generation=%s AND binding_revision=%s AND mapping_revision=%s AND observed_at=%s)",(snapshot.digest,*cfg[:3],p["observed_at"]))
        if cur.fetchone():raise obs.Reject
        cur.execute("UPDATE "+auto.TABLE+" SET state='superseded_unconfirmed' WHERE owner_id=%s AND generation=%s AND binding_revision=%s AND mapping_revision=%s AND state='prepared' AND observed_at<%s",
                    (uid,*cfg[:3],p["observed_at"]))
        cur.execute("INSERT INTO "+auto.TABLE+" (snapshot_sha256,owner_id,generation,binding_revision,mapping_revision,display_day,observed_at,route_sha256,kind,queued,prepared_at,state) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'current',%s,%s,'prepared')",
                    (snapshot.digest,uid,*cfg[:3],p["window"][1],p["observed_at"],routes,result["pending"],now))
        staged.update(result)
        return result["pending"]
    result=obs.ingest_reviewed_rollover_current(recovery.header(),snapshot.observation,snapshot.pins,prepare,authorized,stamp,reviewed_hold=True)
    if result!={"state":"accepted"} or not staged:raise obs.Reject
    return {"state":"new_day_staged_without_send","pending":staged["pending"],"primary":staged["primary"],"secondary":staged["secondary"]}


async def remote(key,uid,operation,expected,clock):
    initial=recovery.context(clock())
    if not allowed(initial,clock()):raise obs.Reject
    ctx=periodic.client_context(periodic.PREFIX)
    raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",wire.GET_PATH)
    if raw==wire.EMPTY_BODY or not allowed(initial,clock()):raise obs.Reject
    snapshot=wire.parse(raw,initial[0].pins)
    if operation=="preview_rollover_queue":
        return await asyncio.to_thread(preview,key,uid,snapshot,initial,clock())
    return await asyncio.to_thread(commit,key,uid,snapshot,initial,expected,clock)


def action(key,uid,operation,expected=None):
    obs.v.verify_identity(key,uid)
    if operation not in ("preview_rollover_queue","commit_rollover_queue"):raise ValueError
    if operation=="commit_rollover_queue" and (type(expected) is not str or not wire.HASH.fullmatch(expected)):raise ValueError
    try:return asyncio.run(remote(key,uid,operation,expected,review._now))
    except (obs.Reject,wire.PullError,ValueError,OSError,auto.Blocked):raise obs.v.Conflict from None
