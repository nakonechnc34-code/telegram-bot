"""Exact held18 local ledger inspection. Default OFF. No provider or release."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import hashlib,importlib.util,json,os,re,stat,sys

REVIEW_MODULE_SHA="9e8be69a655947978a0ada06acb90a93f73e60957238a052cfa4948784498655"
RELEASE_SHA="f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba"
OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
COEXIST_SHA="aed991e5f158af44b628ab18806cad36ca2e195d20ee1cc5b883b192518fec46"
TARGET="iiko-core-held18-ledger-inspection-evidence"
def need(x):
    if not x:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(x):need(type(x)is str and re.fullmatch("[a-f0-9]{64}",x));return x
def now():return datetime.now(timezone.utc)
def utc(t):
    x=datetime.fromisoformat(t);need(x.utcoffset()==timedelta(0));return x
def module(path,digest):
    p=Path(path);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0
        and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==pin(digest))
    v=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(v);v.loader.exec_module(m);return m
def private(path,digest):
    p=Path(path);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and stat.S_IMODE(m.st_mode)==0o400
            and m.st_nlink==1 and 0<m.st_size<=1000000)
        raw=f.read(1000001);need(len(raw)==m.st_size and sha(raw)==pin(digest));return raw
def put(path,raw):
    p=Path(path);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
    return sha(raw)
def sync(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def validate_review(r,h,d,sql):
    need(d["version"]==1 and d["action"]=="CORE_HELD18_CONTINUATION_REVIEW_ONLY_NO_PROVIDER"
       and d["prior_count"]==16 and d["new_count"]==2 and d["known_failure"]=="KNOWN_5XX"
       and d["failure_method"]==r.FOUR[1] and d["candidate_present"] is d["remote_fence_current"] is d["cooldown_exact_verified"] is False
       and d["provider_allowed"] is d["release_allowed"] is d["publication_allowed"] is False
       and d["prospective_paths"]==list(r.FOUR[:2]))
    commit=dict(account=d["account"],new_revision=d["revision"],credential_fingerprint=d["credential_fingerprint"],
       database_oid=d["database_oid"])
    h.check_rows(r,d["prior_rows"],18)
    expected=h.inspect_sql(r,commit,dict(snapshot=d["held_snapshot_sha256"]),d["prior_rows"]).encode()
    need(sql==expected and sha(sql)==d["inspect_sql_sha256"] and sql.endswith(b"ROLLBACK;\n") and b"READ ONLY" in sql)
    return commit
def validate_result(d,out):
    need(set(out)=={"same","snapshot","attempts","held","reserved","observed_at_utc","account_not_before_utc","bucket_times"}
       and out["same"] is out["held"] is True and out["reserved"] is False and out["attempts"]==18
       and out["snapshot"]==d["held_snapshot_sha256"])
    buckets=out["bucket_times"];need(type(buckets)is list and tuple(x["bucket"] for x in buckets)==("auth","dictionary","metadata","olap"))
    for v in (out["observed_at_utc"],out["account_not_before_utc"],*(x["not_before_utc"] for x in buckets)):
        if v not in ("-infinity","infinity"):utc(v)
    need(out["observed_at_utc"]=="-infinity" or (out["observed_at_utc"]!="infinity" and utc(out["observed_at_utc"])<=now()))
    return out
def context(review,review_pin,review_module,release_module,operator,refresh,cfg,cfg_pin,src,luks,coexist,portal_id,portal_image,portal_name):
    r=module(release_module,RELEASE_SHA);h=module(review_module,REVIEW_MODULE_SHA);op=module(operator,OP_SHA)
    rr=op.module(refresh,op.REFRESH_SHA);c=rr.config(cfg,pin(cfg_pin));src=op.sources(src)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"]);root=Path(c["vault"])
    fd=v.vault_fd(root,luks)
    try:
        d=r.decode(private(review,review_pin));sql=private(str(review)+".inspect.sql",d["inspect_sql_sha256"]);validate_review(r,h,d,sql)
        need(not (root/TARGET).exists())
        co=module(coexist,COEXIST_SHA);allowed={}
        if portal_id!="-":
            need(portal_name==co.EMPLOYEE_NAME)
            rec=co.actual(root,c["work"],portal_id,portal_image,portal_name);allowed={portal_id:rec}
        else:need(portal_image==portal_name=="-")
        guard=co.Guard(root,allowed)
        m,ids,docker,eng,stack=co.installed(op,rr,c,guard)
        return fd,root,r,rr,c,co,guard,m,ids,docker,eng,stack,d,sql,allowed
    except BaseException:os.close(fd);raise
def check_doc(review_pin,d,allowed,t):
    return dict(version=1,action="CORE_HELD18_LEDGER_ONLY_LOCAL_REVIEW_NO_DATABASE",checked_at=t.isoformat(),
       expires_at=(t+timedelta(minutes=5)).isoformat(),review_sha256=pin(review_pin),sql_sha256=d["inspect_sql_sha256"],
       held_snapshot_sha256=d["held_snapshot_sha256"],local_portal_profile=allowed,provider_allowed=False,release_allowed=False)
def check(*args):
    # args: shared context then output path
    ctx=context(*args[:-1]);fd,root,r,*rest=ctx
    try:
        d,sql,allowed=ctx[-3:];output=Path(args[-1])
        need(output.parent==Path("/dev/shm"));doc=check_doc(args[1],d,allowed,now())
        digest=put(output,r.enc(doc))
        print("CORE_HELD18_LEDGER_CHECK_READY_OFF_NO_DATABASE_NO_PROVIDER",digest,flush=True)
    finally:os.close(fd)
def inspect(*args):
    ctx=context(*args[:-3]);fd,root,r,rr,c,co,guard,m,ids,docker,eng,stack,d,sql,allowed=ctx
    checkfile,checkpin,approval_ref=args[-3:];started=False;cid=None;target=None;success=False
    try:
        need(type(approval_ref)is str and re.fullmatch("[A-Za-z0-9_:-]{10,160}",approval_ref))
        z=r.decode(private(checkfile,checkpin));need(z==check_doc(args[1],d,allowed,utc(z["checked_at"]))
            and utc(z["checked_at"])<=now()<utc(z["expires_at"]))
        guard(docker);os.mkdir(TARGET,0o700,dir_fd=fd);os.fsync(fd);target=root/TARGET
        ip=put(target/"intent.json",r.enc(dict(version=1,action="HELD18_LEDGER_ONLY_INSPECTION_NO_RELEASE_NO_PROVIDER",
           check_sha256=checkpin,review_sha256=args[1],sql_sha256=d["inspect_sql_sha256"],approval_ref=approval_ref,
           local_portal_profile=allowed,provider_allowed=False,release_allowed=False)));sync(target)
        started=True;stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never","ledger",timeout=100)
        fresh=dict(c);fresh.pop("ledger_cid",None);_,_,cid,_,_=co.setup_gate(rr,fresh,guard)
        guard(docker,{cid})
        out=r.decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1",
            "-h","/var/run/postgresql","-d",r.DB,inp=sql,timeout=30))
        validate_result(d,out);guard(docker,{cid})
        rp=put(target/"result.json",r.enc(dict(version=1,action="HELD18_READ_ONLY_LEDGER_AGGREGATE",
             checked_at=now().isoformat(),intent_sha256=ip,result=out,provider_calls=0,release_allowed=False)));sync(target);success=True
    finally:
        try:
            if started:
                cid=cid or stack("ps","-q","ledger").decode().strip()
                if cid:
                    row,=r.decode(docker("inspect",cid));need(row["Image"]==ids["ledger"]
                         and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                    stack("stop","--timeout","30","ledger");need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
                guard(docker)
            if success:
                cp=put(target/"closed.json",r.enc(dict(version=1,held=True,reserved=False,ledger_stopped=True,
                    portal_profile_unchanged=True,provider_calls=0,release_allowed=False,result_sha256=rp)));sync(target)
                print("CORE_HELD18_LEDGER_INSPECTED_HELD_OFF_NO_PROVIDER",rp,cp,flush=True)
        finally:os.close(fd)
    need(success)
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:
        print("CORE_HELD18_LEDGER_INSPECT_OFF_NO_PROVIDER");raise SystemExit(0)
    try:
        need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
             and len(Path("/proc/swaps").read_text().splitlines())==1)
        if len(sys.argv)==17 and sys.argv[1]=="--check":check(*sys.argv[2:])
        elif len(sys.argv)==19 and sys.argv[1]=="--inspect":inspect(*sys.argv[2:])
        else:raise ValueError("HOLD")
    except BaseException:print("CORE_HELD18_LEDGER_INSPECT_HOLD_NO_PROVIDER_NO_RELEASE",flush=True);raise SystemExit(78) from None
