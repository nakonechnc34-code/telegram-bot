"""Root-only standing scope/readiness bundle. No provider HTTP or release."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import hashlib,json,os,re,stat,subprocess,sys
from uuid import uuid4

PINS={
 "scope":"966af7310e7576667e6e96e0511e9d8518000f55bf18b6a5c896051138e34b0c",
 "directory":"83aa0568001a981b27f15bc9bb09365e2ecfb93e6425154d64d6166ac7400123",
 "review":"2e162df3e8fef3d4f3a7b45717759c66562a8c0ac4ab0bfe06f490bd08512f7d",
 "operator":"6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68",
 "refresh":"fbd162666c6dc74423052b3779d8989be21dbc77e9dfca798b04fa7cbb80a407",
 "local":"4c8e0f17896b2aaed045cd4103e8d0d989778d28834281071b743ff4925a309f",
 "host":"215a47f69ea6a97376c0afa29d6aab2a593e3ab14c73659e0ac7841702375eb2",
 "network":"f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba",
 "base":"b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128",
 "identity":"988e402e1d955e1cec172d4fb8e41dff83223a6eab69ad0f2481b590352d50c2"}
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}
PY=["/usr/bin/python3","-I","-B"]
FLAGS="owner_standing_read_only_approved all_known_other_callers_fenced unknown_external_callers_accepted roster_frozen no_publication no_metrics no_stoplists no_extra_history".split()
def need(x):
    if not x:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(s):need(type(s)is str and re.fullmatch("[a-f0-9]{64}",s));return s
def utc(s):
    t=datetime.fromisoformat(s);need(t.utcoffset()==timedelta(0));return t
def now():return datetime.now(timezone.utc)
def enc(d):return json.dumps(d,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def require(x,reason):
    if not x:raise ValueError(reason)
def source(path,digest,private=False):
    p=Path(path)
    require(p.is_absolute() and p.resolve()==p,"PATH")
    s=p.lstat()
    require(stat.S_ISREG(s.st_mode),"NOT_REGULAR")
    require(s.st_uid==0,"OWNER")
    require(not s.st_mode&0o022,"WRITE_MODE")
    require(s.st_nlink==1,"LINK_COUNT")
    require(not private or stat.S_IMODE(s.st_mode) in (0o400,0o600),"PRIVATE_MODE")
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:raw=f.read(4_000_001)
    require(0<len(raw)<=4_000_000,"SIZE")
    require(sha(raw)==pin(digest),"SHA256");return raw
def put(path,d):
    p=Path(path);need(p.parent==Path("/dev/shm") and p.resolve()==p)
    raw=enc(d);fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
    return sha(raw)
def new(prefix):
    return str(Path("/dev/shm")/(prefix+"-"+uuid4().hex[:16]+".json"))
def run(stage,argv,pattern):
    # All child programs have fixed safe output; error details must never
    # echo private restaurant cards or credential material.
    p=subprocess.run([str(x) for x in argv],env=ENV,stdin=subprocess.DEVNULL,
       stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=100)
    lines=p.stdout.decode("utf-8").strip().splitlines();need(p.returncode==0)
    # Exact pinned stage helper emits this one safe diagnostic before the
    # actual scope/host receipt. Never accept arbitrary extra stdout.
    if stage in ("FRESH_SCOPE","HOST_CHECK","COEXIST_HOST_CHECK") and lines[:1]==["IDENTITY_OPERATOR_FOUR_SOURCES_PINNED_OFF"]:
        lines=lines[1:]
    need(len(lines)==1 and re.fullmatch(pattern,lines[0]));return lines[0].split()
def window(checked,expiry,reference,batches,t,attestation=False):
    a=utc(checked);e=utc(expiry)
    need(timedelta(0)<=t-a<=timedelta(minutes=60 if attestation else 10) and t+timedelta(minutes=4)<e<=a+timedelta(hours=2)
         and isinstance(reference,str) and 0<len(reference)<=160 and reference.isprintable()
         and type(batches)is int and 1<=batches<=12)
    from zoneinfo import ZoneInfo
    need(e.astimezone(ZoneInfo("Europe/Moscow")).date()==t.astimezone(ZoneInfo("Europe/Moscow")).date())
    return a,e

def owner(checked,expiry,reference,scope,network,batches,t):
    a,e=window(checked,expiry,reference,batches,t)
    d=dict(version=1,action="CORE_STANDING_BOUNDED_REVENUE_READ_ONLY",checked_at=a.isoformat(),expires_at=e.isoformat(),
       owner_reference=reference,scope_sha256=pin(scope),network_index_sha256=pin(network),max_batches=batches)
    d.update({k:True for k in FLAGS});return d
def empty_docker():
    p=subprocess.run(["/usr/bin/docker","--host=unix:///var/run/docker.sock","ps","-aq","--no-trunc"],env=ENV,
       stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15)
    need(p.returncode==0 and not p.stdout.strip())
def qualify_pins(scope,review,operator,refresh,directory,old_code,ac,cfg,cfg_pin,src,luks,diag,network,owner_source,checked,expiry,ref,policy_source,remote_pin,remote_time):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    label="PATHS"
    try:
        ac=Path(ac);old=Path(old_code);code=ac/"code";host=ac/"host.py";nr=code/"core_network_revenue_release.py"
        for label,p in (("scope",scope),("review",review),("operator",operator),("refresh",refresh),("directory",directory),("host",host),("network",nr),
             ("base",old/"core_revenue_release.py"),("identity",old/"core_identity_map_contract.py")):source(p,PINS[label])
        label="CONFIG";cfgdoc=json.loads(source(cfg,cfg_pin,True))
        label="LOCAL_HELPER";lh=cfgdoc["local_helper"];source(lh,PINS["local"])
        for label,x in (("OWNER_SOURCE_HASH",owner_source),("POLICY_SOURCE_HASH",policy_source),("DIAGNOSTIC_HASH",diag),("NETWORK_HASH",network)):pin(x)
        label="LUKS_UUID";require(re.fullmatch("[a-f0-9]{32}",luks),"FORMAT")
        root=Path(cfgdoc["vault"])
        label="DIAGNOSTIC_INDEX";source(root/"iiko-core-diagnostic-fallback-evidence/index.json",diag,True)
        label="NETWORK_INDEX";source(root/"iiko-core-network-revenue-evidence/index.json",network,True)
        label="TARGET";require(not (root/"iiko-core-standing-revenue-evidence").exists(),"ALREADY_EXISTS")
        label="OWNER_ATTESTATION";window(checked,expiry,ref,12,now(),attestation=True)
        return cfgdoc,lh,old,code,host,nr
    except BaseException as e:
        allowed={"PATH","NOT_REGULAR","OWNER","WRITE_MODE","LINK_COUNT","PRIVATE_MODE","SIZE","SHA256","FORMAT","ALREADY_EXISTS","HOLD"}
        reason=str(e) if type(e)is ValueError and str(e) in allowed else ("IO" if isinstance(e,OSError) else "VALUE")
        print("CORE_STANDING_PINS_HOLD_LABEL="+str(label).upper()+" REASON="+reason,flush=True)
        raise

def prepare(scope,review,operator,refresh,directory,old_code,ac,cfg,cfg_pin,src,luks,diag,network,owner_source,checked,expiry,ref,policy_source,remote_pin,remote_time):
    stage="PINS"
    try:
        cfgdoc,lh,old,code,host,nr=qualify_pins(scope,review,operator,refresh,directory,old_code,ac,cfg,cfg_pin,src,luks,diag,network,owner_source,checked,expiry,ref,policy_source,remote_pin,remote_time)
        stage="DOCKER_EMPTY";empty_docker()
        dfile=new("wokker-core-standing-directory");of=new("wokker-core-standing-fence");pf=new("wokker-core-standing-policy")
        sf=new("wokker-core-standing-scope");af=new("wokker-core-standing-owner")
        stage="DIRECTORY_READ_ONLY"
        line=run(stage,PY+[directory,"--export",lh,cfgdoc["vault"],cfgdoc["port"],cfgdoc["oid"],cfgdoc["system"],dfile],
              r"CORE_LOCAL_ACTIVE_DIRECTORY_CARDS_READ_ONLY 14 14 0 [a-f0-9]{64}")
        dp=line[-1];source(dfile,dp,True)
        stage="OWNER_POLICY_RECEIPTS"
        line=run(stage,PY+[scope,"--receipts",owner_source,checked,expiry,policy_source,remote_pin,remote_time,of,pf],
              r"CORE_NETWORK_OWNER_POLICY_RECEIPTS_PREPARED_OFF [a-f0-9]{64} [a-f0-9]{64}")
        op,pp=line[-2:];source(of,op,True);source(pf,pp,True)
        stage="FRESH_SCOPE"
        line=run(stage,PY+[scope,"--prepare",review,operator,refresh,cfg,cfg_pin,src,luks,diag,dfile,dp,of,op,pf,pp,lh,old,nr,sf],
              r"CORE_NETWORK_SCOPE_READY_OFF_NO_DATABASE_NO_PROVIDER [a-f0-9]{64}")
        sp=line[-1];scope_doc=json.loads(source(sf,sp,True))
        stage="STANDING_OWNER"
        window(checked,expiry,ref,12,now(),attestation=True)
        fresh_review=now()
        ap=put(af,owner(fresh_review.isoformat(),expiry,ref,sp,network,12,fresh_review))
        argv=[str(x) for x in PY+[host,"--check",review,operator,refresh,cfg,cfg_pin,src,luks,network,sf,sp,af,ap,code]]
        stage="HOST_CHECK";empty_docker()
        run(stage,argv,r"CORE_STANDING_HOST_CHAIN_SCOPE_OWNER_READY_OFF_NO_DATABASE")
        receipt=new("wokker-core-standing-launch-review")
        launch=list(argv);launch[4]="--execute"
        stage="READY"
        # Caller may separately launch only after explicit standing approval;
        # this helper never executes this saved command.
        doc=dict(version=1,action="CORE_STANDING_HOST_CHECK_ONLY_NO_PROVIDER",checked_at=now().isoformat(),
           scope_expires_at=scope_doc["expires_at"],owner_expires_at=expiry,scope_file=sf,scope_sha256=sp,standing_owner_file=af,
           standing_owner_sha256=ap,network_index_sha256=network,execute_argv=launch)
        need(now()+timedelta(seconds=150)<utc(doc["scope_expires_at"]))
        digest=put(receipt,doc)
        print("CORE_STANDING_SCOPE_AND_HOST_CHECK_READY_OFF_NO_PROVIDER",receipt,digest,flush=True)
    except BaseException:
        print("CORE_STANDING_PREPARE_HOLD_STAGE="+stage,flush=True);raise
def launch_record(path,digest):
    need(os.geteuid()==0);d=json.loads(source(path,digest,True));need(d["version"]==1 and d["action"]=="CORE_STANDING_HOST_CHECK_ONLY_NO_PROVIDER")
    need(now()+timedelta(seconds=150)<utc(d["scope_expires_at"]) and now()<utc(d["owner_expires_at"]))
    args=d["execute_argv"];need(type(args)is list and len(args) in (18,20) and args[:3]==PY and args[4]=="--execute")
    # Release argv is emitted only; never executed by this helper.
    need(all(type(a)is str and "\x00" not in a for a in args))
    for i,k in ((3,"host"),(5,"review"),(6,"operator"),(7,"refresh")):source(args[i],PINS[k])
    source(args[8],args[9],True)
    sd=json.loads(source(args[13],args[14],True));source(args[15],args[16],True)
    need(args[12:17]==[d["network_index_sha256"],d["scope_file"],d["scope_sha256"],d["standing_owner_file"],d["standing_owner_sha256"]]
         and sd["expires_at"]==d["scope_expires_at"])
    if len(args)==20:
        need(args[18:]==[d["portal_proof_file"],d["portal_proof_sha256"]]);source(args[18],args[19],True)
    else:need("portal_proof_file" not in d and "portal_proof_sha256" not in d)
    return d

def coexist_check(path,digest,portal_file,portal_pin):
    d=launch_record(path,digest);need(len(d["execute_argv"])==18)
    source(portal_file,portal_pin,True)
    launch=d["execute_argv"]+[portal_file,portal_pin]
    check=list(launch);check[4]="--check"
    run("COEXIST_HOST_CHECK",check,r"CORE_STANDING_HOST_CHAIN_SCOPE_OWNER_READY_OFF_NO_DATABASE")
    d=dict(d,checked_at=now().isoformat(),portal_proof_file=portal_file,portal_proof_sha256=portal_pin,execute_argv=launch)
    need(now()+timedelta(seconds=150)<utc(d["scope_expires_at"]))
    receipt=new("wokker-core-standing-coexist-launch-review");h=put(receipt,d)
    print("CORE_STANDING_COEXIST_HOST_CHECK_READY_OFF_NO_PROVIDER",receipt,h,flush=True)

def argv(path,digest):
    d=launch_record(path,digest);args=d["execute_argv"]
    sys.stdout.buffer.write(b"".join(a.encode()+b"\x00" for a in args))
if __name__=="__main__":
    os.umask(0o077)
    try:
        if len(sys.argv)==1:print("CORE_STANDING_PREPARE_OFF_NO_PROVIDER")
        elif len(sys.argv)==22 and sys.argv[1]=="--prepare":prepare(*sys.argv[2:])
        elif len(sys.argv)==22 and sys.argv[1]=="--pins":
            qualify_pins(*sys.argv[2:]);print("CORE_STANDING_PINS_OK_NO_DATABASE_NO_PROVIDER")
        elif len(sys.argv)==6 and sys.argv[1]=="--coexist-check":coexist_check(*sys.argv[2:])
        elif len(sys.argv)==4 and sys.argv[1]=="--argv":argv(*sys.argv[2:])
        else:raise ValueError("HOLD")
    except BaseException:
        print("CORE_STANDING_PREPARE_HOLD_NO_PROVIDER",file=sys.stderr,flush=True);raise SystemExit(78) from None
