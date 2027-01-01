"""Root held18 exact two-read AUTH/TREE continuation; default OFF."""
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
PREVIOUS="iiko-core-held18-two-read-evidence"
SUCCESS="iiko-core-held18-two-read-evidence-v2"
TARGET="iiko-core-held20-standing-revenue-evidence"
CODE_PINS={"core_automatic_runtime_off.py":"046d8cfd2f01d999b848af9b183e952f795cde0264fe009e682ca0551080bd61","core_standing_relay.py":"c1d6ecf71573386ca6d898fd4e3a0d1ebdcad2d03ea4a916c32d53bb17f7d27f","core_automatic_plan_off.py":"f8af83145f835652a89ba1eff0fa8a75e148eb26ef499c60661987e1ec00a77b","core_network_receipt_metrics.py":"97aa7c0974f231de93f9cdf40b340309bee8de1090913a9904277474186ab335","core_network_grouped.py":"8a6a52bec1ef7f62fc012291ae0d7ed336e75de1b4fb7e02300c595acc8fbd24","core_network_revenue_worker.py":"70e805141e7e5cfb1b791ff8ebbd790e414e1715756ba67cd4a3259fc6ec4563","core_network_revenue_release.py":"f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba","revenue_warmup_fixture.py":"c9eba48414aadbe60ac7900dbda447a6e09c0acbc4f371733a7b81aeba6eb541","core_identity_map_diagnostics.py":"8a3ad63156b103fd4bca1fc13cae6b926a3c2f0ec3be447e84157699b3040672","core_revenue_release.py":"b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128","core_standing_coexist.py":"afcefe2cb769daa0f7cc948e16f7abc6a7d952851041bf1f368c6e604dd6a5b0","core_held18_two_read_worker_off.py":"d8660c4992348e36326ba33370008f318cbd5e392e4a4f16441909a099a66fa9","core_held20_standing_runtime_off.py":"532331e92fae3730e0faa7cbcacd12fcc9de76690f67cb530b6b0dec26817fa1"}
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
    for k,v in CODE_PINS.items():
        x=source(p/k,v);need(stat.S_IMODE(x.lstat().st_mode) in (0o444,0o644))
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


from uuid import UUID,uuid5,NAMESPACE_URL
HELD18_REVIEW_SHA="9e8be69a655947978a0ada06acb90a93f73e60957238a052cfa4948784498655"
LEDGER_INSPECT_SHA="e764f139736b1bbe594b914f7c9f8859d8e1c891ccaefa1067308e49e172b646"
LOCAL_SHA="4c8e0f17896b2aaed045cd4103e8d0d989778d28834281071b743ff4925a309f"
IDENTITY_SHA="988e402e1d955e1cec172d4fb8e41dff83223a6eab69ad0f2481b590352d50c2"
BASE_RELEASE_SHA="b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128"
MODE="CORE_HELD18_TWO_READ_DIAGNOSTIC"
STANDING="CORE_STANDING_BOUNDED_REVENUE_READ_ONLY"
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
    """Rollback-only exact initial held20 release rehearsal; no executor."""
    need(seed["held"] is True and seed["reserved"] is False and seed["same"] is True and len(seed["attempts"])==20)
    need(seed["account"]==commit["account"] and seed["revision"]==commit["new_revision"])
    snap=r.pin(seed["snapshot"]);ac=r.uid(commit["account"]);rev=r.uid(commit["new_revision"])
    hashes=sorted(r.pin(x["digest"]) for x in seed["attempts"]);need(len(set(hashes))==20)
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
 IF ({r.SNAPSHOT}) IS DISTINCT FROM '{snap}' OR (SELECT count(*) FROM wokker_iiko_admission.attempt)<>20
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
    args+=["--entrypoint","python",ids["collector"],"-I","-B","/runtime/core_held20_standing_runtime_off.py","--serve","/qualification/runtime-policy.json",pin]
    return args

def ca_bytes(p,expected):
    p=Path(p);st=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==0
        and not st.st_mode&0o022 and 0<st.st_size<=2_000_000)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:raw=f.read(2_000_001)
    need(0<len(raw)<=2_000_000 and sha(raw)==expected);return raw


def verify_zero_call(r,d,review_pin,docs):
    it=docs["intent.json"];release=docs["release-result.json"];held=docs["reheld-result.json"];cl=docs["closed.json"]
    need(it["action"]=="HELD18_TWO_READ_ONE_SHOT_NO_REPLAY" and it["review_sha256"]==review_pin
         and it["before_snapshot_sha256"]==d["held_snapshot_sha256"] and it["released_snapshot_sha256"]==release["snapshot"] and it["publication_allowed"] is False
         and release["held"] is False and held["held"] is True and held["reserved"] is False
         and held["snapshot"]==d["held_snapshot_sha256"] and len(release["attempts"])==len(held["attempts"])==18
         and release["attempts"]==held["attempts"]==sorted(({k:v for k,v in x.items() if k!="request"} for x in d["prior_rows"]),key=lambda x:x["digest"])
         and cl==dict(version=1,held=True,ledger_stopped=True,publication_allowed=False,diagnostic_result_present=False))
    need(docs["worker.log"]==b"" and docs["relay.log"].splitlines() in ([b"CORE_TWO_READ_RELAY_READY"],[b"CORE_TWO_READ_RELAY_READY",b"CORE_HELD18_TWO_READ_HOST_HOLD_NO_REPLAY"]))
    return True

def previous_zero_call(r,root,d,review_pin):
    """Read-only previous root run proof, never remove/overwrite old intent."""
    p=root/PREVIOUS;meta=p.lstat()
    need(p.resolve()==p and stat.S_ISDIR(meta.st_mode) and meta.st_uid==0 and stat.S_IMODE(meta.st_mode)==0o700)
    names=("intent.json","release-result.json","reheld-result.json","closed.json","relay.log","worker.log")
    need({x.name for x in p.iterdir()}==set(names)|{"provider-ca.pem","two-read-policy.json","state"})
    docs={};hashes={}
    for n in names:
        fd=os.open(p/n,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno());need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_nlink==1 and stat.S_IMODE(st.st_mode)==0o400 and 0<=st.st_size<=1000000)
            raw=f.read(1000001);need(len(raw)==st.st_size)
        hashes[n]=sha(raw);docs[n]=r.decode(raw) if n.endswith(".json") else raw
    verify_zero_call(r,d,review_pin,docs)
    state=p/"state";st=state.lstat();need(state.resolve()==state and stat.S_ISDIR(st.st_mode) and st.st_uid==UID and stat.S_IMODE(st.st_mode)==0o700 and not any(state.iterdir()))
    q=p/"two-read-policy.json";fd=os.open(q,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno());need(stat.S_ISREG(st.st_mode) and st.st_uid==UID and st.st_nlink==1 and stat.S_IMODE(st.st_mode)==0o400 and 0<st.st_size<=16384)
        raw=f.read(16385);need(len(raw)==st.st_size and sha(raw)==docs["intent.json"]["policy_sha256"])
    old=r.decode(raw);need(old["mode"]==MODE and old["scope_sha256"]==docs["intent.json"]["scope_sha256"] and old["max_calls"]==2)
    need(re.fullmatch("[A-Za-z0-9_:-]{10,160}",old["owner_reference"]));hashes["two-read-policy.json"]=sha(raw)
    return dict(previous_action="HELD18_ZERO_CALL_LOCAL_RELEASE_REHELD",previous_files=hashes,previous_sha256=sha(r.enc(hashes)),previous_owner_reference=old["owner_reference"])

def successful_twenty(r,b,root,d,review_pin,earlier):
    p=b.folder(root/SUCCESS,root)
    names={"intent.json","release-result.json","diagnostic-result.json","reheld-result.json","closed.json","relay.log","worker.log","two-read-policy.json","provider-ca.pem","state"}
    need({x.name for x in p.iterdir()}==names)
    hashes={};docs={}
    for n in ("intent.json","release-result.json","diagnostic-result.json","reheld-result.json","closed.json","relay.log","worker.log","two-read-policy.json"):
        owner=UID if n=="two-read-policy.json" else 0
        fd=os.open(p/n,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno());need(stat.S_ISREG(st.st_mode) and st.st_uid==owner and st.st_nlink==1 and stat.S_IMODE(st.st_mode)==0o400 and 0<st.st_size<=1000000)
            raw=f.read(1000001);need(len(raw)==st.st_size)
        hashes[n]=sha(raw);docs[n]=r.decode(raw) if n.endswith(".json") else raw
    it=docs["intent.json"];release=docs["release-result.json"];result=docs["diagnostic-result.json"];held=docs["reheld-result.json"];cl=docs["closed.json"];old=docs["two-read-policy.json"]
    need(it["action"]=="HELD18_TWO_READ_ONE_SHOT_NO_REPLAY" and it["review_sha256"]==review_pin and it["prior_zero_call_sha256"]==earlier["previous_sha256"]
         and it["before_snapshot_sha256"]==d["held_snapshot_sha256"] and it["released_snapshot_sha256"]==release["snapshot"] and it["publication_allowed"] is False
         and it["policy_sha256"]==hashes["two-read-policy.json"] and it["scope_sha256"]==old["scope_sha256"]
         and old["mode"]==MODE and old["prior_rows"]==d["prior_rows"] and old["released_snapshot_sha256"]==release["snapshot"] and old["max_calls"]==2
         and all(old[k]==d[k] for k in ("account","revision","credential_fingerprint","company_fingerprint","binding_sha256","database_oid"))
         and release["held"] is False and release["attempts"]==sorted(({k:v for k,v in x.items() if k!="request"} for x in d["prior_rows"]),key=lambda x:x["digest"])
         and cl==dict(version=1,held=True,ledger_stopped=True,publication_allowed=False,diagnostic_result_present=True)
         and result["outcome"]=="TREE_DIAGNOSTIC_OK" and result["http_status"] is None and result["held"] is result["reserved"] is False)
    need(docs["relay.log"].splitlines() in ([b"CORE_TWO_READ_RELAY_READY",b"CORE_TWO_READ_RELAY_COMPLETE 1",b"CORE_TWO_READ_RELAY_COMPLETE 2"],[b"CORE_TWO_READ_RELAY_READY",b"CORE_TWO_READ_RELAY_COMPLETE 1",b"CORE_TWO_READ_RELAY_COMPLETE 2",b"CORE_HELD18_TWO_READ_HOST_HOLD_NO_REPLAY"])
         and docs["worker.log"].splitlines()==[b"CORE_HELD18_TWO_READ_RESULT TREE_DIAGNOSTIC_OK 2"])
    state=p/"state";st=state.lstat();need(state.resolve()==state and stat.S_ISDIR(st.st_mode) and st.st_uid==UID and stat.S_IMODE(st.st_mode)==0o700)
    ints=list(state.glob("*.intent"));results=list(state.glob("*.result"));need(len(ints)==len(results)==1 and ints[0].stem==results[0].stem)
    need({x.name for x in state.iterdir()}=={ints[0].name,results[0].name,"owner.lock","standing-stop.receipt"})
    def user_file(x):
        fd=os.open(x,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno());need(stat.S_ISREG(st.st_mode) and st.st_uid==UID and st.st_nlink==1 and stat.S_IMODE(st.st_mode)==0o600 and 0<st.st_size<=1000000)
            raw=f.read(1000001);need(len(raw)==st.st_size)
        hashes["state/"+x.name]=sha(raw);return r.decode(raw)
    batch=user_file(ints[0]);need(user_file(results[0])==result)
    need(validate_result(r,result,batch,ints[0].stem,it["policy_sha256"],release["snapshot"],d["prior_rows"])==2)
    rows=result["history"];need(rows==sorted(rows,key=lambda x:x["request"]) and len(rows)==20)
    oldids={x["request"] for x in d["prior_rows"]};added=[x for x in rows if x["request"] not in oldids]
    need(len(added)==2 and {x["method"] for x in added}==set(r.FOUR[:2]) and all(x["state"]=="complete" and x["limited_recorded"] is False for x in added))
    need(held["held"] is True and held["reserved"] is False and held["snapshot"]!=result["after_snapshot_sha256"]
         and held["attempts"]==sorted(({k:v for k,v in x.items() if k!="request"} for x in rows),key=lambda x:x["digest"]))
    stop=user_file(state/"standing-stop.receipt");need(stop==dict(after_snapshot_sha256=held["snapshot"],held=True,publication_allowed=False))
    return dict(previous_action="HELD20_TWO_READ_SUCCESS_CLOSED",previous_files=hashes,previous_sha256=sha(r.enc(hashes)),
                previous_owner_reference=old["owner_reference"],prior_rows=rows,held_snapshot_sha256=held["snapshot"])

def context(review_script,operator,refresh,cfg,cfg_pin,src,luks,code,review_file,review_pin,review_module,ledger_module,ledger_result_pin,ledger_closed_pin,portal_id,portal_image,portal_name):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));code=code_dir(code)
    r=module(code/"core_network_revenue_release.py",CODE_PINS["core_network_revenue_release.py"])
    b=module(review_script,REVIEW_SHA);op=module(operator,OP_SHA);rr=op.module(refresh,op.REFRESH_SHA)
    c=rr.config(cfg,r.pin(cfg_pin));src=op.sources(src)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    root=Path(c["vault"]);fd=v.vault_fd(root,luks)
    try:
        need(TARGET not in os.listdir(fd))
        hr=module(review_module,HELD18_REVIEW_SHA);li=module(ledger_module,LEDGER_INSPECT_SHA)
        d=r.decode(b.private(Path(review_file),r.pin(review_pin)));sql=b.private(Path(str(review_file)+".inspect.sql"),d["inspect_sql_sha256"])
        li.validate_review(r,hr,d,sql)
        earlier=previous_zero_call(r,root,d,review_pin)
        ld=b.folder(root/"iiko-core-held18-ledger-inspection-evidence",root)
        lr=r.decode(b.private(ld/"result.json",r.pin(ledger_result_pin)));lc=r.decode(b.private(ld/"closed.json",r.pin(ledger_closed_pin)))
        need(lr["action"]=="HELD18_READ_ONLY_LEDGER_AGGREGATE" and lr["provider_calls"]==0 and lr["release_allowed"] is False
             and lc["result_sha256"]==ledger_result_pin and lc["held"] is lc["ledger_stopped"] is lc["portal_profile_unchanged"] is True
             and lc["reserved"] is False and lc["provider_calls"]==0 and lc["release_allowed"] is False)
        li.validate_result(d,lr["result"])
        success=successful_twenty(r,b,root,d,review_pin,earlier);d=dict(d,prior_rows=success["prior_rows"],held_snapshot_sha256=success["held_snapshot_sha256"])
        intent=r.decode(b.private(ld/"intent.json",lr["intent_sha256"]))
        need(intent["review_sha256"]==review_pin and intent["sql_sha256"]==d["inspect_sql_sha256"] and intent["provider_allowed"] is intent["release_allowed"] is False)
        ix,commit,credential,oldheld,cards=network_chain(r,b,root,d["network_index_sha256"])
        need(d["account"]==commit["account"] and d["revision"]==commit["new_revision"]
             and all(d[k]==commit[k] for k in ("credential_fingerprint","company_fingerprint","binding_sha256","database_oid"))
             and len(cards)==14)
        co=module(code/"core_standing_coexist.py",CODE_PINS["core_standing_coexist.py"]);allowed={}
        if portal_id!="-":
            need(portal_name==co.EMPLOYEE_NAME)
            rec=co.actual(root,c["work"],portal_id,portal_image,portal_name);allowed={portal_id:rec}
        else:need(portal_image==portal_name=="-")
        guard=co.Guard(root,allowed);m,ids,docker,eng,stack=co.installed(op,rr,c,guard)
        return fd,root,r,b,op,rr,c,v,code,co,guard,m,ids,docker,eng,stack,d,commit,credential,cards,ix,allowed,earlier,success
    except BaseException:os.close(fd);raise

def scope_record(r,c,commit,d,cards,ix,allowed,review_pin,ledger_result_pin,ledger_closed_pin,directory_pin,owner_source,owner_utc,fence_until,owner_ref,policy_source,cap,dns,t):
    a=r.utc(owner_utc);f=r.utc(fence_until);expiry=min(t+timedelta(hours=2),f)
    need(timedelta(0)<=t-a<=timedelta(hours=1) and t+timedelta(seconds=150)<expiry<=f<=t+timedelta(hours=24)
         and type(owner_ref)is str and re.fullmatch("[A-Za-z0-9_:-]{10,160}",owner_ref))
    for k in (review_pin,ledger_result_pin,ledger_closed_pin,directory_pin,owner_source,policy_source):r.pin(k)
    need(cap["local_extra_roots"] is False and dns["dns_only"] is True and dns["host"]=="api-ru.iiko.services" and dns["port"]==443
         and dns["selected_ipv4"] in dns["public_ipv4"] and all(t-timedelta(minutes=2)<=r.utc(x["checked_at"])<=t for x in (cap,dns)))
    selected=commit["diagnostic_map"]["selected"];anchor={k:selected[k] for k in ("key","name","code","digest")}
    need(anchor in cards)
    return dict(version=3,action="CORE_HELD20_STANDING_SCOPE_V3",checked_at=t.isoformat(),expires_at=expiry.isoformat(),
       owner_reference=owner_ref,owner_attested_at=a.isoformat(),owner_fence_until=f.isoformat(),owner_source_sha256=owner_source,
       policy_source_sha256=policy_source,held18_review_sha256=review_pin,ledger_inspection_sha256=ledger_result_pin,ledger_closed_sha256=ledger_closed_pin,
       account=d["account"],revision=d["revision"],network_index_sha256=d["network_index_sha256"],reconciliation_index_sha256=ix["reconciliation_index_sha256"],
       directory_sha256=directory_pin,cards=cards,anchor=anchor,local_portal_profile=allowed,portal_profile_sha256=sha(r.enc(allowed)),
       legacy_deploy_sha=c["legacy_sha"],provider_ca_path="/etc/ssl/certs/ca-certificates.crt",provider_ca_sha256=r.pin(cap["ca_sha256"]),provider_ipv4=dns["selected_ipv4"],
       exact_paths=list(r.FOUR),max_calls=8,max_batches=2,network_target_seconds=180,owner_standing_read_only_approved=True,all_known_other_callers_fenced=True,known_inflight_zero=True,
       historical_remote_stop_verified=True,fresh_remote_dashboard_verified=False,current_local_provider_callers_absent=True,
       unknown_external_callers_accepted=True,remaining_capacity_unknown=True,roster_frozen=True,
       no_retry=True,no_publication=True,no_metrics=True,no_stoplists=True,no_extra_history=True)

def prepare(*args):
    ctx=context(*args[:-9]);fd,root,r,b,op,rr,c,v,code,co,guard,m,ids,docker,eng,stack,d,commit,credential,cards,ix,allowed,earlier,success=ctx
    directory_file,directory_pin,old_scope,owner_source,owner_utc,fence_until,owner_ref,policy_source,output=args[-9:]
    try:
        # Exact historical stop proof, not a fresh remote-dashboard claim.
        recon=root/"iiko-core-reconciled-authority-evidence"
        ri=r.decode(b.private(recon/"index.json",ix["reconciliation_index_sha256"]))
        it=r.decode(b.private(recon/"intent.json",ri["intent_sha256"]));f=it["fence"]
        need(f["legacy_deploy_sha"]==c["legacy_sha"] and r.utc(f["quiet_since"])+timedelta(hours=1)<=now()
          and all(f[k] is True for k in ("independent_fence_reviewed","all_known_callers_fenced","known_inflight_zero","integration_disconnected","owner_attests_same_logical_company","owner_attests_same_new_triplet_as_diagnostics")))
        old=Path(old_scope);source(old/"core_revenue_release.py",BASE_RELEASE_SHA);sys.path.insert(0,str(old))
        i=module(old/"core_identity_map_contract.py",IDENTITY_SHA)
        dd=i.directory(r.decode(b.private(Path(directory_file),r.pin(directory_pin))),now())
        need(dd["active_count"]==dd["eligible_count"]==14 and dd["unmapped_count"]==0 and {x["key"]:x for x in dd["cards"]}=={x["key"]:x for x in cards})
        local=module(c["local_helper"],LOCAL_SHA);_,cap=local.ca_evidence();dns=local.resolve();guard(docker)
        t=now();need(i.directory(r.decode(b.private(Path(directory_file),directory_pin)),t)==dd)
        s=scope_record(r,c,commit,d,cards,ix,allowed,args[9],args[12],args[13],directory_pin,owner_source,owner_utc,fence_until,owner_ref,policy_source,cap,dns,t)
        need(owner_ref not in (earlier["previous_owner_reference"],success["previous_owner_reference"]));s["historical_fence_sha256"]=r.pin(it["fence_sha256"]);s["prior_zero_call_proof"]=earlier;s["prior_success_proof"]=success
        out=Path(output);need(out.parent==Path("/dev/shm"));print("CORE_HELD20_STANDING_SCOPE_READY_OFF_NO_PROVIDER",put(out,r.enc(s)),flush=True)
    finally:os.close(fd)

def validate_scope(r,s,c,d,cards,ix,allowed,review_pin,ledger_result_pin,ledger_closed_pin,t):
    need(set(s)==set("version action checked_at expires_at owner_reference owner_attested_at owner_fence_until owner_source_sha256 policy_source_sha256 held18_review_sha256 ledger_inspection_sha256 ledger_closed_sha256 account revision network_index_sha256 reconciliation_index_sha256 directory_sha256 cards anchor local_portal_profile portal_profile_sha256 legacy_deploy_sha provider_ca_path provider_ca_sha256 provider_ipv4 exact_paths max_calls max_batches network_target_seconds owner_standing_read_only_approved all_known_other_callers_fenced known_inflight_zero historical_remote_stop_verified fresh_remote_dashboard_verified current_local_provider_callers_absent unknown_external_callers_accepted remaining_capacity_unknown roster_frozen no_retry no_publication no_metrics no_stoplists no_extra_history historical_fence_sha256 prior_zero_call_proof prior_success_proof".split())
      and s["version"]==3 and s["action"]=="CORE_HELD20_STANDING_SCOPE_V3" and timedelta(0)<=t-r.utc(s["checked_at"])<=timedelta(minutes=5)
      and t+timedelta(seconds=150)<r.utc(s["expires_at"])<=r.utc(s["checked_at"])+timedelta(hours=2)
      and r.utc(s["expires_at"])<=r.utc(s["owner_fence_until"]) and timedelta(0)<=t-r.utc(s["owner_attested_at"])<=timedelta(hours=1)
      and s["held18_review_sha256"]==review_pin and s["ledger_inspection_sha256"]==ledger_result_pin and s["ledger_closed_sha256"]==ledger_closed_pin
      and s["account"]==d["account"] and s["revision"]==d["revision"] and s["network_index_sha256"]==d["network_index_sha256"]
      and s["reconciliation_index_sha256"]==ix["reconciliation_index_sha256"] and s["cards"]==cards and s["anchor"] in cards
      and s["local_portal_profile"]==allowed and s["portal_profile_sha256"]==sha(r.enc(allowed)) and s["legacy_deploy_sha"]==c["legacy_sha"]
      and type(s["prior_zero_call_proof"]) is dict and s["prior_zero_call_proof"].get("previous_action")=="HELD18_ZERO_CALL_LOCAL_RELEASE_REHELD"
      and type(s["prior_success_proof"]) is dict and s["prior_success_proof"].get("previous_action")=="HELD20_TWO_READ_SUCCESS_CLOSED"
      and s["exact_paths"]==list(r.FOUR) and s["max_calls"]==8 and s["max_batches"]==2 and s["network_target_seconds"]==180 and s["fresh_remote_dashboard_verified"] is False
      and all(s[k] is True for k in ("owner_standing_read_only_approved","all_known_other_callers_fenced","known_inflight_zero","historical_remote_stop_verified",
         "current_local_provider_callers_absent","unknown_external_callers_accepted","remaining_capacity_unknown","roster_frozen","no_retry","no_publication","no_metrics","no_stoplists","no_extra_history")))
    for k in ("directory_sha256","owner_source_sha256","policy_source_sha256","historical_fence_sha256","provider_ca_sha256"):r.pin(s[k])
    need(re.fullmatch("[A-Za-z0-9_:-]{10,160}",s["owner_reference"]) and s["provider_ca_path"]=="/etc/ssl/certs/ca-certificates.crt")
    return s

def validate_result(r,result,batch,intent_hash,policy_pin,released_snapshot,prior):
    need(set(result)=={"outcome","http_status","method","tree_counts","after_snapshot_sha256","history","candidate_sha256","publication_allowed","held","reserved","provider_correlation_id"}
      and result["publication_allowed"] is False and result["candidate_sha256"] is None and result["provider_correlation_id"] is None
      and result["method"] in r.FOUR[:2] and (result["http_status"] is None or (type(result["http_status"])is int and 100<=result["http_status"]<=599))
      and re.fullmatch("[A-Z0-9_]+",result["outcome"]) and pin_status(result["after_snapshot_sha256"]))
    want=sha(r.enc([policy_pin,released_snapshot,"HELD18_AUTH_TREE_ONE_SHOT"]))
    requests=[dict(method=x,request=str(uuid5(NAMESPACE_URL,"CORE-held18-next:"+want+":"+x))) for x in r.FOUR[:2]]
    doc=dict(policy_sha256=policy_pin,before_snapshot_sha256=released_snapshot,requests=requests,publication_allowed=False,metrics_allowed=False,no_retry=True,no_olap=True)
    need(batch==dict(intent=doc,unknown_until_reconciled=True) and sha(r.enc(doc))==intent_hash)
    rows=result["history"];old={x["request"]:x for x in prior};found={x["request"]:x for x in rows}
    need(len(prior)==len(old)==18 and len(rows)==len(found) and len(rows) in (19,20) and all(found.get(k)==v for k,v in old.items()))
    count=len(rows)-18;need(set(found)-set(old)=={x["request"] for x in requests[:count]} and all(found[x["request"]]["method"]==x["method"] for x in requests[:count]))
    counts=result["tree_counts"]
    if counts is not None:
        need(set(counts)=={"EXACT_PAIR_UID","EXACT_PAIR_NO_UID","HOLD_NO_EXACT_PAIR","HOLD_DUPLICATE_PAIR","HOLD_DUPLICATE_UID"}
             and all(type(x)is int and 0<=x<=14 for x in counts.values()) and sum(counts.values())==14 and count==2)
    if result["outcome"]=="TREE_DIAGNOSTIC_OK":need(counts is not None and counts["EXACT_PAIR_UID"]+counts["EXACT_PAIR_NO_UID"]==14 and result["http_status"] is None)
    if result["outcome"]=="KNOWN_5XX":need(result["http_status"] in (500,502,503,504) and result["method"]==requests[count-1]["method"] and counts is None)
    return count
def pin_status(x):return type(x)is str and re.fullmatch("[a-f0-9]{64}",x)

def execute(mode,*args):
    ctx=context(*args[:-2]);fd,root,r,b,op,rr,c,v,code,co,guard,m,ids,docker,eng,stack,d,commit,credential,cards,ix,allowed,earlier,success=ctx
    scope_file,scope_pin=args[-2:];started=False;released=False;cid=None;relay_proc=None;client=None;egress=None;target=None;before=None;status=None
    container="wokker-core-held20-standing-"+uuid4().hex[:12]
    try:
        s=validate_scope(r,r.decode(b.private(Path(scope_file),r.pin(scope_pin))),c,d,cards,ix,allowed,args[9],args[12],args[13],now())
        recon=root/"iiko-core-reconciled-authority-evidence"
        ri=r.decode(b.private(recon/"index.json",ix["reconciliation_index_sha256"]));it=r.decode(b.private(recon/"intent.json",ri["intent_sha256"]))
        need(s["prior_zero_call_proof"]==earlier and s["prior_success_proof"]==success and s["owner_reference"] not in (earlier["previous_owner_reference"],success["previous_owner_reference"]) and s["historical_fence_sha256"]==it["fence_sha256"] and it["fence"]["legacy_deploy_sha"]==c["legacy_sha"])
        ca=ca_bytes(s["provider_ca_path"],s["provider_ca_sha256"]);bm=module(Path(c["bridge"])/"private_tls_bridge.py",BRIDGE_SHA)
        ip=bm.safe_ip(s["provider_ipv4"]);need(ip in {x[4][0] for x in socket.getaddrinfo(bm.HOST,443,socket.AF_INET,socket.SOCK_STREAM)})
        values=b.decode(b.private(credential,owner=UID,limit=16384))
        try:
            need(set(values)=={"binding","credentials"} and sha(values["binding"].encode())==commit["binding_sha256"])
            v.verify(values["credentials"],dict(credential_fingerprint=commit["credential_fingerprint"],company_fingerprint=commit["company_fingerprint"]),values["binding"])
        finally:values.clear()
        if mode=="--check":print("CORE_HELD20_STANDING_HOST_READY_OFF_NO_DATABASE",flush=True);return
        guard(docker);started=True;stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never","ledger",timeout=100)
        fresh=dict(c);fresh.pop("ledger_cid",None);_,_,cid,_,_=co.setup_gate(rr,fresh,guard)
        def psql(sql):return r.decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",r.DB,inp=sql.encode(),timeout=30))
        before=psql(inspect_sql(r,commit));need(before["same"] is before["held"] is True and before["reserved"] is False
          and before["snapshot"]==d["held_snapshot_sha256"] and before["attempts"]==d["prior_rows"])
        sql=release_review_sql(r,commit,before);review=psql(sql)
        need(review["held"] is False and review["snapshot"]!=before["snapshot"] and psql(inspect_sql(r,commit))["snapshot"]==before["snapshot"]
             and sorted(({k:v for k,v in x.items() if k!="request"} for x in before["attempts"]),key=lambda x:x["digest"])==review["attempts"])
        st=docker("run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
             "--user","10011:10011","--log-driver","none","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
             "--entrypoint","stat",ids["collector"],"-Lc","%d|%i|%u","/run/postgresql/.s.PGSQL.5432")
        dev,ino,suid=map(int,st.decode().strip().split("|"));need(dev>0 and ino>0 and suid==999)
        guard(docker,{cid});d18=r.decode(b.private(Path(args[8]),args[9]));need(previous_zero_call(r,root,d18,args[9])==earlier and successful_twenty(r,b,root,d18,args[9],earlier)==success);need(validate_scope(r,r.decode(b.private(Path(scope_file),scope_pin)),c,d,cards,ix,allowed,args[9],args[12],args[13],now())==s)
        os.mkdir(TARGET,0o700,dir_fd=fd);os.fsync(fd);target=root/TARGET;state=target/"state";state.mkdir(mode=0o700);os.chown(state,UID,UID)
        policy_file=target/"runtime-policy.json";ca_file=target/"provider-ca.pem";put(ca_file,ca,0,0o444)
        policy={k:s[k] for k in ("checked_at","expires_at","owner_reference","network_index_sha256","max_batches","owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted","roster_frozen","no_publication","no_metrics","no_stoplists","no_extra_history")}
        policy.update(version=1,mode=STANDING,scope_sha256=scope_pin,reconciliation_index_sha256=ix["reconciliation_index_sha256"],account=d["account"],revision=d["revision"],
          credential_fingerprint=d["credential_fingerprint"],company_fingerprint=d["company_fingerprint"],binding_sha256=d["binding_sha256"],
          released_snapshot_sha256=review["snapshot"],prior_rows=before["attempts"],cards=cards,anchor=s["anchor"],ca_path="/qualification/provider-ca.pem",
          ca_sha256=s["provider_ca_sha256"],socket_dir="/run/postgresql",port=5432,device=dev,inode=ino,socket_uid=suid,database_oid=d["database_oid"],
          state_dir="/runtime-state",provider_ipv4=ip,limits=list(r.LIMITS),max_calls_per_batch=4,exact_paths=list(r.FOUR),network_target_seconds=180)
        raw=r.enc(policy);need(len(raw)<=16384);pp=put(policy_file,raw,UID)
        final=sql[:-len("ROLLBACK;\n")]+"COMMIT;\n"
        put(target/"intent.json",r.enc(dict(version=1,action="HELD20_STANDING_TWO_BATCHES_NO_REPLAY",scope_sha256=scope_pin,policy_sha256=pp,review_sha256=args[9],
          prior_success_sha256=success["previous_sha256"],prior_zero_call_sha256=earlier["previous_sha256"],before_snapshot_sha256=before["snapshot"],released_snapshot_sha256=review["snapshot"],release_sql_sha256=sha(final.encode()),publication_allowed=False)));sync_dir(target)
        released=True;need(psql(final)==review);put(target/"release-result.json",r.enc(review));sync_dir(target)
        egress=Path("/dev/shm")/("wokker-core-held20-standing-"+uuid4().hex[:12]);egress.mkdir(mode=0o750);os.chown(egress,0,UID);egress.chmod(0o750)
        def launch(argv,log):
            f=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
            with os.fdopen(f,"wb") as w:return sp.Popen(argv,env=ENV,stdin=sp.DEVNULL,stdout=w,stderr=sp.DEVNULL)
        guard(docker,{cid});relay_proc=launch(["/usr/bin/python3","-I","-B",str(code/"core_standing_relay.py"),"--serve",str(Path(c["bridge"])/"private_tls_bridge.py"),str(policy_file),pp,str(egress)],target/"relay.log")
        for _ in range(100):
            if (egress/"https.sock").exists():break
            need(relay_proc.poll() is None);time.sleep(.1)
        else:raise ValueError("HOLD")
        guard(docker,{cid});client=launch(args_for(c,m,ids,code,policy_file,ca_file,state,credential,egress,container,pp),target/"worker.log")
        guard.allow_public_retirement()
        print("CORE_HELD20_STANDING_RUNTIME_STARTED_PRIVATE_NO_PUBLICATION "+pp,flush=True)
        while client.poll() is None:
            need(relay_proc.poll() in (None,0) and now()<r.utc(s["expires_at"]))
            guard(docker,{cid},("/"+container,ids["collector"]));time.sleep(.5)
        status=client.returncode
    finally:
        try:
            if relay_proc is not None and relay_proc.poll() is None:relay_proc.terminate();relay_proc.wait(timeout=5)
        finally:
            try:
                if started:
                    try:
                        rows=eng("ps","-aq","--filter","name=^/"+container+"$")
                        if rows:
                            row,=r.decode(docker("inspect",rows));need(row["Name"]=="/"+container and row["Image"]==ids["collector"] and not row["HostConfig"]["Privileged"]);docker("rm","-f",rows)
                        if client is not None and client.poll() is None:client.terminate();client.wait(timeout=5)
                        if released:
                            after=psql(r.rehold_sql(commit));need(after["held"] is True)
                            by={x["digest"]:x for x in after["attempts"]}
                            need(all(by.get(x["digest"])=={k:v for k,v in x.items() if k!="request"} for x in before["attempts"]))
                            need(20<=len(by)<=28)
                            print("CORE_HELD20_STANDING_REHELD_NO_REPLAY "+str(len(by)),flush=True)
                            put(target/"reheld-result.json",r.enc(after));sync_dir(target)
                    finally:
                        cid=cid or stack("ps","-q","ledger").decode().strip()
                        if cid:
                            row,=r.decode(docker("inspect",cid));need(row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                            stack("stop","--timeout","30","ledger");need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
                        guard(docker)
                if target is not None and released:
                    put(target/"closed.json",r.enc(dict(version=1,held=True,ledger_stopped=True,publication_allowed=False,worker_exit=status)));sync_dir(target)
            finally:
                if egress is not None:
                    sock=egress/"https.sock"
                    if sock.exists():need(stat.S_ISSOCK(sock.lstat().st_mode));sock.unlink()
                    egress.rmdir()
                os.close(fd)
    need(status==0)
    print("CORE_HELD20_STANDING_CLOSED_NO_PUBLICATION",flush=True)
def review_only(*args):
    ctx=context(*args)
    try:
        r=ctx[2];allowed=ctx[-3];success=ctx[-1]
        print("CORE_HELD20_STANDING_REVIEW_READY_NO_DATABASE_NO_PROVIDER",success["previous_sha256"],sha(r.enc(allowed)),flush=True)
    finally:os.close(ctx[0])
def stop_signal(*_):raise KeyboardInterrupt()
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_HELD20_STANDING_HOST_OFF_NO_DATABASE_NO_PROVIDER")
    else:
        try:
            signal.signal(signal.SIGTERM,stop_signal);signal.signal(signal.SIGINT,stop_signal)
            if sys.argv[1]=="--review":need(len(sys.argv)==19);review_only(*sys.argv[2:])
            elif sys.argv[1]=="--prepare":need(len(sys.argv)==28);prepare(*sys.argv[2:])
            elif sys.argv[1] in ("--check","--execute"):need(len(sys.argv)==21);execute(*sys.argv[1:])
            else:raise ValueError("HOLD")
        except BaseException:print("CORE_HELD18_TWO_READ_HOST_HOLD_NO_REPLAY",flush=True);raise SystemExit(78) from None
