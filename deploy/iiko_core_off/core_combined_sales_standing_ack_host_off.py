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
TARGET="iiko-core-standing-ack-evidence-off"
CODE_PINS={"core_standing_handoff_ack_off.py":"030cc1fd1b227e3ae8dde3b67bff15b4db6ba9df6763cca9714ede6cd8c0d917","core_standing_live_handoff_off.py":"db6362c29dad37e03864ce0092eb50f38a8c7ded4f47a6a786cfd400b2267159","core_combined_refresh_materializer_off.py":"f5773a1e975310b741520ee67f2dff37528797a03a1c23d34baf6c057aaafbdc","core_automatic_runtime_off.py":"046d8cfd2f01d999b848af9b183e952f795cde0264fe009e682ca0551080bd61","core_standing_relay.py":"c1d6ecf71573386ca6d898fd4e3a0d1ebdcad2d03ea4a916c32d53bb17f7d27f","core_automatic_plan_off.py":"f8af83145f835652a89ba1eff0fa8a75e148eb26ef499c60661987e1ec00a77b","core_network_receipt_metrics.py":"97aa7c0974f231de93f9cdf40b340309bee8de1090913a9904277474186ab335","core_network_grouped.py":"8a6a52bec1ef7f62fc012291ae0d7ed336e75de1b4fb7e02300c595acc8fbd24","core_network_revenue_worker.py":"70e805141e7e5cfb1b791ff8ebbd790e414e1715756ba67cd4a3259fc6ec4563","core_network_revenue_release.py":"f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba","revenue_warmup_fixture.py":"c9eba48414aadbe60ac7900dbda447a6e09c0acbc4f371733a7b81aeba6eb541","core_identity_map_diagnostics.py":"8a3ad63156b103fd4bca1fc13cae6b926a3c2f0ec3be447e84157699b3040672","core_revenue_release.py":"b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128","core_standing_coexist.py":"ba4a06fb9d7847886d7ff7a9162bec93f49f6fe91e530863ae259a12e55e5b28","core_held18_two_read_worker_off.py":"d8660c4992348e36326ba33370008f318cbd5e392e4a4f16441909a099a66fa9","core_held20_standing_runtime_off.py":"532331e92fae3730e0faa7cbcacd12fcc9de76690f67cb530b6b0dec26817fa1","core_combined_sales_metrics_off.py":"b4917d9da98eda9f4933dca2aa39510eebb2646e7897e67778b02efab8bb4717","core_combined_sales_runtime_off.py":"3afcc6bb2f796c8358f14158fec7a9e8eaf187c6356611a591e6d815b5c090c8","core_combined_sales_relay_off.py":"359094173c74620b2bd3f8fc9a4cb7f97567a8e1cf02579647a7e0d59c19ff35","core_combined_sales_refresh_plan_off.py":"5044739a9aee5d0d17b77148cb26b63b4c7439baaf7ad144cd141ac49e5a9c91","core_combined_sales_standing_ack_runtime_off.py":"d48c1aa4da513b0880657fb6a6f8fdd5d10e1d0cd015c6013fa211af48c8f42c","core_combined_sales_standing_ack_relay_off.py":"dd6b75cff8f9289b0a66d8a8af46f05325e33d58577d209d5278c01ebf2544f1"}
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
HELD38_REVIEW_SHA="4481f2ecaacfcb2b596d3cbbeb57aea94c264a2506483aee809a3687c4474733"
LEDGER_INSPECT_SHA="e764f139736b1bbe594b914f7c9f8859d8e1c891ccaefa1067308e49e172b646"
LOCAL_SHA="4c8e0f17896b2aaed045cd4103e8d0d989778d28834281071b743ff4925a309f"
IDENTITY_SHA="988e402e1d955e1cec172d4fb8e41dff83223a6eab69ad0f2481b590352d50c2"
BASE_RELEASE_SHA="b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128"
STANDING="CORE_COMBINED_METRICS_STANDING_ACK_READ_ONLY"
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
    need(seed["held"] is True and seed["reserved"] is False and seed["same"] is True and len(seed["attempts"])==38)
    need(seed["account"]==commit["account"] and seed["revision"]==commit["new_revision"])
    snap=r.pin(seed["snapshot"]);ac=r.uid(commit["account"]);rev=r.uid(commit["new_revision"])
    hashes=sorted(r.pin(x["digest"]) for x in seed["attempts"]);need(len(set(hashes))==38)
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
 IF ({r.SNAPSHOT}) IS DISTINCT FROM '{snap}' OR (SELECT count(*) FROM wokker_iiko_admission.attempt)<>38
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

def args_for(c,m,ids,code,policy,ca,state,credential,egress,ackdir,name,pin):
    args=["docker","--config",str(Path(c["work"])/"cli"),"--host=unix:///var/run/docker.sock","run","--rm","--name",name,
       "--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
       "--user","10011:10011","--cpus","1","--memory","512m","--memory-swap","512m","--pids-limit","64",
       "--ulimit","core=0:0","--log-driver","none","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777",
       "--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly"]
    for path,dest,ro in ((c["bridge"],"/bridge",True),(code,"/runtime",True),(policy,"/qualification/combined-standing-policy.json",True),
         (ca,"/qualification/provider-ca.pem",True),(state,"/runtime-state",False),
         (credential,"/reconciled/credentials.json",True),(egress,"/egress",True),(ackdir,"/handoff-ack",True)):
        args+=["--mount",f"type=bind,src={path},dst={dest}"+(",readonly" if ro else "")]
    args+=["--entrypoint","python",ids["collector"],"-I","-B","/runtime/core_combined_sales_standing_ack_runtime_off.py","--serve","/qualification/combined-standing-policy.json",pin]
    need(args[-2]=="/qualification/combined-standing-policy.json" and sum("dst=/qualification/combined-standing-policy.json," in x for x in args)==1 and sum("dst=/handoff-ack,readonly" in x for x in args)==1)
    return args

def ca_bytes(p,expected):
    p=Path(p);st=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==0
        and not st.st_mode&0o022 and 0<st.st_size<=2_000_000)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:raw=f.read(2_000_001)
    need(0<len(raw)<=2_000_000 and sha(raw)==expected);return raw


def context(review_script,operator,refresh,cfg,cfg_pin,src,luks,code,review_file,review_pin,review_module,held32_file,held32_pin,prior_metrics_scope,prior_metrics_scope_pin,portal_id,portal_image,portal_name):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));code=code_dir(code)
    r=module(code/"core_network_revenue_release.py",CODE_PINS["core_network_revenue_release.py"])
    b=module(review_script,REVIEW_SHA);op=module(operator,OP_SHA);rr=op.module(refresh,op.REFRESH_SHA)
    c=rr.config(cfg,r.pin(cfg_pin));src=op.sources(src);v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    root=Path(c["vault"]);fd=v.vault_fd(root,luks)
    try:
        need(TARGET not in os.listdir(fd))
        hr=module(review_module,HELD38_REVIEW_SHA);d=r.decode(b.private(Path(review_file),r.pin(review_pin)))
        need(d==hr.qualify(hr.load(code/"core_combined_refresh_materializer_off.py"),r,root,held32_file,r.pin(held32_pin),prior_metrics_scope,r.pin(prior_metrics_scope_pin),d["root_intent_sha256"],d["closed_sha256"],d["reheld_sha256"],d["policy_sha256"]) and d["provider_allowed"] is d["publication_allowed"] is False)
        ix,commit,credential,oldheld,cards=network_chain(r,b,root,d["network_index_sha256"])
        need(d["account"]==commit["account"] and d["revision"]==commit["new_revision"] and all(d[k]==commit[k] for k in ("credential_fingerprint","company_fingerprint","binding_sha256","database_oid"))
             and d["cards"]==cards and len(cards)==14 and len(d["prior_rows"])==38)
        co=module(code/"core_standing_coexist.py",CODE_PINS["core_standing_coexist.py"]);allowed={}
        if portal_id!="-":
            need(portal_name==co.EMPLOYEE_NAME);rec=co.actual(root,c["work"],portal_id,portal_image,portal_name);allowed={portal_id:rec}
        else:need(portal_image==portal_name=="-")
        guard=co.Guard(root,allowed);m,ids,docker,eng,stack=co.installed(op,rr,c,guard)
        return fd,root,r,b,op,rr,c,v,code,co,guard,m,ids,docker,eng,stack,d,commit,credential,cards,ix,allowed,hr
    except BaseException:os.close(fd);raise

def scope_record(r,c,commit,d,cards,ix,allowed,review_pin,held32_pin,prior_metrics_scope_pin,directory_pin,owner_source,owner_utc,fence_until,owner_ref,policy_source,cap,dns,t):
    a=r.utc(owner_utc);f=r.utc(fence_until);expiry=min(t+timedelta(hours=2),f)
    need(timedelta(0)<=t-a<=timedelta(hours=1) and t+timedelta(seconds=750)<expiry<=f<=t+timedelta(hours=24)
         and type(owner_ref)is str and re.fullmatch("[A-Za-z0-9_:-]{10,160}",owner_ref))
    for k in (review_pin,held32_pin,prior_metrics_scope_pin,directory_pin,owner_source,policy_source):r.pin(k)
    need(cap["local_extra_roots"] is False and dns["dns_only"] is True and dns["host"]=="api-ru.iiko.services" and dns["port"]==443
         and dns["selected_ipv4"] in dns["public_ipv4"] and all(t-timedelta(minutes=2)<=r.utc(x["checked_at"])<=t for x in (cap,dns)))
    selected=commit["diagnostic_map"]["selected"];anchor={k:selected[k] for k in ("key","name","code","digest")}
    need(anchor in cards)
    return dict(version=7,action="CORE_HELD38_COMBINED_STANDING_ACK_SCOPE_V7",checked_at=t.isoformat(),expires_at=expiry.isoformat(),
       owner_reference=owner_ref,owner_attested_at=a.isoformat(),owner_fence_until=f.isoformat(),owner_source_sha256=owner_source,
       policy_source_sha256=policy_source,held38_review_sha256=review_pin,prior_held32_review_sha256=held32_pin,prior_metrics_scope_sha256=prior_metrics_scope_pin,
       account=d["account"],revision=d["revision"],network_index_sha256=d["network_index_sha256"],reconciliation_index_sha256=ix["reconciliation_index_sha256"],
       directory_sha256=directory_pin,cards=cards,anchor=anchor,local_portal_profile=allowed,portal_profile_sha256=sha(r.enc(allowed)),
       legacy_deploy_sha=c["legacy_sha"],provider_ca_path="/etc/ssl/certs/ca-certificates.crt",provider_ca_sha256=r.pin(cap["ca_sha256"]),provider_ipv4=dns["selected_ipv4"],
       exact_paths=[*r.FOUR,r.FOUR[0],r.FOUR[-1]],exact_stages=["AUTH","TREE","METADATA","PAYMENT_NET_CHECKS","AUTH_REFRESH","INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT"],max_calls=30,max_generations=5,target_network_seconds=180,owner_standing_read_only_approved=True,all_known_other_callers_fenced=True,known_inflight_zero=True,
       historical_remote_stop_verified=True,fresh_remote_dashboard_verified=False,current_local_provider_callers_absent=True,
       unknown_external_callers_accepted=True,remaining_capacity_unknown=True,roster_frozen=True,
       no_retry=True,no_publication=True,no_stoplists=True,no_extra_history=True)

def prepare(*args):
    ctx=context(*args[:-9]);fd,root,r,b,op,rr,c,v,code,co,guard,m,ids,docker,eng,stack,d,commit,credential,cards,ix,allowed,hr=ctx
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
        s=scope_record(r,c,commit,d,cards,ix,allowed,args[9],args[12],args[14],directory_pin,owner_source,owner_utc,fence_until,owner_ref,policy_source,cap,dns,t)
        need(owner_ref!=d["previous_owner_reference"]);s["historical_fence_sha256"]=r.pin(it["fence_sha256"]);s["prior_held38_snapshot_sha256"]=d["held_snapshot_sha256"]
        out=Path(output);need(out.parent==Path("/dev/shm"));print("CORE_HELD38_COMBINED_STANDING_SCOPE_READY_OFF_NO_PROVIDER",put(out,r.enc(s)),flush=True)
    finally:os.close(fd)

def validate_scope(r,s,c,d,cards,ix,allowed,review_pin,held32_pin,prior_metrics_scope_pin,t):
    need(set(s)==set("version action checked_at expires_at owner_reference owner_attested_at owner_fence_until owner_source_sha256 policy_source_sha256 held38_review_sha256 prior_held32_review_sha256 prior_metrics_scope_sha256 account revision network_index_sha256 reconciliation_index_sha256 directory_sha256 cards anchor local_portal_profile portal_profile_sha256 legacy_deploy_sha provider_ca_path provider_ca_sha256 provider_ipv4 exact_paths exact_stages max_calls max_generations target_network_seconds owner_standing_read_only_approved all_known_other_callers_fenced known_inflight_zero historical_remote_stop_verified fresh_remote_dashboard_verified current_local_provider_callers_absent unknown_external_callers_accepted remaining_capacity_unknown roster_frozen no_retry no_publication no_stoplists no_extra_history historical_fence_sha256 prior_held38_snapshot_sha256".split())
      and s["version"]==7 and s["action"]=="CORE_HELD38_COMBINED_STANDING_ACK_SCOPE_V7" and timedelta(0)<=t-r.utc(s["checked_at"])<=timedelta(minutes=5)
      and t+timedelta(seconds=750)<r.utc(s["expires_at"])<=r.utc(s["checked_at"])+timedelta(hours=2)
      and r.utc(s["expires_at"])<=r.utc(s["owner_fence_until"]) and timedelta(0)<=t-r.utc(s["owner_attested_at"])<=timedelta(hours=1)
      and s["held38_review_sha256"]==review_pin and s["prior_held32_review_sha256"]==held32_pin and s["prior_metrics_scope_sha256"]==prior_metrics_scope_pin
      and s["account"]==d["account"] and s["revision"]==d["revision"] and s["network_index_sha256"]==d["network_index_sha256"]
      and s["reconciliation_index_sha256"]==ix["reconciliation_index_sha256"] and s["cards"]==cards and s["anchor"] in cards
      and s["local_portal_profile"]==allowed and s["portal_profile_sha256"]==sha(r.enc(allowed)) and s["legacy_deploy_sha"]==c["legacy_sha"]
      and s["prior_held38_snapshot_sha256"]==d["held_snapshot_sha256"]
      and s["exact_paths"]==[*r.FOUR,r.FOUR[0],r.FOUR[-1]] and s["exact_stages"]==["AUTH","TREE","METADATA","PAYMENT_NET_CHECKS","AUTH_REFRESH","INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT"] and s["max_calls"]==30 and s["max_generations"]==5 and s["target_network_seconds"]==180 and s["fresh_remote_dashboard_verified"] is False
      and all(s[k] is True for k in ("owner_standing_read_only_approved","all_known_other_callers_fenced","known_inflight_zero","historical_remote_stop_verified",
         "current_local_provider_callers_absent","unknown_external_callers_accepted","remaining_capacity_unknown","roster_frozen","no_retry","no_publication","no_stoplists","no_extra_history")))
    for k in ("directory_sha256","owner_source_sha256","policy_source_sha256","historical_fence_sha256","provider_ca_sha256"):r.pin(s[k])
    need(re.fullmatch("[A-Za-z0-9_:-]{10,160}",s["owner_reference"]) and s["provider_ca_path"]=="/etc/ssl/certs/ca-certificates.crt")
    return s

def execute(mode,*args):
    ctx=context(*args[:-2]);fd,root,r,b,op,rr,c,v,code,co,guard,m,ids,docker,eng,stack,d,commit,credential,cards,ix,allowed,hr=ctx
    scope_file,scope_pin=args[-2:];started=False;released=False;cid=None;relay_proc=None;client=None;egress=None;target=None;before=None;status=None
    container="wokker-core-held38-refresh-"+uuid4().hex[:12]
    try:
        s=validate_scope(r,r.decode(b.private(Path(scope_file),r.pin(scope_pin))),c,d,cards,ix,allowed,args[9],args[12],args[14],now())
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
        if mode=="--check":print("CORE_HELD38_COMBINED_STANDING_HOST_READY_OFF_NO_DATABASE",flush=True);return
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
        guard(docker,{cid});need(hr.qualify(hr.load(code/"core_combined_refresh_materializer_off.py"),r,root,args[11],args[12],args[13],args[14],d["root_intent_sha256"],d["closed_sha256"],d["reheld_sha256"],d["policy_sha256"])==d);need(validate_scope(r,r.decode(b.private(Path(scope_file),scope_pin)),c,d,cards,ix,allowed,args[9],args[12],args[14],now())==s)
        os.mkdir(TARGET,0o700,dir_fd=fd);os.fsync(fd);target=root/TARGET;state=target/"state";state.mkdir(mode=0o700);os.chown(state,UID,UID)
        ackdir=target/"handoff-ack";ackdir.mkdir(mode=0o750);os.chown(ackdir,0,UID);os.chmod(ackdir,0o750)
        output=target/"handoff-private";output.mkdir(mode=0o700);sync_dir(target)
        ho=module(code/"core_standing_live_handoff_off.py",CODE_PINS["core_standing_live_handoff_off.py"])
        ack=module(code/"core_standing_handoff_ack_off.py",CODE_PINS["core_standing_handoff_ack_off.py"]);material=hr.load(code/"core_combined_refresh_materializer_off.py")
        policy_file=target/"combined-standing-policy.json";ca_file=target/"provider-ca.pem";put(ca_file,ca,0,0o444)
        policy={k:s[k] for k in ("checked_at","expires_at","owner_reference","max_generations","owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted","roster_frozen","no_retry","no_publication","no_stoplists","no_extra_history")}
        policy.update(version=1,mode=STANDING,scope_sha256=scope_pin,held_proof_sha256=args[9],portal_profile_sha256=s["portal_profile_sha256"],account=d["account"],revision=d["revision"],
          credential_fingerprint=commit["credential_fingerprint"],company_fingerprint=commit["company_fingerprint"],binding_sha256=commit["binding_sha256"],
          released_snapshot_sha256=review["snapshot"],initial_count=len(before["attempts"]),prior_rows=before["attempts"],cards=cards,anchor=s["anchor"],ca_path="/qualification/provider-ca.pem",
          ca_sha256=s["provider_ca_sha256"],socket_dir="/run/postgresql",port=5432,device=dev,inode=ino,socket_uid=suid,database_oid=commit["database_oid"],
          state_dir="/runtime-state",provider_ipv4=ip,limits=list(r.LIMITS),max_calls_per_generation=6,exact_paths=s["exact_paths"],exact_stages=s["exact_stages"],target_network_seconds=180)
        raw=r.enc(policy);need(len(raw)<=16384);pp=put(policy_file,raw,UID)
        final=sql[:-len("ROLLBACK;\n")]+"COMMIT;\n"
        put(target/"intent.json",r.enc(dict(version=1,action="HELD38_COMBINED_STANDING_ACK_FIVE_GENERATIONS_NO_REPLAY",scope_sha256=scope_pin,policy_sha256=pp,review_sha256=args[9],
          held38_proof_sha256=args[9],before_snapshot_sha256=before["snapshot"],released_snapshot_sha256=review["snapshot"],release_sql_sha256=sha(final.encode()),publication_allowed=False)));sync_dir(target)
        released=True;need(psql(final)==review);put(target/"release-result.json",r.enc(review));sync_dir(target)
        egress=Path("/dev/shm")/("wokker-core-held20-standing-"+uuid4().hex[:12]);egress.mkdir(mode=0o750);os.chown(egress,0,UID);egress.chmod(0o750)
        def launch(argv,log):
            f=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
            with os.fdopen(f,"wb") as w:return sp.Popen(argv,env=ENV,stdin=sp.DEVNULL,stdout=w,stderr=sp.DEVNULL)
        guard(docker,{cid});relay_proc=launch(["/usr/bin/python3","-I","-B",str(code/"core_combined_sales_standing_ack_relay_off.py"),"--serve",str(Path(c["bridge"])/"private_tls_bridge.py"),str(policy_file),pp,str(egress)],target/"relay.log")
        for _ in range(100):
            if (egress/"https.sock").exists():break
            need(relay_proc.poll() is None);time.sleep(.1)
        else:raise ValueError("HOLD")
        guard(docker,{cid});client=launch(args_for(c,m,ids,code,policy_file,ca_file,state,credential,egress,ackdir,container,pp),target/"worker.log")
        guard.allow_public_retirement()
        print("CORE_HELD38_COMBINED_STANDING_STARTED_PRIVATE_NO_PUBLICATION "+pp,flush=True)
        handed=0
        def fence():return guard(docker,{cid},("/"+container,ids["collector"]))
        while client.poll() is None:
            need(relay_proc.poll() in (None,0) and now()<r.utc(s["expires_at"]))
            fence()
            if handed<s["max_generations"] and ho.handle_ready(material,r,policy,pp,state,output,ackdir,handed,lambda:psql(inspect_sql(r,commit)),fence,ack):
                handed+=1;print("CORE_STANDING_PRIVATE_HANDOFF_ACK "+str(handed),flush=True)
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
                            need(38<=len(by)<=68)
                            print("CORE_HELD38_COMBINED_STANDING_REHELD_NO_REPLAY "+str(len(by)),flush=True)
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
    print("CORE_HELD38_COMBINED_STANDING_CLOSED_NO_PUBLICATION",flush=True)
def review_only(*args):
    ctx=context(*args)
    try:
        r=ctx[2];allowed=ctx[-2];d=ctx[16]
        print("CORE_HELD38_COMBINED_STANDING_REVIEW_READY_NO_DATABASE_NO_PROVIDER",sha(r.enc(d)),sha(r.enc(allowed)),flush=True)
    finally:os.close(ctx[0])
def stop_signal(*_):raise KeyboardInterrupt()
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_HELD38_COMBINED_STANDING_HOST_OFF_NO_DATABASE_NO_PROVIDER")
    else:
        try:
            signal.signal(signal.SIGTERM,stop_signal);signal.signal(signal.SIGINT,stop_signal)
            if sys.argv[1]=="--review":need(len(sys.argv)==20);review_only(*sys.argv[2:])
            elif sys.argv[1]=="--prepare":need(len(sys.argv)==29);prepare(*sys.argv[2:])
            elif sys.argv[1] in ("--check","--execute"):need(len(sys.argv)==22);execute(*sys.argv[1:])
            else:raise ValueError("HOLD")
        except BaseException:print("CORE_HELD38_COMBINED_STANDING_HOST_HOLD_NO_REPLAY",flush=True);raise SystemExit(78) from None
