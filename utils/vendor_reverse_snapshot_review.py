"""Owner-confirmed review of an existing Vendor feed, not a periodic sender.

The only source is the temporary mTLS snapshot already implemented in #640.
A rollover cannot silently lose a pending claim or invent publication times.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os

from psycopg2.extras import RealDictCursor
from utils import vendor_observation_transport as obs
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as worker
from utils import vendor_reverse_tls_probe as tls
from utils.yandex_ui_poll import vendor_all_order_window
from utils.yandex_collector_contract import stable_hash
from utils.vendor_observation_outbox import clean_comment
from utils import vendor_observation_territories as territories

PREFIX=worker.PREFIX
MAX_WITNESSES=1000


def _witness(row):
    return (row["restaurant_key"],row["display_day"].isoformat(),row["rating"])


def _recovery_enabled():
    return os.getenv(PREFIX+"RECOVERY_ALLOWED")=="1"


def _disposition_enabled():
    return os.getenv(PREFIX+"DISPOSITION_ALLOWED")=="1"


def _current_enabled():
    return os.getenv(PREFIX+"CURRENT_ALLOWED")=="1"


def _now():
    return datetime.now(timezone.utc)


def plan_locked(cur,cfg,uid,b,mapping,allowed,snapshot,feed,observation,now,claimed=None,*,reviewed_quarantine=False,reviewed_deferred=False,reviewed_hold=False,missing_deferred_gate=None):
    """Read-only aggregate decision and private exact witness; no provider call.

    During claim revalidation, reconstruct precisely the pre-claim state, then
    compare the original digest. Never retry a durable attempted record.
    """
    obs.check_feed(feed,uid,cfg,snapshot["scope"])
    plan=territories.routing(cur,b,allowed)
    rows=snapshot["order_observations"]
    if any(x[2] is None for x in rows.values()):raise obs.Reject
    at=snapshot["observed_at"];day=snapshot["window"][1]
    old=feed["display_day"].isoformat()
    exact=at==feed["observed_at"] and old==day
    rollover=old<day and at>=feed["observed_at"]+timedelta(seconds=15)
    current_step=old==day and at>=feed["observed_at"]+timedelta(seconds=15)
    if not (exact or rollover or (current_step and _current_enabled())):raise obs.Reject
    orders={stable_hash(cfg[4],"vendor",x["source_key"],"all-order-observation:"+x["visible_order_number"]):
            x["visible_order_number"] for x in observation["rows"]}
    cur.execute("""SELECT observation_hash,restaurant_key,display_day,rating,first_seen,
                         visible,state,order_number,receipt
                    FROM wokker_vendor_reviews.order_observation_seen
                   WHERE visible OR observation_hash=ANY(%s::text[])
                      OR state IN('pending','attempted','unconfirmed')
                   ORDER BY observation_hash LIMIT %s""",(sorted(rows),MAX_WITNESSES))
    saved={x["observation_hash"]:dict(x) for x in cur.fetchall()}
    if len(saved)>=MAX_WITNESSES:raise obs.Reject
    cur.execute("""SELECT state,count(*) AS n FROM wokker_vendor_reviews.order_observation_seen GROUP BY state""")
    counts={x["state"]:x["n"] for x in cur.fetchall()}
    if claimed is not None:
        ident=claimed["observation_hash"]
        current=saved.get(ident)
        expected=dict(claimed,state="attempted",order_number=None)
        if current!=expected:raise obs.Reject
        saved[ident]=dict(claimed)
        counts["attempted"]-=1
        if not counts["attempted"]:del counts["attempted"]
        counts["pending"]=counts.get("pending",0)+1
    if sum(counts.values())+len(rows)>200000:raise obs.Reject
    legacy=obs._legacy_counts(cur,uid)
    visible={i:_witness(x) for i,x in saved.items() if x["visible"]}
    if exact and visible!=rows:raise obs.Reject
    fresh=set(rows)-saved.keys()
    current_new=sum(rows[i][1]==day for i in fresh)
    current_eligible=sum(rows[i][1]==day and territories.choose(plan,b,allowed,rows[i][0],rows[i][2],at) is not None for i in fresh)
    pending=[x for x in saved.values() if x["state"]=="pending"]
    if len(pending)!=counts.get("pending",0):raise obs.Reject
    from utils import vendor_deferred_comment as deferred
    deferred_records=deferred.records(cur,cfg,uid) if reviewed_deferred else {}
    deferred_ids=set(deferred_records)
    if not deferred_ids.issubset({x["observation_hash"] for x in pending}):raise obs.Reject
    pending=[x for x in pending if x["observation_hash"] not in deferred_ids]
    deferred_fence=not (reviewed_deferred and deferred.enabled()) and deferred.any_pending(cur)
    from utils import vendor_attempted_hold as hold
    held=set(hold.hashes(cur,cfg,uid)) if reviewed_hold and reviewed_quarantine else set()
    from utils import vendor_terminal_unknown as terminal
    auto_unknown=set(terminal.hashes(cur,cfg,uid)) if reviewed_hold and reviewed_quarantine else set()
    if reviewed_hold and not reviewed_quarantine:raise obs.Reject
    uncertain=counts.get("attempted",0)+counts.get("unconfirmed",0)
    if reviewed_quarantine:
        from utils import vendor_cutover_quarantine as quarantine
        excluded=set(quarantine.hashes(cur,cfg,uid))|held|auto_unknown
        uncertain-=len(excluded)
        if uncertain<0:raise obs.Reject
    # Independent age metric: the exclusive missing/changed categories do
    # not establish freshness. Equality remains recoverable under the old
    # guard; disposition cannot overlap with recovery.
    expired=[x for x in pending if x["first_seen"]<now-timedelta(hours=24)]
    disposable=[x for x in expired if x["first_seen"]<=feed["observed_at"]
                and x["display_day"].isoformat()==old and x["receipt"] is None
                and x["visible"] and (x["restaurant_key"] in allowed if plan is None else territories.pinned(cur,plan,b,allowed,x) is not None)
                and obs.v.valid_order_number(x["order_number"])]
    # Classes are exclusive. No old pending order is inferred from dates,
    # counts or a changed rating; the saved order must exactly match UI proof.
    groups=dict(pending_recoverable=0,pending_missing=0,pending_changed=0,
                pending_expired=0,pending_outside_scope=0,pending_not_previous_day=0,
                pending_current_recoverable=0)
    candidates=[]
    for row in pending:
        i=row["observation_hash"]
        if i not in rows:label="pending_missing"
        elif (_witness(row)!=rows[i] or row["order_number"]!=orders[i]
              or not obs.v.valid_order_number(row["order_number"])):label="pending_changed"
        elif not now-timedelta(hours=24)<=row["first_seen"]<=feed["observed_at"]:label="pending_expired"
        elif territories.pinned(cur,plan,b,allowed,row) is None:label="pending_outside_scope"
        elif (_current_enabled() and (exact or current_step) and row["display_day"].isoformat()==day
              and row["visible"]):
            label="pending_current_recoverable"
            candidates.append(row)
        elif (not rollover or row["display_day"].isoformat()!=old or rows[i][1]==day
              or not row["visible"]):label="pending_not_previous_day"
        else:
            label="pending_recoverable"
            candidates.append(row)
        groups[label]+=1
    selected=min(candidates,key=lambda x:(x["first_seen"],x["observation_hash"])) if candidates else None
    send_off=os.getenv("WOKKER_VENDOR_OBSERVATION_SEND")=="0"
    cutover=obs._review_cutover()
    legacy_clear=legacy["pending"]==legacy["uncertain"]==0 and not deferred_fence
    current_ready=bool(current_step and cutover and _current_enabled()
                       and not pending and not uncertain and legacy_clear)
    current_send_ready=bool((exact or current_step) and selected and cutover and _current_enabled()
                            and not uncertain and legacy_clear)
    missing_ids=visible.keys()-rows.keys()
    from utils import vendor_ordinary_quarantine as ordinary
    closed_ordinary=(set(ordinary.hashes(cur,cfg,uid))|auto_unknown) if reviewed_quarantine else set()
    missing_terminal=sum((saved[k]["state"] in ("baseline","sent","suppressed") or (saved[k]["state"]=="unconfirmed" and k in closed_ordinary))
                         and saved[k]["order_number"] is None
                         and (saved[k]["state"]!="sent" or bool(saved[k]["receipt"])) for k in missing_ids)
    out={"day_transition":rollover,"exact_replay":exact,
         "current_step":current_step,"current_intake_ready":current_ready,
         "current_send_ready":current_send_ready,
         "previous_day":old,"snapshot_day":day,
         "visible":len(rows),"already_seen":len(rows)-len(fresh),
         "changed":sum(_witness(saved[i])!=rows[i] for i in saved.keys()&rows.keys()),
         "not_visible_now":len(missing_ids),"missing_terminal":missing_terminal,
         "unseen_current":current_new,"unseen_previous":len(fresh)-current_new,
         "unseen_current_potentially_eligible":current_eligible,
         "new_silent_baseline":len(fresh) if rollover else 0,
         "new_to_send":current_eligible if current_ready else 0,"seen_total":sum(counts.values()),"sent_preserved":counts.get("sent",0),
         "pending_total":len(pending),"pending_age_expired":len(expired),
         "disposition_count":len(disposable),
         "disposition_ready":bool(rollover and cutover and _disposition_enabled()
                                  and pending and len(disposable)==len(pending)
                                  and not uncertain and legacy_clear),
         "uncertain":uncertain,"legacy_pending":legacy["pending"],
         "legacy_uncertain":legacy["uncertain"],"send_off":send_off,
         "recover_ready":bool(rollover and selected and cutover and _recovery_enabled() and not uncertain and legacy_clear),
         "rollover_ready":bool((rollover or exact) and cutover and not pending and not uncertain and legacy_clear),
         **groups}
    if reviewed_hold and hold.enabled():out["missing_held"]=len(missing_ids&held)
    if reviewed_deferred and deferred.enabled():out["deferred_pending"]=len(deferred_ids)
    withdrawn_witnesses=[]
    if missing_deferred_gate is not None:
        if not reviewed_deferred or not deferred.enabled():raise obs.Reject
        permit,routes=missing_deferred_gate
        absent=deferred_ids-rows.keys()
        withdrawn_witnesses=deferred.missing_witnesses(cur,b,allowed,plan,saved,deferred_records,absent,routes,permit[0])
        # Only a SAME-DAY fresh transition may relax the terminal-missing
        # decision. Prior invisible rows stay held; rollover remains separate.
        out["missing_deferred"]=len(missing_ids&absent) if current_step else 0
        out["missing_deferred_rollover"]=len(missing_ids&absent) if rollover else 0
    # Hash only rows the decision or ensuing mutation can touch, plus exact
    # state totals. Historical non-visible non-pending rows have no mutation.
    # HMAC also binds current scope, destination, policy and the exact wire.
    # Never disclose the selected pending identity or any raw identifier.
    evidence={"scope":snapshot["scope"],"wire":hashlib.sha256(wire.envelope(cfg[:3],observation)).hexdigest(),
              "owner":uid,"binding":[str(feed[x]) for x in ("generation","binding_revision","mapping_revision","display_day","observed_at")],
              "target":[b["chat_id"],b["topic_id"],*[b[k] for k in obs.v.CATEGORY_FIELDS]],
              "allowed":sorted(allowed),"counts":counts,"legacy":dict(legacy),
              "saved":[dict(x,first_seen=x["first_seen"].isoformat(),display_day=x["display_day"].isoformat()) for x in saved.values()],
              "selected":selected["observation_hash"] if selected else None,
              "aggregate":out,"recovery_allowed":_recovery_enabled(),
              "disposition_allowed":_disposition_enabled(),"current_allowed":_current_enabled()}
    if missing_deferred_gate is not None:
        permit,routes=missing_deferred_gate
        evidence["missing_deferred_gate"]=[permit[0],permit[1].isoformat(),permit[2].isoformat(),routes]
        evidence["missing_deferred_witnesses"]=withdrawn_witnesses
    if plan is not None:
        evidence["territorial_routes"]=territories.evidence(plan)
        evidence["selected_route"]=territories.destination(territories.pinned(cur,plan,b,allowed,selected)) if selected else None
    raw=json.dumps(evidence,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
    out["decision_digest"]=hmac.new(cfg[4],b"vendor-rollover-v1\x00"+raw,hashlib.sha256).hexdigest()
    # Only the current owner, after live scope/identity checks, sees a single
    # exact pending candidate; no historical orders or other territories.
    if out["recover_ready"] or out["current_send_ready"]:
        out["candidate"]=_candidate(selected)
        if plan is not None:
            chosen=territories.pinned(cur,plan,b,allowed,selected)
            out["candidate_destination"]={"name":chosen["name"],"chat_id":chosen["binding"]["chat_id"],"topic_id":chosen["binding"]["topic_id"]}
    return out,selected


def _candidate(row):
    return {"restaurant_key":row["restaurant_key"],"order_number":row["order_number"],
            "rating":row["rating"],"display_day":row["display_day"].isoformat()}


def _attested_comment(proof,expected,row):
    """Explicit owner attestation from visible Vendor UI, not automated evidence.

    Unknown or missing is never equivalent to confirmed absence. Do not retain
    guest text; the existing renderer receives only the sanitized value.
    """
    if (type(proof) is not dict or set(proof)!={"decision_digest","candidate","state","comment"}
        or proof["decision_digest"]!=expected or type(proof["candidate"]) is not dict
        or wire.encode(proof["candidate"])!=wire.encode(_candidate(row))):
        raise obs.Reject
    state=proof["state"];raw=proof["comment"]
    if state=="absent" and raw is None:return None
    if state!="visible" or type(raw) is not str:raise obs.Reject
    try:comment=clean_comment(raw)
    except ValueError:raise obs.Reject from None
    if comment is None:raise obs.Reject
    return comment


def _context(cur,header,key,uid,snapshot,now,authorize):
    obs.v.actor(cur,key,uid)
    cfg=obs.config();obs.authenticate(header,cfg)
    if cfg[:3]!=snapshot.pins or not authorize():raise obs.Reject
    current,b,mapping,names,allowed=obs.locked_context(cur,cfg)
    obs.v.actor(cur,key,uid)
    if current!=uid or not authorize() or obs.config()!=cfg:raise obs.Reject
    proof=vendor_all_order_window(mapping,snapshot.observation,now,cfg[4])
    feed=obs._feed(cur)
    return cfg,b,mapping,names,allowed,proof,feed


def preview(header,key,uid,snapshot,authorize,now=None):
    now=now or _now()
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,b,mapping,names,allowed,proof,feed=_context(cur,header,key,uid,snapshot,now,authorize)
        result,_=plan_locked(cur,cfg,uid,b,mapping,allowed,proof,feed,snapshot.observation,now)
        obs.v.actor(cur,key,uid)
        if not authorize() or obs.config()!=cfg:raise obs.Reject
        if result.get("candidate"):
            result["candidate_name"]=names[result["candidate"]["restaurant_key"]]
        return result


def _digest(expected,actual):
    if type(expected) is not str or not wire.HASH.fullmatch(expected) or not hmac.compare_digest(expected,actual):
        raise obs.Reject



def activation_plan_locked(cur,cfg,uid,b,mapping,names,allowed,proof,feed,observation,now):
    """Exact prospective cutover; review only, no route activation or queue writes."""
    if (not territories.cutover_enabled() or not _current_enabled() or not obs._review_cutover()
            or os.getenv("WOKKER_VENDOR_PERIODIC_AUTO_PREPARE")=="1"
            or os.getenv("WOKKER_VENDOR_PERIODIC_AUTO_DISPATCH")=="1"):
        raise obs.Reject
    if territories.routing(cur,b,allowed) is not None:raise obs.Reject
    plan=territories.prospective(cur,b,allowed,names)
    # Ordinary proof binds exact wire, durable prior witness/counts and primary
    # context. Prospective destination and counts get a distinct HMAC domain.
    base,_=plan_locked(cur,cfg,uid,b,mapping,allowed,proof,feed,observation,now)
    if (not base["current_intake_ready"] or base["changed"] or base["not_visible_now"]
            or proof["observed_at"]>now):raise obs.Reject
    rows=proof["order_observations"]
    cur.execute("SELECT observation_hash FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=ANY(%s::text[])",(list(rows),))
    prior={x["observation_hash"] for x in cur.fetchall()}
    counts={"primary":0,"secondary":0,"current_outside_filter":0,"previous_day_baseline":0}
    day=proof["window"][1]
    for ident,(point,group,rating) in rows.items():
        if ident in prior:continue
        if group!=day:counts["previous_day_baseline"]+=1;continue
        route=territories.choose(plan,b,allowed,point,rating)
        if route is None:counts["current_outside_filter"]+=1
        else:counts["primary" if route is plan["primary"] else "secondary"]+=1
    if (sum(counts.values())!=base["unseen_current"]+base["unseen_previous"]
            or counts["primary"]!=base["unseen_current_potentially_eligible"]):raise obs.Reject
    result={"visible":base["visible"],"already_seen":base["already_seen"],
            "unseen_current":base["unseen_current"],"sent_preserved":base["sent_preserved"],
            "pending_total":base["pending_total"],"uncertain":base["uncertain"],
            "snapshot_day":day,"activation_ready":True,**counts}
    evidence={"prior_decision":base["decision_digest"],"routes":territories.evidence(plan),
              "result":result,"secondary_test_receipt":plan["secondary"]["binding"]["test_receipt"]}
    raw=json.dumps(evidence,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
    result["decision_digest"]=hmac.new(cfg[4],b"vendor-reviewed-territory-cutover-v1\\x00"+raw,hashlib.sha256).hexdigest()
    return result,plan


def preview_activation(header,key,uid,snapshot,authorize,now=None):
    now=now or _now()
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,b,mapping,names,allowed,proof,feed=_context(cur,header,key,uid,snapshot,now,authorize)
        result,_=activation_plan_locked(cur,cfg,uid,b,mapping,names,allowed,proof,feed,snapshot.observation,now)
        obs.v.actor(cur,key,uid)
        if not authorize() or obs.config()!=cfg:raise obs.Reject
        return result


def activate_current(header,key,uid,snapshot,expected,authorize,now=None):
    staged={}
    def authorized(cur):
        obs.v.actor(cur,key,uid)
        return (territories.cutover_enabled() and _current_enabled()
                and os.getenv("WOKKER_VENDOR_PERIODIC_AUTO_PREPARE")!="1"
                and os.getenv("WOKKER_VENDOR_PERIODIC_AUTO_DISPATCH")!="1" and authorize() is True)
    def prepare(cur,cfg,current,b,mapping,allowed,proof,feed,observation,stamp):
        if current!=uid or not authorized(cur):raise obs.Reject
        cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY key")
        names={x["key"]:x["name"] for x in cur.fetchall()}
        result,plan=activation_plan_locked(cur,cfg,current,b,mapping,names,allowed,proof,feed,observation,stamp)
        _digest(expected,result["decision_digest"])
        territories.activate_reviewed(cur,plan,feed,stamp)
        staged.update(result)
        return {k:result[k] for k in ("primary","secondary")}
    result=obs.ingest_reviewed_activation(header,snapshot.observation,snapshot.pins,prepare,authorized,now or _now())
    if result!={"state":"accepted"} or not staged:raise obs.Reject
    return {"state":"territory_activated_current_staged","primary":staged["primary"],"secondary":staged["secondary"]}


def commit(header,key,uid,snapshot,expected,authorize,now=None):
    def authorized(cur):
        obs.v.actor(cur,key,uid)
        return authorize() is True
    def prepare(cur,cfg,current,b,mapping,allowed,proof,feed,raw,stamp):
        if current!=uid:raise obs.Reject
        result,_=plan_locked(cur,cfg,uid,b,mapping,allowed,proof,feed,raw,stamp)
        _digest(expected,result["decision_digest"])
        if ((os.getenv("WOKKER_VENDOR_ROLLOVER_QUEUE")=="1"
             or os.getenv("WOKKER_VENDOR_PERIODIC_ROLLOVER_CURRENT")=="1"
             or os.getenv("WOKKER_VENDOR_START_BASELINE")=="1") and result["day_transition"]
                and result["unseen_current_potentially_eligible"]):raise obs.Reject
        return result["rollover_ready"]
    return obs.ingest_reviewed_rollover(header,snapshot.observation,snapshot.pins,prepare,authorized,now or _now())


def stage_current(header,key,uid,snapshot,expected,authorize,now=None):
    def authorized(cur):
        obs.v.actor(cur,key,uid)
        return _current_enabled() and authorize() is True
    def prepare(cur,cfg,current,b,mapping,allowed,proof,feed,raw,stamp):
        if current!=uid:raise obs.Reject
        result,_=plan_locked(cur,cfg,uid,b,mapping,allowed,proof,feed,raw,stamp)
        _digest(expected,result["decision_digest"])
        return result["current_intake_ready"]
    result=obs.ingest_reviewed_current(header,snapshot.observation,snapshot.pins,prepare,authorized,now or _now())
    if result!={"state":"accepted"}:raise obs.Reject
    return {"state":"current_snapshot_staged"}


def recover_one(header,key,uid,snapshot,expected,authorize,now=None,comment_proof=None,*,current_day=False):
    """One explicit recovery from an existing durable pending claim, not replay.

    No source ACK, no feed mutation and never a new message claim. If the
    second phase fails, the durable attempted claim remains non-retryable.
    """
    ready_key="current_send_ready" if current_day else "recover_ready"
    enabled=_current_enabled if current_day else _recovery_enabled
    clock_override=now
    now=now or _now()
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,b,mapping,names,allowed,proof,feed=_context(cur,header,key,uid,snapshot,now,authorize)
        result,row=plan_locked(cur,cfg,uid,b,mapping,allowed,proof,feed,snapshot.observation,now)
        _digest(expected,result["decision_digest"])
        if not result[ready_key] or not row or not authorize():raise obs.Reject
        comment=_attested_comment(comment_proof,expected,row)
        from utils import vendor_prior_day_fence as prior_fence
        prior_fence.guard(cur,row["observation_hash"])
        obs.v.actor(cur,key,uid)
        if obs.config()!=cfg or not obs._review_cutover() or not enabled():raise obs.Reject
        cur.execute("""UPDATE wokker_vendor_reviews.order_observation_seen SET state='attempted',order_number=NULL
                        WHERE observation_hash=%s AND state='pending'""",(row["observation_hash"],))
        if cur.rowcount!=1 or not authorize():raise obs.Reject
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        actual=clock_override or _now()
        current,b,mapping,names,allowed,proof,feed=_context(cur,header,key,uid,snapshot,actual,authorize)
        if current!=cfg:raise obs.Reject
        result,selected=plan_locked(cur,cfg,uid,b,mapping,allowed,proof,feed,snapshot.observation,actual,claimed=row)
        _digest(expected,result["decision_digest"])
        obs.v.actor(cur,key,uid)
        if (not result[ready_key] or selected!=row or not authorize()
            or obs.config()!=cfg or not obs._review_cutover() or not enabled()):raise obs.Reject
        # The installed sender's exact claim/delivery code; no fabricated
        # comment, no separate queue or destination.
        if _attested_comment(comment_proof,expected,selected)!=comment:raise obs.Reject
        plan=territories.routing(cur,b,allowed)
        selected_route=territories.pinned(cur,plan,b,allowed,row)
        if selected_route is None:raise obs.Reject
        return obs.deliver_claimed(cur,selected_route["binding"],names,row,comment)


def dispose_expired(header,key,uid,snapshot,expected,authorize,now=None):
    """Owner-confirmed terminal suppression of the exact expired batch.

    Existing hash/restaurant/rating/day/first_seen and absent receipt remain
    intact. Raw order numbers are pending-only and are erased on transition.
    No delivery, feed update, ACK, new claim, reset or deletion.
    """
    now=now or _now()
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,b,mapping,names,allowed,proof,feed=_context(cur,header,key,uid,snapshot,now,authorize)
        result,_=plan_locked(cur,cfg,uid,b,mapping,allowed,proof,feed,snapshot.observation,now)
        _digest(expected,result["decision_digest"])
        obs.v.actor(cur,key,uid)
        if (not result["disposition_ready"] or not authorize() or obs.config()!=cfg
            or not obs._review_cutover() or not _disposition_enabled()):raise obs.Reject
        # The digest binds the complete current pending set under shared
        # locks; count/conditions checked again in the mutation itself.
        cur.execute("""UPDATE wokker_vendor_reviews.order_observation_seen
                       SET state='suppressed',order_number=NULL
                       WHERE state='pending' AND receipt IS NULL AND visible
                         AND display_day=%s AND first_seen<%s AND first_seen<=%s""",
                    (feed["display_day"],now-timedelta(hours=24),feed["observed_at"]))
        if (cur.rowcount!=result["disposition_count"] or not authorize() or obs.config()!=cfg
            or not obs._review_cutover() or not _disposition_enabled()):raise obs.Reject
        return {"state":"expired_closed_without_send","closed":result["disposition_count"]}


async def _remote(key,uid,operation,digest=None,comment_proof=None):
    from utils import vendor_periodic_receiver as periodic
    initial,prefix=periodic.review_context()
    if initial is None:raise obs.Reject
    # Separate mode never auto-starts. Sender may remain ON for preview;
    # every write/recovery needs a separately agreed paused cutover.
    if operation!="preview" and not obs._review_cutover():raise obs.Reject
    if operation in ("preview_activation","activate_current") and not territories.cutover_enabled():raise obs.Reject
    authorized=lambda:periodic.review_context()==(initial,prefix)
    context=periodic.client_context(prefix)
    header="WokkerVendorObservation "+os.environ[prefix+"TOKEN"]
    if not authorized():raise obs.Reject
    raw=await worker._exchange(initial.address,worker.PORT,context,"GET",wire.GET_PATH)
    if raw==wire.EMPTY_BODY:raise obs.Reject
    snapshot=wire.parse(raw,initial.pins)
    if not authorized():raise obs.Reject
    if operation=="preview":
        return await asyncio.to_thread(preview,header,key,uid,snapshot,authorized)
    if operation=="preview_activation":
        return await asyncio.to_thread(preview_activation,header,key,uid,snapshot,authorized)
    if operation=="activate_current":
        return await asyncio.to_thread(activate_current,header,key,uid,snapshot,digest,authorized)
    if operation in ("recover","send_current"):
        return await asyncio.to_thread(recover_one,header,key,uid,snapshot,digest,authorized,
                                       comment_proof=comment_proof,current_day=operation=="send_current")
    if operation=="stage_current":
        # Keep the immutable source available for the owner's exact comment
        # attestation. ACK only after pending is zero and exact replay approved.
        return await asyncio.to_thread(stage_current,header,key,uid,snapshot,digest,authorized)
    if operation=="dispose":
        return await asyncio.to_thread(dispose_expired,header,key,uid,snapshot,digest,authorized)
    result=await asyncio.to_thread(commit,header,key,uid,snapshot,digest,authorized)
    if result!={"state":"accepted"} or not authorized():raise obs.Reject
    # ACK only committed rollover or an explicitly confirmed exact replay.
    response=await worker._exchange(initial.address,worker.PORT,context,"POST",wire.ACK_PATH,
                                     wire.encode({"sha256":snapshot.digest}),max_body=128)
    if response!=wire.ACK_BODY:raise wire.PullError("ack_unconfirmed")
    return {"state":"baseline_acknowledged"}


def action(key,uid,operation,digest=None,comment_proof=None):
    # Authenticate before allocating a network connection; re-attest after
    # locking for preview, claim and commit.
    obs.v.verify_identity(key,uid)
    if operation not in ("preview","recover","commit","dispose","stage_current","send_current","preview_activation","activate_current"):raise ValueError
    if operation not in ("preview","preview_activation") and (type(digest) is not str or not wire.HASH.fullmatch(digest)):raise ValueError
    try:
        return asyncio.run(_remote(key,uid,operation,digest,comment_proof))
    except (obs.Reject,wire.PullError,ValueError,OSError):
        raise obs.v.Conflict from None
