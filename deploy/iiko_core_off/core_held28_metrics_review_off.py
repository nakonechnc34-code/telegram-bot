"""Closed held28 authoritative continuation review, file-only, no provider/DB."""
from datetime import datetime,timezone
from hashlib import sha256
import importlib.util,os,re,stat,sys
from pathlib import Path
from uuid import uuid5,NAMESPACE_URL
SHA="f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba"
ROOT=Path("/mnt/wokker-db-secure")
EVIDENCE="iiko-core-held20-standing-revenue-evidence"
FRESH="sales-fresh-materialization-evidence-v1"
UID=10011
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return sha256(b).hexdigest()
def source(path):
    p=Path(path);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==SHA)
    spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def read(p,owner=0,modes=(0o400,),limit=1000000):
    p=Path(p);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==owner and s.st_nlink==1 and stat.S_IMODE(s.st_mode) in modes and 0<s.st_size<=limit)
        raw=f.read(limit+1);a=os.fstat(f.fileno());need(len(raw)==s.st_size and (s.st_dev,s.st_ino,s.st_size,s.st_ctime_ns,s.st_mtime_ns)==(a.st_dev,a.st_ino,a.st_size,a.st_ctime_ns,a.st_mtime_ns))
    return raw
def directory(p,owner):
    s=p.lstat();need(p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==owner and stat.S_IMODE(s.st_mode)==0o700)
def stripped(rows):return sorted(({k:v for k,v in x.items() if k!="request"} for x in rows),key=lambda x:x["digest"])
def exact_rows(r,rows,n):
    need(type(rows)is list and len(rows)==n and rows==sorted(rows,key=lambda x:x["request"])
      and len({r.uid(x["request"]) for x in rows})==n and len({r.pin(x["digest"]) for x in rows})==n)
    for x in rows:need(set(x)=={"digest","request","method","lane","state","limited_recorded"} and x["lane"]=="sales" and x["method"] in (*r.FOUR,r.ORG)
      and x["state"] in ("complete","uncertain") and x["limited_recorded"] is False)
    return rows
def cycle(r,prior,before,policy_pin,idx,doc,result,intent_pin,result_pin,candidate_pin):
    ident=sha(r.enc([policy_pin,before,idx]));requests=[dict(method=x,request=str(uuid5(NAMESPACE_URL,"CORE-standing:"+ident+":"+x))) for x in r.FOUR]
    expected=dict(policy_sha256=policy_pin,batch=idx,before_snapshot_sha256=before,requests=requests,publication_allowed=False,metrics_allowed=False,stoplists_allowed=False)
    need(doc==dict(intent=expected,unknown_until_reconciled=True) and sha(r.enc(expected))==r.pin(intent_pin)
      and sha(r.enc(result))==r.pin(result_pin))
    need(set(result)=={"outcome","after_snapshot_sha256","history","candidate_sha256","publication_allowed","held","reserved"}
      and result["publication_allowed"] is result["held"] is result["reserved"] is False and result["outcome"]=="SUCCESS" and result["candidate_sha256"]==r.pin(candidate_pin))
    rows=exact_rows(r,result["history"],len(prior)+4);old={x["request"]:x for x in prior};found={x["request"]:x for x in rows}
    need(all(found.get(k)==v for k,v in old.items()) and set(found)-set(old)=={x["request"] for x in requests}
      and all(found[x["request"]]["method"]==x["method"] and found[x["request"]]["state"]=="complete" for x in requests))
    return rows,r.pin(result["after_snapshot_sha256"])
def qualify(r,root,scope_file,scope_pin,source_review_pin):
    p=root/EVIDENCE;state=p/"state";fresh=root/FRESH
    directory(p,0);directory(state,UID);directory(fresh,0)
    sr=read(fresh/"source-review.json");need(sha(sr)==r.pin(source_review_pin));review=r.decode(sr)
    need(review["action"]=="CORE_CLOSED_STANDING_FRESH_REVENUE_PREVIEW_ONLY" and review["attempts_total"]==28
      and review["scope_sha256"]==scope_pin and review["publication_allowed"] is review["metrics_qualified"] is False
      and len(review["recorded_cycles"])==2 and review["present_point_days"]+review["unknown_point_days"]==28)
    scraw=read(Path(scope_file),modes=(0o400,0o600));need(sha(scraw)==r.pin(scope_pin));scope=r.decode(scraw)
    def get(n,ref,owner=0):
        raw=read(p/n,owner);need(sha(raw)==r.pin(review[ref]));return r.decode(raw)
    it=get("intent.json","root_intent_sha256");rel=get("release-result.json","release_sha256");held=get("reheld-result.json","reheld_sha256");cl=get("closed.json","closed_sha256");policy=get("runtime-policy.json","policy_sha256",UID)
    need(scope["action"]=="CORE_HELD20_STANDING_SCOPE_V3" and scope["no_publication"] is scope["no_metrics"] is scope["no_retry"] is True
      and it["action"]=="HELD20_STANDING_TWO_BATCHES_NO_REPLAY" and it["scope_sha256"]==scope_pin and it["policy_sha256"]==review["policy_sha256"] and it["publication_allowed"] is False
      and it["prior_success_sha256"]==scope["prior_success_proof"]["previous_sha256"] and it["before_snapshot_sha256"]==scope["prior_success_proof"]["held_snapshot_sha256"]
      and it["released_snapshot_sha256"]==rel["snapshot"]==policy["released_snapshot_sha256"] and rel["held"] is False
      and policy["scope_sha256"]==scope_pin and policy["mode"]=="CORE_STANDING_BOUNDED_REVENUE_READ_ONLY" and policy["max_batches"]==2
      and policy["exact_paths"]==list(r.FOUR) and policy["limits"]==list(r.LIMITS)
      and all(policy[k]==scope[k] for k in ("account","revision","cards","owner_reference","network_index_sha256","reconciliation_index_sha256"))
      and policy["prior_rows"]==scope["prior_success_proof"]["prior_rows"] and rel["attempts"]==stripped(policy["prior_rows"])
      and cl["held"] is cl["ledger_stopped"] is True and cl["publication_allowed"] is False and cl["worker_exit"]==0 and held["held"] is True and held["reserved"] is False)
    prior=exact_rows(r,policy["prior_rows"],20);snap=policy["released_snapshot_sha256"];files={"owner.lock","standing-stop.receipt"}
    for i,rec in enumerate(review["recorded_cycles"]):
        need(rec["batch"]==i and rec["outcome"]=="SUCCESS" and rec["new_attempts"]==4)
        ix=r.pin(rec["intent_sha256"]);rp=r.pin(rec["result_sha256"]);cp=r.pin(rec["candidate_sha256"])
        ins=read(state/(ix+".intent"),UID,(0o600,));res=read(state/(ix+".result"),UID,(0o600,));candidate=read(state/(cp+".candidate"),UID,(0o600,),8000000)
        need(sha(res)==rp and sha(candidate)==cp)
        prior,snap=cycle(r,prior,snap,review["policy_sha256"],i,r.decode(ins),r.decode(res),ix,rp,cp)
        files.update((ix+".intent",ix+".result",cp+".candidate"))
    need(review["recorded_cycles"][-1]["candidate_sha256"]==review["candidate_sha256"] and {x.name for x in state.iterdir()}==files)
    stop=r.decode(read(state/"standing-stop.receipt",UID,(0o600,)))
    need(stop==dict(after_snapshot_sha256=held["snapshot"],held=True,publication_allowed=False) and held["snapshot"]!=snap and held["attempts"]==stripped(prior) and len(prior)==28)
    logs=read(p/"relay.log",limit=65536);need(sha(logs)==review["relay_sha256"])
    need([x for x in logs.decode("ascii").splitlines() if x.startswith("CORE_STANDING_PRIVATE_STREAM_COMPLETE ")]==["CORE_STANDING_PRIVATE_STREAM_COMPLETE "+str(i) for i in range(1,9)])
    worker=read(p/"worker.log",limit=65536);lines=worker.decode("ascii").splitlines()
    need(lines.count("PRIVATE_REVENUE_STAGED")==2 and lines.count("STOP_BOUNDED_POLICY")==1 and all(x in ("PRIVATE_REVENUE_STAGED","WAIT_DURABLE_COOLDOWN","WAIT_RELAY_NO_PROVIDER","STOP_BOUNDED_POLICY") for x in lines))
    cards=policy["cards"];need(len(cards)==14)
    for c in cards:r.mapping_digest(c)
    return dict(version=1,action="CORE_HELD28_EXACT_REVIEW_NO_DATABASE_NO_PROVIDER",source_review_sha256=source_review_pin,scope_sha256=scope_pin,root_intent_sha256=review["root_intent_sha256"],root_closed_sha256=review["closed_sha256"],root_reheld_sha256=review["reheld_sha256"],policy_sha256=review["policy_sha256"],worker_log_sha256=sha(worker),
      account=policy["account"],revision=policy["revision"],credential_fingerprint=policy["credential_fingerprint"],company_fingerprint=policy["company_fingerprint"],binding_sha256=policy["binding_sha256"],database_oid=policy["database_oid"],network_index_sha256=policy["network_index_sha256"],reconciliation_index_sha256=policy["reconciliation_index_sha256"],
      cards=cards,anchor=policy["anchor"],prior_rows=prior,held_snapshot_sha256=held["snapshot"],previous_owner_reference=policy["owner_reference"],provider_allowed=False,publication_allowed=False)
def main(release,scope_file,scope_pin,source_review_pin,output):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and ROOT.resolve()==ROOT and ROOT.is_mount() and len(Path("/proc/swaps").read_text().splitlines())==1)
    r=source(release);d=qualify(r,ROOT,scope_file,scope_pin,source_review_pin);p=Path(output);need(p.parent==Path("/dev/shm"))
    raw=r.enc(d);fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
    print("CORE_HELD28_EXACT_REVIEW_READY_NO_DATABASE_NO_PROVIDER",sha(raw))
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_HELD28_REVIEW_OFF")
    else:
        try:need(len(sys.argv)==7 and sys.argv[1]=="--review");main(*sys.argv[2:])
        except BaseException:print("CORE_HELD28_REVIEW_HOLD_NO_PROVIDER",flush=True);raise SystemExit(78) from None
