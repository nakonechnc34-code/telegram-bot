"""Materialize only closed, authenticated CORE standing revenue to private Sales preview.
No provider, database, app mutation, historical writes, or public activation.
"""
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from hashlib import sha256
import importlib.util,os,re,stat,sys
from pathlib import Path
from uuid import UUID,uuid5,NAMESPACE_URL
from zoneinfo import ZoneInfo
RELEASE_SHA="f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba"
ROOT=Path("/mnt/wokker-db-secure")
EVIDENCE="iiko-core-held20-standing-revenue-evidence"
TARGET="sales-employee-preview-fresh-v1"
PROOF="sales-fresh-materialization-evidence-v1"
UID=10011
GID=19002
MSK=ZoneInfo("Europe/Moscow")
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return sha256(b).hexdigest()
def now():return datetime.now(timezone.utc)
def source(path):
    p=Path(path);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==RELEASE_SHA)
    spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def read(p,owner=0,modes=(0o400,),limit=1000000,allow_empty=False):
    p=Path(p);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==owner and s.st_nlink==1 and stat.S_IMODE(s.st_mode) in modes and (0 if allow_empty else 1)<=s.st_size<=limit)
        raw=f.read(limit+1);a=os.fstat(f.fileno())
        need(len(raw)==s.st_size and (s.st_dev,s.st_ino,s.st_size,s.st_ctime_ns,s.st_mtime_ns)==(a.st_dev,a.st_ino,a.st_size,a.st_ctime_ns,a.st_mtime_ns))
    return raw,datetime.fromtimestamp(s.st_mtime,timezone.utc)
def directory(p,owner,mode):
    s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==owner and stat.S_IMODE(s.st_mode)==mode)
def root_doc(r,p,pin,owner=0,modes=(0o400,),limit=1000000):
    raw,t=read(p,owner,modes,limit);need(sha(raw)==r.pin(pin));return r.decode(raw),t
def exact_rows(r,rows,n):
    need(type(rows)is list and len(rows)==n and rows==sorted(rows,key=lambda x:x["request"])
      and len({r.uid(x["request"]) for x in rows})==n and len({r.pin(x["digest"]) for x in rows})==n)
    for x in rows:
        need(set(x)=={"digest","request","method","lane","state","limited_recorded"} and x["lane"]=="sales" and x["method"] in (*r.FOUR,r.ORG)
          and x["state"] in ("complete","limited","uncertain","claimed") and type(x["limited_recorded"]) is bool)
    return rows
def stripped(rows):
    return sorted(({k:v for k,v in x.items() if k!="request"} for x in rows),key=lambda x:x["digest"])
def cycle(r,policy_pin,policy,prior,before,batch,doc,intent_pin,result,candidate):
    need(type(batch)is int and batch in (0,1))
    ident=sha(r.enc([policy_pin,before,batch]));requests=[dict(method=x,request=str(uuid5(NAMESPACE_URL,"CORE-standing:"+ident+":"+x))) for x in r.FOUR]
    expected=dict(policy_sha256=policy_pin,batch=batch,before_snapshot_sha256=before,requests=requests,publication_allowed=False,metrics_allowed=False,stoplists_allowed=False)
    need(doc==dict(intent=expected,unknown_until_reconciled=True) and sha(r.enc(expected))==r.pin(intent_pin))
    need(set(result)=={"outcome","after_snapshot_sha256","history","candidate_sha256","publication_allowed","held","reserved"} and result["publication_allowed"] is False
      and result["reserved"] is False and r.pin(result["after_snapshot_sha256"]))
    rows=result["history"];exact_rows(r,rows,len(rows));old={x["request"]:x for x in prior};found={x["request"]:x for x in rows};n=len(rows)-len(prior)
    need(1<=n<=4 and all(found.get(k)==v for k,v in old.items()) and set(found)-set(old)=={x["request"] for x in requests[:n]})
    for x in requests[:n]:need(found[x["request"]]["method"]==x["method"] and found[x["request"]]["lane"]=="sales")
    if result["outcome"]=="SUCCESS":
        need(n==4 and result["held"] is False and all(found[x["request"]]["state"]=="complete" and found[x["request"]]["limited_recorded"] is False for x in requests))
        need(candidate is not None and r.pin(result["candidate_sha256"])==sha(r.enc(candidate))
             and set(candidate)=={"format","policy_sha256","intent_sha256","account","revision","dates","days","coverage","publication_allowed","metrics_qualified"}
             and candidate["format"]=="CORE_STANDING_REVENUE_PRIVATE_V1_NOT_PUBLISHABLE" and candidate["policy_sha256"]==policy_pin
             and candidate["intent_sha256"]==intent_pin and candidate["account"]==policy["account"] and candidate["revision"]==policy["revision"]
             and candidate["publication_allowed"] is candidate["metrics_qualified"] is False)
        r.validate_network_days(candidate["days"],candidate["dates"],candidate["coverage"],policy["cards"])
    else:need(candidate is None and result["candidate_sha256"] is None)
    return rows,result["after_snapshot_sha256"],n
def project(r,doc,cards,observed,t):
    need(observed.utcoffset()==timedelta(0) and observed<=t and t-observed<=timedelta(minutes=10) and observed.astimezone(MSK).date()==t.astimezone(MSK).date())
    dt=observed.astimezone(MSK).date();dates=[(dt-timedelta(days=1)).isoformat(),dt.isoformat()]
    need(doc["dates"]==dates and len(cards)==14)
    present=r.validate_network_days(doc["days"],dates,doc["coverage"],cards)
    names={c["key"]:c["name"] for c in cards};out=[]
    for day in dates:
        points=[]
        for key in sorted(names):
            state=doc["coverage"][key][day];amount=None
            if state=="PRESENT":
                rows=doc["days"][key][day]["rows"]
                if day==dates[1]:need(all(row["hour"]<=observed.astimezone(MSK).hour for row in rows))
                amount=format(sum((Decimal(row["amount"]) for row in rows),Decimal(0)),".2f")
                need(re.fullmatch(r"-?[0-9]{1,20}\.[0-9]{2}",amount))
            points.append(dict(key=key,coverage=state,turnover=amount))
        out.append(dict(day=day,points=points))
    return dict(observed_at=observed.isoformat(),names=names,days=out),present
def qualify(r,root,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin,t):
    directory(root/EVIDENCE,0,0o700);p=root/EVIDENCE;state=p/"state";directory(state,UID,0o700)
    need(set(x.name for x in p.iterdir())=={"intent.json","release-result.json","reheld-result.json","closed.json","runtime-policy.json","provider-ca.pem","relay.log","worker.log","state"})
    scope,_=root_doc(r,Path(scope_file),scope_pin,modes=(0o400,0o600));it,_=root_doc(r,p/"intent.json",intent_pin)
    cl,_=root_doc(r,p/"closed.json",closed_pin);held,_=root_doc(r,p/"reheld-result.json",reheld_pin)
    policy,_=root_doc(r,p/"runtime-policy.json",policy_pin,UID)
    relraw,_=read(p/"release-result.json");release=r.decode(relraw)
    need(scope["action"]=="CORE_HELD20_STANDING_SCOPE_V3" and scope["max_batches"]==2 and scope["max_calls"]==8 and scope["no_publication"] is scope["no_metrics"] is scope["no_stoplists"] is scope["no_retry"] is True
      and it["action"]=="HELD20_STANDING_TWO_BATCHES_NO_REPLAY" and it["scope_sha256"]==scope_pin and it["policy_sha256"]==policy_pin and it["publication_allowed"] is False
      and it["prior_success_sha256"]==scope["prior_success_proof"]["previous_sha256"] and it["before_snapshot_sha256"]==scope["prior_success_proof"]["held_snapshot_sha256"]
      and it["released_snapshot_sha256"]==release["snapshot"]==policy["released_snapshot_sha256"] and release["held"] is False
      and policy["scope_sha256"]==scope_pin and policy["mode"]=="CORE_STANDING_BOUNDED_REVENUE_READ_ONLY" and policy["max_batches"]==2 and policy["max_calls_per_batch"]==4
      and policy["exact_paths"]==list(r.FOUR) and policy["limits"]==list(r.LIMITS) and policy["no_publication"] is policy["no_metrics"] is policy["no_stoplists"] is True
      and all(policy[k]==scope[k] for k in ("account","revision","owner_reference","cards","checked_at","expires_at","network_index_sha256","reconciliation_index_sha256"))
      and policy["prior_rows"]==scope["prior_success_proof"]["prior_rows"] and release["attempts"]==stripped(policy["prior_rows"])
      and cl["held"] is cl["ledger_stopped"] is True and cl["publication_allowed"] is False and cl["worker_exit"] in (None,0)
      and held["held"] is True and held["reserved"] is False)
    start=r.utc(policy["checked_at"]);expiry=r.utc(policy["expires_at"]);need(start<expiry<=start+timedelta(hours=2))
    prior=exact_rows(r,policy["prior_rows"],20);before=policy["released_snapshot_sha256"]
    ints=list(state.glob("*.intent"));results=list(state.glob("*.result"));need(1<=len(ints)==len(results)<=2 and {f.stem for f in ints}=={f.stem for f in results})
    entries=[];candnames=set();count=0;selected=None
    for f in ints:
        raw,tm=read(f,UID,(0o600,));obj=r.decode(raw);entries.append((obj["intent"]["batch"],f,obj,tm))
    entries.sort(key=lambda x:x[0]);need([x[0] for x in entries]==list(range(len(entries))))
    proof_rows=[]
    for batch,f,obj,tm in entries:
        file=state/(f.stem+".result");raw,rt=read(file,UID,(0o600,));res=r.decode(raw)
        need(start<=tm<=rt<=expiry and rt<=t)
        cand=None;observed=None
        if res["outcome"]=="SUCCESS":
            pin=r.pin(res["candidate_sha256"]);cp=state/(pin+".candidate");cr,observed=read(cp,UID,(0o600,),8000000)
            need(sha(cr)==pin and tm<=observed<=rt)
            cand=r.decode(cr);candnames.add(cp.name)
        rows,snap,n=cycle(r,policy_pin,policy,prior,before,batch,obj,f.stem,res,cand);count+=n
        proof_rows.append(dict(batch=batch,intent_sha256=f.stem,result_sha256=sha(raw),outcome=res["outcome"],new_attempts=n,candidate_sha256=res["candidate_sha256"]))
        prior=rows;before=snap
        if cand is not None:selected=(cand,observed,res["candidate_sha256"])
        else:need(batch==entries[-1][0])
    need(held["attempts"]==stripped(prior) and len(prior)==20+count and 4<=count<=8 and selected is not None)
    need({x.name for x in state.iterdir()}<={x.name for x in ints+results}|candnames|{"owner.lock","standing-stop.receipt"})
    if (state/"standing-stop.receipt").exists():
        raw,_=read(state/"standing-stop.receipt",UID,(0o600,));need(r.decode(raw)==dict(after_snapshot_sha256=held["snapshot"],held=True,publication_allowed=False))
    logs,_=read(p/"relay.log",limit=65536);lines=logs.decode("ascii").splitlines()
    need([x for x in lines if x.startswith("CORE_STANDING_PRIVATE_STREAM_COMPLETE ")]==["CORE_STANDING_PRIVATE_STREAM_COMPLETE "+str(i) for i in range(1,count+1)])
    cand,observed,candidate_pin=selected;data,present=project(r,cand,policy["cards"],observed,t)
    proof=dict(version=1,action="CORE_CLOSED_STANDING_FRESH_REVENUE_PREVIEW_ONLY",scope_sha256=scope_pin,root_intent_sha256=intent_pin,policy_sha256=policy_pin,closed_sha256=closed_pin,reheld_sha256=reheld_pin,release_sha256=sha(relraw),relay_sha256=sha(logs),candidate_sha256=candidate_pin,
      recorded_cycles=proof_rows,attempts_total=len(prior),present_point_days=present,unknown_point_days=28-present,observed_at=data["observed_at"],dates=cand["dates"],projection_sha256=sha(r.enc(data)),publication_allowed=False,metrics_qualified=False)
    return proof,data
def put(path,raw,mode=0o400,gid=0):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:os.fchown(w.fileno(),0,gid);os.fchmod(w.fileno(),mode);w.write(raw);w.flush();os.fsync(w.fileno())
    return sha(raw)
def sync(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def main(mode,release,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin,*args):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and len(Path("/proc/swaps").read_text().splitlines())==1)
    r=source(release);root=ROOT;need(root.resolve()==root and root.is_mount())
    proof,data=qualify(r,root,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin,now());proof_raw=r.enc(proof);pp=sha(proof_raw)
    if mode=="--review":
        need(len(args)==1);out=Path(args[0]);need(out.parent==Path("/dev/shm"));need(put(out,proof_raw)==pp)
        print("CORE_FRESH_REVENUE_PREVIEW_REVIEW_OFF",pp,proof["candidate_sha256"],proof["present_point_days"],proof["unknown_point_days"],proof["observed_at"])
        return
    need(mode=="--stage" and len(args)==3)
    review_file,review_pin,approval_ref=args;review,_=root_doc(r,Path(review_file),review_pin)
    need(review==proof and review_pin==pp and re.fullmatch("[A-Za-z0-9_:-]{10,160}",approval_ref))
    dst=root/TARGET;ev=root/PROOF;need(not dst.exists() and not ev.exists())
    ev.mkdir(mode=0o700);sync(root)
    transfer=dict(version=1,action="CORE_FRESH_REVENUE_MINIMIZED_PRIVATE_PREVIEW_STAGED_NO_PUBLICATION",source_review_sha256=pp,scope_sha256=scope_pin,candidate_sha256=proof["candidate_sha256"],projection_sha256=proof["projection_sha256"],owner_approval_reference=approval_ref,publication_allowed=False,metrics_qualified=False)
    tp=put(ev/"transfer-receipt.json",r.enc(transfer));put(ev/"source-review.json",proof_raw);sync(ev)
    preview=dict(format="WOKKER_SALES_PRIVATE_REVENUE_VIEW_V1",source_index_sha256=pp,source_candidate_sha256=proof["candidate_sha256"],source_scope_sha256=scope_pin,transfer_receipt_sha256=tp,projection_sha256=proof["projection_sha256"],**data,
        metrics_qualified=False,publication_allowed=False,last_good_write_allowed=False,scope="PRIVATE_REVENUE_PREVIEW_ONLY")
    dst.mkdir(mode=0o700);os.chown(dst,0,GID)
    pv=put(dst/"preview.json",r.enc(preview),0o440,GID);sync(dst)
    put(ev/"stage-result.json",r.enc(dict(preview_sha256=pv,transfer_receipt_sha256=tp,source_review_sha256=pp,publication_allowed=False)));sync(ev)
    os.chmod(dst,0o750);sync(root)
    print("CORE_FRESH_REVENUE_PRIVATE_PREVIEW_STAGED_OFF_NO_PUBLICATION",pv,tp,pp)
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_FRESH_REVENUE_MATERIALIZER_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:main(*sys.argv[1:])
        except BaseException:print("CORE_FRESH_REVENUE_MATERIALIZER_HOLD_NO_PUBLICATION",flush=True);raise SystemExit(78) from None
