"""Read-only review of the closed actual standing 18-row continuation.

No provider, DB execution, credential contents, release or account change.
Produces private exact review + read-only ledger inspection SQL only.
"""
import hashlib,importlib.util,json,os,re,stat,sys
from pathlib import Path
from datetime import datetime,timezone,timedelta
from uuid import uuid5,NAMESPACE_URL
HOST_SHA="99b94b3597aaa36921e6d4f362b37a54fc58cd3e856469e127fa6216210057be" # actual closed #1088 host, not a future replacement
RELEASE_SHA="f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba"
REVIEW_SHA="2e162df3e8fef3d4f3a7b45717759c66562a8c0ac4ab0bfe06f490bd08512f7d"
OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
COEXIST_SHA="0f6a61b3a52b3cdce8036cb4368725ae683a7117c913e533281c79e00a001a06"
UID=10011
def need(x):
    if not x:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(x):need(type(x)is str and re.fullmatch("[a-f0-9]{64}",x));return x
def now():return datetime.now(timezone.utc)
def source(path,digest):
    p=Path(path);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0
        and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==pin(digest))
    return p
def module(path,digest):
    p=source(path,digest);spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def private(p,expected=None,owner=0,mode=0o400,limit=8000000):
    p=Path(p);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==owner and stat.S_IMODE(m.st_mode)==mode
             and m.st_nlink==1 and 0<m.st_size<=limit)
        raw=f.read(limit+1);need(len(raw)==m.st_size)
    if expected is not None:need(sha(raw)==pin(expected))
    return raw
def put(path,raw):
    p=Path(path);need(p.parent==Path("/dev/shm") and p.resolve()==p)
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
    return sha(raw)
def reduced(rows):return sorted(({k:v for k,v in x.items() if k!="request"} for x in rows),key=lambda x:x["digest"])
def check_rows(r,rows,n):
    need(type(rows)is list and len(rows)==n and rows==sorted(rows,key=lambda x:x["request"])
         and len({r.uid(x["request"]) for x in rows})==n and len({pin(x["digest"]) for x in rows})==n)
    for x in rows:need(set(x)=={"digest","request","method","lane","state","limited_recorded"} and x["lane"]=="sales"
       and x["method"] in (*r.FOUR,r.ORG) and x["state"] in ("complete","uncertain") and x["limited_recorded"] is False)
def validate(r,h,commit,held,cards,index_pin,root_intent,policy,policy_pin,release,intent,hash_intent,result,reheld,closed):
    need(root_intent["version"]==1 and root_intent["action"]=="ONE_STANDING_RELEASE_NO_REPLAY"
       and root_intent["publication_allowed"] is False and root_intent["portal_coexistence_sha256"] is None
       and root_intent["network_index_sha256"]==index_pin and root_intent["policy_sha256"]==policy_pin
       and root_intent["before_snapshot_sha256"]==held["snapshot"] and root_intent["released_snapshot_sha256"]==release["snapshot"])
    need(policy["version"]==1 and policy["mode"]=="CORE_STANDING_BOUNDED_REVENUE_READ_ONLY"
         and policy["network_index_sha256"]==index_pin and policy["scope_sha256"]==root_intent["scope_sha256"]
         and policy["account"]==commit["account"] and policy["revision"]==commit["new_revision"]
         and all(policy[k]==commit[k] for k in ("credential_fingerprint","company_fingerprint","binding_sha256"))
         and policy["database_oid"]==commit["database_oid"] and policy["cards"]==cards and policy["anchor"] in cards
         and policy["released_snapshot_sha256"]==release["snapshot"] and policy["limits"]==list(r.LIMITS)
         and policy["exact_paths"]==list(r.FOUR) and policy["max_calls_per_batch"]==4 and policy["network_target_seconds"]==180
         and all(policy[k] is True for k in ("owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted","roster_frozen","no_publication","no_metrics","no_stoplists","no_extra_history")))
    prior=policy["prior_rows"];check_rows(r,prior,16)
    need(reduced(prior)==held["attempts"]==release["attempts"] and set(release)=={"snapshot","held","attempts"}
         and release["held"] is False and release["snapshot"]!=held["snapshot"])
    seed=dict(same=True,held=True,reserved=False,account=commit["account"],revision=commit["new_revision"],snapshot=held["snapshot"],attempts=prior)
    sql=h.release_review_sql(r,commit,seed)
    need(sql.endswith("ROLLBACK;\n") and sha((sql[:-len("ROLLBACK;\n")]+"COMMIT;\n").encode())==root_intent["sql_sha256"])
    want=sha(r.enc([policy_pin,release["snapshot"],0]))
    requests=[dict(method=x,request=str(uuid5(NAMESPACE_URL,"CORE-standing:"+want+":"+x))) for x in r.FOUR]
    doc=dict(policy_sha256=policy_pin,batch=0,before_snapshot_sha256=release["snapshot"],requests=requests,
        publication_allowed=False,metrics_allowed=False,stoplists_allowed=False)
    need(intent==dict(intent=doc,unknown_until_reconciled=True) and sha(r.enc(doc))==hash_intent)
    need(set(result)=={"outcome","after_snapshot_sha256","history","candidate_sha256","publication_allowed","held","reserved"}
         and result["outcome"]=="KNOWN_5XX" and result["candidate_sha256"] is None
         and result["publication_allowed"] is result["held"] is result["reserved"] is False)
    rows=result["history"];check_rows(r,rows,18);old={x["request"]:x for x in prior};found={x["request"]:x for x in rows}
    need(all(found.get(k)==v for k,v in old.items()) and set(found)-set(old)=={x["request"] for x in requests[:2]})
    for x in requests[:2]:need(found[x["request"]]["method"]==x["method"] and found[x["request"]]["state"]=="complete")
    need(set(reheld)=={"snapshot","attempts","held","reserved"} and reheld["held"] is True and reheld["reserved"] is False
         and reheld["attempts"]==reduced(rows) and pin(reheld["snapshot"])!=pin(result["after_snapshot_sha256"]))
    need(set(closed)=={"version","held","ledger_stopped","worker_exit","publication_allowed"} and closed["version"]==1
         and closed["held"] is closed["ledger_stopped"] is True and closed["publication_allowed"] is False)
    return rows

def inspect_sql(r,commit,reheld,rows):
    check_rows(r,rows,18);snap=pin(reheld["snapshot"]);hashes=sorted(pin(x["digest"]) for x in rows)
    arr=",".join("'"+x+"'" for x in hashes)
    return r.header().replace("BEGIN;","BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;",1)+f"""SELECT jsonb_build_object(
 'same',({r.identity(commit,True)}) AND current_setting('transaction_read_only')='on' AND ({r.SNAPSHOT})='{snap}'
 AND (SELECT count(*)=18 FROM wokker_iiko_admission.attempt)
 AND (SELECT array_agg(encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') ORDER BY encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex')) FROM wokker_iiko_admission.attempt t)=ARRAY[{arr}],
 'snapshot',{r.SNAPSHOT},'attempts',(SELECT count(*) FROM wokker_iiko_admission.attempt),
 'held',(SELECT held FROM wokker_iiko_admission.account),'reserved',(SELECT owner IS NOT NULL OR request IS NOT NULL OR lease_until IS NOT NULL FROM wokker_iiko_admission.account),
 'observed_at_utc',(SELECT observed_at::text FROM wokker_iiko_admission.account),
 'account_not_before_utc',(SELECT not_before::text FROM wokker_iiko_admission.account),
 'bucket_times',(SELECT jsonb_agg(jsonb_build_object('bucket',bucket,'not_before_utc',not_before::text) ORDER BY bucket) FROM wokker_iiko_admission.method));
ROLLBACK;
"""

def review(host,release_module,review_module,operator,refresh,cfg,cfg_pin,src,luks,network_index_pin,standing_intent_pin,reheld_pin,closed_pin,coexist,output,portal_id="-",portal_image="-",portal_name="-"):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    h=module(host,HOST_SHA);r=module(release_module,RELEASE_SHA);b=module(review_module,REVIEW_SHA)
    op=module(operator,OP_SHA);rr=op.module(refresh,op.REFRESH_SHA);c=rr.config(cfg,pin(cfg_pin));src=op.sources(src)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"]);root=Path(c["vault"]);fd=v.vault_fd(root,luks)
    try:
        # Exact previous #1050 chain; credential file path is returned only,
        # no credential content opened.
        ix,commit,_cred,held,cards=h.network_chain(r,b,root,pin(network_index_pin))
        q=b.folder(root/"iiko-core-standing-revenue-evidence",root)
        ir=private(q/"intent.json",standing_intent_pin);root_intent=r.decode(ir)
        pr=private(q/"runtime-policy.json",root_intent["policy_sha256"],UID,0o400,16384);policy=r.decode(pr)
        lr=private(q/"release-result.json");release=r.decode(lr)
        rr0=private(q/"reheld-result.json",reheld_pin);reheld=r.decode(rr0)
        cr=private(q/"closed.json",closed_pin);closed=r.decode(cr)
        st=q/"state";m=st.lstat();need(stat.S_ISDIR(m.st_mode) and m.st_uid==UID and stat.S_IMODE(m.st_mode)==0o700 and st.resolve()==st)
        files=list(st.iterdir());ints=[p for p in files if p.suffix==".intent"];res=[p for p in files if p.suffix==".result"]
        need(len(ints)==len(res)==1 and ints[0].stem==res[0].stem and {p.name for p in files}<={"owner.lock",ints[0].name,res[0].name,"standing-stop.receipt"})
        ir0=private(ints[0],owner=UID,mode=0o600);res0=private(res[0],owner=UID,mode=0o600)
        intent=r.decode(ir0);result=r.decode(res0)
        rows=validate(r,h,commit,held,cards,network_index_pin,root_intent,policy,sha(pr),release,intent,ints[0].stem,result,reheld,closed)
        if (st/"standing-stop.receipt").exists():
            stop=r.decode(private(st/"standing-stop.receipt",owner=UID,mode=0o600))
            need(stop["held"] is True and stop["publication_allowed"] is False and stop["after_snapshot_sha256"]==reheld["snapshot"])
        relay=private(q/"relay.log").decode().splitlines()
        need([x for x in relay if x.startswith("CORE_STANDING_PRIVATE_STREAM_COMPLETE ")]==[
           "CORE_STANDING_PRIVATE_STREAM_COMPLETE 1","CORE_STANDING_PRIVATE_STREAM_COMPLETE 2"])
        worker=private(q/"worker.log").decode().splitlines()
        need("WAIT_NEW_GENERATION_NO_REPLAY" in worker and "PRIVATE_REVENUE_STAGED" not in worker)
        co=module(coexist,COEXIST_SHA);allowed={}
        if portal_id!="-":
            need(portal_name==co.EMPLOYEE_NAME)
            rec=co.actual(root,c["work"],portal_id,portal_image,portal_name);allowed={portal_id:rec}
        else:need(portal_image==portal_name=="-")
        guard=co.Guard(root,allowed);guard(lambda *a:co.dock(c["work"],*a))
        # This current local profile is not a fresh remote caller fence.
        sql=inspect_sql(r,commit,reheld,rows).encode();out=Path(output);sqlpath=out.with_name(out.name+".inspect.sql")
        need(not out.exists() and not sqlpath.exists())
        sqlpin=put(sqlpath,sql)
        doc=dict(version=1,action="CORE_HELD18_CONTINUATION_REVIEW_ONLY_NO_PROVIDER",checked_at=now().isoformat(),
           account=commit["account"],revision=commit["new_revision"],credential_fingerprint=commit["credential_fingerprint"],
           company_fingerprint=commit["company_fingerprint"],binding_sha256=commit["binding_sha256"],database_oid=commit["database_oid"],
           network_index_sha256=network_index_pin,standing_intent_sha256=standing_intent_pin,standing_policy_sha256=sha(pr),
           standing_release_sha256=sha(lr),standing_result_sha256=sha(res0),standing_batch_intent_sha256=sha(ir0),
           standing_reheld_sha256=reheld_pin,standing_closed_sha256=closed_pin,held_snapshot_sha256=reheld["snapshot"],
           prior_rows=rows,prior_count=16,new_count=2,known_failure="KNOWN_5XX",failure_method=r.FOUR[1],
           candidate_present=False,local_no_provider_profile=allowed,remote_fence_current=False,
           cooldown_exact_verified=False,inspect_sql_sha256=sqlpin,prospective_paths=list(r.FOUR[:2]),
           provider_allowed=False,release_allowed=False,publication_allowed=False)
        outpin=put(out,r.enc(doc))
        print("CORE_HELD18_REVIEW_READY_NO_DATABASE_NO_PROVIDER",outpin,sqlpin,flush=True)
    finally:os.close(fd)
if __name__=="__main__":
    os.umask(0o077)
    try:
        if len(sys.argv)==1:print("CORE_HELD18_CONTINUATION_REVIEW_OFF")
        else:need(sys.argv[1]=="--review" and len(sys.argv) in (17,20));review(*sys.argv[2:])
    except BaseException:print("CORE_HELD18_CONTINUATION_REVIEW_HOLD_NO_PROVIDER",flush=True);raise SystemExit(78) from None
