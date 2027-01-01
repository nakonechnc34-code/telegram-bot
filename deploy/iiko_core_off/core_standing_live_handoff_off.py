"""Root handoff of a completed standing generation while ledger is unreserved.

No external source call or application DB writes. Called by exact host after
its isolated ledger read-only snapshot, while worker waits for root ACK.
Never treats a private generation as final run closure/publication.
"""
from pathlib import Path
from datetime import timedelta,datetime,timezone
from uuid import uuid5,NAMESPACE_URL
import os,json,hashlib,stat
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def cycle(m,r,policy,pin,prior,before,batch,doc,intent_pin,result,candidate):
    need(type(batch)is int and 0<=batch<policy["max_generations"]<=166)
    paths=[*r.FOUR,r.FOUR[0],r.FOUR[-1]]
    ident=sha(r.enc([pin,before,batch,"COMBINED_METRICS_AUTH_REFRESH"]))
    requests=[dict(ordinal=i,stage=m.PATH_STAGES[i],method=x,request=str(uuid5(NAMESPACE_URL,"CORE-metrics-refresh:"+ident+":"+str(i)+":"+x))) for i,x in enumerate(paths)]
    expected=dict(policy_sha256=pin,batch=batch,before_snapshot_sha256=before,requests=requests,publication_allowed=False,metrics_qualified=False,no_retry=True)
    need(doc==dict(intent=expected,unknown_until_reconciled=True) and sha(r.enc(expected))==r.pin(intent_pin))
    need(set(result)=={"outcome","after_snapshot_sha256","history","candidate_sha256","payment_partial_sha256","publication_allowed","metrics_qualified","held","reserved","failure_method","http_status"}
      and result["publication_allowed"] is result["metrics_qualified"] is result["held"] is result["reserved"] is False
      and result["outcome"]=="SUCCESS" and result["failure_method"] is result["http_status"] is None)
    rows=m.exact_rows(r,result["history"],len(prior)+6);old={x["request"]:x for x in prior};found={x["request"]:x for x in rows}
    need(all(found.get(k)==v for k,v in old.items()) and set(found)-set(old)=={x["request"] for x in requests})
    need(all(found[x["request"]]["method"]==x["method"] and found[x["request"]]["state"]=="complete" and found[x["request"]]["limited_recorded"] is False for x in requests))
    need(candidate["policy_sha256"]==pin and candidate["intent_sha256"]==intent_pin and candidate["account"]==policy["account"] and candidate["revision"]==policy["revision"]
      and r.pin(result["candidate_sha256"])==sha(r.enc(candidate)) and candidate["publication_allowed"] is candidate["metrics_qualified"] is candidate["organization_mapping_qualified"] is False)
    return rows,r.pin(result["after_snapshot_sha256"])

def qualify_latest(m,r,policy,policy_pin,state,ledger,t,expected_batch):
    need(policy["mode"]=="CORE_COMBINED_METRICS_PERSISTENT_ACK_READ_ONLY" and 0<=expected_batch<policy["max_generations"]<=166
      and policy["no_publication"] is policy["no_retry"] is policy["no_stoplists"] is True)
    need(ledger["same"] is True and ledger["held"] is ledger["reserved"] is False and ledger["account"]==policy["account"] and ledger["revision"]==policy["revision"])
    before=policy["released_snapshot_sha256"];initial=policy["initial_count"];need(type(initial)is int and 38<=initial<=1000);prior=m.exact_rows(r,policy["prior_rows"],initial)
    start=r.utc(policy["checked_at"]);end=policy["standing_authority"]["active_until"];expiry=r.utc(end) if end is not None else datetime.max.replace(tzinfo=timezone.utc);need(start<=t<expiry)
    entries=[]
    for f in state.glob("*.intent"):
        raw,tm=m.read(f,m.UID,(0o600,));obj=r.decode(raw);entries.append((obj["intent"]["batch"],f,obj,tm))
    entries.sort(key=lambda x:x[0]);need([x[0] for x in entries]==list(range(expected_batch+1)))
    need({f.stem for f in state.glob("*.result")}=={x[1].stem for x in entries})
    records=[]
    for batch,f,obj,tm in entries:
        raw,rt=m.read(state/(f.stem+".result"),m.UID,(0o600,));result=r.decode(raw);need(start<=tm<=rt<=t)
        cp=r.pin(result["candidate_sha256"]);cr,ct=m.read(state/(cp+".candidate"),m.UID,(0o600,),8000000)
        need(sha(cr)==cp and tm<=ct<=rt)
        cand=r.decode(cr);obs=m.observed_near_file(r.utc(cand["observed_at"]),tm,ct);need(start<=obs<=expiry and obs<=rt+m.CLOCK_SLACK)
        pp=r.pin(result["payment_partial_sha256"]);pr,pt=m.read(state/(pp+".payment-partial"),m.UID,(0o600,),8000000)
        need(sha(pr)==pp and tm<=pt<=ct);m.check_partial(r,cand,r.decode(pr),policy["cards"],tm,pt)
        prior,before=cycle(m,r,policy,policy_pin,prior,before,batch,obj,f.stem,result,cand)
        records.append(dict(batch=batch,intent_sha256=f.stem,result_sha256=sha(raw),outcome="SUCCESS",new_attempts=6,candidate_sha256=cp,payment_partial_sha256=pp))
    need(ledger["snapshot"]==before and ledger["attempts"]==prior and len(prior)==initial+6*(expected_batch+1))
    # Root's fresh read-only ledger proof is the completion receipt; original
    # provider observation stays precise and private.
    complete=r.utc(ledger["checked_at_utc"]);need(r.utc(cand["observed_at"])<=complete<=t and t-complete<=timedelta(seconds=30))
    data=m.project(r,cand,policy["cards"],tm,complete,t)
    proof=dict(version=1,action="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY",generation_batch=expected_batch,policy_sha256=policy_pin,scope_sha256=policy["scope_sha256"],
      root_live_ledger_sha256=sha(r.enc(ledger)),after_snapshot_sha256=before,candidate_sha256=cp,recorded_cycles=[records[-1]],prior_cycles_sha256=sha(r.enc(records[:-1])),attempts_total=len(prior),
      present_point_days=data["present_point_days"],unknown_point_days=data["unknown_point_days"],hourly_matched_point_days=data["hourly_matched_point_days"],
      payment_matched_point_days=data["payment_matched_point_days"],payment_partial_point_days=data["payment_partial_point_days"],projection_sha256=sha(r.enc(data)),publication_allowed=False,metrics_qualified=False)
    return proof,data

def stage(m,r,root,proof,data,policy,approval_ref):
    need(proof["action"]=="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY" and approval_ref==policy["owner_reference"] and proof["publication_allowed"] is False)
    dest=root/("generation-"+str(proof["generation_batch"]));need(not os.path.lexists(dest))
    dest.mkdir(mode=0o700);m.sync(root);pp=m.put(dest/"source-review.json",r.enc(proof))
    transfer=dict(version=1,action="CORE_LIVE_LEDGER_VERIFIED_NORMALIZED_SOURCE_STAGED_OFF",source_review_sha256=pp,scope_sha256=proof["scope_sha256"],candidate_sha256=proof["candidate_sha256"],projection_sha256=proof["projection_sha256"],owner_approval_reference=approval_ref,publication_allowed=False,metrics_qualified=False)
    tp=m.put(dest/"transfer-receipt.json",r.enc(transfer))
    payload=dict(data,source_review_sha256=pp,transfer_receipt_sha256=tp,source_candidate_sha256=proof["candidate_sha256"],source_scope_sha256=proof["scope_sha256"])
    np=m.put(dest/"combined-metrics.json",r.enc(payload));sp=m.put(dest/"stage-result.json",r.enc(dict(normalized_sha256=np,transfer_receipt_sha256=tp,source_review_sha256=pp,publication_allowed=False)));m.sync(dest);m.sync(root)
    return dict(batch=proof["generation_batch"],result_sha256=proof["recorded_cycles"][-1]["result_sha256"],source_review_sha256=pp,normalized_sha256=np,stage_result_sha256=sp,publication_allowed=False)
def handle_ready(m,r,policy,policy_pin,state,output,ackdir,expected_batch,inspect,guard,ack_module):
    """Call only from an exact reviewed root host loop. No direct provider,
    DB or portal action: inspect is host's isolated read-only PG snapshot
    and guard is its exact live Docker/profile fence. ACK is after fsync.
    """
    need(os.geteuid()==0 and sha(r.enc(policy))==r.pin(policy_pin))
    m.directory(output,0,0o700)
    # Inspect only after durable result count is complete; no polling DB
    # every 500ms during provider IO. Worker blocks until this ACK.
    ints=list(state.glob("*.intent"));results=list(state.glob("*.result"))
    if len(results)==expected_batch:return False
    need(len(results)==len(ints)==expected_batch+1)
    guard();ledger=inspect()
    proof,data=qualify_latest(m,r,policy,policy_pin,state,ledger,m.now(),expected_batch)
    receipt=stage(m,r,output,proof,data,policy,policy["owner_reference"])
    guard();ack_module.write(ackdir,receipt)
    return receipt
if __name__=="__main__":print("CORE_STANDING_LIVE_HANDOFF_OFF")
