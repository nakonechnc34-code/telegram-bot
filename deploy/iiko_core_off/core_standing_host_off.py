"""One bounded root supervisor, default OFF; no provider action on import."""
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
TARGET="iiko-core-standing-revenue-evidence"
CODE_PINS={"core_automatic_runtime_off.py":"046d8cfd2f01d999b848af9b183e952f795cde0264fe009e682ca0551080bd61","core_standing_relay.py":"c1d6ecf71573386ca6d898fd4e3a0d1ebdcad2d03ea4a916c32d53bb17f7d27f","core_automatic_plan_off.py":"f8af83145f835652a89ba1eff0fa8a75e148eb26ef499c60661987e1ec00a77b","core_network_receipt_metrics.py":"97aa7c0974f231de93f9cdf40b340309bee8de1090913a9904277474186ab335","core_network_grouped.py":"8a6a52bec1ef7f62fc012291ae0d7ed336e75de1b4fb7e02300c595acc8fbd24","core_network_revenue_worker.py":"70e805141e7e5cfb1b791ff8ebbd790e414e1715756ba67cd4a3259fc6ec4563","core_network_revenue_release.py":"f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba","revenue_warmup_fixture.py":"c9eba48414aadbe60ac7900dbda447a6e09c0acbc4f371733a7b81aeba6eb541","core_identity_map_diagnostics.py":"8a3ad63156b103fd4bca1fc13cae6b926a3c2f0ec3be447e84157699b3040672","core_revenue_release.py":"b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128","core_standing_coexist.py":"aed991e5f158af44b628ab18806cad36ca2e195d20ee1cc5b883b192518fec46"}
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

import signal

def inspect_sql(r,commit):
    # Read-only exact isolated DB identity and full server clock. This SQL is
    # not executed by this module; host qualification must establish socket.
    return r.header().replace("BEGIN;","BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;",1)+f"""SELECT jsonb_build_object(
 'same',({r.identity(commit,False)}) AND current_setting('transaction_read_only')='on',
 'snapshot',{r.SNAPSHOT},'account',(SELECT account::text FROM wokker_iiko_admission.account),
 'revision',(SELECT revision::text FROM wokker_iiko_admission.account),
 'attempts',(SELECT jsonb_agg(jsonb_build_object(
   'digest',encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex'),
   'request',request::text,'method',method,'lane',lane,'state',state,'limited_recorded',limited_recorded) ORDER BY request)
   FROM wokker_iiko_admission.attempt t),
 'held',(SELECT held FROM wokker_iiko_admission.account),
 'reserved',(SELECT owner IS NOT NULL OR request IS NOT NULL OR lease_until IS NOT NULL FROM wokker_iiko_admission.account),
 'observed_at_utc',(SELECT observed_at::text FROM wokker_iiko_admission.account),
 'account_not_before_utc',(SELECT not_before::text FROM wokker_iiko_admission.account),
 'bucket_times',(SELECT jsonb_agg(jsonb_build_object('bucket',bucket,'not_before_utc',not_before::text) ORDER BY bucket)
 FROM wokker_iiko_admission.method),'checked_at_utc',clock_timestamp()::text);
ROLLBACK;
"""

def release_review_sql(r,commit,seed):
    """Rollback-only exact initial held16 release rehearsal; no executor."""
    need(seed["held"] is True and seed["reserved"] is False and seed["same"] is True and len(seed["attempts"])==16)
    need(seed["account"]==commit["account"] and seed["revision"]==commit["new_revision"])
    snap=r.pin(seed["snapshot"]);ac=r.uid(commit["account"]);rev=r.uid(commit["new_revision"])
    hashes=sorted(r.pin(x["digest"]) for x in seed["attempts"]);need(len(set(hashes))==16)
    arr=",".join("'"+x+"'" for x in hashes)
    return r.header()+f"""DO $x$
BEGIN
 IF NOT ({r.identity(commit,True)}) OR NOT pg_try_advisory_xact_lock(6144,977)
 THEN RAISE EXCEPTION 'standing release identity HOLD'; END IF;
END $x$;
LOCK TABLE wokker_iiko_admission.account,wokker_iiko_admission.method,wokker_iiko_admission.attempt IN EXCLUSIVE MODE;
DO $x$
DECLARE ba jsonb;aa jsonb;bm jsonb;bt jsonb;n int;
BEGIN
 IF ({r.SNAPSHOT}) IS DISTINCT FROM '{snap}' OR (SELECT count(*) FROM wokker_iiko_admission.attempt)<>16
 OR (SELECT array_agg(encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') ORDER BY encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex')) FROM wokker_iiko_admission.attempt t) IS DISTINCT FROM ARRAY[{arr}]
 OR EXISTS(SELECT 1 FROM wokker_iiko_admission.account WHERE not_before>clock_timestamp() OR observed_at>clock_timestamp())
 OR EXISTS(SELECT 1 FROM wokker_iiko_admission.method WHERE not_before>clock_timestamp())
 THEN RAISE EXCEPTION 'standing release prior or cooldown HOLD'; END IF;
 SELECT to_jsonb(x) INTO ba FROM wokker_iiko_admission.account x;
 SELECT jsonb_agg(to_jsonb(x) ORDER BY account,bucket) INTO bm FROM wokker_iiko_admission.method x;
 SELECT jsonb_agg(to_jsonb(x) ORDER BY account,request) INTO bt FROM wokker_iiko_admission.attempt x;
 UPDATE wokker_iiko_admission.account SET held=false WHERE account='{ac}' AND revision='{rev}' AND held AND owner IS NULL AND request IS NULL AND lease_until IS NULL;
 GET DIAGNOSTICS n=ROW_COUNT;
 SELECT to_jsonb(x) INTO aa FROM wokker_iiko_admission.account x;
 IF n<>1 OR (aa-'held') IS DISTINCT FROM (ba-'held') OR aa->>'held'<>'false'
 OR bm IS DISTINCT FROM (SELECT jsonb_agg(to_jsonb(x) ORDER BY account,bucket) FROM wokker_iiko_admission.method x)
 OR bt IS DISTINCT FROM (SELECT jsonb_agg(to_jsonb(x) ORDER BY account,request) FROM wokker_iiko_admission.attempt x)
 THEN RAISE EXCEPTION 'standing release immutable HOLD'; END IF;
END $x$;
SELECT jsonb_build_object('snapshot',{r.SNAPSHOT},'held',false,'attempts',{r.ROWS});
ROLLBACK;
"""

def network_chain(r,b,root,pin):
    d=b.folder(root/"iiko-core-network-revenue-evidence",root)
    x=r.decode(b.private(d/"index.json",r.pin(pin)))
    need(x["classification"]=="CORE_NETWORK_GROUPED_REVENUE_PRIVATE_HELD_OFF" and x["held"] is x["ledger_stopped"] is x["report_scope_qualified"] is True
         and x["publication_allowed"] is x["metrics_qualified"] is x["organization_mapping_qualified"] is False
         and x["kind"]=="NETWORK_SCOPED_REVENUE_ONLY" and x["provider_calls"]==4)
    ix,c,cr,credential=r.receipt_chain(b,root,r.pin(x["diagnostic_index_sha256"]))
    need(x["identity_index_sha256"]==ix["identity_index_sha256"] and x["reconciliation_index_sha256"]==ix["reconciliation_index_sha256"])
    def read(name,key):return r.decode(b.private(d/name,r.pin(x[key])))
    intent=read("intent.json","intent_sha256");rel=read("release-result.json","release_result_sha256");complete=read("complete-result.json","complete_result_sha256");held=read("reheld-result.json","reheld_result_sha256")
    doc=r.decode(b.private(d/(r.pin(x["result_sha256"])+".json"),x["result_sha256"],limit=8000000))
    need(intent["action"]=="CORE_NETWORK_GROUPED_AFTER_DIAGNOSTIC_RELEASE_NO_RETRY" and intent["index"]==x["diagnostic_index_sha256"]
         and intent["held_snapshot"]==c["after_snapshot_sha256"] and intent["released_snapshot"]==rel["snapshot"]==doc["release_snapshot_sha256"]
         and intent["manifest_sha256"]==doc["arm_sha256"] and intent["scope"]==doc["scope_receipt_sha256"]
         and doc["complete_ledger_sha256"]==complete["snapshot"] and doc["account"]==c["account"] and doc["revision"]==c["new_revision"]
         and doc["publication_allowed"] is doc["metrics_qualified"] is False
         and rel["attempts"]==c["after"]["attempts"] and rel["held"] is rel["reserved"] is False
         and complete["same"] is True and complete["held"] is complete["reserved"] is False
         and held["held"] is True and held["reserved"] is False and held["attempts"]==complete["attempts"]
         and held["snapshot"]!=complete["snapshot"] and len(held["attempts"])==16)
    cards=[{k:v[k] for k in ("key","name","code","digest")} for v in doc["cards"]]
    need(cards==[{k:v[k] for k in ("key","name","code","digest")} for v in c["identity_map"]["cards"]]
        and x["active_count"]==len(cards)==14)
    days=sorted(next(iter(doc["coverage"].values())))
    need(r.completion_kind(held["attempts"],rel["attempts"],True,doc["days"],days,doc["coverage"],cards)=="NETWORK_SCOPED_REVENUE_ONLY"
         and sum(v=="PRESENT" for ds in doc["coverage"].values() for v in ds.values())==x["present_point_days"]==22
         and sum(v=="UNKNOWN_NO_ROWS" for ds in doc["coverage"].values() for v in ds.values())==x["unknown_point_days"]==6)
    return x,c,credential,held,cards

def standing(r,a,s,index_pin,t):
    need(set(a)==set("version action checked_at expires_at owner_reference scope_sha256 network_index_sha256 max_batches owner_standing_read_only_approved all_known_other_callers_fenced unknown_external_callers_accepted roster_frozen no_publication no_metrics no_stoplists no_extra_history".split()))
    t0=r.utc(a["checked_at"]);expiry=r.utc(a["expires_at"])
    need(a["version"]==1 and a["action"]=="CORE_STANDING_BOUNDED_REVENUE_READ_ONLY"
         and timedelta(0)<=t-t0<=timedelta(minutes=10) and t+timedelta(seconds=150)<expiry<=t0+timedelta(hours=2)
         and expiry<=r.utc(s["fence_until"]) and expiry.astimezone(ZoneInfo("Europe/Moscow")).date()==t.astimezone(ZoneInfo("Europe/Moscow")).date()
         and a["network_index_sha256"]==r.pin(index_pin) and r.pin(a["scope_sha256"])
         and type(a["owner_reference"]) is str and 0<len(a["owner_reference"])<=160 and a["owner_reference"].isprintable()
         and type(a["max_batches"]) is int and 1<=a["max_batches"]<=12
         and all(a[k] is True for k in ("owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted","roster_frozen","no_publication","no_metrics","no_stoplists","no_extra_history")))
    return expiry

def same_prior(r,seed,held):
    rows=seed["attempts"]
    need(seed["same"] is seed["held"] is True and seed["reserved"] is False
         and seed["snapshot"]==held["snapshot"] and len(rows)==len(held["attempts"])==16
         and len({r.uid(x["request"]) for x in rows})==16
         and [{k:v for k,v in x.items() if k!="request"} for x in sorted(rows,key=lambda y:y["digest"])]==held["attempts"])

def compare(r,after,before):
    need(after["held"] is True and len(after["attempts"])>=16)
    rows={x["digest"]:x for x in after["attempts"]}
    need(all(rows.get(x["digest"])=={k:v for k,v in x.items() if k!="request"} for x in before["attempts"]))

def args_for(c,m,ids,code,policy,ca,state,credential,egress,name,pin):
    args=["docker","--config",str(Path(c["work"])/"cli"),"--host=unix:///var/run/docker.sock","run","--rm","--name",name,
       "--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
       "--user","10011:10011","--cpus","1","--memory","512m","--memory-swap","512m","--pids-limit","64",
       "--ulimit","core=0:0","--log-driver","none","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777",
       "--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly"]
    for path,dest,ro in ((c["bridge"],"/bridge",True),(code,"/runtime",True),(policy,"/qualification/runtime-policy.json",True),
         (ca,"/qualification/provider-ca.pem",True),(state,"/runtime-state",False),
         (credential,"/reconciled/credentials.json",True),(egress,"/egress",True)):
        args+=["--mount",f"type=bind,src={path},dst={dest}"+(",readonly" if ro else "")]
    args+=["--entrypoint","python",ids["collector"],"-I","-B","/runtime/core_automatic_runtime_off.py","--serve","/qualification/runtime-policy.json",pin]
    return args

def ca_bytes(p,expected):
    p=Path(p);st=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==0
        and not st.st_mode&0o022 and 0<st.st_size<=2_000_000)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:raw=f.read(2_000_001)
    need(0<len(raw)<=2_000_000 and sha(raw)==expected);return raw


def execute(mode,review_script,operator,refresh,cfg,cfg_pin,src,luks,index_pin,scope_file,scope_pin,owner_file,owner_pin,code,portal_file=None,portal_pin=None):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and mode in ("--check","--execute")
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    code=code_dir(code);r=module(code/"core_network_revenue_release.py",CODE_PINS["core_network_revenue_release.py"])
    b=module(review_script,REVIEW_SHA);op=module(operator,OP_SHA);rr=op.module(refresh,op.REFRESH_SHA)
    c=rr.config(cfg,r.pin(cfg_pin));src=op.sources(src)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    root=Path(c["vault"]);fd=v.vault_fd(root,luks)
    target=None;started=False;released=False;cid=None;relay=None;client=None;egress=None;before=None;status=None
    container="wokker-core-standing-"+uuid4().hex[:12]
    try:
        need(TARGET not in os.listdir(fd))
        ix,commit,credential,held,cards=network_chain(r,b,root,index_pin)
        def proofs():
            for z in (scope_file,owner_file):need(Path(z).parent==Path("/dev/shm"))
            s=r.scope_proof(r.decode(b.private(Path(scope_file),r.pin(scope_pin),modes=(0o400,0o600))),commit,now())
            a=r.decode(b.private(Path(owner_file),r.pin(owner_pin),modes=(0o400,0o600)))
            expiry=standing(r,a,s,index_pin,now());need(a["scope_sha256"]==scope_pin and s["cards"]==cards and s["legacy_deploy_sha"]==c["legacy_sha"])
            return s,a,expiry
        s,a,expiry=proofs();co=module(code/"core_standing_coexist.py",CODE_PINS["core_standing_coexist.py"])
        allowed={}
        if portal_file is not None:
            need(Path(portal_file).parent==Path("/dev/shm"))
            allowed=co.validate_proof(r.decode(b.private(Path(portal_file),r.pin(portal_pin),modes=(0o400,0o600))),scope_pin,owner_pin,expiry,now())
        guard=co.Guard(root,allowed)
        ca=ca_bytes(s["provider_ca_path"],s["provider_ca_sha256"])
        bridge=module(Path(c["bridge"])/"private_tls_bridge.py",BRIDGE_SHA)
        ip=bridge.safe_ip(s["provider_ipv4"]);need(ip in {x[4][0] for x in socket.getaddrinfo(bridge.HOST,443,socket.AF_INET,socket.SOCK_STREAM)})
        values=b.decode(b.private(credential,owner=UID,limit=16384))
        try:
            need(set(values)=={"binding","credentials"} and sha(values["binding"].encode())==commit["binding_sha256"])
            v.verify(values["credentials"],dict(credential_fingerprint=commit["credential_fingerprint"],company_fingerprint=commit["company_fingerprint"]),values["binding"])
        finally:values.clear()
        m,ids,docker,eng,stack=co.installed(op,rr,c,guard)
        if mode=="--check":
            print("CORE_STANDING_HOST_CHAIN_SCOPE_OWNER_READY_OFF_NO_DATABASE",flush=True);return
        guard(docker);started=True
        stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never","ledger",timeout=100)
        fresh=dict(c);fresh.pop("ledger_cid",None);_,_,cid,_,_=co.setup_gate(rr,fresh,guard)
        def psql(sql):
            return r.decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1",
                "-h","/var/run/postgresql","-d",r.DB,inp=sql.encode(),timeout=30))
        before=psql(inspect_sql(r,commit));same_prior(r,before,held)
        sql=release_review_sql(r,commit,before);need(sql.endswith("ROLLBACK;\n"))
        review=psql(sql);need(review["held"] is False and review["attempts"]==held["attempts"] and review["snapshot"]!=held["snapshot"]
           and psql(inspect_sql(r,commit))["snapshot"]==before["snapshot"])
        st=docker("run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
            "--user","10011:10011","--log-driver","none","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
            "--entrypoint","stat",ids["collector"],"-Lc","%d|%i|%u","/run/postgresql/.s.PGSQL.5432")
        dev,ino,suid=map(int,st.decode().strip().split("|"));need(dev>0 and ino>0 and suid==999)
        guard(docker,{cid})
        need(proofs()==(s,a,expiry) and network_chain(r,b,root,index_pin)==(ix,commit,credential,held,cards))
        os.mkdir(TARGET,0o700,dir_fd=fd);os.fsync(fd);target=root/TARGET
        state=target/"state";state.mkdir(mode=0o700);os.chown(state,UID,UID)
        policy_file=target/"runtime-policy.json";ca_file=target/"provider-ca.pem"
        put(ca_file,ca,0,0o444)
        policy={k:a[k] for k in ("checked_at","expires_at","owner_reference","scope_sha256","network_index_sha256","max_batches","owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted","roster_frozen","no_publication","no_metrics","no_stoplists","no_extra_history")}
        policy.update(version=1,mode=a["action"],reconciliation_index_sha256=ix["reconciliation_index_sha256"],account=commit["account"],revision=commit["new_revision"],
          credential_fingerprint=commit["credential_fingerprint"],company_fingerprint=commit["company_fingerprint"],binding_sha256=commit["binding_sha256"],
          released_snapshot_sha256=review["snapshot"],prior_rows=before["attempts"],cards=cards,anchor=s["card"],ca_path="/qualification/provider-ca.pem",
          ca_sha256=s["provider_ca_sha256"],socket_dir="/run/postgresql",port=5432,device=dev,inode=ino,socket_uid=suid,database_oid=commit["database_oid"],
          state_dir="/runtime-state",provider_ipv4=ip,limits=list(r.LIMITS),max_calls_per_batch=4,exact_paths=list(r.FOUR),network_target_seconds=180)
        raw=r.enc(policy);need(len(raw)<=16384);policy_pin=put(policy_file,raw,UID)
        final_sql=sql[:-len("ROLLBACK;\n")]+"COMMIT;\n"
        put(target/"intent.json",r.enc(dict(version=1,action="ONE_STANDING_RELEASE_NO_REPLAY",owner_sha256=owner_pin,scope_sha256=scope_pin,
            network_index_sha256=index_pin,portal_coexistence_sha256=portal_pin,policy_sha256=policy_pin,before_snapshot_sha256=held["snapshot"],
            released_snapshot_sha256=review["snapshot"],sql_sha256=sha(final_sql.encode()),publication_allowed=False)));sync_dir(target)
        guard(docker,{cid});released=True;need(psql(final_sql)==review);put(target/"release-result.json",r.enc(review));sync_dir(target)
        # Egress relay only starts after durable exact release. Root alone
        # can see this directory; socket is the only collector network.
        egress=Path("/dev/shm")/("wokker-core-standing-egress-"+uuid4().hex[:12]);egress.mkdir(mode=0o750);os.chown(egress,0,UID);egress.chmod(0o750)
        def launch(argv,log):
            f=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
            with os.fdopen(f,"wb") as w:return sp.Popen(argv,env=ENV,stdin=sp.DEVNULL,stdout=w,stderr=sp.DEVNULL)
        guard(docker,{cid});relay=launch(["/usr/bin/python3","-I","-B",str(code/"core_standing_relay.py"),"--serve",str(Path(c["bridge"])/"private_tls_bridge.py"),
          str(policy_file),policy_pin,str(egress)],target/"relay.log")
        for _ in range(100):
            if (egress/"https.sock").exists():break
            need(relay.poll() is None);time.sleep(.1)
        else:raise ValueError("HOLD")
        guard(docker,{cid});client=launch(args_for(c,m,ids,code,policy_file,ca_file,state,credential,egress,container,policy_pin),target/"worker.log")
        guard.allow_public_retirement()
        print("CORE_STANDING_RUNTIME_STARTED_PRIVATE_NO_PUBLICATION "+policy_pin,flush=True)
        while client.poll() is None:
            need(relay.poll() is None and now()<expiry)
            guard(docker,{cid},("/"+container,ids["collector"]));time.sleep(1)
        status=client.returncode
    finally:
        try:
            if relay is not None and relay.poll() is None:relay.terminate();relay.wait(timeout=5)
        finally:
            try:
                if started:
                    try:
                        rows=eng("ps","-aq","--filter","name=^/"+container+"$")
                        if rows:
                            row,=r.decode(docker("inspect",rows));need(row["Name"]=="/"+container and row["Image"]==ids["collector"] and not row["HostConfig"]["Privileged"]);docker("rm","-f",rows)
                        if client is not None and client.poll() is None:client.terminate();client.wait(timeout=5)
                        if released:
                            # No reset, including pending reservation or indefinite
                            # cooldown; unknown must remain held for investigation.
                            after=psql(r.rehold_sql(commit));compare(r,after,before)
                            put(target/"reheld-result.json",r.enc(after));sync_dir(target)
                            print("CORE_STANDING_RUNTIME_HELD_NO_REPLAY "+str(len(after["attempts"])),flush=True)
                    finally:
                        cid=cid or stack("ps","-q","ledger").decode().strip()
                        if cid:
                            row,=r.decode(docker("inspect",cid));need(row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                            stack("stop","--timeout","30","ledger");need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
                        guard(docker)
                if target is not None:
                    put(target/"closed.json",r.enc(dict(version=1,held=True,ledger_stopped=True,worker_exit=status,publication_allowed=False)));sync_dir(target)
            finally:
                if egress is not None:
                    sock=egress/"https.sock"
                    if sock.exists():need(stat.S_ISSOCK(sock.lstat().st_mode));sock.unlink()
                    egress.rmdir()
                os.close(fd)
    need(status==0)

def stop_signal(*_):raise KeyboardInterrupt()
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_STANDING_HOST_OFF_NO_DATABASE_NO_PROVIDER")
    else:
        try:
            signal.signal(signal.SIGTERM,stop_signal);signal.signal(signal.SIGINT,stop_signal)
            need(len(sys.argv) in (15,17));execute(*sys.argv[1:])
        except BaseException:print("CORE_STANDING_HOST_HOLD_NO_REPLAY_RETAIN_INTENT",flush=True);raise SystemExit(78) from None
