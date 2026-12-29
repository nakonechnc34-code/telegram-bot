"""Owner-approved one-time recovery of exact current #654 pending observations.

Separate origin, no staff/Telegram impersonation, no historic publication claim.
Source proof authorization and batch send approval are independent. No raw
guest text or raw order list is persisted in the recovery database receipt.
"""
import asyncio
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import hmac
import json
import os
from uuid import UUID,uuid4

from psycopg2.extras import RealDictCursor
from utils import vendor_periodic_stage as health
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as peer
from utils import vendor_periodic_receiver as periodic
from utils import vendor_periodic_intake as auto
from utils import vendor_observation_transport as obs
from utils import vendor_observation_territories as territorial
from utils import vendor_reverse_snapshot_review as review
from utils import vendor_cutover_recovery_wire as recovery
from utils import vendor_cutover_quarantine as quarantine
from utils import vendor_recovery_mailbox as mailbox
from utils.yandex_collector_contract import stable_hash

READ="WOKKER_VENDOR_CUTOVER_RECOVERY_READ"
SEND="WOKKER_VENDOR_CUTOVER_RECOVERY_SEND"
TABLE="wokker_vendor_reviews.order_observation_cutover_recovery"
CLAIMS="wokker_vendor_reviews.order_observation_cutover_claim"
ALERT_CLAIMS="wokker_vendor_reviews.order_observation_alert_claim"
GAP="WOKKER_VENDOR_CURRENT_GAP_RECOVERY"
OLDER_DEFERRED_FLAG="WOKKER_VENDOR_CURRENT_GAP_PRESERVE_OLDER_DEFERRED"


class ReadRejected(obs.Reject):
    """Fixed owner-only pre-INSERT decision rejection; no receipt in this attempt."""
    def __init__(self,reason):
        if reason not in obs.v.RECOVERY_READ_REASONS:raise ValueError
        self.reason=reason
        super().__init__(reason)


class CheckRejected(obs.Reject):
    """Fixed owner-only read-only proof check failure, never a send decision."""
    def __init__(self,reason):
        if reason not in obs.v.RECOVERY_CHECK_REASONS:raise ValueError
        self.reason=reason
        super().__init__(reason)


def enabled():
    return os.getenv(READ)=="1"


def context(stamp,send=False):
    if (not enabled() or (send and os.getenv(SEND)!="1")
            or os.getenv(periodic.PREFIX+"ORDER_SOURCE_OK")!="1"
            or os.getenv(periodic.PREFIX+"AUTO_PREPARE")=="1"
            or os.getenv(periodic.PREFIX+"ORDER_ALERTS")=="1"
            or os.getenv(periodic.PREFIX+"AUTO_DISPATCH")=="1"
            or not obs._review_cutover() or not review._current_enabled() or not territorial.enabled()):
        raise obs.Reject
    initial,prefix=periodic.review_context()
    if initial is None or prefix!=periodic.PREFIX:raise obs.Reject
    try:
        epoch=os.environ[prefix+"ORDER_EPOCH"]
        if str(UUID(epoch))!=epoch:raise ValueError
        start=health.timestamp(os.environ[prefix+"ORDER_FROM"])
        end=health.timestamp(os.environ[prefix+"ORDER_UNTIL"])
        if not start<=stamp<end<=initial.until or end-start>timedelta(days=1):raise ValueError
        return initial,epoch,start,end
    except Exception:raise obs.Reject from None


def authorized(initial,stamp,send=False):
    try:return context(stamp,send)==initial
    except obs.Reject:return False


def header():
    return "WokkerVendorObservation "+os.environ[periodic.PREFIX+"TOKEN"]


def _digest(cfg,domain,value):
    raw=json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
    return hmac.new(cfg[4],domain+b"\x00"+raw,sha256).hexdigest()


def _older_deferred(cur,cfg,uid,b,allowed,feed,plan,routes,origin,stamp):
    """Prove exact older, already deferred identities, never a send authority."""
    from utils import vendor_deferred_comment as deferred
    from utils import vendor_prior_day_fence as prior_fence
    mode=os.getenv(OLDER_DEFERRED_FLAG,"0")
    if mode in ("","0"):
        if deferred.any_pending(cur):raise obs.Reject
        return None
    if mode!="1" or not origin or os.getenv(GAP)!="1" or not deferred.enabled():
        raise obs.Reject
    # This alternative requires an existing staged current receipt. Historical
    # rows remain pending; every actual older deferred row must be proven.
    records=deferred.records(cur,cfg,uid)
    cur.execute("SELECT s.* FROM "+deferred.TABLE+" d JOIN "+deferred.SEEN+
                " s USING(observation_hash) WHERE s.state='pending' ORDER BY observation_hash LIMIT 1000 FOR UPDATE OF s")
    rows=list(cur.fetchall())
    if len(rows)>=1000 or set(records)!={x["observation_hash"] for x in rows}:raise obs.Reject
    # An independently live prior-day approval or any durable prior-day claim
    # must not be mixed into this current receipt.
    approval_table="wokker_vendor_reviews.order_observation_prior_day_approval"
    cur.execute("SELECT to_regclass(%s) AS relation",(approval_table,))
    if cur.fetchone()["relation"]:
        cur.execute("SELECT 1 FROM "+approval_table+" WHERE owner_id=%s AND until>%s LIMIT 1",(uid,stamp))
        if cur.fetchone():raise obs.Reject
    saved={x["observation_hash"]:x for x in rows}
    by_epoch={}
    for row in rows:
        ident=row["observation_hash"];record=records[ident]
        if (row["display_day"]>=feed["display_day"] or row["first_seen"]>=feed["observed_at"]
                or row["receipt"] is not None or not obs.v.valid_order_number(row["order_number"])):
            raise obs.Reject
        prior_fence.guard(cur,ident)
        by_epoch.setdefault(str(record["proof_epoch"]),set()).add(ident)
    # Bind each exact original epoch, original receipt and pinned route; this
    # never upgrades or reuses an older proof as current evidence.
    witnesses=[]
    for epoch,ids in sorted(by_epoch.items()):
        witnesses.extend(deferred.missing_witnesses(cur,b,allowed,plan,saved,records,ids,routes,epoch))
    cur.execute("SELECT 1 FROM "+deferred.SEEN+" WHERE state='pending' AND NOT(observation_hash=ANY(%s::text[])) "
                "AND (display_day<>%s OR first_seen<>%s OR NOT visible OR receipt IS NOT NULL OR order_number IS NULL) LIMIT 1",
                (sorted(saved),feed["display_day"],feed["observed_at"]))
    if cur.fetchone():raise obs.Reject
    evidence={"deferred":witnesses,"rows":[[r["observation_hash"],r["restaurant_key"],
        r["display_day"].isoformat(),r["rating"],r["first_seen"].isoformat(),r["visible"],
        r["state"],r["order_number"]] for r in rows]}
    return sorted(saved),_digest(cfg,b"vendor-current-gap-historical-deferred-v1",evidence)


def _historical_receipt(state,initial,authorized_at):
    # A deterministic opaque UUID under the existing secret binds the precise
    # older-deferred witness set to the current receipt without new DDL. It is
    # verified on every proof check/claim/delivery. Legacy receipts unchanged.
    cfg,_,_,_,_,_,feed,_,routes,origin,historical=state
    if historical is None:return None
    value=_digest(cfg,b"vendor-current-gap-historical-receipt-v1",
        [origin,historical[1],routes,initial[1],feed["observed_at"].astimezone(timezone.utc).isoformat(),authorized_at.astimezone(timezone.utc).isoformat()])
    return str(UUID(bytes=bytes.fromhex(value)[:16],version=5))


def locked(cur,key,uid,snapshot,initial,stamp,send=False,claimed_hash=None):
    if not authorized(initial,stamp,send):raise obs.Reject
    cfg,b,mapping,names,allowed,p,feed=review._context(cur,header(),key,uid,snapshot,stamp,
                    lambda:authorized(initial,stamp,send))
    obs.check_feed(feed,uid,cfg,p["scope"])
    plan=territorial.routing(cur,b,allowed)
    if plan is None:raise obs.Reject
    routes=auto.route_digest(cur,cfg,b,names,allowed)
    second=plan["secondary"]["binding"]
    at=feed["observed_at"]
    # #651 normal silent activation has baseline==feed. #654 exact cutover
    # sets the prior DB feed as cutoff and activates at actual server time.
    if (not second["baseline_observed_at"] or not second["activated_at"]
            or not second["baseline_observed_at"]<at
            or feed["display_day"]!=stamp.astimezone(health.MOSCOW).date()
            or p["window"][1]!=feed["display_day"].isoformat()
            or p["observed_at"]<at or at<stamp-timedelta(hours=24)):
        raise obs.Reject
    cur.execute("SELECT * FROM "+auto.TABLE+" WHERE generation=%s AND binding_revision=%s AND mapping_revision=%s AND observed_at=%s FOR UPDATE",(*cfg[:3],at))
    receipt=cur.fetchone()
    origin=None
    if at<=second["activated_at"]:
        if receipt:raise obs.Reject
    else:
        if (os.getenv(GAP)!="1" or not quarantine.enabled() or not receipt
                or receipt["owner_id"]!=uid or receipt["route_sha256"]!=routes
                or receipt["kind"]!="current" or receipt["state"]!="prepared"
                or receipt["display_day"]!=feed["display_day"]
                or not receipt["queued"] or at>stamp
                or not at-timedelta(seconds=30)<=receipt["prepared_at"]<=stamp):
            raise obs.Reject
        origin=receipt["snapshot_sha256"]
        # Exact atomic #653 receipt owns this later current observation
        # batch. No already attempted ordinary auto-alert claim may be mixed.
        cur.execute("SELECT 1 FROM "+ALERT_CLAIMS+" WHERE snapshot_sha256=%s LIMIT 1",(origin,))
        if cur.fetchone():raise obs.Reject
        cur.execute("""SELECT count(*) AS total,count(*) FILTER(WHERE s.state IN('pending','sent','attempted','unconfirmed')) AS eligible
                      FROM wokker_vendor_reviews.order_observation_seen s JOIN """+territorial.ROUTES+""" r USING(observation_hash)
                      WHERE s.first_seen=%s AND s.display_day=%s""",(at,feed["display_day"]))
        counts=cur.fetchone()
        if counts["total"]!=receipt["queued"] or counts["eligible"]!=receipt["queued"]:raise obs.Reject
        cur.execute("SELECT 1 FROM pg_attribute WHERE attrelid=to_regclass(%s) AND attname='auto_snapshot_sha256' AND NOT attisdropped",(TABLE,))
        if not cur.fetchone():raise obs.Reject
    cur.execute("SELECT to_regclass(%s) AS receipt,to_regclass(%s) AS claims,to_regclass(%s) AS alert_claims",(TABLE,CLAIMS,ALERT_CLAIMS))
    if not all(cur.fetchone().values()):raise obs.Reject
    historical=_older_deferred(cur,cfg,uid,b,allowed,feed,plan,routes,origin,stamp)
    legacy=obs._legacy_counts(cur,uid)
    if legacy["pending"] or legacy["uncertain"]:raise obs.Reject
    excluded=quarantine.hashes(cur,cfg,uid)
    cur.execute("SELECT observation_hash,state FROM wokker_vendor_reviews.order_observation_seen WHERE state IN('attempted','unconfirmed') AND NOT(observation_hash=ANY(%s::text[])) LIMIT 2",(excluded,))
    attempts=[(x["observation_hash"],x["state"]) for x in cur.fetchall()]
    if attempts!=([(claimed_hash,"attempted")] if claimed_hash else []):raise obs.Reject
    return cfg,b,mapping,names,allowed,p,feed,plan,routes,origin,historical


def pending(cur,state,snapshot):
    cfg,b,mapping,names,allowed,p,feed,plan,routes,origin,historical=state
    if historical is None:
        cur.execute("SELECT * FROM wokker_vendor_reviews.order_observation_seen WHERE state='pending' ORDER BY first_seen,observation_hash LIMIT 200 FOR UPDATE")
    else:
        cur.execute("SELECT * FROM wokker_vendor_reviews.order_observation_seen WHERE state='pending' AND NOT(observation_hash=ANY(%s::text[])) ORDER BY first_seen,observation_hash LIMIT 200 FOR UPDATE",(historical[0],))
    rows=cur.fetchall()
    if len(rows)>=200:raise obs.Reject
    exact={(x["restaurant_key"],x["visible_order_number"]):x for x in snapshot.observation["rows"]}
    result=[]
    for row in rows:
        item=exact.get((row["restaurant_key"],row["order_number"]))
        if (row["first_seen"]!=feed["observed_at"] or row["display_day"]!=feed["display_day"] or not row["visible"]
                or not item or item["rating"]!=row["rating"] or item["display_group_day"]!=row["display_day"].isoformat()):
            raise obs.Reject
        route=territorial.pinned(cur,plan,b,allowed,row)
        if route is None:raise obs.Reject
        ident=stable_hash(cfg[4],"vendor",item["source_key"],"all-order-observation:"+item["visible_order_number"])
        if ident!=row["observation_hash"]:raise obs.Reject
        cur.execute("SELECT 1 FROM "+CLAIMS+" WHERE observation_hash=%s UNION ALL SELECT 1 FROM "+ALERT_CLAIMS+" WHERE observation_hash=%s",(ident,ident))
        if cur.fetchone():raise obs.Reject
        result.append((dict(row),{k:item[k] for k in ("restaurant_key","visible_order_number","display_group_day","rating")}
                       | {"binding_revision":str(route["binding"]["revision"])},territorial.destination(route)))
    return result


def _counts(entries,state):
    plan=state[7];counts={"primary":0,"secondary":0}
    for _,item,_ in entries:
        name="primary" if item["binding_revision"]==str(plan["primary"]["binding"]["revision"]) else "secondary"
        counts[name]+=1
    return counts


def _decision(cur,key,uid,snapshot,initial,stamp):
    state=locked(cur,key,uid,snapshot,initial,stamp)
    cfg,b,mapping,names,allowed,p,feed,plan,routes,origin,historical=state
    rows=pending(cur,state,snapshot)
    if not rows:raise obs.Reject
    # Existing owner proof detects missing/changed visible witnesses and stale
    # categories; no historical recovery or synthetic session.
    base,_=review.plan_locked(cur,cfg,uid,b,mapping,allowed,p,feed,snapshot.observation,stamp,reviewed_deferred=historical is not None)
    if base["changed"] or base["not_visible_now"] or base["pending_current_recoverable"]!=len(rows):raise obs.Reject
    cur.execute("SELECT 1 FROM "+TABLE+" WHERE owner_id=%s AND feed_observed_at=%s AND until>%s LIMIT 1",(uid,feed["observed_at"],stamp))
    if cur.fetchone():raise obs.Reject
    counts=_counts(rows,state)
    evidence={"source":snapshot.digest,"decision":base["decision_digest"],"route":routes,
             "epoch":initial[1],"permission_start":initial[2].isoformat(),"permission_end":initial[3].isoformat(),
             "items":[[r["observation_hash"],item,target] for r,item,target in rows]}
    if origin:evidence["auto_origin"]=origin
    if historical is not None:evidence["older_deferred_sha256"]=historical[1]
    return state,rows,counts,_digest(cfg,b"vendor-cutover-recovery-read-v1",evidence)


def preview_read(key,uid,snapshot,initial,stamp):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        state,rows,counts,digest=_decision(cur,key,uid,snapshot,initial,stamp)
        result={"ready":True,"pending":len(rows),**counts,"decision_digest":digest}
        if state[9]:result["origin"]="auto_current"
        return result


def authorize_read(key,uid,snapshot,initial,expected,stamp):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        try:state,rows,counts,digest=_decision(cur,key,uid,snapshot,initial,stamp)
        except obs.Reject:raise ReadRejected("recovery_decision_not_ready") from None
        try:review._digest(expected,digest)
        except obs.Reject:raise ReadRejected("recovery_decision_changed") from None
        cfg,b,mapping,names,allowed,p,feed,plan,routes,origin,historical=state
        tomorrow=datetime.combine(feed["display_day"]+timedelta(days=1),datetime.min.time(),health.MOSCOW).astimezone(timezone.utc)
        until=min(stamp+timedelta(minutes=30),initial[3],tomorrow-timedelta(seconds=1))
        if until<=stamp+timedelta(minutes=2):raise ReadRejected("recovery_window_too_short")
        manifest={"version":recovery.VERSION,"receipt":_historical_receipt(state,initial,stamp) or str(uuid4()),"epoch":initial[1],
                  "not_before":stamp.isoformat(),"until":until.isoformat(),
                  "feed_observed_at":feed["observed_at"].astimezone(timezone.utc).isoformat(),"pins":list(cfg[:3]),"route_sha256":routes,
                  "items":sorted((item for _,item,_ in rows),key=recovery.order.key)}
        raw=recovery.canonical(manifest);manifest_sha=sha256(raw).hexdigest()
        columns="receipt_id,owner_id,generation,binding_revision,mapping_revision,second_revision,feed_observed_at,activation_at,route_sha256,manifest_sha256,epoch,authorized_at,until,pending_count"
        values=(manifest["receipt"],uid,*cfg[:3],str(plan["secondary"]["binding"]["revision"]),feed["observed_at"],
                plan["secondary"]["binding"]["activated_at"],routes,manifest_sha,initial[1],stamp,until,len(rows))
        if origin:
            columns+=",auto_snapshot_sha256";values+=(origin,)
        cur.execute("INSERT INTO "+TABLE+" ("+columns+") VALUES("+",".join(["%s"]*len(values))+")",values)
        if not authorized(initial,stamp):raise obs.Reject
        # Owner-only control plane, private file transfer; never guest text.
        return {"receipt":manifest["receipt"],"manifest":manifest,"manifest_json":raw.decode("ascii"),"manifest_sha256":manifest_sha,**counts}


def _receipt(cur,uid,state,initial,ident,stamp):
    cfg,b,mapping,names,allowed,p,feed,plan,routes,origin,historical=state
    cur.execute("SELECT * FROM "+TABLE+" WHERE receipt_id=%s FOR UPDATE",(ident,))
    r=cur.fetchone()
    if (not r or r["owner_id"]!=uid or tuple(str(r[x]) for x in ("generation","binding_revision","mapping_revision"))!=cfg[:3]
            or str(r["second_revision"])!=str(plan["secondary"]["binding"]["revision"])
            or r["feed_observed_at"]!=feed["observed_at"] or r["activation_at"]!=plan["secondary"]["binding"]["activated_at"]
            or r["route_sha256"]!=routes or r.get("auto_snapshot_sha256")!=origin or str(r["epoch"])!=initial[1]
            or not initial[2]<=r["authorized_at"]<=stamp<r["until"]<=initial[3]):raise obs.Reject
    if historical is None:
        if UUID(str(r["receipt_id"])).version==5:raise obs.Reject
    elif _historical_receipt(state,initial,r["authorized_at"])!=str(r["receipt_id"]):raise obs.Reject
    return r


def _proof(state,snapshot,raw_snapshot,raw_proof,r,initial,stamp):
    # Reconstruct the original immutable manifest from the returned exact items,
    # including already sent members whose raw order was removed from the queue.
    try:
        p=wire.decode(raw_proof)
        items=[{k:x[k] for k in ("restaurant_key","visible_order_number","display_group_day","rating","binding_revision")}
               for x in p["proofs"]]
        manifest={"version":recovery.VERSION,"receipt":str(r["receipt_id"]),"epoch":str(r["epoch"]),
                  "not_before":r["authorized_at"].astimezone(timezone.utc).isoformat(),"until":r["until"].astimezone(timezone.utc).isoformat(),
                  "feed_observed_at":r["feed_observed_at"].astimezone(timezone.utc).isoformat(),"pins":[str(r[x]) for x in ("generation","binding_revision","mapping_revision")],
                  "route_sha256":r["route_sha256"],"items":items}
        raw_manifest=recovery.canonical(manifest)
        if len(items)!=r["pending_count"] or sha256(raw_manifest).hexdigest()!=r["manifest_sha256"]:raise ValueError
        validated=recovery.manifest(raw_manifest,(initial[0].pins,),(initial[1],initial[2],initial[3]),stamp)
        return recovery.parse(raw_proof,snapshot.observation,raw_snapshot,validated,stamp)
    except Exception:raise obs.Reject from None


def _check(cur,key,uid,snapshot,raw_snapshot,raw_proof,initial,ident,stamp,send=False,diagnose=False):
    def checked(call,reason):
        try:return call()
        except (obs.Reject,ValueError):
            if diagnose:raise CheckRejected(reason) from None
            raise
    def pending_rejected():
        if diagnose:raise CheckRejected("recovery_check_pending_mismatch")
        raise obs.Reject
    state=checked(lambda:locked(cur,key,uid,snapshot,initial,stamp,send),"recovery_check_context_not_ready")
    r=checked(lambda:_receipt(cur,uid,state,initial,ident,stamp),"recovery_check_receipt_mismatch")
    proofs=checked(lambda:_proof(state,snapshot,raw_snapshot,raw_proof,r,initial,stamp),"recovery_check_proof_mismatch")
    entries=checked(lambda:pending(cur,state,snapshot),"recovery_check_pending_mismatch")
    if any(recovery.order.key(item) not in proofs for _,item,_ in entries):pending_rejected()
    # Each manifest member must still be pending or sent by this receipt, not
    # silently closed, redirected, or sent by a separate path.
    cfg,b,mapping,names,allowed,p,feed,plan,routes,origin,historical=state
    prior=0
    exact={(x["restaurant_key"],x["visible_order_number"]):x for x in snapshot.observation["rows"]}
    pending_ids={row["observation_hash"] for row,_,_ in entries}
    for ident_key,item in proofs.items():
        x=exact[ident_key]
        h=stable_hash(cfg[4],"vendor",x["source_key"],"all-order-observation:"+x["visible_order_number"])
        if h in pending_ids:continue
        cur.execute("SELECT c.binding_revision FROM "+CLAIMS+" c JOIN wokker_vendor_reviews.order_observation_seen s ON s.observation_hash=c.observation_hash WHERE c.observation_hash=%s AND c.receipt_id=%s AND s.state='sent'",(h,str(r["receipt_id"])))
        old=cur.fetchone()
        if not old or str(old["binding_revision"])!=item["binding_revision"]:pending_rejected()
        prior+=1
    if len(entries)+prior!=r["pending_count"]:pending_rejected()
    counts=_counts(entries,state)
    evidence={"receipt":str(r["receipt_id"]),"source":snapshot.digest,"proof":sha256(raw_proof).hexdigest(),
              "pending":[[row["observation_hash"],target] for row,_,target in entries],"routes":routes}
    if historical is not None:evidence["older_deferred_sha256"]=historical[1]
    digest=_digest(cfg,b"vendor-cutover-recovery-send-v1",evidence)
    return state,r,proofs,entries,counts,digest


def preview_send(key,uid,snapshot,raw_snapshot,raw_proof,initial,ident,stamp):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        state,r,proofs,entries,counts,digest=_check(cur,key,uid,snapshot,raw_snapshot,raw_proof,initial,ident,stamp,diagnose=True)
        if r["send_started_at"] or not entries:raise CheckRejected("recovery_check_already_started_or_empty")
        visible=sum(proofs[recovery.order.key(item)]["state"]=="visible" for _,item,_ in entries)
        result={"ready":True,"pending":len(entries),**counts,"visible":visible,"absent":len(entries)-visible,"decision_digest":digest}
        if state[9]:result["origin"]="auto_current"
        return result


def _bounded_margin(r,snapshot,initial,stamp):
    if not quarantine.enabled():return
    # The listener lease lasts at most five minutes and may have started as
    # early as the capture; reserve at least 75 s for TLS/DB/provider checks.
    captured=health.timestamp(snapshot.observation["observed_at"])
    if (captured<stamp-timedelta(minutes=3,seconds=45)
            or min(r["until"],initial[3],initial[0].until)<=stamp+timedelta(seconds=75)):
        raise obs.Reject


def start_send(key,uid,snapshot,raw_snapshot,raw_proof,initial,ident,expected,stamp):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        _,r,_,entries,counts,digest=_check(cur,key,uid,snapshot,raw_snapshot,raw_proof,initial,ident,stamp,True)
        review._digest(expected,digest)
        _bounded_margin(r,snapshot,initial,stamp)
        if not entries or r["send_started_at"]:raise obs.Reject
        cur.execute("UPDATE "+TABLE+" SET send_started_at=%s,send_digest=%s,send_snapshot_sha256=%s,send_proof_sha256=%s WHERE receipt_id=%s AND send_started_at IS NULL",(stamp,digest,snapshot.digest,sha256(raw_proof).hexdigest(),ident))
        if cur.rowcount!=1 or not authorized(initial,stamp,True):raise obs.Reject
        return len(entries)


def _approved(r,snapshot,raw_proof,stamp):
    if (r["send_started_at"] is None or r["send_started_at"]>stamp or not r["send_digest"]
            or r["send_snapshot_sha256"]!=snapshot.digest or r["send_proof_sha256"]!=sha256(raw_proof).hexdigest()):
        raise obs.Reject


def check_continuation(key,uid,snapshot,raw_snapshot,raw_proof,initial,ident,expected,stamp):
    if not quarantine.enabled():raise obs.Reject
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        _,r,_,_,_,_=_check(cur,key,uid,snapshot,raw_snapshot,raw_proof,initial,ident,stamp,True)
        _approved(r,snapshot,raw_proof,stamp)
        review._digest(expected,r["send_digest"])


def _claim_digest(cfg,r,item,target):
    evidence={"receipt":str(r["receipt_id"]),"source":r["send_snapshot_sha256"],
              "proof":item,"target":target,"manifest":r["manifest_sha256"]}
    if r.get("auto_snapshot_sha256"):evidence["auto_origin"]=r["auto_snapshot_sha256"]
    return _digest(cfg,b"vendor-cutover-recovery-claim-v1",evidence)


def claim_one(key,uid,snapshot,raw_snapshot,raw_proof,initial,ident,stamp):
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        state,r,proofs,entries,_,_=_check(cur,key,uid,snapshot,raw_snapshot,raw_proof,initial,ident,stamp,True)
        _approved(r,snapshot,raw_proof,stamp)
        _bounded_margin(r,snapshot,initial,stamp)
        if not entries:return None
        row,item,target=entries[0];item=proofs[recovery.order.key(item)]
        from utils import vendor_prior_day_fence as prior_fence
        prior_fence.guard(cur,row["observation_hash"])
        digest=_claim_digest(state[0],r,item,target)
        cur.execute("INSERT INTO "+CLAIMS+""" (observation_hash,receipt_id,proof_sha256,proof_state,
                    verified_at,binding_revision,claimed_at) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                    (row["observation_hash"],ident,digest,item["state"],health.timestamp(item["verified_at"]),target["binding_revision"],stamp))
        cur.execute("UPDATE wokker_vendor_reviews.order_observation_seen SET state='attempted',order_number=NULL WHERE observation_hash=%s AND state='pending'",(row["observation_hash"],))
        if cur.rowcount!=1 or not authorized(initial,stamp,True):raise obs.Reject
        return row,target,digest


def deliver(key,uid,snapshot,raw_snapshot,raw_proof,initial,ident,claimed,stamp):
    row,target,digest=claimed
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        state=locked(cur,key,uid,snapshot,initial,stamp,True,row["observation_hash"])
        cfg,b,mapping,names,allowed,p,feed,plan,routes,origin,historical=state
        r=_receipt(cur,uid,state,initial,ident,stamp)
        _approved(r,snapshot,raw_proof,stamp)
        proofs=_proof(state,snapshot,raw_snapshot,raw_proof,r,initial,stamp)
        item=proofs.get((row["restaurant_key"],row["order_number"]))
        if (not item or not hmac.compare_digest(_claim_digest(cfg,r,item,target),digest)):raise obs.Reject
        cur.execute("SELECT * FROM "+CLAIMS+" WHERE observation_hash=%s",(row["observation_hash"],))
        claim=cur.fetchone()
        if (not claim or str(claim["receipt_id"])!=ident or claim["proof_sha256"]!=digest
                or str(claim["binding_revision"])!=target["binding_revision"]):raise obs.Reject
        cur.execute("SELECT * FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=%s FOR UPDATE",(row["observation_hash"],))
        current=cur.fetchone()
        if not current or dict(current)!=dict(row,state="attempted",order_number=None):raise obs.Reject
        route=territorial.pinned(cur,plan,b,allowed,row)
        if route is None or territorial.destination(route)!=target or not authorized(initial,stamp,True):raise obs.Reject
        return obs.deliver_claimed(cur,route["binding"],names,row,item["comment"])["state"]


async def remote(key,uid,operation,ident=None,expected=None,clock=review._now):
    send=operation in ("send","continue")
    read_authorize=operation=="authorize";read_check=operation=="check"
    if read_authorize and mailbox.enabled() and os.getenv(SEND)=="1":
        raise ReadRejected("recovery_authorization_unconfigured")
    try:initial=context(clock(),send)
    except obs.Reject:
        if read_authorize:raise ReadRejected("recovery_authorization_unconfigured") from None
        if read_check:raise CheckRejected("recovery_check_context_not_ready") from None
        raise
    try:
        ctx=periodic.client_context(periodic.PREFIX)
        raw=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",wire.GET_PATH)
        if raw==wire.EMPTY_BODY:raise obs.Reject
        snapshot=wire.parse(raw,initial[0].pins)
    except (obs.Reject,wire.PullError,ValueError,OSError,auto.Blocked):
        if read_authorize:raise ReadRejected("recovery_source_not_ready") from None
        if read_check:raise CheckRejected("recovery_check_snapshot_unavailable") from None
        raise
    if operation=="preview":return await asyncio.to_thread(preview_read,key,uid,snapshot,initial,clock())
    if operation=="authorize":
        result=await asyncio.to_thread(authorize_read,key,uid,snapshot,initial,expected,clock())
        if not mailbox.enabled():return result
        # The exact owner decision and immutable receipt are already committed.
        # This is one authenticated transfer attempt, never a send approval,
        # ACK, data ingest, remote retry or source refresh.
        result["manifest_transfer"]="unconfirmed"
        try:
            if os.getenv(SEND)=="1" or not mailbox.enabled() or not authorized(initial,clock()):raise obs.Reject
            obs.v.verify_identity(key,uid)
            body=mailbox.sign(result["manifest"],os.environ[periodic.PREFIX+"CLIENT_CERT_PEM"],
                              os.environ[periodic.PREFIX+"CLIENT_KEY_PEM"])
            raw_ack=await peer._exchange(initial[0].address,peer.PORT,ctx,"POST",mailbox.PATH,body,max_body=256)
            expected_ack=mailbox.receipt_ack((result["manifest"],result["manifest_sha256"]))
            if (raw_ack!=expected_ack or os.getenv(SEND)=="1"
                    or not mailbox.enabled() or not authorized(initial,clock())):raise obs.Reject
            result["manifest_transfer"]="installed"
        except asyncio.CancelledError:raise
        except Exception:pass # immutable receipt remains; do not retry an uncertain transfer
        # Automatic transfer keeps the raw order manifest out of the admin
        # response (manual OFF path above keeps its existing private export).
        return {k:v for k,v in result.items() if k not in ("manifest","manifest_json")} | {"until":result["manifest"]["until"]}
    try:raw_proof=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",recovery.PATH)
    except (obs.Reject,wire.PullError,ValueError,OSError,auto.Blocked):
        if read_check:raise CheckRejected("recovery_check_proof_unavailable") from None
        raise
    if operation=="check":
        return await asyncio.to_thread(preview_send,key,uid,snapshot,raw,raw_proof,initial,ident,clock())
    if quarantine.enabled():
        if operation=="send":
            await asyncio.to_thread(start_send,key,uid,snapshot,raw,raw_proof,initial,ident,expected,clock())
        else:
            # Exact explicit original batch approval, not a new authorization.
            await asyncio.to_thread(check_continuation,key,uid,snapshot,raw,raw_proof,initial,ident,expected,clock())
        claimed=await asyncio.to_thread(claim_one,key,uid,snapshot,raw,raw_proof,initial,ident,clock())
        if not claimed:return {"state":"sent","sent":0}
        fresh=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",recovery.PATH)
        result=await asyncio.to_thread(deliver,key,uid,snapshot,raw,fresh,initial,ident,claimed,clock())
        return {"state":"continue","sent":1} if result=="sent" else {"state":"unconfirmed","sent_before_failure":0}
    count=await asyncio.to_thread(start_send,key,uid,snapshot,raw,raw_proof,initial,ident,expected,clock())
    sent=0
    for _ in range(count):
        fresh=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",recovery.PATH)
        claimed=await asyncio.to_thread(claim_one,key,uid,snapshot,raw,fresh,initial,ident,clock())
        if not claimed:raise obs.Reject
        # Irreversible attempt already committed. Any loss here remains
        # attempted/unknown; the receipt cannot be blindly resumed.
        fresh=await peer._exchange(initial[0].address,peer.PORT,ctx,"GET",recovery.PATH)
        result=await asyncio.to_thread(deliver,key,uid,snapshot,raw,fresh,initial,ident,claimed,clock())
        if result!="sent":return {"state":"unconfirmed","sent_before_failure":sent}
        sent+=1
    return {"state":"sent","sent":sent}


def action(key,uid,operation,ident=None,expected=None):
    obs.v.verify_identity(key,uid)
    if operation in ("quarantine_preview","quarantine_commit"):
        return quarantine.action(key,uid,operation,expected)
    if operation not in ("preview","authorize","check","send","continue"):raise ValueError
    if operation=="continue" and not quarantine.enabled():raise obs.v.Conflict
    if operation in ("check","send","continue") and (type(ident) is not str or str(UUID(ident))!=ident):raise ValueError
    if operation in ("authorize","send","continue") and (type(expected) is not str or not wire.HASH.fullmatch(expected)):raise ValueError
    try:return asyncio.run(remote(key,uid,operation,ident,expected,review._now))
    except ReadRejected as exc:
        if operation=="authorize":
            obs.v.verify_identity(key,uid)
            raise obs.v.RecoveryReadConflict(exc.reason) from None
        raise obs.v.Conflict from None
    except CheckRejected as exc:
        if operation=="check":
            obs.v.verify_identity(key,uid)
            raise obs.v.RecoveryCheckConflict(exc.reason) from None
        raise obs.v.Conflict from None
    except (obs.Reject,wire.PullError,ValueError,OSError,auto.Blocked):raise obs.v.Conflict from None
