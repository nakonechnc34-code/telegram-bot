"""Closed held32 authoritative continuation review, file-only, no provider/DB."""
from datetime import datetime,timezone
from hashlib import sha256
import importlib.util,os,re,stat,sys
from pathlib import Path
from uuid import uuid5,NAMESPACE_URL
SHA="f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba"
ROOT=Path("/mnt/wokker-db-secure")
EVIDENCE="iiko-core-held28-combined-metrics-evidence-v2"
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
STAGES=("AUTH","TREE","METADATA","PAYMENT_NET_CHECKS","INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT")
def cycle(r,prior,before,policy_pin,doc,result,intent_pin):
    paths=[*r.FOUR,r.FOUR[-1]];ident=sha(r.enc([policy_pin,before,0,"COMBINED_METRICS"]))
    requests=[dict(ordinal=i,stage=STAGES[i],method=x,request=str(uuid5(NAMESPACE_URL,"CORE-metrics:"+ident+":"+str(i)+":"+x))) for i,x in enumerate(paths)]
    expected=dict(policy_sha256=policy_pin,batch=0,before_snapshot_sha256=before,requests=requests,publication_allowed=False,metrics_qualified=False,no_retry=True)
    need(doc==dict(intent=expected,unknown_until_reconciled=True) and sha(r.enc(expected))==r.pin(intent_pin))
    need(set(result)=={"outcome","after_snapshot_sha256","history","candidate_sha256","publication_allowed","metrics_qualified","held","reserved","failure_method","http_status"}
      and result["publication_allowed"] is result["metrics_qualified"] is result["held"] is result["reserved"] is False
      and result["outcome"]=="METRIC_SCOPE_OR_RESULT_HOLD" and result["candidate_sha256"] is result["http_status"] is None and result["failure_method"]==r.FOUR[-1])
    rows=exact_rows(r,result["history"],32);old={x["request"]:x for x in prior};found={x["request"]:x for x in rows}
    need(len(old)==28 and all(found.get(k)==v for k,v in old.items()) and set(found)-set(old)=={x["request"] for x in requests[:4]}
      and all(found[x["request"]]["method"]==x["method"] and found[x["request"]]["state"]=="complete" for x in requests[:4]))
    return rows,r.pin(result["after_snapshot_sha256"])
def qualify(r,root,held28_file,held28_pin,scope_file,scope_pin):
    p=root/EVIDENCE;state=p/"state";directory(p,0);directory(state,UID)
    need({x.name for x in p.iterdir()}=={"intent.json","release-result.json","reheld-result.json","closed.json","combined-metrics-policy.json","provider-ca.pem","relay.log","worker.log","state"})
    d28raw=read(Path(held28_file));need(sha(d28raw)==r.pin(held28_pin));d28=r.decode(d28raw)
    scraw=read(Path(scope_file),modes=(0o400,0o600));need(sha(scraw)==r.pin(scope_pin));scope=r.decode(scraw)
    hashes={};docs={}
    for n in ("intent.json","release-result.json","reheld-result.json","closed.json","combined-metrics-policy.json","relay.log","worker.log"):
        raw=read(p/n,UID if n=="combined-metrics-policy.json" else 0);hashes[n]=sha(raw);docs[n]=r.decode(raw) if n.endswith(".json") else raw
    it=docs["intent.json"];rel=docs["release-result.json"];held=docs["reheld-result.json"];cl=docs["closed.json"];policy=docs["combined-metrics-policy.json"]
    need(d28["action"]=="CORE_HELD28_EXACT_REVIEW_NO_DATABASE_NO_PROVIDER" and d28["provider_allowed"] is d28["publication_allowed"] is False
      and scope["action"]=="CORE_HELD28_COMBINED_METRICS_SCOPE_V4" and scope["held28_review_sha256"]==held28_pin and scope["max_generations"]==2 and scope["max_calls"]==10
      and scope["no_publication"] is scope["no_retry"] is True and it["action"]=="HELD28_COMBINED_METRICS_TWO_GENERATIONS_NO_REPLAY"
      and it["scope_sha256"]==scope_pin and it["held28_proof_sha256"]==held28_pin and it["policy_sha256"]==hashes["combined-metrics-policy.json"] and it["publication_allowed"] is False
      and it["failed_zero_call_sha256"]==scope["failed_zero_call_proof"]["previous_sha256"] and it["before_snapshot_sha256"]==d28["held_snapshot_sha256"]==scope["prior_held28_snapshot_sha256"]
      and it["released_snapshot_sha256"]==rel["snapshot"]==policy["released_snapshot_sha256"] and rel["held"] is False
      and policy["scope_sha256"]==scope_pin and policy["mode"]=="CORE_COMBINED_METRICS_BOUNDED_READ_ONLY" and policy["held28_proof_sha256"]==held28_pin
      and policy["max_generations"]==2 and policy["max_calls_per_generation"]==5 and policy["exact_paths"]==[*r.FOUR,r.FOUR[-1]] and policy["exact_stages"]==list(STAGES)
      and policy["limits"]==list(r.LIMITS) and policy["no_publication"] is policy["no_retry"] is True
      and all(policy[k]==scope[k] for k in ("account","revision","cards","owner_reference","checked_at","expires_at","portal_profile_sha256"))
      and policy["prior_rows"]==d28["prior_rows"] and rel["attempts"]==stripped(policy["prior_rows"])
      and all(policy[k]==d28[k] for k in ("account","revision","cards","anchor","credential_fingerprint","company_fingerprint","binding_sha256","database_oid"))
      and cl["held"] is cl["ledger_stopped"] is True and cl["publication_allowed"] is False and cl["worker_exit"]==0 and held["held"] is True and held["reserved"] is False)
    prior=exact_rows(r,policy["prior_rows"],28)
    ints=list(state.glob("*.intent"));results=list(state.glob("*.result"));need(len(ints)==len(results)==1 and ints[0].stem==results[0].stem)
    need({x.name for x in state.iterdir()}=={ints[0].name,results[0].name,"owner.lock","standing-stop.receipt"})
    def user_file(x):
        raw=read(x,UID,(0o600,));hashes["state/"+x.name]=sha(raw);return r.decode(raw)
    doc=user_file(ints[0]);result=user_file(results[0]);rows,snap=cycle(r,prior,rel["snapshot"],hashes["combined-metrics-policy.json"],doc,result,ints[0].stem)
    stop=user_file(state/"standing-stop.receipt");need(stop==dict(after_snapshot_sha256=held["snapshot"],held=True,publication_allowed=False) and held["snapshot"]!=snap and held["attempts"]==stripped(rows))
    relay=docs["relay.log"].decode("ascii").splitlines()
    need([x for x in relay if x.startswith("CORE_COMBINED_PRIVATE_STREAM_COMPLETE ")]==["CORE_COMBINED_PRIVATE_STREAM_COMPLETE "+str(i) for i in range(1,5)])
    worker=docs["worker.log"].decode("ascii").splitlines()
    waits=worker.count("WAIT_METRIC_DURABLE_COOLDOWN INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT")
    need(waits>0 and worker.count("STOP_ERROR_NO_RETRY")==1 and all(x in ("STOP_ERROR_NO_RETRY","WAIT_DURABLE_COOLDOWN","WAIT_RELAY_NO_PROVIDER") or x.startswith("WAIT_METRIC_DURABLE_COOLDOWN ") and x.rsplit(" ",1)[-1] in STAGES for x in worker))
    # Do not claim a provider 401. The local 300s token registry plus the
    # proven durable 600s wait explains the boundary, but original error
    # handler did not retain an exact exception class.
    return dict(version=1,action="CORE_HELD32_EXACT_REVIEW_NO_PROVIDER_NO_DATABASE",held28_review_sha256=held28_pin,scope_sha256=scope_pin,proof_files=hashes,
      account=policy["account"],revision=policy["revision"],credential_fingerprint=policy["credential_fingerprint"],company_fingerprint=policy["company_fingerprint"],binding_sha256=policy["binding_sha256"],database_oid=policy["database_oid"],
      network_index_sha256=d28["network_index_sha256"],reconciliation_index_sha256=d28["reconciliation_index_sha256"],cards=policy["cards"],anchor=policy["anchor"],prior_rows=rows,held_snapshot_sha256=held["snapshot"],
      previous_owner_reference=policy["owner_reference"],previous_approved_calls=10,previous_consumed_calls=4,previous_unconsumed_calls=6,local_wait_markers=waits,previous_candidate_present=False,provider_allowed=False,publication_allowed=False)
def main(release,held28_file,held28_pin,scope_file,scope_pin,output):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and ROOT.resolve()==ROOT and ROOT.is_mount() and len(Path("/proc/swaps").read_text().splitlines())==1)
    r=source(release);d=qualify(r,ROOT,held28_file,held28_pin,scope_file,scope_pin);p=Path(output);need(p.parent==Path("/dev/shm"))
    raw=r.enc(d);fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
    print("CORE_HELD32_EXACT_REVIEW_READY_NO_DATABASE_NO_PROVIDER",sha(raw))
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_HELD32_REVIEW_OFF")
    else:
        try:need(len(sys.argv)==8 and sys.argv[1]=="--review");main(*sys.argv[2:])
        except BaseException:print("CORE_HELD32_REVIEW_HOLD_NO_PROVIDER",flush=True);raise SystemExit(78) from None
