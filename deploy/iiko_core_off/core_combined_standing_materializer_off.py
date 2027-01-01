"""Materialize closed authenticated combined Sales metric receipt to root-only normalized source.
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
EVIDENCE="iiko-core-held38-combined-standing-evidence"
TARGET="sales-core-combined-metrics-standing-v1"
PROOF="sales-core-combined-metrics-standing-v1"
UID=10011
GID=19002
MSK=ZoneInfo("Europe/Moscow")
CLOCK_SLACK=timedelta(seconds=1)
def observed_near_file(value,started,finished):
    need(started-CLOCK_SLACK<=value<=finished+CLOCK_SLACK)
    return value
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
PATH_STAGES=("AUTH","TREE","METADATA","PAYMENT_NET_CHECKS","AUTH_REFRESH","INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT")
def cycle(r,policy_pin,policy,prior,before,batch,doc,intent_pin,result,candidate):
    need(type(batch)is int and 0<=batch<policy["max_generations"]<=5)
    paths=[*r.FOUR,r.FOUR[0],r.FOUR[-1]];ident=sha(r.enc([policy_pin,before,batch,"COMBINED_METRICS_AUTH_REFRESH"]))
    requests=[dict(ordinal=i,stage=PATH_STAGES[i],method=x,request=str(uuid5(NAMESPACE_URL,"CORE-metrics-refresh:"+ident+":"+str(i)+":"+x))) for i,x in enumerate(paths)]
    expected=dict(policy_sha256=policy_pin,batch=batch,before_snapshot_sha256=before,requests=requests,publication_allowed=False,metrics_qualified=False,no_retry=True)
    need(doc==dict(intent=expected,unknown_until_reconciled=True) and sha(r.enc(expected))==r.pin(intent_pin))
    need(set(result)=={"outcome","after_snapshot_sha256","history","candidate_sha256","payment_partial_sha256","publication_allowed","metrics_qualified","held","reserved","failure_method","http_status"}
      and result["publication_allowed"] is result["metrics_qualified"] is result["reserved"] is False and r.pin(result["after_snapshot_sha256"]))
    rows=result["history"];exact_rows(r,rows,len(rows));old={x["request"]:x for x in prior};found={x["request"]:x for x in rows};n=len(rows)-len(prior)
    need(1<=n<=6 and all(found.get(k)==v for k,v in old.items()) and set(found)-set(old)=={x["request"] for x in requests[:n]})
    for x in requests[:n]:need(found[x["request"]]["method"]==x["method"] and found[x["request"]]["lane"]=="sales")
    need(all(found[x["request"]]["state"]=="complete" and found[x["request"]]["limited_recorded"] is False for x in requests[:n-1]))
    if result["outcome"]=="SUCCESS":
        need(n==6 and result["held"] is False and result["failure_method"] is result["http_status"] is None
             and all(found[x["request"]]["state"]=="complete" and found[x["request"]]["limited_recorded"] is False for x in requests))
        need(candidate is not None and r.pin(result["candidate_sha256"])==sha(r.enc(candidate))
             and set(candidate)==set("format dates days coverage present_point_days unknown_point_days hourly_matched_point_days payment_matched_point_days payment_partial_point_days field_selection metrics_qualified publication_allowed organization_mapping_qualified all_present_metrics_matched policy_sha256 intent_sha256 account revision observed_at".split())
             and candidate["format"]=="CORE_GROUPED_COMBINED_SALES_METRICS_PRIVATE_V1_NOT_PUBLISHABLE" and candidate["policy_sha256"]==policy_pin
             and candidate["intent_sha256"]==intent_pin and candidate["account"]==policy["account"] and candidate["revision"]==policy["revision"]
             and candidate["publication_allowed"] is candidate["metrics_qualified"] is candidate["organization_mapping_qualified"] is False)
    else:need(candidate is None and result["candidate_sha256"] is None)
    return rows,result["after_snapshot_sha256"],n
def check_partial(r,d,p,cards,started,completed):
    need(set(p)==set("format dates days coverage present_point_days unknown_point_days field_selection metrics_qualified publication_allowed policy_sha256 intent_sha256 account revision observed_at".split())
      and p["format"]=="CORE_COMBINED_PAYMENT_REVENUE_PARTIAL_PRIVATE_V1_NOT_PUBLISHABLE"
      and p["metrics_qualified"] is p["publication_allowed"] is False
      and all(p[k]==d[k] for k in ("dates","field_selection","policy_sha256","intent_sha256","account","revision","present_point_days","unknown_point_days"))
      and started-CLOCK_SLACK<=r.utc(p["observed_at"])<=r.utc(d["observed_at"])
      and r.utc(p["observed_at"])<=completed+CLOCK_SLACK<=r.utc(d["observed_at"])+CLOCK_SLACK)
    rev={};coverage={}
    for c in cards:
        key=c["key"];coverage[key]={}
        for day in d["dates"]:
            coverage[key][day]=d["coverage"][key][day]["revenue"]
            if coverage[key][day]=="PRESENT":
                rows=[dict(x,hour_checks=None,hour_discount=None,payment_checks=None) for x in d["days"][key][day]["rows"]]
                rev.setdefault(key,{})[day]=dict(rows=rows,content_sha256=r.sha(r.enc(rows)))
    need(p["days"]==rev and p["coverage"]==coverage and r.validate_network_days(rev,p["dates"],coverage,cards)==p["present_point_days"])
def project(r,d,cards,started,completed,t):
    """Preserve old exact row contribution semantics and explicit per-day coverage.
    The payment report is taken before the independent-hour report. The source
    interval labels this fact; no claim both calls were simultaneous.
    """
    observed=r.utc(d["observed_at"]);need(started<=observed<=completed<=t)
    # File-only archival never mislabels an older successful source as live.
    # Reader/publication authority checks its original completion timestamp.
    dt=observed.astimezone(MSK).date();dates=[(dt-timedelta(days=1)).isoformat(),dt.isoformat()]
    need(d["dates"]==dates and len(cards)==14)
    names={x["key"]:x["name"] for x in cards};need(len(names)==14 and set(d["coverage"])==set(names))
    for c in cards:r.mapping_digest(c)
    f=d["field_selection"]
    need(set(f)=={"net","checks","discount","hour","payment","scope_mode"} and f["net"]=="DishDiscountSumInt"
      and f["scope_mode"] in ("DEPARTMENT_ID_EXACT","EXACT_NAME_AND_CODE_ECHO","EXACT_UNIQUE_NAME_ECHO")
      and all(type(f[k])is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,80}",f[k]) for k in ("net","checks","discount","hour","payment"))
      and len({f[k] for k in ("net","checks","discount","hour","payment")})==5)
    rev={};coverage={};final=[];present=hm=pc=part=0
    for key in sorted(names):
        need(set(d["coverage"][key])==set(dates));coverage[key]={}
        for day in dates:
            status=d["coverage"][key][day];need(set(status)=={"revenue","hourly_checks_discount","payment_checks"})
            rv,hs,cs=(status[k] for k in ("revenue","hourly_checks_discount","payment_checks"))
            val=d["days"].get(key,{}).get(day)
            if rv=="UNKNOWN_NO_ROWS":
                need(val is None and hs==cs=="UNKNOWN_NO_BASELINE")
                final.append(dict(restaurant_key=key,business_day=day,coverage=status,rows=None));coverage[key][day]="UNKNOWN_NO_ROWS";continue
            need(rv=="PRESENT" and type(val)is dict and set(val)=={"rows","content_sha256"} and r.sha(r.enc(val["rows"]))==r.pin(val["content_sha256"]))
            rows=val["rows"];stripped=[dict(x,hour_checks=None,hour_discount=None,payment_checks=None) for x in rows]
            revenue=dict(rows=stripped,content_sha256=r.sha(r.enc(stripped)));r.normalized_day(revenue);rev.setdefault(key,{})[day]=revenue;coverage[key][day]="PRESENT";present+=1
            if day==dates[1]:need(all(x["hour"]<=observed.astimezone(MSK).hour for x in rows))
            grouped={}
            for x in rows:grouped.setdefault(x["hour"],[]).append(x)
            hgood=hs=="MATCHED_INDEPENDENT_HOURS";need(hgood or hs=="UNKNOWN_HOUR_REVENUE_MISMATCH_OR_MISSING")
            if hgood:
                hm+=1
                for xs in grouped.values():
                    for i,x in enumerate(xs):
                        need(type(x["hour_checks"])is int and 0<=x["hour_checks"]<=2147483647 and type(x["hour_discount"])is str and re.fullmatch(r"-?[0-9]{1,15}\.[0-9]{2}",x["hour_discount"]))
                        if i:need(x["hour_checks"]==0 and Decimal(x["hour_discount"])==0)
            else:need(all(x["hour_checks"] is x["hour_discount"] is x["payment_checks"] is None for x in rows) and cs=="UNKNOWN_NO_BASELINE")
            verified=0
            if hgood:
                for xs in grouped.values():
                    vals=[x["payment_checks"] for x in xs];all_none=all(v is None for v in vals)
                    if not all_none:
                        need(all(type(v)is int and 0<=v<=2147483647 for v in vals))
                        need(sum(vals)==sum(x["hour_checks"] for x in xs));verified+=1
                if cs=="MATCHED_ALL_PAYMENT_ROWS":need(verified==len(grouped));pc+=1
                elif cs=="PARTIAL_VERIFIED_HOURS":need(0<verified<len(grouped));part+=1
                else:need(cs=="UNKNOWN_PAYMENT_OR_CHECK_MISMATCH" and verified==0)
            final.append(dict(restaurant_key=key,business_day=day,coverage=status,
               rows=[dict(sale_date=day,opening_hour=x["hour"],payment_method=x["payment"],total_amount=x["amount"],
                    iiko_hour_checks_contribution=x["hour_checks"],iiko_hour_discount_contribution=x["hour_discount"],iiko_verified_payment_checks=x["payment_checks"]) for x in rows]))
    need(set(d["days"])==set(rev) and all(set(d["days"][k])==set(rev[k]) for k in rev))
    need(r.validate_network_days(rev,dates,coverage,cards)==present)
    need((d["present_point_days"],d["unknown_point_days"],d["hourly_matched_point_days"],d["payment_matched_point_days"],d["payment_partial_point_days"])==(present,28-present,hm,pc,part)
      and d["all_present_metrics_matched"] is (hm==pc==present))
    return dict(format="WOKKER_SALES_CORE_NORMALIZED_METRIC_SOURCE_V1_PRIVATE_OFF",dates=dates,names=names,points=final,
        revenue_observed_not_before=started.isoformat(),metric_completion_observed_at=observed.isoformat(),completion_receipt_time=completed.isoformat(),
        field_selection=f,present_point_days=present,unknown_point_days=28-present,hourly_matched_point_days=hm,payment_matched_point_days=pc,payment_partial_point_days=part,
        all_present_metrics_matched=hm==pc==present,all_network_metrics_complete=hm==pc==28,
        metrics_qualified=False,publication_allowed=False,last_good_write_allowed=False,channel_mapping_qualified=False)
HELD38_ACTION="CORE_HELD38_EXACT_REVIEW_NO_PROVIDER_NO_DATABASE"
def qualify(r,root,held38_file,held38_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin,t):
    directory(root/EVIDENCE,0,0o700);p=root/EVIDENCE;state=p/"state";directory(state,UID,0o700)
    need(set(x.name for x in p.iterdir())=={"intent.json","release-result.json","reheld-result.json","closed.json","combined-standing-policy.json","provider-ca.pem","relay.log","worker.log","state"})
    d38,_=root_doc(r,Path(held38_file),held38_pin);scope,_=root_doc(r,Path(scope_file),scope_pin,modes=(0o400,0o600));it,_=root_doc(r,p/"intent.json",intent_pin)
    cl,closed_time=root_doc(r,p/"closed.json",closed_pin);held,_=root_doc(r,p/"reheld-result.json",reheld_pin)
    policy,_=root_doc(r,p/"combined-standing-policy.json",policy_pin,UID);relraw,_=read(p/"release-result.json");release=r.decode(relraw)
    need(d38["action"]==HELD38_ACTION and d38["provider_allowed"] is d38["publication_allowed"] is False
      and scope["action"]=="CORE_HELD38_COMBINED_STANDING_SCOPE_V6" and scope["max_generations"]==5 and scope["max_calls"]==30
      and scope["no_publication"] is scope["no_stoplists"] is scope["no_retry"] is True and scope["held38_review_sha256"]==held38_pin
      and it["action"]=="HELD38_COMBINED_STANDING_FIVE_GENERATIONS_NO_REPLAY" and it["held38_proof_sha256"]==held38_pin and it["scope_sha256"]==scope_pin and it["policy_sha256"]==policy_pin and it["publication_allowed"] is False
      and it["review_sha256"]==held38_pin
      and it["before_snapshot_sha256"]==d38["held_snapshot_sha256"]==scope["prior_held38_snapshot_sha256"]
      and it["released_snapshot_sha256"]==release["snapshot"]==policy["released_snapshot_sha256"] and release["held"] is False
      and policy["scope_sha256"]==scope_pin and policy["mode"]=="CORE_COMBINED_METRICS_STANDING_REFRESH_READ_ONLY" and policy["held38_proof_sha256"]==held38_pin
      and policy["max_generations"]==5 and policy["max_calls_per_generation"]==6 and policy["exact_paths"]==[*r.FOUR,r.FOUR[0],r.FOUR[-1]]
      and policy["exact_stages"]==list(PATH_STAGES) and policy["limits"]==list(r.LIMITS) and policy["no_publication"] is policy["no_retry"] is policy["no_stoplists"] is True
      and all(policy[k]==scope[k] for k in ("account","revision","owner_reference","cards","checked_at","expires_at","portal_profile_sha256"))
      and policy["prior_rows"]==d38["prior_rows"] and release["attempts"]==stripped(policy["prior_rows"])
      and all(policy[k]==d38[k] for k in ("account","revision","cards","anchor","credential_fingerprint","company_fingerprint","binding_sha256","database_oid"))
      and cl["held"] is cl["ledger_stopped"] is True and cl["publication_allowed"] is False and cl["worker_exit"] in (None,0)
      and held["held"] is True and held["reserved"] is False)
    start=r.utc(policy["checked_at"]);expiry=r.utc(policy["expires_at"]);need(start<expiry<=start+timedelta(hours=2))
    prior=exact_rows(r,policy["prior_rows"],38);before=policy["released_snapshot_sha256"]
    ints=list(state.glob("*.intent"));results=list(state.glob("*.result"));need(1<=len(ints)==len(results)<=5 and {f.stem for f in ints}=={f.stem for f in results})
    entries=[];candnames=set();count=0;selected=[]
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
            cand=r.decode(cr);obs=observed_near_file(r.utc(cand["observed_at"]),tm,observed);need(start<=obs<=expiry and obs<=rt+CLOCK_SLACK);candnames.add(cp.name)
            pp=r.pin(res["payment_partial_sha256"]);pf=state/(pp+".payment-partial");pr,pt=read(pf,UID,(0o600,),8000000)
            need(sha(pr)==pp and tm<=pt<=observed);partial=r.decode(pr);check_partial(r,cand,partial,policy["cards"],tm,pt);candnames.add(pf.name)
        rows,snap,n=cycle(r,policy_pin,policy,prior,before,batch,obj,f.stem,res,cand);count+=n
        proof_rows.append(dict(batch=batch,intent_sha256=f.stem,result_sha256=sha(raw),outcome=res["outcome"],new_attempts=n,candidate_sha256=res["candidate_sha256"],payment_partial_sha256=res["payment_partial_sha256"]))
        prior=rows;before=snap
        if cand is not None:
            need(rt<=closed_time<=t and r.utc(cand["observed_at"])<=rt+CLOCK_SLACK)
            # Worker result file mtime can lag internal observation very slightly.
            # A bounded max uses genuine internal observation, not invented fresh time.
            selected.append((batch,cand,tm,max(rt,r.utc(cand["observed_at"])),res["candidate_sha256"],len(prior)))
        else:
            need(batch==entries[-1][0]);pp=res["payment_partial_sha256"]
            if pp is not None:
                pp=r.pin(pp);pf=state/(pp+".payment-partial");pr,pt=read(pf,UID,(0o600,),8000000);need(sha(pr)==pp and tm<=pt<=rt);candnames.add(pf.name)
    need(held["attempts"]==stripped(prior) and len(prior)==38+count and 6<=count<=30 and bool(selected))
    need({x.name for x in state.iterdir()}<={x.name for x in ints+results}|candnames|{"owner.lock","standing-stop.receipt"})
    need(held["snapshot"]!=before)
    if (state/"standing-stop.receipt").exists():
        raw,_=read(state/"standing-stop.receipt",UID,(0o600,));need(r.decode(raw)==dict(after_snapshot_sha256=held["snapshot"],held=True,publication_allowed=False))
    else:need(cl["worker_exit"] is None and proof_rows[-1]["outcome"]=="SUCCESS")
    logs,_=read(p/"relay.log",limit=65536);lines=logs.decode("ascii").splitlines()
    stream_lines=[x for x in lines if x.startswith("CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE ")]
    stream_n=len(stream_lines);need(stream_lines==["CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE "+str(i) for i in range(1,stream_n+1)]
      and stream_n>=6*len(selected) and (stream_n==count or proof_rows[-1]["outcome"]!="SUCCESS" and stream_n==count-1))
    artifacts=[]
    for batch,cand,started,completed,candidate_pin,attempts_total in selected:
        data=project(r,cand,policy["cards"],started,completed,t)
        proof=dict(version=1,action="CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY",generation_batch=batch,held38_review_sha256=held38_pin,scope_sha256=scope_pin,root_intent_sha256=intent_pin,policy_sha256=policy_pin,closed_sha256=closed_pin,reheld_sha256=reheld_pin,release_sha256=sha(relraw),relay_sha256=sha(logs),candidate_sha256=candidate_pin,
          recorded_cycles=[proof_rows[batch]],attempts_total=attempts_total,final_run_attempts_total=len(prior),present_point_days=data["present_point_days"],unknown_point_days=data["unknown_point_days"],hourly_matched_point_days=data["hourly_matched_point_days"],payment_matched_point_days=data["payment_matched_point_days"],payment_partial_point_days=data["payment_partial_point_days"],
          revenue_observed_not_before=data["revenue_observed_not_before"],metric_completion_observed_at=data["metric_completion_observed_at"],completion_receipt_time=data["completion_receipt_time"],dates=data["dates"],projection_sha256=sha(r.enc(data)),publication_allowed=False,metrics_qualified=False)
        artifacts.append((proof,data))
    index=dict(version=1,action="CORE_CLOSED_COMBINED_STANDING_GENERATIONS_PRIVATE_ONLY",held38_review_sha256=held38_pin,scope_sha256=scope_pin,
       root_intent_sha256=intent_pin,closed_sha256=closed_pin,reheld_sha256=reheld_pin,policy_sha256=policy_pin,final_run_attempts_total=len(prior),
       all_recorded_cycles=proof_rows,successful_generations=[dict(batch=p["generation_batch"],source_review_sha256=sha(r.enc(p)),candidate_sha256=p["candidate_sha256"],projection_sha256=p["projection_sha256"]) for p,d in artifacts],
       publication_allowed=False,metrics_qualified=False)
    return index,artifacts
def put(path,raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
    return sha(raw)
def sync(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def main(mode,release,held38_file,held38_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin,*args):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and len(Path("/proc/swaps").read_text().splitlines())==1)
    r=source(release);root=ROOT;need(root.resolve()==root and root.is_mount())
    index,artifacts=qualify(r,root,held38_file,held38_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin,now());raw=r.enc(index);ip=sha(raw)
    if mode=="--review":
        need(len(args)==1);out=Path(args[0]);need(out.parent==Path("/dev/shm"));need(put(out,raw)==ip)
        print("CORE_COMBINED_STANDING_SOURCE_REVIEW_OFF",ip,len(artifacts),index["final_run_attempts_total"])
        for p,d in artifacts:print("CORE_STANDING_GENERATION_COUNTS",p["generation_batch"],p["candidate_sha256"],p["present_point_days"],p["unknown_point_days"],p["hourly_matched_point_days"],p["payment_matched_point_days"],p["payment_partial_point_days"])
        return
    need(mode=="--stage" and len(args)==3)
    review_file,review_pin,approval_ref=args;review,_=root_doc(r,Path(review_file),review_pin)
    need(review==index and review_pin==ip and re.fullmatch("[A-Za-z0-9_:-]{10,160}",approval_ref))
    dst=root/TARGET;need(not dst.exists());dst.mkdir(mode=0o700);sync(root)
    put(dst/"source-index.json",raw);staged=[]
    for p,d in artifacts:
        g=dst/("generation-"+str(p["generation_batch"]));g.mkdir(mode=0o700);sync(dst)
        pp=put(g/"source-review.json",r.enc(p))
        manifest=dict(version=1,action="CORE_COMBINED_METRIC_NORMALIZED_SOURCE_STAGED_OFF",source_review_sha256=pp,scope_sha256=scope_pin,candidate_sha256=p["candidate_sha256"],projection_sha256=p["projection_sha256"],owner_approval_reference=approval_ref,publication_allowed=False,metrics_qualified=False)
        mp=put(g/"transfer-receipt.json",r.enc(manifest))
        payload=dict(d,source_review_sha256=pp,transfer_receipt_sha256=mp,source_candidate_sha256=p["candidate_sha256"],source_scope_sha256=scope_pin)
        pv=put(g/"combined-metrics.json",r.enc(payload));sp=put(g/"stage-result.json",r.enc(dict(normalized_sha256=pv,transfer_receipt_sha256=mp,source_review_sha256=pp,publication_allowed=False)));sync(g)
        staged.append(dict(batch=p["generation_batch"],normalized_sha256=pv,transfer_receipt_sha256=mp,source_review_sha256=pp,stage_result_sha256=sp))
    put(dst/"stage-index.json",r.enc(dict(source_index_sha256=ip,staged=staged,publication_allowed=False)));sync(dst)
    print("CORE_COMBINED_STANDING_SOURCE_STAGED_OFF_NO_PUBLICATION",len(staged),ip)
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_COMBINED_METRIC_MATERIALIZER_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:main(*sys.argv[1:])
        except BaseException:print("CORE_COMBINED_METRIC_MATERIALIZER_HOLD_NO_PUBLICATION",flush=True);raise SystemExit(78) from None
