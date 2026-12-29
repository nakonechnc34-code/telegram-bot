"""Owner-reviewed new-day gap staging, never a publication-time claim or send.

The first complete new-day snapshot may contain orders not in the durable prior
baseline. Preserve those exact current identities for independent comment proof,
instead of putting them into a silent baseline. Existing auto modes are unchanged.
"""
import asyncio
from datetime import timedelta
import os
import logging
from hashlib import sha256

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
from utils import vendor_order_alert_proof as ordinary_proof
from utils import vendor_order_standing_grant as standing
from utils import vendor_partial_order_proof as partial
from utils.yandex_collector_contract import stable_hash

FLAG="WOKKER_VENDOR_ROLLOVER_QUEUE"
MISSING_PRIOR_FLAG="WOKKER_VENDOR_ROLLOVER_REVIEWED_MISSING_PRIOR"
PROOF_PREFLIGHT_FLAG="WOKKER_VENDOR_ROLLOVER_QUEUE_PROOF_PREFLIGHT"
MAX_MISSING_PRIOR=10
_LOG=logging.getLogger(__name__)
# Fixed, non-sensitive diagnostic names. Never interpolate a source identifier,
# exception string, route, digest, witness or order number.
_REASONS=frozenset({
    "context_rejected","permission_changed","source_empty","source_invalid",
    "feed_rejected","date_window","route_missing","route_boundary","route_digest",
    "review_plan_rejected","not_day_transition","changed_overlap",
    "pending_fence","uncertain_fence","legacy_fence","rollover_not_ready",
    "prior_overlap_changed","missing_prior_disabled","missing_prior_limit",
    "missing_prior_empty_overlap","missing_prior_unseen","missing_prior_outside_scope",
    "missing_prior_state","missing_prior_deferred_witness","active_recovery",
    "receipt_table_missing","eligible_count_mismatch","ordinary_proof_invalid",
    "ordinary_proof_missing","unexpected_rejection"
})
_COUNTERS=("pending_total","uncertain","legacy_pending","legacy_uncertain","deferred_pending",
           "missing_prior","prior_visible","unseen_previous","changed","eligible_expected","eligible_counted",
           "proof_visible","proof_absent","proof_unverified","proof_missing")


def _diagnostic(reason,counts=None):
    if reason not in _REASONS:reason="unexpected_rejection"
    safe={key:counts[key] for key in _COUNTERS if counts is not None
          and type(counts.get(key)) is int and 0<=counts[key]<=200000}
    _LOG.warning("Vendor rollover diagnostic: reason=%s counters=%s",reason,safe)


def _reject(reason,diagnose=False,counts=None):
    if diagnose:_diagnostic(reason,counts)
    raise obs.Reject


def enabled():
    return os.getenv(FLAG)=="1"


def allowed(initial,stamp):
    return (enabled() and quarantine.enabled() and os.getenv(recovery.GAP)=="1"
            and os.getenv(recovery.SEND)!="1" and recovery.authorized(initial,stamp))


def proof_mode():
    raw=os.getenv(PROOF_PREFLIGHT_FLAG,"0")
    return "off" if raw in ("","0") else "on" if raw=="1" else "invalid"


def reviewed_standing_enabled(initial,stamp):
    """Only #852 paused owner review; never alter ordinary standing flags."""
    if (proof_mode()!="on" or not allowed(initial,stamp)
            or os.getenv(recovery.READ)!="1" or os.getenv("WOKKER_VENDOR_OBSERVATION_SEND")!="0"
            or any(os.getenv(auto.PREFIX+k) not in (None,"","0")
                   for k in ("AUTO_PREPARE","ORDER_ALERTS","AUTO_DISPATCH"))):
        raise ValueError("reviewed_standing_not_authorized")
    flag=os.getenv(standing.FLAG)
    if flag!="1":
        return standing.enabled()
    # Do not toggle, copy-and-strip or bypass standing authority. Only the
    # receiver's no-send READ flag is compatible inside this bounded review.
    if (not partial.enabled() or any(os.getenv(k) not in (None,"","0")
            for k in standing.INCOMPATIBLE if k!=recovery.READ)):
        raise ValueError("standing_scope_incompatible")
    if standing.effective_epoch(os.getenv(standing.SCOPE_SHA),standing.expected_route())!=initial[1]:
        raise ValueError("invalid_standing_epoch")
    return True


def proof_counts(cfg,snapshot,eligible,proofs):
    # Only current, route-eligible unseen identities from the locked plan.
    # No proof comments or order identifiers are returned or logged.
    keys={}
    for row in snapshot.observation["rows"]:
        ident=stable_hash(cfg[4],"vendor",row["source_key"],"all-order-observation:"+row["visible_order_number"])
        if ident not in eligible:continue
        if ident in keys:raise obs.Reject
        keys[ident]=(row["restaurant_key"],row["visible_order_number"])
    if set(keys)!=eligible or len(set(keys.values()))!=len(keys):raise obs.Reject
    result={"eligible":len(eligible),"visible":0,"absent":0,"unverified":0,"missing":0}
    for key in keys.values():
        state=proofs.get(key,"missing")
        if state not in ("visible","absent","unverified","missing"):raise obs.Reject
        result[state]+=1
    return result


def decision(cur,cfg,uid,b,mapping,names,points,p,feed,snapshot,initial,stamp,*,diagnose=False,proof_input=None):
    def reject(reason,counts=None):_reject(reason,diagnose,counts)
    if not allowed(initial,stamp):reject("permission_changed")
    try:obs.check_feed(feed,uid,cfg,p["scope"])
    except obs.Reject:reject("feed_rejected")
    day=stamp.astimezone(health.MOSCOW).date()
    at=p["observed_at"]
    # One adjacent local date only, not a reconstruction of missed days.
    if (feed["display_day"]+timedelta(days=1)!=day
            or p["window"][1]!=day.isoformat()
            or not initial[2]<=feed["observed_at"]<at<=stamp
            or stamp-feed["observed_at"]>timedelta(hours=24)):reject("date_window")
    plan=territorial.routing(cur,b,points)
    if plan is None:reject("route_missing")
    second=plan["secondary"]["binding"]
    if (not second["baseline_observed_at"] or not second["activated_at"]
            or not second["baseline_observed_at"]<feed["observed_at"] or at<=second["activated_at"]):
        reject("route_boundary")
    try:routes=auto.route_digest(cur,cfg,b,names,points,
                                 reviewed_rollover=(initial,stamp) if proof_mode()=="on" else None)
    except auto.Blocked:
        if diagnose:_diagnostic("route_digest")
        raise
    try:
        result,_=review.plan_locked(cur,cfg,uid,b,mapping,points,p,feed,snapshot.observation,stamp,
                                  reviewed_quarantine=True,reviewed_deferred=True,reviewed_hold=True)
    except obs.Reject:reject("review_plan_rejected")
    if not result["day_transition"]:reject("not_day_transition",result)
    if not result["rollover_ready"]:
        reason=("pending_fence" if result["pending_total"] else
                "uncertain_fence" if result["uncertain"] else
                "legacy_fence" if result["legacy_pending"] or result["legacy_uncertain"] else
                "rollover_not_ready")
        reject(reason,result)
    if result["changed"]:reject("changed_overlap",result)
    # Prior current-day cards still fall within the new window. A disappearance
    # there is not explained by rolling off the oldest day.
    cur.execute("SELECT observation_hash,restaurant_key,display_day,rating,state,receipt,order_number FROM wokker_vendor_reviews.order_observation_seen WHERE visible AND display_day=%s ORDER BY observation_hash",(feed["display_day"],))
    prior=list(cur.fetchall())
    missing=[x for x in prior if x["observation_hash"] not in p["order_observations"]]
    if any(p["order_observations"][x["observation_hash"]]!=(x["restaurant_key"],x["display_day"].isoformat(),x["rating"]) for x in prior if x["observation_hash"] in p["order_observations"]):reject("prior_overlap_changed")
    absence={"sent":0,"terminal":0,"deferred":0,"held":0}
    absence_witness=[]
    # Explicit reviewed exception, bounded to no more than ten absent prior-day
    # identities and never an empty overlap. Absence isn't a dispute or receipt.
    if missing:
        prior_counts={"missing_prior":len(missing),"prior_visible":len(prior),"unseen_previous":result["unseen_previous"]}
        if os.getenv(MISSING_PRIOR_FLAG)!="1":reject("missing_prior_disabled",prior_counts)
        if len(missing)>MAX_MISSING_PRIOR:reject("missing_prior_limit",prior_counts)
        if len(missing)>=len(prior):reject("missing_prior_empty_overlap",prior_counts)
        if result["unseen_previous"]:reject("missing_prior_unseen",prior_counts)
        from utils import vendor_deferred_comment as deferred
        from utils import vendor_attempted_hold as hold
        records=deferred.records(cur,cfg,uid)
        from utils import vendor_terminal_unknown as terminal
        held=set(hold.hashes(cur,cfg,uid))|set(terminal.hashes(cur,cfg,uid))
        deferred_ids=set()
        saved={x["observation_hash"]:x for x in missing}
        routed_points=plan["primary"]["points"]|plan["secondary"]["points"]
        for row in missing:
            ident=row["observation_hash"]
            state=row["state"]
            if row["restaurant_key"] not in routed_points:reject("missing_prior_outside_scope",prior_counts)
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
            else:reject("missing_prior_state",prior_counts)
            absence[kind]+=1
            absence_witness.append([ident,kind])
        try:absence_witness.extend(deferred.missing_witnesses(cur,b,points,plan,saved,records,deferred_ids,routes,initial[1]))
        except obs.Reject:reject("missing_prior_deferred_witness",prior_counts)
    cur.execute("SELECT 1 FROM "+recovery.TABLE+" WHERE owner_id=%s AND until>%s LIMIT 1",(uid,stamp))
    if cur.fetchone():reject("active_recovery")
    cur.execute("SELECT to_regclass(%s) AS relation",(auto.TABLE,))
    if not cur.fetchone()["relation"]:reject("receipt_table_missing")
    counts={"primary":0,"secondary":0}
    eligible=set()
    cur.execute("SELECT observation_hash FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=ANY(%s::text[])",(list(p["order_observations"]),))
    seen={x["observation_hash"] for x in cur.fetchall()}
    for ident,(point,group,rating) in p["order_observations"].items():
        if ident in seen or group!=day.isoformat():continue
        route=territorial.choose(plan,b,points,point,rating,at)
        if route is not None:
            counts["primary" if route is plan["primary"] else "secondary"]+=1
            eligible.add(ident)
    count=sum(counts.values())
    if count!=result["unseen_current_potentially_eligible"]:reject("eligible_count_mismatch",{"eligible_expected":result["unseen_current_potentially_eligible"],"eligible_counted":count})
    evidence={"source":snapshot.digest,"decision":result["decision_digest"],"route":routes,
              "epoch":initial[1],"permission_start":initial[2].isoformat(),"permission_end":initial[3].isoformat(),
              "counts":counts,"day":day.isoformat(),"missing_prior_mode":os.getenv(MISSING_PRIOR_FLAG)=="1",
              "missing_prior":absence,"missing_prior_witnesses":absence_witness}
    mode=proof_mode()
    extra={}
    if mode=="invalid" or (mode=="on")!=(proof_input is not None):reject("ordinary_proof_invalid")
    if mode=="on":
        # Revalidated within the exact owner-reviewed snapshot transaction.
        # A missing marker is not a comment absence; it cannot be staged.
        if not partial.enabled():reject("ordinary_proof_invalid")
        raw_digest,states=proof_input
        try:summary=proof_counts(cfg,snapshot,eligible,states)
        except obs.Reject:reject("ordinary_proof_invalid")
        extra["ordinary_proof"]=summary
        evidence["ordinary_proof_sha256"]=raw_digest
        evidence["ordinary_proof_counts"]=summary
        if summary["missing"] and diagnose:
            _diagnostic("ordinary_proof_missing",{"eligible_expected":count,
                "proof_visible":summary["visible"],"proof_absent":summary["absent"],
                "proof_unverified":summary["unverified"],"proof_missing":summary["missing"]})
    digest=recovery._digest(cfg,b"vendor-rollover-stage-v1",evidence)
    return routes,{"ready":count>0 and not extra.get("ordinary_proof",{}).get("missing",0),
                   "pending":count,**counts,"day":day.isoformat(),"decision_digest":digest,
                   "missing_prior":sum(absence.values()),"missing_prior_counts":absence,**extra}


def preview(key,uid,snapshot,initial,stamp,proof_input=None):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        try:
            cfg,b,mapping,names,points,p,feed=review._context(cur,recovery.header(),key,uid,snapshot,stamp,
                    lambda:allowed(initial,stamp))
        except obs.Reject:_reject("context_rejected",True)
        return decision(cur,cfg,uid,b,mapping,names,points,p,feed,snapshot,initial,stamp,diagnose=True,proof_input=proof_input)[1]


def commit(key,uid,snapshot,initial,expected,clock,proof_input=None):
    stamp=clock();staged={}
    def authorized(cur):
        obs.v.actor(cur,key,uid)
        mode=proof_mode()
        return (allowed(initial,clock()) and mode!="invalid"
                and (mode=="on")==(proof_input is not None)
                and (mode!="on" or partial.enabled()))
    def prepare(cur,cfg,owner,b,mapping,points,p,feed,raw,now):
        if owner!=uid or not authorized(cur):raise obs.Reject
        cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY key")
        names={x["key"]:x["name"] for x in cur.fetchall()}
        routes,result=decision(cur,cfg,uid,b,mapping,names,points,p,feed,snapshot,initial,now,proof_input=proof_input)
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
    diagnose=operation=="preview_rollover_queue"
    try:initial=recovery.context(clock())
    except obs.Reject:_reject("context_rejected",diagnose)
    if not allowed(initial,clock()):_reject("permission_changed",diagnose)
    ctx=periodic.client_context(periodic.PREFIX)
    raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",wire.GET_PATH)
    if raw==wire.EMPTY_BODY:_reject("source_empty",diagnose)
    if not allowed(initial,clock()):_reject("permission_changed",diagnose)
    try:snapshot=wire.parse(raw,initial[0].pins)
    except wire.PullError:
        if diagnose:_diagnostic("source_invalid")
        raise
    proof_input=None
    mode=proof_mode()
    if mode=="invalid":_reject("ordinary_proof_invalid",diagnose)
    if mode=="on":
        if not partial.enabled():_reject("ordinary_proof_invalid",diagnose)
        try:
            proof_raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",ordinary_proof.PATH)
            stamp=clock()
            parsed=partial.parse(proof_raw,snapshot.observation,raw,initial[1],stamp,initial[2])
        except (wire.PullError,health.Stop,ValueError,OSError):
            _reject("ordinary_proof_invalid",diagnose)
        if not allowed(initial,stamp) or proof_mode()!=mode:_reject("permission_changed",diagnose)
        proof_input=(sha256(proof_raw).hexdigest(),{k:item["state"] for k,item in parsed.items()})
    if operation=="preview_rollover_queue":
        return await asyncio.to_thread(preview,key,uid,snapshot,initial,clock(),proof_input)
    return await asyncio.to_thread(commit,key,uid,snapshot,initial,expected,clock,proof_input)


def action(key,uid,operation,expected=None):
    obs.v.verify_identity(key,uid)
    if operation not in ("preview_rollover_queue","commit_rollover_queue"):raise ValueError
    if operation=="commit_rollover_queue" and (type(expected) is not str or not wire.HASH.fullmatch(expected)):raise ValueError
    try:return asyncio.run(remote(key,uid,operation,expected,review._now))
    except (obs.Reject,wire.PullError,ValueError,OSError,auto.Blocked):raise obs.v.Conflict from None
