"""Root native one-shot CORE diagnostic and exact old Sales fallback, default OFF."""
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
TARGET="iiko-core-network-revenue-evidence"
CODE_PINS={"core_network_revenue_release.py":"f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba","core_network_revenue_worker.py":"70e805141e7e5cfb1b791ff8ebbd790e414e1715756ba67cd4a3259fc6ec4563","core_network_grouped.py":"8a6a52bec1ef7f62fc012291ae0d7ed336e75de1b4fb7e02300c595acc8fbd24","core_identity_map_diagnostics.py":"8a3ad63156b103fd4bca1fc13cae6b926a3c2f0ec3be447e84157699b3040672","core_revenue_release.py":"b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128","revenue_warmup_fixture.py":"c9eba48414aadbe60ac7900dbda447a6e09c0acbc4f371733a7b81aeba6eb541"}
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

def approve(r,s,index_pin,scope_pin,dates):
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
        out.write("Grouped Sales read: "+str(s["active_count"])+" independently reviewed active eligible cards; Moscow dates "+",".join(dates)+
           "; scope hash "+scope_pin+"; independently held one-card diagnostic index "+index_pin+".\n"
           "Up to four read-only iiko requests (AUTH, TREE, columns, one exact grouped OLAP only if all active cards and metadata safely qualify). Remaining quota unknown. "
           "Current remote dashboard "+("independently verified; " if s["fresh_remote_dashboard_verified"] else "not independently verified; ")+"historical stop, owner attestation and local absence cannot prove no external caller. "
           "Your digit 1 explicitly accepts this residual uncertainty for this batch only. "
           "TREE diagnostics for all eligible cards, no raw TREE retained. All exact pairs and grouping field capabilities must qualify; no cross-product/outside scope, no guessed alias, missing card/day remains unknown. No retry, token retention, notification, publication, scheduler, full metrics or new account. "
           "Gate released only for this batch then held again. Type exactly 1 and Enter to approve ONLY this up-to-four-read grouped action; anything else cancels: ");out.flush()
        exact_native_answer(tty.readline(128))
    return dict(checked_at=now().isoformat(),scope_sha256=scope_pin,diagnostic_index_sha256=index_pin,
           phrase=r.PHRASE,max_calls=4,paths=list(r.FOUR),no_retry=True,no_publication=True,residual_unknown_external_callers_accepted=True)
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
       "--mount",f"type=bind,src={code},dst=/network,readonly",
       "--mount",f"type=bind,src={cred},dst=/reconciled/credentials.json,readonly"]
    if egress:args+=["--mount",f"type=bind,src={egress},dst=/egress,readonly"]
    args+=["--entrypoint","python",ids["collector"],"-I","-B","/network/core_network_revenue_worker.py",mode,"/qualification/manifest.json",manifest_pin]
    p=sp.run(args,env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,timeout=82 if egress else 30)
    lines=p.stdout.splitlines()
    need(len(lines)==1 and re.fullmatch(rb"CORE_NETWORK_REVENUE_(RELEASED_GATE_MATCH_NO_PROVIDER|WORKER_HOLD_NO_RETRY|PRIVATE_STAGED [a-f0-9]{64} (TREE_DIAGNOSTIC_ONLY|METADATA_DIAGNOSTIC_ONLY|REPORT_DIAGNOSTIC_ONLY|NETWORK_SCOPED_REVENUE_ONLY) [234])",lines[0]))
    need(p.returncode==0);return lines[0].decode()

def relay(bridge_script,code,manifest,manifest_pin,scope_file,scope_pin,egress):
    r=module(code_dir(code)/"core_network_revenue_release.py",CODE_PINS["core_network_revenue_release.py"])
    b=module(bridge_script,BRIDGE_SHA);need(os.geteuid()==0 and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    m=b.private(manifest,manifest_pin,UID);s=b.private(scope_file,scope_pin,0)
    need(m["mode"]=="network_grouped_revenue_after_diagnostic" and m["scope_receipt_sha256"]==scope_pin
         and m["approval"]["scope_sha256"]==scope_pin and m["approval"]["phrase"]==r.PHRASE
         and m["approval"]["paths"]==list(r.FOUR)==s["exact_paths"] and m["approval"]["max_calls"]==4
         and m["approval"]["residual_unknown_external_callers_accepted"] is True
         and m["card"]==s["card"] and m["department"]==s["department"]
         and m["cards"]==s["cards"] and m["identity_index_sha256"]==s["identity_index_sha256"]
         and m["diagnostic_index_sha256"]==s["diagnostic_index_sha256"] and m["diagnostic_evidence_sha256"]==s["diagnostic_evidence_sha256"]
         and m["approval"]["diagnostic_index_sha256"]==s["diagnostic_index_sha256"])
    expiry=r.utc(m["expires_at"]);need(now()<expiry<=r.utc(s["expires_at"]))
    ip=b.safe_ip(s["provider_ipv4"])
    need(ip in {x[4][0] for x in socket.getaddrinfo(b.HOST,443,socket.AF_INET,socket.SOCK_STREAM)})
    d=Path(egress);st=d.lstat();need(d.parent==Path("/dev/shm") and d.resolve()==d and st.st_uid==0 and st.st_gid==UID
         and stat.S_IMODE(st.st_mode)==0o750 and not any(d.iterdir()))
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        path=d/"https.sock";listener.bind(str(path));os.chown(path,0,UID);os.chmod(path,0o660);listener.listen(1)
        os.setgroups([]);os.setgid(65534);os.setuid(65534);need(os.geteuid()==65534)
        print("CORE_PRIVATE_FOUR_STREAM_RELAY_READY",flush=True)
        # Prefix diagnostics may legitimately stop after two or three reads.
        # Record fixed stream completion markers only, no TLS payload or IDs.
        deadline=time.monotonic()+(expiry-now()).total_seconds()
        for count in range(1,5):
            slack=deadline-time.monotonic();need(slack>0);listener.settimeout(slack)
            client,_=listener.accept()
            with client:
                need(b.peer_uid(client)==UID)
                if count==1:deadline=min(deadline,time.monotonic()+70)
                single=min(deadline,time.monotonic()+16)
                with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as upstream:
                    upstream.settimeout(single-time.monotonic());upstream.connect((ip,443))
                    b.raw_stream(client,upstream,single)
            print("CORE_PRIVATE_STREAM_COMPLETE "+str(count),flush=True)
        print("CORE_PRIVATE_FOUR_STREAM_RELAY_CLOSED",flush=True)

def execute(mode,review_script,operator,refresh,cfg,cfg_pin,src,luks,index_pin,scope_file,scope_pin,code):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));need(mode in ("--check","--execute"))
    code=code_dir(code);r=module(code/"core_network_revenue_release.py",CODE_PINS["core_network_revenue_release.py"])
    b=module(review_script,REVIEW_SHA);op=module(operator,OP_SHA);rr=op.module(refresh,op.REFRESH_SHA)
    c=rr.config(cfg,r.pin(cfg_pin));src=op.sources(src)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    root=Path(c["vault"]);fd=v.vault_fd(root,luks)
    target=None;started=False;released=False;cid=None;relay_proc=None;egress=None;work=None;success=False
    candidate=None;outcome=None;reheld=None;before=None;manifest_pin=None;rel_pin=None;complete_pin=None;reheld_pin=None
    container="wokker-core-network-revenue-"+uuid4().hex[:12]
    try:
        need(TARGET not in os.listdir(fd))
        chain=r.receipt_chain(b,root,index_pin);ix,commit,cr,credential=chain
        scope_path=Path(scope_file);need(scope_path.parent==Path("/dev/shm"))
        s=r.scope_proof(r.decode(b.private(scope_path,r.pin(scope_pin),modes=(0o400,0o600))),commit,now())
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
            print("CORE_NETWORK_REVENUE_HOST_SCOPE_RECEIPTS_READY_OFF_NO_DATABASE",flush=True);return
        today=now().astimezone(ZoneInfo("Europe/Moscow")).date();dates=[(today-timedelta(days=1)).isoformat(),today.isoformat()]
        approval=approve(r,s,index_pin,scope_pin,dates)
        need(r.receipt_chain(b,root,index_pin)==chain
             and r.scope_proof(r.decode(b.private(scope_path,scope_pin,modes=(0o400,0o600))),commit,now())==s and not eng("ps","-aq"))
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
             and r.scope_proof(r.decode(b.private(scope_path,scope_pin,modes=(0o400,0o600))),commit,now())==s)
        token=uuid4().hex[:12];work=Path("/dev/shm")/("wokker-core-network-revenue-"+token)
        work.mkdir(mode=0o700);os.chown(work,UID,UID);stage=work/"stage";stage.mkdir(mode=0o700);os.chown(stage,UID,UID)
        put(work/"provider-ca.pem",ca,0,0o444)
        manifest=dict(version=1,mode="network_grouped_revenue_after_diagnostic",expires_at=expiry.isoformat(),
           account=commit["account"],revision=commit["new_revision"],card=s["card"],department=s["department"],dates=dates,
           cards=s["cards"],identity_evidence_sha256=s["identity_evidence_sha256"],
           diagnostic_index_sha256=index_pin,diagnostic_evidence_sha256=s["diagnostic_evidence_sha256"],
           credential_fingerprint=commit["credential_fingerprint"],company_fingerprint=commit["company_fingerprint"],binding_sha256=commit["binding_sha256"],
           ca_path="/qualification/provider-ca.pem",ca_sha256=s["provider_ca_sha256"],socket_dir="/run/postgresql",port=5432,
           device=dev,inode=ino,socket_uid=suid,database_oid=commit["database_oid"],limits=list(r.LIMITS),state_dir="/qualification/stage",
           prior_rows=before["attempts"],before_ledger_sha256=before["snapshot"],release_snapshot_sha256=review["snapshot"],
           reconciliation_index_sha256=ix["reconciliation_index_sha256"],identity_index_sha256=ix["identity_index_sha256"],commit_receipt_sha256=ix["commit_result_sha256"],scope_receipt_sha256=scope_pin,approval=approval)
        need(len(r.enc(manifest))<=16000);manifest_pin=put(work/"manifest.json",r.enc(manifest),UID)
        # Durable exact one-shot before opening the grant or relay. Crash or
        # partial intent permanently inhibits automatic retry.
        os.mkdir(TARGET,0o700,dir_fd=fd);os.fsync(fd);target=root/TARGET
        ip=put(target/"intent.json",r.enc(dict(version=1,action="CORE_NETWORK_GROUPED_AFTER_DIAGNOSTIC_RELEASE_NO_RETRY",scope=scope_pin,index=index_pin,
             manifest_sha256=manifest_pin,identity_evidence_sha256=s["identity_evidence_sha256"],diagnostic_evidence_sha256=s["diagnostic_evidence_sha256"],approval=approval,held_snapshot=before["snapshot"],released_snapshot=review["snapshot"],
             release_sql_sha256=sha(r.release_sql(commit,review=False).encode()),activation_allowed_only_this_batch=True)))
        sync_dir(target)
        released=True;need(psql(r.release_sql(commit,review=False))==review)
        rel_pin=put(target/"release-result.json",r.enc(review));sync_dir(target)
        need(run_client(fresh,m,ids,code,work,credential,manifest_pin,"--preflight",container)=="CORE_NETWORK_REVENUE_RELEASED_GATE_MATCH_NO_PROVIDER")
        egress=Path("/dev/shm")/("wokker-core-network-revenue-egress-"+token);egress.mkdir(mode=0o750);os.chown(egress,0,UID);egress.chmod(0o750)
        log=target/"relay.log";lf=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
        with os.fdopen(lf,"wb") as out:
            relay_proc=sp.Popen(["/usr/bin/python3","-I","-B",str(Path(__file__).resolve()),"--relay",str(Path(c["bridge"])/"private_tls_bridge.py"),
                    str(code),str(work/"manifest.json"),manifest_pin,str(scope_path),scope_pin,str(egress)],env=ENV,stdin=sp.DEVNULL,stdout=out,stderr=out)
            for _ in range(100):
                if b"CORE_PRIVATE_FOUR_STREAM_RELAY_READY" in log.read_bytes():break
                need(relay_proc.poll() is None);time.sleep(.1)
            else:raise ValueError("HOLD")
            line=run_client(fresh,m,ids,code,work,credential,manifest_pin,"--armed",container,egress)
            need(line.startswith("CORE_NETWORK_REVENUE_PRIVATE_STAGED "))
            _,version,kind,count=line.split();version=r.pin(version);count=int(count)
            # Root verifies the physical TLS completed-stream prefix equals
            # worker's durable claim count. Stop unused listener for 2/3.
            expected=[("CORE_PRIVATE_STREAM_COMPLETE "+str(n)).encode() for n in range(1,count+1)]
            for _ in range(50):
                marks=[v for v in log.read_bytes().splitlines() if v.startswith(b"CORE_PRIVATE_STREAM_COMPLETE ")]
                if marks==expected:break
                need(relay_proc.poll() is None);time.sleep(.1)
            else:raise ValueError("HOLD")
            if count==4:need(relay_proc.wait(timeout=5)==0)
            else:
                need(relay_proc.poll() is None);relay_proc.terminate();relay_proc.wait(timeout=5)
                need([v for v in log.read_bytes().splitlines() if v.startswith(b"CORE_PRIVATE_STREAM_COMPLETE ")]==expected)
        candidate=b.private(stage/(version+".json"),version,owner=UID,modes=(0o600,),limit=8000000)
        outcome=psql(r.inspect_sql(commit));rows=r.check_rows(outcome["attempts"],before["attempts"])
        doc=r.decode(candidate)
        need(outcome["same"] is True and outcome["held"] is outcome["reserved"] is False
             and len(rows)==count and all(x["state"]=="complete" and x["limited_recorded"] is False for x in rows)
             and doc["format"]==r.FORMAT and doc["arm_sha256"]==manifest_pin and doc["complete_ledger_sha256"]==outcome["snapshot"]
             and doc["account"]==commit["account"] and doc["revision"]==commit["new_revision"]
             and doc["restaurant"]==s["card"]["key"] and doc["mapping"]==s["card"]["digest"]
             and (not doc["report_access_qualified"] or s["department"] is None or doc["department"]==s["department"])
             and doc["identity_index_sha256"]==ix["identity_index_sha256"] and doc["identity_evidence_sha256"]==s["identity_evidence_sha256"]
             and doc["diagnostic_index_sha256"]==index_pin and doc["diagnostic_evidence_sha256"]==s["diagnostic_evidence_sha256"]
             and doc["kind"]==kind and doc["provider_calls"]==count
             and [dict((k,x[k]) for k in ("key","name","code","digest")) for x in doc["cards"]]==manifest["cards"]
             and doc["selected"] in doc["cards"] and doc["selected"]["key"]==s["card"]["key"]
             and doc["report_scope_qualified"] is doc["report_access_qualified"]
             and doc["organization_mapping_qualified"] is False
             and doc["scope_receipt_sha256"]==scope_pin and doc["release_snapshot_sha256"]==review["snapshot"]
             and r.completion_kind(outcome["attempts"],before["attempts"],doc["report_access_qualified"],doc["days"],dates,doc["coverage"],s["cards"])==kind
             and (not doc["report_access_qualified"] or (all(x["state"] in ("EXACT_PAIR_UID","EXACT_PAIR_NO_UID") and x["exact_pair_count"]==1 for x in doc["cards"])
                 and doc["metadata_diagnostics"]["scope_mode"] in ("DEPARTMENT_ID_EXACT","EXACT_NAME_AND_CODE_ECHO","EXACT_UNIQUE_NAME_ECHO")
                 and (doc["metadata_diagnostics"]["scope_mode"]!="EXACT_UNIQUE_NAME_ECHO" or all(x["unique_name"] is True for x in doc["cards"]))
                 and (doc["metadata_diagnostics"]["scope_mode"]!="DEPARTMENT_ID_EXACT" or (all(x["department"] is not None for x in doc["cards"]) and len({x["department"] for x in doc["cards"]})==len(doc["cards"])))))
             and doc["publication_allowed"] is doc["metrics_qualified"] is False)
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
                iz=put(target/"index.json",r.enc(dict(version=1,classification="CORE_NETWORK_GROUPED_REVENUE_PRIVATE_HELD_OFF" if success else "CORE_DIAGNOSTIC_HOLD_NO_RETRY",
                    intent_sha256=ip,result_sha256=version,identity_index_sha256=ix["identity_index_sha256"],diagnostic_index_sha256=index_pin,reconciliation_index_sha256=ix["reconciliation_index_sha256"],
                    release_result_sha256=rel_pin,complete_result_sha256=complete_pin,reheld_result_sha256=reheld_pin,
                    held=True,ledger_stopped=True,provider_calls=count if success else None,publication_allowed=False,kind=kind if success else None,
                    report_scope_qualified=doc["report_scope_qualified"] if success else False,metrics_qualified=False,organization_mapping_qualified=False,
                    active_count=s["active_count"],present_point_days=sum(v=="PRESENT" for ds in doc["coverage"].values() for v in ds.values()) if success and doc["report_scope_qualified"] else 0,
                    unknown_point_days=sum(v=="UNKNOWN_NO_ROWS" for ds in doc["coverage"].values() for v in ds.values()) if success and doc["report_scope_qualified"] else None)))
                sync_dir(target);print("CORE_NETWORK_REVENUE_PRIVATE_EVIDENCE_HELD_OFF "+iz,flush=True)
                if success:
                    print("CORE_NETWORK_REVENUE_RESULT "+kind+" "+str(count),flush=True)
                    if doc["report_scope_qualified"]:
                        print("CORE_NETWORK_REVENUE_COVERAGE "+str(s["active_count"])+" "+str(sum(v=="PRESENT" for ds in doc["coverage"].values() for v in ds.values()))+" "+str(sum(v=="UNKNOWN_NO_ROWS" for ds in doc["coverage"].values() for v in ds.values())),flush=True)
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
    if len(sys.argv)==1:print("CORE_NETWORK_REVENUE_HOST_OFF_NO_DATABASE_NO_PROVIDER")
    else:
        try:
            if len(sys.argv)==9 and sys.argv[1]=="--relay":relay(*sys.argv[2:])
            elif len(sys.argv)==13:execute(*sys.argv[1:])
            else:raise ValueError("HOLD")
        except BaseException:print("CORE_NETWORK_REVENUE_HOST_HOLD_NO_RETRY_RETAIN_INTENT",flush=True);raise SystemExit(78) from None
