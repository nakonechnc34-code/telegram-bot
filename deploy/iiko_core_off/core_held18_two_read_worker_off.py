"""Held18 exact one-shot AUTH/TREE diagnostic worker, default OFF.

No provider execution in repository CI; real root scope/release/relay remain
separate. Two deterministic new permit UUIDs only; no retry or OLAP.
"""
from datetime import datetime,timedelta,timezone,date
from uuid import UUID,uuid5,NAMESPACE_URL
from pathlib import Path
import os,json,stat,socket,resource,sys,time
if __name__=="__main__" and len(sys.argv)==1:
    print("CORE_HELD18_TWO_READ_WORKER_OFF_NO_PROVIDER_NO_DATABASE")
    raise SystemExit(0)

sys.path[:0]=["/opt/core","/network","/diagnostic","/bridge","/runtime"]
import core_automatic_runtime_off as runtime
import core_automatic_plan_off as p
import core_network_revenue_release as r
import core_network_revenue_worker as old_worker
import core_identity_map_diagnostics as diag
import private_tls_bridge as bridge
import qualifier
from contract import need,private,absolute,decode,public_ca
from utils import iiko_shared_admission as admission,iiko_sales
from utils.iiko_shared_admission_core import GateCore
from utils.modular_iiko_kernel import Scope
from scripts import check_iiko_sales_access as access
MODE="CORE_HELD18_TWO_READ_DIAGNOSTIC"
PATHS=tuple(r.FOUR[:2])
INDICES={PATHS[0]:0,PATHS[1]:4}
CRED="/reconciled/credentials.json"
def now():return datetime.now(timezone.utc)
def pin(x):return p.pin(x)
def validate_policy(d,t):
    keys="version mode checked_at expires_at owner_reference scope_sha256 held18_review_sha256 ledger_inspection_sha256 portal_profile_sha256 account revision credential_fingerprint company_fingerprint binding_sha256 released_snapshot_sha256 prior_rows cards anchor ca_path ca_sha256 socket_dir port device inode socket_uid database_oid state_dir provider_ipv4 limits max_calls exact_paths owner_two_read_approved all_known_other_callers_fenced unknown_external_callers_accepted roster_frozen no_retry no_olap no_publication no_metrics no_stoplists no_extra_history".split()
    need(set(d)==set(keys) and d["version"]==1 and d["mode"]==MODE)
    checked=p.utc(d["checked_at"]);expiry=p.utc(d["expires_at"])
    need(checked<=t<expiry<=checked+timedelta(minutes=10) and t-checked<=timedelta(minutes=5)
         and type(d["owner_reference"])is str and 0<len(d["owner_reference"])<=160 and d["owner_reference"].isprintable()
         and d["max_calls"]==2 and d["exact_paths"]==list(PATHS) and d["limits"]==list(p.PACING))
    need(all(d[k] is True for k in ("owner_two_read_approved","all_known_other_callers_fenced","unknown_external_callers_accepted","roster_frozen","no_retry","no_olap","no_publication","no_metrics","no_stoplists","no_extra_history")))
    for k in ("scope_sha256","held18_review_sha256","ledger_inspection_sha256","portal_profile_sha256","credential_fingerprint",
               "company_fingerprint","binding_sha256","released_snapshot_sha256","ca_sha256"):pin(d[k])
    p.uid(d["account"]);p.uid(d["revision"])
    cards=d["cards"];need(type(cards)is list and len(cards)==14 and d["anchor"] in cards)
    for c in cards:r.mapping_digest(c)
    need(len({c["key"] for c in cards})==len(cards)==len({(c["name"],c["code"]) for c in cards}))
    rows=d["prior_rows"]
    need(type(rows)is list and len(rows)==18 and len({p.uid(x["request"]) for x in rows})==18
         and len({pin(x["digest"]) for x in rows})==18 and sorted(rows,key=lambda x:x["request"])==rows)
    need(all(set(x)=={"digest","request","method","lane","state","limited_recorded"} and x["lane"]=="sales"
         and x["method"] in (*r.FOUR,r.ORG) and x["state"] in ("complete","uncertain") and x["limited_recorded"] is False for x in rows))
    need(type(d["database_oid"])is int and d["database_oid"]>0 and d["port"]==5432 and d["socket_uid"]==999
         and all(type(d[x])is int and d[x]>0 for x in ("device","inode")))
    need(bridge.safe_ip(d["provider_ipv4"])==d["provider_ipv4"])
    need(d["socket_dir"]=="/run/postgresql" and d["ca_path"]=="/qualification/provider-ca.pem" and d["state_dir"]=="/runtime-state")
    return d

class Arm:
    """Actual mode needs root-minted immutable standing policy and fixed mounts."""
    def __init__(self,path,digest):
        self.path=absolute(path);self.pin=pin(digest)
        need(str(self.path)=="/qualification/two-read-policy.json")
        mounts=[l.split(" - ",1)[0].split() for l in Path("/proc/self/mountinfo").read_text().splitlines()]
        matched=[x for x in mounts if x[4]==str(self.path)]
        need(len(matched)==1 and "ro" in matched[0][5].split(",") and os.statvfs(self.path).f_flag&os.ST_RDONLY)
        self.doc=validate_policy(decode(private(self.path,self.pin)),now())
        d=self.doc;c=d["anchor"];self.scope=Scope(UUID(d["account"]),UUID(d["revision"]),c["key"],r.mapping_digest(c))
        self.card=iiko_sales.RestaurantCard(c["key"],c["name"],c["code"]);self.cards=tuple(d["cards"])
        self.department=None;self.fingerprint=d["credential_fingerprint"];self.company_fingerprint=d["company_fingerprint"];self.binding_pin=d["binding_sha256"]
        self.ca_path=d["ca_path"];self.ca_pin=d["ca_sha256"];self.socket_dir=absolute(d["socket_dir"]);self.port=d["port"]
        self.socket_identity=(d["device"],d["inode"],d["socket_uid"]);self.db_oid=d["database_oid"];self.limits=p.PACING
        self.expires=p.utc(d["expires_at"]);self.state_dir=absolute(d["state_dir"]);self.days=tuple(date.fromisoformat(x) for x in p.msk_dates(now()))
        self.current()
    def current(self):
        need(validate_policy(decode(private(self.path,self.pin)),now())==self.doc)
        st=(self.socket_dir/".s.PGSQL.5432").lstat()
        need(stat.S_ISSOCK(st.st_mode) and self.socket_identity==(st.st_dev,st.st_ino,st.st_uid))
        public_ca(self.ca_path,self.ca_pin)
        need([x.isoformat() for x in self.days]==p.msk_dates(now()))

def release_review_sql(commit,seed):
    """Rollback-only exact initial held18 release rehearsal; no executor."""
    need(seed["held"] is True and seed["reserved"] is False and seed["same"] is True and len(seed["attempts"])==18)
    need(seed["account"]==commit["account"] and seed["revision"]==commit["new_revision"])
    snap=pin(seed["snapshot"]);ac=p.uid(commit["account"]);rev=p.uid(commit["new_revision"])
    hashes=sorted(pin(x["digest"]) for x in seed["attempts"]);need(len(set(hashes))==18)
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
 IF ({r.SNAPSHOT}) IS DISTINCT FROM '{snap}' OR (SELECT count(*) FROM wokker_iiko_admission.attempt)<>18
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

class DiagnosticFailure(Exception):
    def __init__(self,code,path,status):
        self.code=code;self.path=path;self.status=status

class DiagnosticCall:
    def __init__(self,arm,store,values):
        self.boundary=old_worker.Boundary(arm,store,values);self.store=store;self.gate=GateCore(store,fixture_only=False,enabled=admission.enabled)
    def invoke(self,path,body,token=None,timeout=12):
        b=self.boundary;b.validate(path,body,token)
        expected=self.store.intent["requests"][b.calls];need(expected["method"]==path)
        req=UUID(expected["request"]);deadline=time.monotonic()+3
        permit=None
        for _ in range(7):
            status,permit=self.gate.claim(self.store.authority,"sales",path,req,short_wait=True)
            if status=="granted" and permit is not None:break
            if status!="cooldown" or time.monotonic()>=deadline:raise DiagnosticFailure("PRECLAIM_HOLD",path,None)
            time.sleep(min(.5,max(0,deadline-time.monotonic())))
        else:raise PhaseFailure("PRECLAIM_HOLD")
        need(permit.request==req)
        try:
            result=access._iiko_request_legacy(b,INDICES[path],body,token,timeout=timeout)
        except BaseException as e:
            out,delay,code=runtime.failure(e)
            try:
                done=self.gate.finish(self.store.authority,permit,out,retry_after=delay)
                need(done in ("complete","limited","uncertain"))
            except BaseException:raise DiagnosticFailure("COMPLETION_UNCONFIRMED",path,None) from None
            status=e.status if isinstance(e,access.ProbeHTTPError) and type(e.status)is int and 100<=e.status<=599 else None
            raise DiagnosticFailure(code,path,status) from None
        need(self.gate.finish(self.store.authority,permit,"complete")=="complete")
        if path==PATHS[0]:admission._bind_token(access.report_token(result),b.token_scope,remember=True)
        return result

def collect(arm,store,values,connect):
    call=DiagnosticCall(arm,store,values);previous=socket.create_connection
    access._manual_fields_cache=None;socket.create_connection=connect
    try:
        token=access.report_token(call.invoke(PATHS[0],values,timeout=8))
        tree=call.invoke(PATHS[1],{},token,timeout=12)
        _,entries=diag.diagnose_tree(tree,list(arm.cards))
        counts={k:sum(x["state"]==k for x in entries) for k in ("EXACT_PAIR_UID","EXACT_PAIR_NO_UID","HOLD_NO_EXACT_PAIR","HOLD_DUPLICATE_PAIR","HOLD_DUPLICATE_UID")}
        need(len(entries)==14 and call.boundary.calls==2)
        return counts
    except DiagnosticFailure:raise
    except BaseException:raise DiagnosticFailure("SCOPE_OR_RESULT_HOLD",PATHS[max(0,min(call.boundary.calls-1,1))],None) from None
    finally:
        socket.create_connection=previous;access._manual_fields_cache=None;admission._TOKENS.clear();call.boundary.values.clear()
def intent(arm,g):
    need(not g["held"] and not g["reserved"])
    ident=p.sha(p.enc([arm.pin,g["snapshot"],"HELD18_AUTH_TREE_ONE_SHOT"]))
    req=[dict(method=x,request=str(uuid5(NAMESPACE_URL,"CORE-held18-next:"+ident+":"+x))) for x in PATHS]
    need(not any(x["request"] in {v["request"] for v in g["history"]} for x in req))
    return dict(policy_sha256=arm.pin,before_snapshot_sha256=g["snapshot"],requests=req,
         publication_allowed=False,metrics_allowed=False,no_retry=True,no_olap=True)
def run_once(arm,values,connect,journal):
    need(set(os.listdir(journal.fd))=={"owner.lock"})
    store=runtime.Store(arm,arm.doc["prior_rows"])
    with runtime.enabled(),store.batch():
        before=store.read();need(before["snapshot"]==arm.doc["released_snapshot_sha256"] and not before["held"] and not before["reserved"])
        need(now()+timedelta(seconds=30)<arm.expires)
        # All existing four method deadlines remain, even though only two
        # are used. No reset or shortcut around a prior rate-limit hold.
        need(runtime.due(before,now(),now())<=now())
        doc=intent(arm,before);key=journal.begin_runtime(doc);store.intent=doc
        counts=None;outcome="TREE_DIAGNOSTIC_OK";status=None;method=PATHS[1]
        try:
            counts=collect(arm,store,values,connect)
            if counts["EXACT_PAIR_UID"]+counts["EXACT_PAIR_NO_UID"]!=14:outcome="TREE_MAPPING_HOLD"
        except DiagnosticFailure as e:outcome=e.code;status=e.status;method=e.path
        after=store.read();prefix=after["added"];need(1<=len(prefix)<=2)
        if outcome=="TREE_DIAGNOSTIC_OK":need(len(prefix)==2 and not after["held"] and not after["reserved"] and all(x["state"]=="complete" for x in prefix))
        journal.finish_runtime(key,dict(outcome=outcome,http_status=status,method=method,tree_counts=counts,
            after_snapshot_sha256=after["snapshot"],history=after["history"],candidate_sha256=None,
            publication_allowed=False,held=after["held"],reserved=after["reserved"],provider_correlation_id=None))
        store.history=after["history"];store.intent=None
        if not after["held"] and not after["reserved"]:
            closed=store.rehold_clean(after["snapshot"]);journal._put("standing-stop.receipt",dict(after_snapshot_sha256=closed["snapshot"],held=True,publication_allowed=False))
        return outcome,len(prefix)
def serve(path,digest):
    qualifier.check_env();need(os.getuid()==os.getgid()==10011 and len(Path("/proc/swaps").read_text().splitlines())==1
         and {n for _,n in socket.if_nameindex()}=={"lo"} and not Path("/var/run/docker.sock").exists())
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));arm=Arm(path,digest)
    meta=Path("/egress/https.sock").lstat();need(stat.S_ISSOCK(meta.st_mode) and meta.st_uid==0 and meta.st_gid==10011 and stat.S_IMODE(meta.st_mode)==0o660)
    values=old_worker.bundle(arm,CRED,mount=True)
    try:
        with runtime.Journal(arm.state_dir) as j:out,count=run_once(arm,values,bridge.via_unix("/egress/https.sock"),j)
        print("CORE_HELD18_TWO_READ_RESULT "+out+" "+str(count),flush=True)
    finally:values.clear()
if __name__=="__main__":
    try:need(len(sys.argv)==4 and sys.argv[1]=="--serve");serve(*sys.argv[2:])
    except BaseException:print("CORE_HELD18_TWO_READ_HOLD_NO_RETRY",flush=True);raise SystemExit(78) from None
