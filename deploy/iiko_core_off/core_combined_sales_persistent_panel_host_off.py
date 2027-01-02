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
TARGET="iiko-core-persistent-standing-evidence-v1"
POLICY_MAX_BYTES=384*1024  # exact standing policy, bounded history (1000 rows)
LIVE_READER_QUALIFIED=True  # exact reviewed runtime-v2 cohort accepts live proof; actual approval still required
CODE_PINS={"core_persistent_successor_chain_off.py":"79291809cf2fcb061bc9b65940955d7995750a47001d8993289ceafa90ac3fb2","core_sales_standing_publication_off.py":"9f131048325bf90c5d529e5e3e13c9c561ee2bedcfd975e916e04504561bc39d","core_sales_day_index_off.py":"5cc28f66d6718c989401f6ad02923620c030edb7d5bd7db011e7cc4445fb8afa","core_persistent_scoped_publisher_off.py":"b2a4e72e4ce878ce3f5740a2a7f8ee2992d7038ee3e1e924434fe6553d1ec145","core_standing_supervisor_off.py":"8789902ff66d86cb4a2298a8b6fc662d8454c4f1843fde99b9b7d4a95bf17627","core_standing_handoff_ack_off.py":"030cc1fd1b227e3ae8dde3b67bff15b4db6ba9df6763cca9714ede6cd8c0d917","core_standing_live_handoff_off.py":"42471cbc1699726f7126f61015ddf18511a288714f7184243bb8b96b92353978","core_combined_standing_materializer_off.py":"f7568dea537eccb6d6eed4fc79c98a6ff43425da9fcb5a844752577bf6b510bf","core_automatic_runtime_off.py":"046d8cfd2f01d999b848af9b183e952f795cde0264fe009e682ca0551080bd61","core_standing_relay.py":"c1d6ecf71573386ca6d898fd4e3a0d1ebdcad2d03ea4a916c32d53bb17f7d27f","core_automatic_plan_off.py":"f8af83145f835652a89ba1eff0fa8a75e148eb26ef499c60661987e1ec00a77b","core_network_receipt_metrics.py":"97aa7c0974f231de93f9cdf40b340309bee8de1090913a9904277474186ab335","core_network_grouped.py":"8a6a52bec1ef7f62fc012291ae0d7ed336e75de1b4fb7e02300c595acc8fbd24","core_network_revenue_worker.py":"70e805141e7e5cfb1b791ff8ebbd790e414e1715756ba67cd4a3259fc6ec4563","core_network_revenue_release.py":"f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba","revenue_warmup_fixture.py":"c9eba48414aadbe60ac7900dbda447a6e09c0acbc4f371733a7b81aeba6eb541","core_identity_map_diagnostics.py":"8a3ad63156b103fd4bca1fc13cae6b926a3c2f0ec3be447e84157699b3040672","core_revenue_release.py":"b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128","core_standing_coexist.py":"420a3b9a34c2ac3cbfe8219e7b3a65c572e631071a6bfe29aedf537a9922609e","core_held18_two_read_worker_off.py":"d8660c4992348e36326ba33370008f318cbd5e392e4a4f16441909a099a66fa9","core_held20_standing_runtime_off.py":"532331e92fae3730e0faa7cbcacd12fcc9de76690f67cb530b6b0dec26817fa1","core_combined_sales_metrics_off.py":"b4917d9da98eda9f4933dca2aa39510eebb2646e7897e67778b02efab8bb4717","core_combined_sales_runtime_off.py":"3afcc6bb2f796c8358f14158fec7a9e8eaf187c6356611a591e6d815b5c090c8","core_combined_sales_relay_off.py":"359094173c74620b2bd3f8fc9a4cb7f97567a8e1cf02579647a7e0d59c19ff35","core_combined_sales_refresh_plan_off.py":"5044739a9aee5d0d17b77148cb26b63b4c7439baaf7ad144cd141ac49e5a9c91","core_combined_sales_persistent_runtime_off.py":"588905c6c53bdea41fcbdfa6b0cf4dd5ca9f907d11dcb81d193c6a7b3c41f72a","core_combined_sales_persistent_relay_off.py":"1beff2940e3a6b2bf93f088828be5b7b5bb282fd83f3c04c410e632e914a1323"}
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
SUCCESSOR_REVIEW_SHA="1e81414f67a5e634acb7ccce0bc219858dbfe5c4be9c29ab4b254a9ead43e597"
LEDGER_INSPECT_SHA="e764f139736b1bbe594b914f7c9f8859d8e1c891ccaefa1067308e49e172b646"
LOCAL_SHA="4c8e0f17896b2aaed045cd4103e8d0d989778d28834281071b743ff4925a309f"
IDENTITY_SHA="988e402e1d955e1cec172d4fb8e41dff83223a6eab69ad0f2481b590352d50c2"
BASE_RELEASE_SHA="b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128"
STANDING="CORE_COMBINED_METRICS_PERSISTENT_ACK_READ_ONLY"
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
    """Rollback-only exact initial held38 release rehearsal; no executor."""
    n=len(seed["attempts"]);need(seed["held"] is True and seed["reserved"] is False and seed["same"] is True and 38<=n<=994)
    need(seed["account"]==commit["account"] and seed["revision"]==commit["new_revision"])
    snap=r.pin(seed["snapshot"]);ac=r.uid(commit["account"]);rev=r.uid(commit["new_revision"])
    hashes=sorted(r.pin(x["digest"]) for x in seed["attempts"]);need(len(set(hashes))==n)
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
 IF ({r.SNAPSHOT}) IS DISTINCT FROM '{snap}' OR (SELECT count(*) FROM wokker_iiko_admission.attempt)<>{n}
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

def args_for(c,m,ids,code,policy,ca,state,credential,egress,ackdir,control,name,pin):
    args=["docker","--config",str(Path(c["work"])/"cli"),"--host=unix:///var/run/docker.sock","run","--rm","--name",name,
       "--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
       "--user","10011:10011","--cpus","1","--memory","512m","--memory-swap","512m","--pids-limit","64",
       "--ulimit","core=0:0","--log-driver","none","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777",
       "--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly"]
    for path,dest,ro in ((c["bridge"],"/bridge",True),(code,"/runtime",True),(policy,"/qualification/combined-standing-policy.json",True),
         (ca,"/qualification/provider-ca.pem",True),(state,"/runtime-state",False),
         (credential,"/reconciled/credentials.json",True),(egress,"/egress",True),(ackdir,"/handoff-ack",True),(control,"/standing-control",True)):
        args+=["--mount",f"type=bind,src={path},dst={dest}"+(",readonly" if ro else "")]
    args+=["--entrypoint","python",ids["collector"],"-I","-B","/runtime/core_combined_sales_persistent_runtime_off.py","--serve","/qualification/combined-standing-policy.json",pin]
    need(args[-2]=="/qualification/combined-standing-policy.json" and sum("dst=/qualification/combined-standing-policy.json," in x for x in args)==1 and sum("dst=/handoff-ack,readonly" in x for x in args)==1 and sum("dst=/standing-control,readonly" in x for x in args)==1)
    return args

def ca_bytes(p,expected):
    p=Path(p);st=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==0
        and not st.st_mode&0o022 and 0<st.st_size<=2_000_000)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:raw=f.read(2_000_001)
    need(0<len(raw)<=2_000_000 and sha(raw)==expected);return raw


def recovery_read(path,owner,mode,limit=POLICY_MAX_BYTES):
    p=Path(path);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==owner and stat.S_IMODE(m.st_mode)==mode and m.st_nlink==1 and 0<m.st_size<=limit)
        data=f.read(limit+1);need(len(data)==m.st_size);return data
def recovery_enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def recovery_doc(data):
    def pairs(xs):d=dict(xs);need(len(d)==len(xs));return d
    q=json.loads(data,object_pairs_hook=pairs);need(recovery_enc(q)==data);return q
def recovery_record(root,path,base,original_pin):
    """Prove zero new durable rows AND zero provider streams. Never replay."""
    root=Path(root);path=Path(path);d=path.lstat()
    need(path.parent==root and path.resolve()==path and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and stat.S_IMODE(d.st_mode)==0o700
      and sha(recovery_enc(base))==original_pin and base["provider_allowed"] is base["publication_allowed"] is False)
    names={"combined-standing-policy.json","provider-ca.pem","intent.json","release-result.json","reheld-result.json","closed.json","worker.log","relay.log","state","standing-control","handoff-ack","handoff-private"}
    need({x.name for x in path.iterdir()}==names)
    files={}
    for n in names-{"state","standing-control","handoff-ack","handoff-private"}:
        owner=UID if n=="combined-standing-policy.json" else 0
        files[n]=recovery_read(path/n,owner,0o444 if n=="provider-ca.pem" else 0o400,2_000_000 if n=="provider-ca.pem" else POLICY_MAX_BYTES)
    for n,uid,gid,mode,contents in (("state",UID,UID,0o700,{"owner.lock"}),("standing-control",0,UID,0o750,{"control.json"}),("handoff-ack",0,UID,0o750,set()),("handoff-private",0,0,0o700,set())):
        p=path/n;st=p.lstat();need(p.resolve()==p and stat.S_ISDIR(st.st_mode) and st.st_uid==uid and st.st_gid==gid and stat.S_IMODE(st.st_mode)==mode and {x.name for x in p.iterdir()}==contents)
    lock=path/"state/owner.lock";st=lock.lstat();need(lock.resolve()==lock and stat.S_ISREG(st.st_mode) and st.st_uid==UID and stat.S_IMODE(st.st_mode)==0o600 and st.st_nlink==1 and st.st_size==0)
    import fcntl
    fd=os.open(lock,os.O_RDONLY|os.O_NOFOLLOW)
    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    finally:os.close(fd)
    control=path/"standing-control/control.json";st=control.lstat();need(st.st_gid==UID)
    files["standing-control/control.json"]=recovery_read(control,0,0o440,4096)
    i=recovery_doc(files["intent.json"]);policy=recovery_doc(files["combined-standing-policy.json"]);l=recovery_doc(files["release-result.json"]);r=recovery_doc(files["reheld-result.json"]);c=recovery_doc(files["closed.json"])
    pp=sha(files["combined-standing-policy.json"]);old=[{k:v for k,v in x.items() if k!="request"} for x in base["prior_rows"]];old.sort(key=lambda x:x["digest"])
    need(i["action"]=="PERSISTENT_STANDING_NO_REPLAY" and i["version"]==1 and i["review_sha256"]==i["held38_proof_sha256"]==original_pin and i["policy_sha256"]==pp
      and i["before_snapshot_sha256"]==base["held_snapshot_sha256"]==r["snapshot"] and i["released_snapshot_sha256"]==l["snapshot"]==policy["released_snapshot_sha256"]
      and i["publication_allowed"] is False and i["scope_sha256"]==policy["scope_sha256"] and policy["held_proof_sha256"]==original_pin
      and policy["initial_count"]==base["initial_count"]==len(old) and policy["prior_rows"]==base["prior_rows"] and policy["account"]==base["account"] and policy["revision"]==base["revision"]
      and r["attempts"]==l["attempts"]==old and r["held"] is True and r["reserved"] is False and l["held"] is False and l["snapshot"]!=r["snapshot"]
      and c==dict(version=1,held=True,ledger_stopped=True,publication_allowed=False,worker_exit=78))
    need(files["relay.log"]==b"CORE_COMBINED_REFRESH_PRIVATE_RELAY_READY\n" and files["worker.log"]==b"CORE_COMBINED_REFRESH_HOLD_NO_REPLAY\n"
      and recovery_doc(files["standing-control/control.json"])==dict(format="WOKKER_CORE_STANDING_CONTROL_V1",policy_sha256=pp,state="RUN")
      and sha(files["provider-ca.pem"])==policy["ca_sha256"])
    arch=TARGET+"-preprovider-closed-"+sha(files["intent.json"])[:16]
    need(path.name in (TARGET,arch))
    return dict(format="WOKKER_PERSISTENT_PREPROVIDER_CLOSED_RECOVERY_V1",archive_name=arch,original_review_sha256=original_pin,attempts_total=len(old),held_snapshot_sha256=r["snapshot"],provider_streams=0,new_attempts=0,files_sha256={k:sha(v) for k,v in sorted(files.items())},owner_lock_empty=True,publication_allowed=False)
def recover_closed(original_file,original_pin,archive_or_live,approval_ref,output):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and re.fullmatch("[a-f0-9]{64}",original_pin) and re.fullmatch("[A-Za-z0-9_:-]{10,160}",approval_ref))
    root=Path("/mnt/wokker-db-secure");need(root.resolve()==root and root.is_mount() and root.stat().st_uid==0 and len(Path("/proc/swaps").read_text().splitlines())==1)
    # A provider-held service must already have been stopped for this update.
    q=sp.run(["/usr/bin/systemctl","is-active","wokker-core-persistent-standing.service"],capture_output=True,env=ENV,timeout=10)
    need(q.returncode!=0 and q.stdout.strip() in (b"inactive",b"failed"))
    raw=recovery_read(original_file,0,0o400);need(sha(raw)==original_pin);base=recovery_doc(raw)
    need("preprovider_recovery" not in base)
    path=root/(TARGET if archive_or_live=="LIVE" else archive_or_live);rec=recovery_record(root,path,base,original_pin)
    dest=root/rec["archive_name"];out=Path(output);need(out.parent==Path("/dev/shm") and out.resolve()==out and not out.exists())
    if path.name==TARGET:need(not dest.exists());os.rename(path,dest);sync_dir(root)
    else:need(path==dest and not (root/TARGET).exists())
    need(recovery_record(root,dest,base,original_pin)==rec)
    result=dict(base,preprovider_recovery=dict(rec,recovery_approval_reference=approval_ref));pin=put(out,recovery_enc(result));print("CORE_PERSISTENT_PREPROVIDER_CLOSED_RECOVERY_READY_NO_DATABASE_NO_PROVIDER",pin,rec["attempts_total"],rec["archive_name"],flush=True)
def recovery_base(root,doc):
    rec=doc["preprovider_recovery"];base={k:v for k,v in doc.items() if k!="preprovider_recovery"}
    need(re.fullmatch("[A-Za-z0-9_:-]{10,160}",rec["recovery_approval_reference"]))
    expected={k:v for k,v in rec.items() if k!="recovery_approval_reference"}
    need(re.fullmatch(TARGET+"-preprovider-closed-[a-f0-9]{16}",rec["archive_name"])
      and recovery_record(root,root/rec["archive_name"],base,rec["original_review_sha256"])==expected)
    return base
def successor_modules(code):
    d=module(code/"core_persistent_successor_chain_off.py",CODE_PINS["core_persistent_successor_chain_off.py"])
    m=module(code/"core_combined_standing_materializer_off.py",CODE_PINS["core_combined_standing_materializer_off.py"])
    h=module(code/"core_standing_live_handoff_off.py",CODE_PINS["core_standing_live_handoff_off.py"])
    a=module(code/"core_standing_handoff_ack_off.py",CODE_PINS["core_standing_handoff_ack_off.py"])
    sys.path.insert(0,str(code))
    p=module(code/"core_sales_standing_publication_off.py",CODE_PINS["core_sales_standing_publication_off.py"])
    i=module(code/"core_sales_day_index_off.py",CODE_PINS["core_sales_day_index_off.py"])
    rr=module(code/"core_persistent_scoped_publisher_off.py",CODE_PINS["core_persistent_scoped_publisher_off.py"])
    return d,m,h,a,p,i,rr
def resolve_review(root,doc,code,r,depth=0,require_current=True):
    need(depth<=30)
    if doc.get("format")!="WOKKER_PERSISTENT_SUCCESSOR_REVIEW_CHAIN_V1":
        base=recovery_base(root,doc);return base,base,[]
    need(set(doc)=={"format","previous_review","previous_review_sha256","persistent_predecessor","recovery_approval_reference"} and re.fullmatch("[A-Za-z0-9_:-]{10,160}",doc["recovery_approval_reference"]))
    previous=doc["previous_review"];previous_pin=r.pin(doc["previous_review_sha256"]);need(sha(r.enc(previous))==previous_pin)
    base,initial,archives=resolve_review(root,previous,code,r,depth+1,False)
    rec=doc["persistent_predecessor"];name=rec["archive_name"];need(re.fullmatch(TARGET+"-completed-[a-f0-9]{16}",name) and name not in archives)
    d,m,h,a,p,i,rr=successor_modules(code)
    observed,derived=d.qualify(m,r,h,a,p,i,rr,root,root/name,base,previous_pin,require_current);need(observed==rec)
    return derived,initial,archives+[name]
def archive_set(root,archives):
    need(set(archives)=={x.name for x in root.glob(TARGET+"-completed-*")})
def successor_closed(previous_file,previous_pin,archive_or_live,approval_ref,output,code):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and re.fullmatch("[a-f0-9]{64}",previous_pin) and re.fullmatch("[A-Za-z0-9_:-]{10,160}",approval_ref))
    root=Path("/mnt/wokker-db-secure");need(root.resolve()==root and root.is_mount() and root.stat().st_uid==0 and len(Path("/proc/swaps").read_text().splitlines())==1)
    q=sp.run(["/usr/bin/systemctl","is-active","wokker-core-persistent-standing.service"],capture_output=True,env=ENV,timeout=10)
    need(q.returncode!=0 and q.stdout.strip() in (b"inactive",b"failed"))
    code=code_dir(code);r=module(code/"core_network_revenue_release.py",CODE_PINS["core_network_revenue_release.py"])
    raw=recovery_read(previous_file,0,0o400);need(sha(raw)==previous_pin);previous=recovery_doc(raw)
    base,_,archives=resolve_review(root,previous,code,r,require_current=False)
    path=root/(TARGET if archive_or_live=="LIVE" else archive_or_live);d,m,h,a,p,i,rr=successor_modules(code)
    rec,derived=d.qualify(m,r,h,a,p,i,rr,root,path,base,previous_pin);name=rec["archive_name"];dest=root/name
    need(name not in archives and set(archives)|({name} if path==dest else set())=={x.name for x in root.glob(TARGET+"-completed-*")})
    out=Path(output);need(out.parent==Path("/dev/shm") and out.resolve()==out and not out.exists())
    if path.name==TARGET:need(not dest.exists());os.rename(path,dest);sync_dir(root)
    else:need(path==dest and not (root/TARGET).exists())
    need(d.qualify(m,r,h,a,p,i,rr,root,dest,base,previous_pin)==(rec,derived))
    result=dict(format="WOKKER_PERSISTENT_SUCCESSOR_REVIEW_CHAIN_V1",previous_review=previous,previous_review_sha256=previous_pin,persistent_predecessor=rec,recovery_approval_reference=approval_ref)
    raw=r.enc(result);need(len(raw)<=POLICY_MAX_BYTES);pin=put(out,raw)
    print("CORE_PERSISTENT_COMPLETED_SUCCESSOR_READY_NO_DATABASE_NO_PROVIDER",pin,derived["initial_count"],name,flush=True)
def context(review_script,operator,refresh,cfg,cfg_pin,src,luks,code,review_file,review_pin,review_module,held38_file,held38_pin,prior_metrics_scope,prior_metrics_scope_pin,primary_id,side_id,reader_id,portal_image):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));code=code_dir(code)
    r=module(code/"core_network_revenue_release.py",CODE_PINS["core_network_revenue_release.py"])
    b=module(review_script,REVIEW_SHA);op=module(operator,OP_SHA);rr=op.module(refresh,op.REFRESH_SHA)
    c=rr.config(cfg,r.pin(cfg_pin));src=op.sources(src);v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    root=Path(c["vault"]);fd=v.vault_fd(root,luks)
    try:
        need(TARGET not in os.listdir(fd))
        hr=module(review_module,SUCCESSOR_REVIEW_SHA);new_review=r.decode(b.private(Path(review_file),r.pin(review_pin),limit=POLICY_MAX_BYTES));d,initial,archives=resolve_review(root,new_review,code,r);archive_set(root,archives)
        need(initial==hr.qualify(hr.load(code/"core_combined_standing_materializer_off.py"),r,root,held38_file,r.pin(held38_pin),prior_metrics_scope,r.pin(prior_metrics_scope_pin),d["root_intent_sha256"],d["closed_sha256"],d["reheld_sha256"],d["policy_sha256"]) and d["provider_allowed"] is d["publication_allowed"] is False)
        ix,commit,credential,oldheld,cards=network_chain(r,b,root,d["network_index_sha256"])
        need(d["account"]==commit["account"] and d["revision"]==commit["new_revision"] and all(d[k]==commit[k] for k in ("credential_fingerprint","company_fingerprint","binding_sha256","database_oid"))
             and d["cards"]==cards and len(cards)==14 and len(d["prior_rows"])==d["initial_count"] and 38<=d["initial_count"]<=994)
        co=module(code/"core_standing_coexist.py",CODE_PINS["core_standing_coexist.py"])
        allowed=co.actual_full_cohort(root,c["work"],primary_id,side_id,reader_id,portal_image)
        guard=co.Guard(root,allowed);m,ids,docker,eng,stack=co.installed(op,rr,c,guard)
        return fd,root,r,b,op,rr,c,v,code,co,guard,m,ids,docker,eng,stack,d,commit,credential,cards,ix,allowed,hr
    except BaseException:os.close(fd);raise

def scope_record(r,c,commit,d,cards,ix,allowed,review_pin,held38_pin,prior_metrics_scope_pin,directory_pin,authority,authority_pin,owner_utc,owner_ref,policy_source,cap,dns,t,standing):
    standing.validate_authority(authority);need(standing.current_authority(authority,t)==authority_pin and r.pin(authority_pin))
    a=r.utc(owner_utc);need(timedelta(0)<=t-a<=timedelta(hours=1) and authority["approved_at"]==a.isoformat() and authority["owner_reference"]==owner_ref
      and authority["allow_known_finite_429_new_generation"] is False and (LIVE_READER_QUALIFIED or authority["allow_live_scoped_reader_transfer"] is False) and all(authority[k]==d[k] for k in ("account","revision","credential_fingerprint","company_fingerprint","binding_sha256")))
    for k in (review_pin,held38_pin,prior_metrics_scope_pin,directory_pin,policy_source):r.pin(k)
    need(cap["local_extra_roots"] is False and dns["dns_only"] is True and dns["host"]=="api-ru.iiko.services" and dns["port"]==443
      and dns["selected_ipv4"] in dns["public_ipv4"] and all(t-timedelta(minutes=2)<=r.utc(x["checked_at"])<=t for x in (cap,dns)))
    selected=commit["diagnostic_map"]["selected"];anchor={k:selected[k] for k in ("key","name","code","digest")};need(anchor in cards)
    n=d["initial_count"];need(38<=n<=994)
    return dict(version=1,action="CORE_PERSISTENT_STANDING_SCOPE_V1",checked_at=t.isoformat(),standing_authority=authority,standing_authority_sha256=authority_pin,owner_reference=owner_ref,owner_attested_at=a.isoformat(),
       policy_source_sha256=policy_source,successor_review_sha256=review_pin,prior_held38_review_sha256=held38_pin,prior_metrics_scope_sha256=prior_metrics_scope_pin,
       account=d["account"],revision=d["revision"],network_index_sha256=d["network_index_sha256"],reconciliation_index_sha256=ix["reconciliation_index_sha256"],
       directory_sha256=directory_pin,cards=cards,anchor=anchor,local_portal_profile=allowed,portal_profile_sha256=sha(r.enc(allowed)),
       legacy_deploy_sha=c["legacy_sha"],provider_ca_path="/etc/ssl/certs/ca-certificates.crt",provider_ca_sha256=r.pin(cap["ca_sha256"]),provider_ipv4=dns["selected_ipv4"],
       exact_paths=[*r.FOUR,r.FOUR[0],r.FOUR[-1]],exact_stages=["AUTH","TREE","METADATA","PAYMENT_NET_CHECKS","AUTH_REFRESH","INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT"],initial_count=n,
       max_generations=(1000-n)//6,target_network_seconds=180,owner_standing_read_only_approved=True,all_known_other_callers_fenced=True,known_inflight_zero=True,
       historical_remote_stop_verified=True,fresh_remote_dashboard_verified=False,current_local_provider_callers_absent=True,
       unknown_external_callers_accepted=True,remaining_capacity_unknown=True,roster_frozen=True,no_retry=True,no_publication=True,no_stoplists=True,no_extra_history=True)

def prepare(*args):
    ctx=context(*args[:-9]);fd,root,r,b,op,rr,c,v,code,co,guard,m,ids,docker,eng,stack,d,commit,credential,cards,ix,allowed,hr=ctx
    directory_file,directory_pin,old_scope,authority_file,authority_pin,owner_utc,owner_ref,policy_source,output=args[-9:]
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
        standing=module(code/"core_standing_supervisor_off.py",CODE_PINS["core_standing_supervisor_off.py"]);authority=r.decode(b.private(Path(authority_file),r.pin(authority_pin)))
        s=scope_record(r,c,commit,d,cards,ix,allowed,args[9],args[12],args[14],directory_pin,authority,authority_pin,owner_utc,owner_ref,policy_source,cap,dns,t,standing)
        need(owner_ref!=d["previous_owner_reference"]);s["historical_fence_sha256"]=r.pin(it["fence_sha256"]);s["prior_held_snapshot_sha256"]=d["held_snapshot_sha256"]
        out=Path(output);need(out.parent==Path("/dev/shm"));print("CORE_PERSISTENT_STANDING_SCOPE_READY_OFF_NO_PROVIDER",put(out,r.enc(s)),flush=True)
    finally:os.close(fd)

def validate_scope(r,s,c,d,cards,ix,allowed,review_pin,held38_pin,prior_metrics_scope_pin,t,standing,fresh=True):
    need(set(s)==set("version action checked_at standing_authority standing_authority_sha256 owner_reference owner_attested_at policy_source_sha256 successor_review_sha256 prior_held38_review_sha256 prior_metrics_scope_sha256 account revision network_index_sha256 reconciliation_index_sha256 directory_sha256 cards anchor local_portal_profile portal_profile_sha256 legacy_deploy_sha provider_ca_path provider_ca_sha256 provider_ipv4 exact_paths exact_stages initial_count max_generations target_network_seconds owner_standing_read_only_approved all_known_other_callers_fenced known_inflight_zero historical_remote_stop_verified fresh_remote_dashboard_verified current_local_provider_callers_absent unknown_external_callers_accepted remaining_capacity_unknown roster_frozen no_retry no_publication no_stoplists no_extra_history historical_fence_sha256 prior_held_snapshot_sha256".split())
      and s["version"]==1 and s["action"]=="CORE_PERSISTENT_STANDING_SCOPE_V1" and timedelta(0)<=t-r.utc(s["checked_at"]) and (not fresh or t-r.utc(s["checked_at"])<=timedelta(minutes=5))
      and timedelta(0)<=t-r.utc(s["owner_attested_at"]) and (not fresh or t-r.utc(s["owner_attested_at"])<=timedelta(hours=1)) and s["successor_review_sha256"]==review_pin and s["prior_held38_review_sha256"]==held38_pin and s["prior_metrics_scope_sha256"]==prior_metrics_scope_pin
      and s["account"]==d["account"] and s["revision"]==d["revision"] and s["network_index_sha256"]==d["network_index_sha256"] and s["reconciliation_index_sha256"]==ix["reconciliation_index_sha256"]
      and s["cards"]==cards and s["anchor"] in cards and s["local_portal_profile"]==allowed and s["portal_profile_sha256"]==sha(r.enc(allowed)) and s["legacy_deploy_sha"]==c["legacy_sha"]
      and s["prior_held_snapshot_sha256"]==d["held_snapshot_sha256"] and s["initial_count"]==d["initial_count"] and s["max_generations"]==(1000-d["initial_count"])//6
      and s["exact_paths"]==[*r.FOUR,r.FOUR[0],r.FOUR[-1]] and s["exact_stages"]==["AUTH","TREE","METADATA","PAYMENT_NET_CHECKS","AUTH_REFRESH","INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT"] and s["target_network_seconds"]==180 and s["fresh_remote_dashboard_verified"] is False
      and all(s[k] is True for k in ("owner_standing_read_only_approved","all_known_other_callers_fenced","known_inflight_zero","historical_remote_stop_verified","current_local_provider_callers_absent","unknown_external_callers_accepted","remaining_capacity_unknown","roster_frozen","no_retry","no_publication","no_stoplists","no_extra_history")))
    authority=standing.validate_authority(s["standing_authority"])
    need(standing.current_authority(authority,t)==s["standing_authority_sha256"] and authority["owner_reference"]==s["owner_reference"] and authority["approved_at"]==s["owner_attested_at"]
      and authority["allow_known_finite_429_new_generation"] is False and all(authority[k]==d[k] for k in ("account","revision","credential_fingerprint","company_fingerprint","binding_sha256")))
    for k in ("directory_sha256","policy_source_sha256","historical_fence_sha256","provider_ca_sha256"):r.pin(s[k])
    need(s["provider_ca_path"]=="/etc/ssl/certs/ca-certificates.crt")
    return s

def initial_due(r,seed):
    def d(x):
        if x=="-infinity":return datetime.min.replace(tzinfo=timezone.utc)
        if x=="infinity":return datetime.max.replace(tzinfo=timezone.utc)
        return r.utc(x)
    return max(d(seed["account_not_before_utc"]),d(seed["observed_at_utc"]),*(d(x["not_before_utc"]) for x in seed["bucket_times"]))
def execute(mode,*args):
    ctx=context(*args[:-2]);fd,root,r,b,op,rr,c,v,code,co,guard,m,ids,docker,eng,stack,d,commit,credential,cards,ix,allowed,hr=ctx
    scope_file,scope_pin=args[-2:];started=False;released=False;cid=None;relay_proc=None;client=None;egress=None;target=None;before=None;status=None
    container="wokker-core-held38-refresh-"+uuid4().hex[:12]
    try:
        standing=module(code/"core_standing_supervisor_off.py",CODE_PINS["core_standing_supervisor_off.py"]);s=validate_scope(r,r.decode(b.private(Path(scope_file),r.pin(scope_pin))),c,d,cards,ix,allowed,args[9],args[12],args[14],now(),standing)
        recon=root/"iiko-core-reconciled-authority-evidence"
        ri=r.decode(b.private(recon/"index.json",ix["reconciliation_index_sha256"]));it=r.decode(b.private(recon/"intent.json",ri["intent_sha256"]))
        need(s["owner_reference"]!=d["previous_owner_reference"] and s["historical_fence_sha256"]==it["fence_sha256"] and it["fence"]["legacy_deploy_sha"]==c["legacy_sha"])
        ca=ca_bytes(s["provider_ca_path"],s["provider_ca_sha256"]);bm=module(Path(c["bridge"])/"private_tls_bridge.py",BRIDGE_SHA)
        ip=bm.safe_ip(s["provider_ipv4"]);need(ip in {x[4][0] for x in socket.getaddrinfo(bm.HOST,443,socket.AF_INET,socket.SOCK_STREAM)})
        values=b.decode(b.private(credential,owner=UID,limit=16384))
        try:
            need(set(values)=={"binding","credentials"} and sha(values["binding"].encode())==commit["binding_sha256"])
            v.verify(values["credentials"],dict(credential_fingerprint=commit["credential_fingerprint"],company_fingerprint=commit["company_fingerprint"]),values["binding"])
        finally:values.clear()
        if mode=="--check":print("CORE_PERSISTENT_STANDING_HOST_READY_OFF_NO_DATABASE",flush=True);return
        guard(docker);started=True;stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never","ledger",timeout=100)
        fresh=dict(c);fresh.pop("ledger_cid",None);_,_,cid,_,_=co.setup_gate(rr,fresh,guard)
        def psql(sql):return r.decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",r.DB,inp=sql.encode(),timeout=30))
        before=psql(inspect_sql(r,commit));need(before["same"] is before["held"] is True and before["reserved"] is False
          and before["snapshot"]==d["held_snapshot_sha256"] and before["attempts"]==d["prior_rows"])
        due=initial_due(r,before)
        need(due!=datetime.max.replace(tzinfo=timezone.utc))
        if due>now():print("CORE_PERSISTENT_STANDING_WAIT_INITIAL_DURABLE_COOLDOWN",flush=True)
        while due>now():
            standing.current_authority(s["standing_authority"],now());guard(docker,{cid})
            observed=psql(inspect_sql(r,commit));need(observed["same"] is observed["held"] is True and observed["reserved"] is False and observed["snapshot"]==before["snapshot"] and observed["attempts"]==before["attempts"])
            time.sleep(max(.1,min(15,(due-now()).total_seconds())))
        sql=release_review_sql(r,commit,before);review=psql(sql)
        need(review["held"] is False and review["snapshot"]!=before["snapshot"] and psql(inspect_sql(r,commit))["snapshot"]==before["snapshot"]
             and sorted(({k:v for k,v in x.items() if k!="request"} for x in before["attempts"]),key=lambda x:x["digest"])==review["attempts"])
        st=docker("run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
             "--user","10011:10011","--log-driver","none","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
             "--entrypoint","stat",ids["collector"],"-Lc","%d|%i|%u","/run/postgresql/.s.PGSQL.5432")
        dev,ino,suid=map(int,st.decode().strip().split("|"));need(dev>0 and ino>0 and suid==999)
        guard(docker,{cid});qd,initial,archives=resolve_review(root,r.decode(b.private(Path(args[8]),r.pin(args[9]),limit=POLICY_MAX_BYTES)),code,r);archive_set(root,archives);need(qd==d);need(hr.qualify(hr.load(code/"core_combined_standing_materializer_off.py"),r,root,args[11],args[12],args[13],args[14],d["root_intent_sha256"],d["closed_sha256"],d["reheld_sha256"],d["policy_sha256"])==initial);need(validate_scope(r,r.decode(b.private(Path(scope_file),scope_pin)),c,d,cards,ix,allowed,args[9],args[12],args[14],now(),standing,False)==s)
        os.mkdir(TARGET,0o700,dir_fd=fd);os.fsync(fd);target=root/TARGET;state=target/"state";state.mkdir(mode=0o700);os.chown(state,UID,UID)
        ackdir=target/"handoff-ack";ackdir.mkdir(mode=0o750);os.chown(ackdir,0,UID);os.chmod(ackdir,0o750)
        output=target/"handoff-private";output.mkdir(mode=0o700);control=target/"standing-control";control.mkdir(mode=0o750);os.chown(control,0,UID);os.chmod(control,0o750);sync_dir(target)
        ho=module(code/"core_standing_live_handoff_off.py",CODE_PINS["core_standing_live_handoff_off.py"])
        ack=module(code/"core_standing_handoff_ack_off.py",CODE_PINS["core_standing_handoff_ack_off.py"]);material=hr.load(code/"core_combined_standing_materializer_off.py")
        policy_file=target/"combined-standing-policy.json";ca_file=target/"provider-ca.pem";put(ca_file,ca,0,0o444)
        policy={k:s[k] for k in ("checked_at","standing_authority","owner_reference","max_generations","owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted","roster_frozen","no_retry","no_publication","no_stoplists","no_extra_history")}
        policy.update(version=1,mode=STANDING,scope_sha256=scope_pin,held_proof_sha256=args[9],portal_profile_sha256=s["portal_profile_sha256"],account=d["account"],revision=d["revision"],
          credential_fingerprint=commit["credential_fingerprint"],company_fingerprint=commit["company_fingerprint"],binding_sha256=commit["binding_sha256"],
          released_snapshot_sha256=review["snapshot"],initial_count=len(before["attempts"]),prior_recent=d["prior_recent"],prior_rows=before["attempts"],cards=cards,anchor=s["anchor"],ca_path="/qualification/provider-ca.pem",
          ca_sha256=s["provider_ca_sha256"],socket_dir="/run/postgresql",port=5432,device=dev,inode=ino,socket_uid=suid,database_oid=commit["database_oid"],
          state_dir="/runtime-state",provider_ipv4=ip,limits=list(r.LIMITS),max_calls_per_generation=6,exact_paths=s["exact_paths"],exact_stages=s["exact_stages"],target_network_seconds=180)
        raw=r.enc(policy);need(len(raw)<=POLICY_MAX_BYTES);pp=put(policy_file,raw,UID)
        cf=control/"control.json";fd0=os.open(cf,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
        with os.fdopen(fd0,"wb") as w:
            os.fchown(w.fileno(),0,UID);os.fchmod(w.fileno(),0o440);w.write(r.enc(dict(format="WOKKER_CORE_STANDING_CONTROL_V1",policy_sha256=pp,state="RUN")));w.flush();os.fsync(w.fileno())
        sync_dir(control)
        final=sql[:-len("ROLLBACK;\n")]+"COMMIT;\n"
        put(target/"intent.json",r.enc(dict(version=1,action="PERSISTENT_STANDING_NO_REPLAY",scope_sha256=scope_pin,policy_sha256=pp,review_sha256=args[9],
          held38_proof_sha256=args[9],before_snapshot_sha256=before["snapshot"],released_snapshot_sha256=review["snapshot"],release_sql_sha256=sha(final.encode()),publication_allowed=False)));sync_dir(target)
        released=True;need(psql(final)==review);put(target/"release-result.json",r.enc(review));sync_dir(target)
        egress=Path("/dev/shm")/("wokker-core-held20-standing-"+uuid4().hex[:12]);egress.mkdir(mode=0o750);os.chown(egress,0,UID);egress.chmod(0o750)
        def launch(argv,log):
            f=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
            with os.fdopen(f,"wb") as w:return sp.Popen(argv,env=ENV,stdin=sp.DEVNULL,stdout=w,stderr=sp.DEVNULL)
        guard(docker,{cid});relay_proc=launch(["/usr/bin/python3","-I","-B",str(code/"core_combined_sales_persistent_relay_off.py"),"--serve",str(Path(c["bridge"])/"private_tls_bridge.py"),str(policy_file),pp,str(egress)],target/"relay.log")
        for _ in range(100):
            if (egress/"https.sock").exists():break
            need(relay_proc.poll() is None);time.sleep(.1)
        else:raise ValueError("HOLD")
        guard(docker,{cid});client=launch(args_for(c,m,ids,code,policy_file,ca_file,state,credential,egress,ackdir,control,container,pp),target/"worker.log")
        guard.allow_public_retirement()
        print("CORE_PERSISTENT_STANDING_STARTED_PRIVATE_NO_PUBLICATION "+pp,flush=True)
        handed=0;handoff_blocked=False
        sys.path.insert(0,str(code));pub=module(code/"core_sales_standing_publication_off.py",CODE_PINS["core_sales_standing_publication_off.py"]);dayindex=module(code/"core_sales_day_index_off.py",CODE_PINS["core_sales_day_index_off.py"]);publisher=module(code/"core_persistent_scoped_publisher_off.py",CODE_PINS["core_persistent_scoped_publisher_off.py"])
        def fence():return guard(docker,{cid},("/"+container,ids["collector"]))
        while client.poll() is None:
            need(relay_proc.poll() in (None,0));standing.current_authority(s["standing_authority"],now())
            fence()
            done=False
            if not handoff_blocked and handed<s["max_generations"]:
                try:done=ho.handle_ready(material,r,policy,pp,state,output,ackdir,handed,lambda:psql(inspect_sql(r,commit)),fence,ack)
                except Exception:
                    handoff_blocked=True;print("CORE_PERSISTENT_HANDOFF_HOLD_NO_ACK_NO_REPLAY",flush=True)
            if done:
                current_batch=handed;handed+=1;print("CORE_STANDING_PRIVATE_HANDOFF_ACK "+str(handed),flush=True)
                if policy["standing_authority"]["allow_live_scoped_reader_transfer"]:
                    try:
                        fence();receipt=publisher.publish(pub,dayindex,root,output/("generation-"+str(current_batch)),done,policy["standing_authority"],now())
                        put(target/("reader-pointer-"+str(current_batch)+".json"),r.enc(receipt));sync_dir(target);print("CORE_PERSISTENT_SCOPED_V2_POINTER_READY "+str(handed),flush=True)
                    except Exception:print("CORE_PERSISTENT_READER_POINTER_HOLD_PRIVATE_SOURCE_PRESERVED",flush=True)
            time.sleep(.5)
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
                            need(d["initial_count"]<=len(by)<=1000)
                            print("CORE_PERSISTENT_STANDING_REHELD_NO_REPLAY "+str(len(by)),flush=True)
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
    print("CORE_PERSISTENT_STANDING_CLOSED_NO_PUBLICATION",flush=True)
def review_only(*args):
    ctx=context(*args)
    try:
        r=ctx[2];allowed=ctx[-2];d=ctx[16]
        print("CORE_PERSISTENT_STANDING_REVIEW_READY_NO_DATABASE_NO_PROVIDER",sha(r.enc(d)),sha(r.enc(allowed)),flush=True)
    finally:os.close(ctx[0])
def control_change(mode,policy_pin,approval_ref):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and mode in ("--drain","--revoke")
      and re.fullmatch("[a-f0-9]{64}",policy_pin) and re.fullmatch("[A-Za-z0-9_:-]{10,160}",approval_ref))
    root=Path("/mnt/wokker-db-secure")/TARGET;control=root/"standing-control";d=control.lstat()
    need(root.resolve()==root and control.resolve()==control and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o750)
    def read_exact(p,uid,gid,mode,limit=65536):
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==uid and s.st_gid==gid and stat.S_IMODE(s.st_mode)==mode and s.st_nlink==1 and 0<s.st_size<=limit)
            b=f.read(limit+1);need(len(b)==s.st_size);return b
    raw=read_exact(root/"combined-standing-policy.json",UID,UID,0o400,POLICY_MAX_BYTES);need(sha(raw)==policy_pin)
    f=control/"control.json";old=read_exact(f,0,UID,0o440);q=json.loads(old)
    need(q==dict(format="WOKKER_CORE_STANDING_CONTROL_V1",policy_sha256=policy_pin,state="RUN"))
    q["state"]="DRAIN" if mode=="--drain" else "REVOKED";new=json.dumps(q,sort_keys=True,separators=(",",":")).encode()
    event=json.dumps(dict(format="WOKKER_CORE_STANDING_CONTROL_EVENT_V1",policy_sha256=policy_pin,old_sha256=sha(old),new_sha256=sha(new),approval_reference=approval_ref,at=now().isoformat()),sort_keys=True,separators=(",",":")).encode()
    temp=control/(".next-"+sha(new));fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:os.fchown(w.fileno(),0,UID);os.fchmod(w.fileno(),0o440);w.write(new);w.flush();os.fsync(w.fileno())
    need(read_exact(f,0,UID,0o440)==old);os.replace(temp,f);sync_dir(control)
    put(root/("control-event-"+sha(event)+".json"),event);sync_dir(root)
    print("CORE_PERSISTENT_CONTROL_"+q["state"]+"_NO_PROVIDER_REPLAY",flush=True)
def stop_signal(*_):raise KeyboardInterrupt()
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_PERSISTENT_STANDING_HOST_OFF_NO_DATABASE_NO_PROVIDER")
    else:
        try:
            signal.signal(signal.SIGTERM,stop_signal);signal.signal(signal.SIGINT,stop_signal)
            if sys.argv[1]=="--successor-closed-persistent":need(len(sys.argv)==8);successor_closed(*sys.argv[2:])
            elif sys.argv[1]=="--recover-closed-preprovider":need(len(sys.argv)==7);recover_closed(*sys.argv[2:])
            elif sys.argv[1] in ("--drain","--revoke"):need(len(sys.argv)==4);control_change(*sys.argv[1:])
            elif sys.argv[1]=="--review":need(len(sys.argv)==21);review_only(*sys.argv[2:])
            elif sys.argv[1]=="--prepare":need(len(sys.argv)==30);prepare(*sys.argv[2:])
            elif sys.argv[1] in ("--check","--execute"):need(len(sys.argv)==23);execute(*sys.argv[1:])
            else:raise ValueError("HOLD")
        except BaseException as error:
            print("CORE_PERSISTENT_STANDING_HOST_HOLD_NO_REPLAY",flush=True)
            if sys.argv[1]=="--execute" and not isinstance(error,KeyboardInterrupt) and (Path("/mnt/wokker-db-secure")/TARGET/"closed.json").exists():
                print("CORE_PERSISTENT_SERVICE_ON_PROVIDER_HELD",flush=True)
                try:
                    while True:time.sleep(30)
                except KeyboardInterrupt:raise SystemExit(0) from None
            raise SystemExit(78) from None
