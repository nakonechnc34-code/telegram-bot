"""Root native one-shot CORE identity-only two-call release and rehold, default OFF."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import shutil
import socket
import stat
import subprocess as sp
import sys
import time
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
REVIEW_SHA="2e162df3e8fef3d4f3a7b45717759c66562a8c0ac4ab0bfe06f490bd08512f7d"
BRIDGE_SHA="7edae92ff992834bec93bfcbf70e86fe87f131f2a20742d2ad402a16baf166cd"
UID=10011
TARGET="iiko-core-identity-map-evidence"
CODE_PINS={"core_revenue_release.py":"b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128","core_identity_map_contract.py":"988e402e1d955e1cec172d4fb8e41dff83223a6eab69ad0f2481b590352d50c2","core_identity_map_worker.py":"8bd4bc90ad8fc67f56a357215851211c757bd01479c559a4dda1a82e9f82d7d9","revenue_warmup_fixture.py":"c9eba48414aadbe60ac7900dbda447a6e09c0acbc4f371733a7b81aeba6eb541"}
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}

def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def now():return datetime.now(timezone.utc)
def source(path,expected):
    p=Path(path);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and "," not in str(p) and stat.S_ISREG(s.st_mode)
         and s.st_uid==0 and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==expected)
    return p
def module(path,expected):
    p=source(path,expected);spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def code_dir(path):
    p=Path(path);st=p.lstat();need(p.is_absolute() and p.resolve()==p and "," not in str(p) and stat.S_ISDIR(st.st_mode)
        and st.st_uid==0 and stat.S_IMODE(st.st_mode) in (0o555,0o755)
        and {x.name for x in p.iterdir()}==set(CODE_PINS))
    for k,v in CODE_PINS.items():source(p/k,v)
    return p
def put(path,raw,uid=0,mode=0o400):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:
        os.fchown(w.fileno(),uid,uid);os.fchmod(w.fileno(),mode);w.write(raw);w.flush();os.fsync(w.fileno())
    return sha(raw)
def sync_dir(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def exact_native_answer(value):
    need(type(value)is str and value=="1\n")

def approve(r,i,s,index_pin,scope_pin):
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
        out.write("All independently reviewed eligible active nonoffice cards: "+str(s["eligible_count"])+
           " of "+str(s["active_count"])+"; directory proof "+s["directory_evidence_sha256"]+
           "; scope hash "+scope_pin+"; applied index "+index_pin+".\n"
           "Two read-only iiko requests only (AUTH and TREE); exact name/code to Department UID; remaining quota unknown. "
           "No OLAP, organization linkage claim, token retention, notification, publication, scheduler, retry or new account. "
           "Old remote stop historically verified and current owner attestation/local absence reviewed; current remote dashboard not independently verified, unknown external callers cannot be ruled out. "
           "Gate released only for this batch then held again. Type exactly 1 and Enter to approve ONLY this two-read action; anything else cancels: ");out.flush()
        exact_native_answer(tty.readline(128))
    return dict(checked_at=now().isoformat(),scope_sha256=scope_pin,reconciliation_index_sha256=index_pin,
           phrase=i.PHRASE,max_calls=2,paths=list(i.PATHS),no_retry=True,no_publication=True,residual_unknown_external_callers_accepted=True)
def ca_bytes(p,expected):
    p=Path(p);st=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==0
        and not st.st_mode&0o022 and 0<st.st_size<=2_000_000)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:raw=f.read(2_000_001)
    need(0<len(raw)<=2_000_000 and sha(raw)==expected);return raw
def run_client(c,m,ids,code,proof,cred,manifest_pin,mode,name,egress=None):
    args=["docker","--config",str(Path(c["work"])/"cli"),"--host=unix:///var/run/docker.sock","run","--rm","--name",name,
       "--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
       "--user","10011:10011","--cpus","1","--memory","512m","--memory-swap","512m","--pids-limit","64",
       "--ulimit","core=0:0","--log-driver","none","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777",
       "--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
       "--mount",f"type=bind,src={proof},dst=/qualification",
       "--mount",f"type=bind,src={c['bridge']},dst=/bridge,readonly",
       "--mount",f"type=bind,src={code},dst=/identity,readonly",
       "--mount",f"type=bind,src={cred},dst=/reconciled/credentials.json,readonly"]
    if egress:args+=["--mount",f"type=bind,src={egress},dst=/egress,readonly"]
    args+=["--entrypoint","python",ids["collector"],"-I","-B","/identity/core_identity_map_worker.py",mode,"/qualification/manifest.json",manifest_pin]
    p=sp.run(args,env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,timeout=55 if egress else 30)
    lines=p.stdout.splitlines()
    need(len(lines)==1 and re.fullmatch(rb"CORE_IDENTITY_(RELEASED_GATE_MATCH_NO_PROVIDER|WORKER_HOLD_NO_RETRY|PRIVATE_TWO_READS_STAGED [a-f0-9]{64} [0-9]{1,2} [0-9]{1,2} [0-9]{1,2})",lines[0]))
    need(p.returncode==0);return lines[0].decode()

def relay(bridge_script,code,manifest,manifest_pin,scope_file,scope_pin,egress):
    r=module(code_dir(code)/"core_revenue_release.py",CODE_PINS["core_revenue_release.py"])
    sys.path.insert(0,str(code_dir(code)));i=module(code_dir(code)/"core_identity_map_contract.py",CODE_PINS["core_identity_map_contract.py"]);b=module(bridge_script,BRIDGE_SHA);need(os.geteuid()==0 and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    m=b.private(manifest,manifest_pin,UID);s=b.private(scope_file,scope_pin,0)
    need(m["mode"]=="all_eligible_two_reads_identity_only" and m["scope_receipt_sha256"]==scope_pin
         and m["approval"]["scope_sha256"]==scope_pin and m["approval"]["phrase"]==i.PHRASE
         and m["approval"]["paths"]==list(i.PATHS)==s["exact_paths"] and m["approval"]["max_calls"]==2 and m["approval"]["residual_unknown_external_callers_accepted"] is True
         and m["directory_evidence_sha256"]==s["directory_evidence_sha256"] and m["eligible_count"]==s["eligible_count"])
    expiry=r.utc(m["expires_at"]);need(now()<expiry<=r.utc(s["expires_at"]))
    ip=b.safe_ip(s["provider_ipv4"])
    need(ip in {x[4][0] for x in socket.getaddrinfo(b.HOST,443,socket.AF_INET,socket.SOCK_STREAM)})
    d=Path(egress);st=d.lstat();need(d.parent==Path("/dev/shm") and d.resolve()==d and st.st_uid==0 and st.st_gid==UID
         and stat.S_IMODE(st.st_mode)==0o750 and not any(d.iterdir()))
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        path=d/"https.sock";listener.bind(str(path));os.chown(path,0,UID);os.chmod(path,0o660);listener.listen(1)
        os.setgroups([]);os.setgid(65534);os.setuid(65534);need(os.geteuid()==65534)
        print("CORE_PRIVATE_TWO_STREAM_RELAY_READY",flush=True)
        need(b.run_tls_relay(listener,(ip,443),time.monotonic()+(expiry-now()).total_seconds(),UID,2)==2)
        print("CORE_PRIVATE_TWO_STREAM_RELAY_CLOSED",flush=True)

def execute(mode,review_script,operator,refresh,cfg,cfg_pin,src,luks,index_pin,scope_file,scope_pin,directory_file,directory_pin,code):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));need(mode in ("--check","--execute"))
    code=code_dir(code);r=module(code/"core_revenue_release.py",CODE_PINS["core_revenue_release.py"])
    sys.path.insert(0,str(code));i=module(code/"core_identity_map_contract.py",CODE_PINS["core_identity_map_contract.py"])
    b=module(review_script,REVIEW_SHA);op=module(operator,OP_SHA);rr=op.module(refresh,op.REFRESH_SHA)
    c=rr.config(cfg,r.pin(cfg_pin));src=op.sources(src)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    root=Path(c["vault"]);fd=v.vault_fd(root,luks)
    target=None;started=False;released=False;cid=None;relay_proc=None;egress=None;work=None;success=False
    candidate=None;outcome=None;reheld=None;before=None;manifest_pin=None
    container="wokker-core-identity-"+uuid4().hex[:12]
    try:
        need(TARGET not in os.listdir(fd))
        chain=r.receipt_chain(b,root,index_pin);ix,commit,cr,credential=chain
        scope_path=Path(scope_file);directory_path=Path(directory_file);need(scope_path.parent==directory_path.parent==Path("/dev/shm"))
        directory=i.directory(r.decode(b.private(directory_path,r.pin(directory_pin))),now())
        s=i.scope_proof(r.decode(b.private(scope_path,r.pin(scope_pin),modes=(0o400,0o600))),commit,directory,directory_pin,now())
        need(s["legacy_deploy_sha"]==c["legacy_sha"])
        ca=ca_bytes(s["provider_ca_path"],s["provider_ca_sha256"])
        bridge_module=module(Path(c["bridge"])/"private_tls_bridge.py",BRIDGE_SHA);bridge_module.safe_ip(s["provider_ipv4"])
        # Exact sealed credential HMACs checked without stdout/argv or file copy.
        values=b.decode(b.private(credential,owner=UID,limit=16384))
        try:
            need(set(values)=={"binding","credentials"} and sha(values["binding"].encode())==commit["binding_sha256"])
            v.verify(values["credentials"],dict(credential_fingerprint=commit["credential_fingerprint"],company_fingerprint=commit["company_fingerprint"]),values["binding"])
        finally:values.clear()
        m,ids,docker,eng,stack=op.installed(rr,c)
        if mode=="--check":
            print("CORE_IDENTITY_HOST_SCOPE_RECEIPTS_READY_OFF_NO_DATABASE",flush=True);return
        approval=approve(r,i,s,index_pin,scope_pin)
        need(r.receipt_chain(b,root,index_pin)==chain
             and i.scope_proof(r.decode(b.private(scope_path,scope_pin,modes=(0o400,0o600))),commit,directory,directory_pin,now())==s
             and i.directory(r.decode(b.private(directory_path,directory_pin)),now())==directory and not eng("ps","-aq"))
        started=True;stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never","ledger",timeout=100)
        fresh=dict(c);fresh.pop("ledger_cid",None);_,_,cid,_,_=rr.setup_gate(fresh)
        def psql(sql):
            return r.decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1",
                "-h","/var/run/postgresql","-d",r.DB,inp=sql.encode(),timeout=30))
        before=psql(r.inspect_sql(commit))
        need(before["same"] is before["held"] is True and before["reserved"] is False
             and before["snapshot"]==commit["after_snapshot_sha256"] and before["attempts"]==commit["after"]["attempts"])
        review=psql(r.release_sql(commit,review=True))
        need(review["held"] is review["reserved"] is False and review["attempts"]==before["attempts"]
             and r.pin(review["snapshot"])!=before["snapshot"] and psql(r.inspect_sql(commit))==before)
        # Revalidate socket identity in actual installed collector image.
        st=docker("run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
             "--user","10011:10011","--log-driver","none","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
             "--entrypoint","stat",ids["collector"],"-Lc","%d|%i|%u","/run/postgresql/.s.PGSQL.5432")
        dev,ino,suid=map(int,st.decode().strip().split("|"));need(dev>0 and ino>0 and suid==999)
        expiry=r.utc(s["expires_at"]);need(now()+timedelta(seconds=100)<expiry
             and now()-r.utc(approval["checked_at"])<timedelta(minutes=5)
             and r.receipt_chain(b,root,index_pin)==chain
             and i.scope_proof(r.decode(b.private(scope_path,scope_pin,modes=(0o400,0o600))),commit,directory,directory_pin,now())==s
             and i.directory(r.decode(b.private(directory_path,directory_pin)),now())==directory)
        token=uuid4().hex[:12];work=Path("/dev/shm")/("wokker-core-identity-"+token)
        work.mkdir(mode=0o700);os.chown(work,UID,UID);stage=work/"stage";stage.mkdir(mode=0o700);os.chown(stage,UID,UID)
        put(work/"provider-ca.pem",ca,0,0o444)
        manifest=dict(version=1,mode="all_eligible_two_reads_identity_only",expires_at=expiry.isoformat(),
           account=commit["account"],revision=commit["new_revision"],cards=directory["cards"],active_count=directory["active_count"],eligible_count=directory["eligible_count"],directory_evidence_sha256=directory_pin,
           credential_fingerprint=commit["credential_fingerprint"],company_fingerprint=commit["company_fingerprint"],binding_sha256=commit["binding_sha256"],
           ca_path="/qualification/provider-ca.pem",ca_sha256=s["provider_ca_sha256"],socket_dir="/run/postgresql",port=5432,
           device=dev,inode=ino,socket_uid=suid,database_oid=commit["database_oid"],limits=list(r.LIMITS),state_dir="/qualification/stage",
           prior_rows=before["attempts"],before_ledger_sha256=before["snapshot"],release_snapshot_sha256=review["snapshot"],
           reconciliation_index_sha256=index_pin,commit_receipt_sha256=ix["commit_result_sha256"],scope_receipt_sha256=scope_pin,approval=approval)
        need(len(r.enc(manifest))<=16000);manifest_pin=put(work/"manifest.json",r.enc(manifest),UID)
        # Durable exact one-shot before opening the grant or relay. Crash or
        # partial intent permanently inhibits automatic retry.
        os.mkdir(TARGET,0o700,dir_fd=fd);os.fsync(fd);target=root/TARGET
        ip=put(target/"intent.json",r.enc(dict(version=1,action="CORE_ONE_TWO_READ_IDENTITY_RELEASE_NO_RETRY",scope=scope_pin,index=index_pin,directory_evidence_sha256=directory_pin,
             manifest_sha256=manifest_pin,approval=approval,held_snapshot=before["snapshot"],released_snapshot=review["snapshot"],
             release_sql_sha256=sha(r.release_sql(commit,review=False).encode()),activation_allowed_only_this_batch=True)))
        sync_dir(target)
        released=True;need(psql(r.release_sql(commit,review=False))==review)
        release_pin=put(target/"release-result.json",r.enc(review));sync_dir(target)
        need(run_client(fresh,m,ids,code,work,credential,manifest_pin,"--preflight",container)=="CORE_IDENTITY_RELEASED_GATE_MATCH_NO_PROVIDER")
        egress=Path("/dev/shm")/("wokker-core-identity-egress-"+token);egress.mkdir(mode=0o750);os.chown(egress,0,UID);egress.chmod(0o750)
        log=target/"relay.log";lf=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
        with os.fdopen(lf,"wb") as out:
            relay_proc=sp.Popen(["/usr/bin/python3","-I","-B",str(Path(__file__).resolve()),"--relay",str(Path(c["bridge"])/"private_tls_bridge.py"),
                    str(code),str(work/"manifest.json"),manifest_pin,str(scope_path),scope_pin,str(egress)],env=ENV,stdin=sp.DEVNULL,stdout=out,stderr=out)
            for _ in range(100):
                if b"CORE_PRIVATE_TWO_STREAM_RELAY_READY" in log.read_bytes():break
                need(relay_proc.poll() is None);time.sleep(.1)
            else:raise ValueError("HOLD")
            line=run_client(fresh,m,ids,code,work,credential,manifest_pin,"--armed",container,egress)
            need(line.startswith("CORE_IDENTITY_PRIVATE_TWO_READS_STAGED ") and relay_proc.wait(timeout=5)==0)
        version=r.pin(line.split()[1]);candidate=b.private(stage/(version+".json"),version,owner=UID,modes=(0o600,),limit=150000)
        outcome=psql(r.inspect_sql(commit));rows=r.check_rows(outcome["attempts"],before["attempts"])
        doc=r.decode(candidate)
        need(outcome["same"] is True and outcome["held"] is outcome["reserved"] is False
             and len(rows)==2 and all(x["state"]=="complete" and x["limited_recorded"] is False for x in rows)
             and doc["format"]==i.FORMAT and doc["arm_sha256"]==manifest_pin and doc["complete_ledger_sha256"]==outcome["snapshot"]
             and doc["account"]==commit["account"] and doc["revision"]==commit["new_revision"]
             and doc["directory_evidence_sha256"]==directory_pin and doc["scope_receipt_sha256"]==scope_pin and doc["release_snapshot_sha256"]==review["snapshot"]
             and doc["active_count"]==directory["active_count"] and doc["eligible_count"]==directory["eligible_count"]
             and doc["matched_count"]==sum(x["state"]=="EXACT_DEPARTMENT" for x in doc["cards"])
             and list(map(int,line.split()[2:]))==[doc["matched_count"],doc["eligible_count"],doc["active_count"]]
             and [dict((k,x[k]) for k in ("key","name","code","digest")) for x in doc["cards"]]==directory["cards"]
             and all((x["department"] is None and x["state"]=="HOLD_NO_EXACT_DEPARTMENT") or (x["state"]=="EXACT_DEPARTMENT" and r.uid(x["department"])) for x in doc["cards"])
             and len({x["department"] for x in doc["cards"] if x["department"]})==doc["matched_count"]
             and doc["publication_allowed"] is doc["organization_mapping_qualified"] is doc["report_access_qualified"] is False)
        complete_pin=put(target/"complete-result.json",r.enc(outcome));sync_dir(target)
        success=True
    finally:
        try:
            try:
                if relay_proc is not None and relay_proc.poll() is None:relay_proc.terminate();relay_proc.wait(timeout=5)
            finally:
                if started:
                    try:
                        rows=eng("ps","-aq","--filter","name=^/"+container+"$")
                        if rows:
                            row,=r.decode(docker("inspect",rows));need(row["Name"]=="/"+container and row["Image"]==ids["collector"] and not row["HostConfig"]["Privileged"]);docker("rm","-f",rows)
                        if released:
                            # Even failed/uncertain operations are held again without
                            # clearing any reservation; no replay possible.
                            reheld=psql(r.rehold_sql(commit));need(reheld["held"] is True)
                            r.check_rows(reheld["attempts"],before["attempts"])
                            if outcome is not None:need(reheld["attempts"]==outcome["attempts"])
                            if target is not None:reheld_pin=put(target/"reheld-result.json",r.enc(reheld));sync_dir(target)
                    finally:
                        # If rehold or readback fails, always stop exact isolated
                        # ledger; durable intent remains an unresolved HOLD.
                        cid=cid or stack("ps","-q","ledger").decode().strip()
                        if cid:
                            row,=r.decode(docker("inspect",cid));need(row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                            stack("stop","--timeout","30","ledger");need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
                        need(not eng("ps","-aq"))
            if target is not None:
                need(reheld is not None)
                if success:
                    version=sha(candidate);put(target/(version+".json"),candidate)
                else:version=None
                iz=put(target/"index.json",r.enc(dict(version=1,classification="CORE_PRIVATE_IDENTITY_MAP_STAGED_HELD_OFF" if success else "CORE_IDENTITY_MAP_HOLD_NO_RETRY",
                    intent_sha256=ip,result_sha256=version,release_result_sha256=release_pin if success else None,
                    reheld_result_sha256=reheld_pin,complete_result_sha256=complete_pin if success else None,
                    reconciliation_index_sha256=index_pin,scope_receipt_sha256=scope_pin,directory_evidence_sha256=directory_pin,
                    manifest_sha256=manifest_pin,held=True,ledger_stopped=True,provider_calls=2 if success else None,
                    publication_allowed=False,organization_mapping_qualified=False,report_access_qualified=False,
                    matched_count=doc["matched_count"] if success else None,eligible_count=directory["eligible_count"],active_count=directory["active_count"])))
                sync_dir(target);print("CORE_IDENTITY_PRIVATE_EVIDENCE_HELD_OFF "+iz,flush=True)
        finally:
            # Remove only own transient socket/source directories, not
            # protected durable evidence or previous records.
            if egress is not None:
                sock=egress/"https.sock"
                if sock.exists():need(stat.S_ISSOCK(sock.lstat().st_mode));sock.unlink()
                egress.rmdir()
            if work is not None:
                # The candidate is transient sensitive business data; persist
                # only after successful rehold. Otherwise retain private tmpfs
                # dir for owner review rather than silently destroying evidence.
                if success and reheld is not None:shutil.rmtree(work)
            os.close(fd)
    need(success)

if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_IDENTITY_HOST_OFF_NO_DATABASE_NO_PROVIDER")
    else:
        try:
            if len(sys.argv)==9 and sys.argv[1]=="--relay":relay(*sys.argv[2:])
            elif len(sys.argv)==15:execute(*sys.argv[1:])
            else:raise ValueError("HOLD")
        except BaseException:print("CORE_IDENTITY_HOST_HOLD_NO_RETRY_RETAIN_INTENT",flush=True);raise SystemExit(78) from None
