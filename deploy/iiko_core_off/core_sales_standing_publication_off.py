"""OFF standing Sales generation publication contract.

No API client, database, Docker, provider, or actual host entrypoint. The
existing six-read worker and shared admission ledger remain authoritative.
A future supervised operator may call these functions only after approved,
closed generation proof and a separate publication authority.
"""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import hashlib,json,os,re,stat

FORMAT="WOKKER_SALES_CORE_GENERATION_POINTER_V1"
UID=11008
FLOOR_SECONDS=600
TARGET_SECONDS=180
MAX_AGE_SECONDS=600

def need(v):
    if not v:raise ValueError("HOLD")
def pin(v):
    need(type(v)is str and re.fullmatch("[a-f0-9]{64}",v));return v
def utc(v):
    q=datetime.fromisoformat(v);need(q.utcoffset()==timedelta(0));return q
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def sha(v):return hashlib.sha256(v).hexdigest()

def next_generation(t,last_started,account_due,buckets,remaining_calls,ledger_rows,expires,outcome):
    """Use actual persisted timestamps, not a local sleep or rate-reset."""
    need(t.utcoffset()==last_started.utcoffset()==account_due.utcoffset()==expires.utcoffset()==timedelta(0))
    need(set(buckets)=={"auth","dictionary","metadata","olap"} and all(x.utcoffset()==timedelta(0) for x in buckets.values()))
    need(type(remaining_calls)is int and type(ledger_rows)is int and 0<=remaining_calls and 0<=ledger_rows<=1000)
    if outcome not in ("FIRST","SUCCESS_CLOSED"):
        return dict(action="HOLD_NO_REPLAY",not_before=None)
    if remaining_calls<6 or ledger_rows+6>1000:return dict(action="STOP_REVIEW_BUDGET",not_before=None)
    due=max(last_started+timedelta(seconds=TARGET_SECONDS),account_due,*buckets.values())
    if due==datetime.max.replace(tzinfo=timezone.utc) or due+timedelta(seconds=750)>=expires:return dict(action="STOP_REVIEW_WINDOW",not_before=None)
    if due>t:return dict(action="WAIT_DURABLE_COOLDOWN",not_before=due.isoformat())
    return dict(action="BEGIN_NEW_SIX_ORDINAL_GENERATION",not_before=t.isoformat())

def _proposed_pointer(source,review,transfer,proof,previous,previous_source,previous_review,approval_ref,t,allow_rollover,require_fresh=True,allow_live_verified=False):
    """Validate metadata-only lineage; caller has already verified exact root
    materializer and source SHA under immutable protected directory. No raw
    provider result, no authorization by a client supplied pointer.
    Unknowns remain unknown in immutable per-point/date source data.
    """
    need(type(source)is dict and type(review)is dict and type(proof)is dict and type(transfer)is dict)
    need(type(approval_ref)is str and re.fullmatch("[A-Za-z0-9_:-]{10,160}",approval_ref))
    need(source["format"]=="WOKKER_SALES_CORE_NORMALIZED_METRIC_SOURCE_V1_PRIVATE_OFF"
      and source["publication_allowed"] is source["metrics_qualified"] is source["channel_mapping_qualified"] is False
      and source["last_good_write_allowed"] is False)
    need(review["action"]=="CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY" or allow_live_verified and review["action"]=="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY"
      and all(pin(review[k]) for k in ("root_live_ledger_sha256","after_snapshot_sha256","prior_cycles_sha256","policy_sha256")))
    need(review["action"] in ("CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY","CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY")
      and review["publication_allowed"] is review["metrics_qualified"] is False
      and type(review["attempts_total"])is int and 38<=review["attempts_total"]<=1000
      and len(review["recorded_cycles"])==1 and review["recorded_cycles"][0]["outcome"]=="SUCCESS"
      and review["recorded_cycles"][0]["new_attempts"]==6 and review["recorded_cycles"][0]["candidate_sha256"]==source["source_candidate_sha256"]
      and pin(review["recorded_cycles"][0]["payment_partial_sha256"]))
    projection={k:v for k,v in source.items() if k not in ("source_review_sha256","transfer_receipt_sha256","source_candidate_sha256","source_scope_sha256")}
    need(sha(enc(review))==pin(source["source_review_sha256"]) and sha(enc(projection))==pin(review["projection_sha256"])
      and review["candidate_sha256"]==source["source_candidate_sha256"] and review["scope_sha256"]==source["source_scope_sha256"]
      and proof["normalized_sha256"]==sha(enc(source)) and proof["source_review_sha256"]==source["source_review_sha256"]
      and proof["transfer_receipt_sha256"]==pin(source["transfer_receipt_sha256"]) and proof["publication_allowed"] is False
      and sha(enc(transfer))==source["transfer_receipt_sha256"] and transfer["projection_sha256"]==review["projection_sha256"] and transfer["source_review_sha256"]==source["source_review_sha256"] and transfer["candidate_sha256"]==source["source_candidate_sha256"] and transfer["scope_sha256"]==source["source_scope_sha256"] and transfer["publication_allowed"] is False
      and (review["action"]!="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY" or transfer["action"]=="CORE_LIVE_LEDGER_VERIFIED_NORMALIZED_SOURCE_STAGED_OFF"))
    started=utc(source["revenue_observed_not_before"]);observed=utc(source["metric_completion_observed_at"]);completed=utc(source["completion_receipt_time"])
    need(started<=observed<=completed<=t and (not require_fresh or t-completed<=timedelta(minutes=10)))
    names=source["names"];dates=source["dates"];points=source["points"]
    need(len(names)==14 and len(dates)==2 and len(points)==28 and {(x["restaurant_key"],x["business_day"]) for x in points}=={(k,d) for k in names for d in dates})
    present=0
    for x in points:
        cov=x["coverage"];need(set(cov)=={"revenue","hourly_checks_discount","payment_checks"})
        if cov["revenue"]=="UNKNOWN_NO_ROWS":
            need(x["rows"] is None and cov["hourly_checks_discount"]==cov["payment_checks"]=="UNKNOWN_NO_BASELINE")
        else:
            need(cov["revenue"]=="PRESENT" and type(x["rows"])is list and x["rows"]);present+=1
    need(present==source["present_point_days"] and source["unknown_point_days"]==28-present and present>0)
    p=pin(proof["normalized_sha256"])
    if previous is not None:
        validate_pointer(previous);need(type(previous_source)is dict and sha(enc(previous_source))==previous["normalized_sha256"])
        need(type(previous_review)is dict and sha(enc(previous_review))==previous["source_review_sha256"] and p!=previous["generation"] and completed>utc(previous_source["completion_receipt_time"]) and review["attempts_total"]>previous_review["attempts_total"])
        # V1 serves exactly two dates. Never silently remove a historical
        # day at midnight; next version must activate atomic day-index first.
        need(allow_rollover or set(previous_source["dates"])<=set(dates))
        prev=previous["generation"]
    else:need(previous_source is previous_review is None);prev=None
    return dict(format=FORMAT,generation=p,normalized_sha256=p,source_review_sha256=source["source_review_sha256"],transfer_receipt_sha256=source["transfer_receipt_sha256"],
      stage_result_sha256=sha(enc(proof)),previous_generation=prev,activation_approved_ref=approval_ref,publication_allowed=False)

def proposed_pointer(source,review,transfer,proof,previous,previous_source,previous_review,approval_ref,t):
    return _proposed_pointer(source,review,transfer,proof,previous,previous_source,previous_review,approval_ref,t,False)

def validate_pointer(p):
    need(set(p)==set("format generation normalized_sha256 source_review_sha256 transfer_receipt_sha256 stage_result_sha256 previous_generation activation_approved_ref publication_allowed".split())
      and p["format"]==FORMAT and p["publication_allowed"] is False and p["generation"]==p["normalized_sha256"]
      and type(p["activation_approved_ref"])is str and re.fullmatch("[A-Za-z0-9_:-]{10,160}",p["activation_approved_ref"]))
    for k in ("generation","normalized_sha256","source_review_sha256","transfer_receipt_sha256","stage_result_sha256"):pin(p[k])
    if p["previous_generation"] is not None:need(pin(p["previous_generation"])!=p["generation"])
    return p

def read_health(pointer,source,t):
    validate_pointer(pointer);need(sha(enc(source))==pointer["normalized_sha256"] and t>=utc(source["completion_receipt_time"]))
    age=(t-utc(source["completion_receipt_time"])).total_seconds()
    return dict(status="STALE_LAST_GOOD" if age>MAX_AGE_SECONDS else "AVAILABLE_WITH_COVERAGE",age_seconds=int(age),source_sha256=pointer["normalized_sha256"],
      present_point_days=source["present_point_days"],unknown_point_days=source["unknown_point_days"])

def _atomic_pointer(directory,current,proposed,validate,verify_extra):
    """Fixture-ready filesystem primitive only. Dedicated parent root:11008
    0750, source generations immutable root:11008 0440. Compare-and-swap is
    serialized by a root publisher lock; fsync data & directory, no overwrite of
    immutable generation files. Power loss preserves either complete old or new
    pointer. Future operator must supply verified generation under its lock.
    """
    import fcntl
    d=Path(directory);s=d.lstat();need(d.is_absolute() and d.resolve()==d and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o750)
    validate(proposed)
    lock=d/".publish.lock";lf=os.open(lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        lm=os.fstat(lf);need(stat.S_ISREG(lm.st_mode) and lm.st_uid==0 and stat.S_IMODE(lm.st_mode)==0o600 and lm.st_nlink==1);fcntl.flock(lf,fcntl.LOCK_EX)
        def read(p,limit=8000000):
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
            with os.fdopen(fd,"rb") as f:
                m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==UID and stat.S_IMODE(m.st_mode)==0o440 and m.st_nlink==1 and 0<m.st_size<=limit)
                b=f.read(limit+1);need(len(b)==m.st_size);return b
        pointer=d/"current.json";existing=read(pointer,16384) if os.path.lexists(pointer) else None
        need(existing==current and proposed["previous_generation"]==(validate(json.loads(current))["generation"] if current is not None else None))
        gen=d/proposed["generation"];gs=gen.lstat();need(gen.resolve()==gen and stat.S_ISDIR(gs.st_mode) and gs.st_uid==0 and gs.st_gid==UID and stat.S_IMODE(gs.st_mode)==0o750 and {p.name for p in gen.iterdir()}=={"combined-metrics.json","source-review.json","transfer-receipt.json","stage-result.json"})
        for fname,k in (("combined-metrics.json","normalized_sha256"),("source-review.json","source_review_sha256"),("transfer-receipt.json","transfer_receipt_sha256"),("stage-result.json","stage_result_sha256")):need(sha(read(gen/fname))==proposed[k])
        verify_extra(d,proposed,read)
        name=d/(".next-"+sha(enc(proposed)));fd=os.open(name,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o400)
        try:
            with os.fdopen(fd,"wb") as w:
                os.fchown(w.fileno(),0,UID);os.fchmod(w.fileno(),0o440);w.write(enc(proposed));w.flush();os.fsync(w.fileno())
            os.replace(name,pointer)
            df=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(df)
            finally:os.close(df)
        finally:
            if os.path.lexists(name):name.unlink()
    finally:os.close(lf)
def atomic_pointer(directory,current,proposed):
    return _atomic_pointer(directory,current,proposed,validate_pointer,lambda *_:None)
if __name__=="__main__":
    print("CORE_SALES_STANDING_PUBLICATION_CONTRACT_OFF")
