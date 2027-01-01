"""Bounded automatic combined Sales metric worker, OFF.
Source-only until actual fresh root policy/held38 release/multi-stream relay qualified.
No raw provider retention; distinct same-path permit ordinals; no retry on error.
"""
from datetime import datetime,timedelta,timezone,date,time as wall_time
from zoneinfo import ZoneInfo
from uuid import UUID,uuid5,NAMESPACE_URL
from pathlib import Path
from urllib.parse import urlsplit
import os,json,stat,socket,resource,sys,time,logging
if __name__=="__main__" and len(sys.argv)==1:
    print("CORE_COMBINED_REFRESH_RUNTIME_OFF_NO_PROVIDER_NO_DATABASE")
    raise SystemExit(0)
sys.path[:0]=["/opt/core","/network","/diagnostic","/bridge","/runtime"]
import core_held20_standing_runtime_off as runtime
import core_automatic_plan_off as p
import core_network_revenue_release as r
import core_network_revenue_worker as old_worker
import core_combined_sales_metrics_off as combined
import core_combined_sales_refresh_plan_off as refresh
import core_standing_handoff_ack_off as handoff_ack
import core_standing_supervisor_off as standing
import private_tls_bridge as bridge
import qualifier
from contract import need,private,absolute,decode,public_ca,UnixStore
from utils import iiko_shared_admission as admission,iiko_sales
from utils.iiko_shared_admission_core import GateCore
from utils.modular_iiko_kernel import Scope
from scripts import check_iiko_sales_access as access
MODE="CORE_COMBINED_METRICS_PERSISTENT_ACK_READ_ONLY"
PATHS=refresh.PATHS
INDICES=(0,4,2,3,0,3)
CRED="/reconciled/credentials.json"
POLICY_MAX_BYTES=384*1024  # only standing history policy; credentials keep old cap
def read_policy(path,expected):return decode(private(path,expected,limit=POLICY_MAX_BYTES))
def now():return datetime.now(timezone.utc)
def pin(x):return p.pin(x)
def validate_policy(d,t):
    keys="version mode checked_at standing_authority prior_recent owner_reference scope_sha256 held_proof_sha256 portal_profile_sha256 account revision credential_fingerprint company_fingerprint binding_sha256 released_snapshot_sha256 initial_count prior_rows cards anchor ca_path ca_sha256 socket_dir port device inode socket_uid database_oid state_dir provider_ipv4 limits max_generations max_calls_per_generation exact_paths exact_stages target_network_seconds owner_standing_read_only_approved all_known_other_callers_fenced unknown_external_callers_accepted roster_frozen no_retry no_publication no_stoplists no_extra_history".split()
    need(set(d)==set(keys) and d["version"]==1 and d["mode"]==MODE)
    checked=p.utc(d["checked_at"]);authority=standing.validate_authority(d["standing_authority"]);standing.current_authority(authority,t)
    need(checked<=t and type(d["owner_reference"])is str and 0<len(d["owner_reference"])<=160 and d["owner_reference"].isprintable()
      and type(d["max_generations"])is int and 1<=d["max_generations"]<=(p.PACING[3]-d["initial_count"])//6 and d["max_calls_per_generation"]==6
      and d["exact_paths"]==list(PATHS) and d["exact_stages"]==list(refresh.STAGES) and d["limits"]==list(p.PACING) and d["target_network_seconds"]==p.TARGET_NETWORK_SECONDS)
    need(all(d[k] is True for k in ("owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted","roster_frozen","no_retry","no_publication","no_stoplists","no_extra_history")))
    need(all(authority[k]==d[k] for k in ("account","revision","credential_fingerprint","company_fingerprint","binding_sha256","owner_reference")))
    need(type(d["prior_recent"])is list and 0<len(d["prior_recent"])<=1000 and sum(x["count"] for x in d["prior_recent"])==d["initial_count"] and all(set(x)=={"count","completed_at"} and type(x["count"])is int and x["count"]>0 and p.utc(x["completed_at"])<=checked for x in d["prior_recent"]))
    for k in ("scope_sha256","held_proof_sha256","portal_profile_sha256","credential_fingerprint","company_fingerprint","binding_sha256","released_snapshot_sha256","ca_sha256"):pin(d[k])
    p.uid(d["account"]);p.uid(d["revision"])
    cards=d["cards"];need(type(cards)is list and len(cards)==14 and d["anchor"] in cards)
    for c in cards:r.mapping_digest(c)
    need(len({c["key"] for c in cards})==len(cards)==len({(c["name"],c["code"]) for c in cards}))
    rows=d["prior_rows"]
    n=d["initial_count"];need(type(n)is int and 38<=n<=1000 and type(rows)is list and len(rows)==n and len({p.uid(x["request"]) for x in rows})==n
         and len({pin(x["digest"]) for x in rows})==n and sorted(rows,key=lambda x:x["request"])==rows)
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
        need(str(self.path)=="/qualification/combined-standing-policy.json")
        mounts=[l.split(" - ",1)[0].split() for l in Path("/proc/self/mountinfo").read_text().splitlines()]
        matched=[x for x in mounts if x[4]==str(self.path)]
        need(len(matched)==1 and "ro" in matched[0][5].split(",") and os.statvfs(self.path).f_flag&os.ST_RDONLY)
        self.doc=validate_policy(read_policy(self.path,self.pin),now())
        d=self.doc;c=d["anchor"];self.scope=Scope(UUID(d["account"]),UUID(d["revision"]),c["key"],r.mapping_digest(c))
        self.card=iiko_sales.RestaurantCard(c["key"],c["name"],c["code"]);self.cards=tuple(d["cards"])
        self.department=None;self.fingerprint=d["credential_fingerprint"];self.company_fingerprint=d["company_fingerprint"];self.binding_pin=d["binding_sha256"]
        self.ca_path=d["ca_path"];self.ca_pin=d["ca_sha256"];self.socket_dir=absolute(d["socket_dir"]);self.port=d["port"]
        self.socket_identity=(d["device"],d["inode"],d["socket_uid"]);self.db_oid=d["database_oid"];self.limits=p.PACING
        self.standing=d["standing_authority"];self.expires=now();self.state_dir=absolute(d["state_dir"]);self.days=();self.control_dir=Path("/standing-control")
        self.current(require_day=False)
    def control(self):
        d=self.control_dir;m=d.lstat();need(d.resolve()==d and stat.S_ISDIR(m.st_mode) and m.st_uid==0 and m.st_gid==10011 and stat.S_IMODE(m.st_mode)==0o750 and os.statvfs(d).f_flag&os.ST_RDONLY)
        mounts=[l.split(" - ",1)[0].split() for l in Path("/proc/self/mountinfo").read_text().splitlines()];matched=[x for x in mounts if x[4]==str(d)];need(len(matched)==1 and "ro" in matched[0][5].split(","))
        f=d/"control.json";fd=os.open(f,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"rb") as w:
            st=os.fstat(w.fileno());need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_gid==10011 and stat.S_IMODE(st.st_mode)==0o440 and st.st_nlink==1 and 0<st.st_size<4096)
            q=decode(w.read(4096));need(set(q)=={"format","policy_sha256","state"} and q["format"]=="WOKKER_CORE_STANDING_CONTROL_V1" and q["policy_sha256"]==self.pin and q["state"] in ("RUN","DRAIN","REVOKED"));return q["state"]
    def start_cycle(self,t):
        self.days=tuple(date.fromisoformat(x) for x in p.msk_dates(t));midnight=datetime.combine(t.astimezone(ZoneInfo("Europe/Moscow")).date()+timedelta(days=1),wall_time.min,tzinfo=ZoneInfo("Europe/Moscow")).astimezone(timezone.utc)
        self.expires=min(midnight,t+timedelta(minutes=20),p.utc(self.standing["active_until"]) if self.standing["active_until"] is not None else datetime.max.replace(tzinfo=timezone.utc));need(t+timedelta(seconds=750)<self.expires)
        self.current(require_day=True)
    def current(self,require_day=False):  # local ledger verification before/after a cycle is date-neutral
        need(validate_policy(read_policy(self.path,self.pin),now())==self.doc)
        st=(self.socket_dir/".s.PGSQL.5432").lstat()
        need(stat.S_ISSOCK(st.st_mode) and self.socket_identity==(st.st_dev,st.st_ino,st.st_uid))
        public_ca(self.ca_path,self.ca_pin)
        need(self.control()!="REVOKED")
        if require_day:need([x.isoformat() for x in self.days]==p.msk_dates(now()) and now()<self.expires)


def release_review_sql(commit,seed):
    """Rollback-only exact initial held32 release rehearsal; no executor."""
    n=len(seed["attempts"]);need(seed["held"] is True and seed["reserved"] is False and seed["same"] is True and 38<=n<=p.PACING[3]-6)
    need(seed["account"]==commit["account"] and seed["revision"]==commit["new_revision"])
    snap=pin(seed["snapshot"]);ac=p.uid(commit["account"]);rev=p.uid(commit["new_revision"])
    hashes=sorted(pin(x["digest"]) for x in seed["attempts"]);need(len(set(hashes))==n)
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

class Store(runtime.Store):
    ordinal=None
    def checked(self,cur):
        rows=runtime.history(cur);old={x["request"]:x for x in self.history};found={x["request"]:x for x in rows}
        need(all(found.get(k)==v for k,v in old.items()))
        new=set(found)-set(old)
        if self.intent is None:need(not new);return []
        want=self.intent["requests"];n=len(new);need(n<=6 and new=={x["request"] for x in want[:n]})
        added=[found[x["request"]] for x in want[:n]]
        need(all(y["method"]==x["method"] and y["lane"]=="sales" and y["state"] in ("complete","claimed","limited","uncertain") for x,y in zip(want,added))
             and all(x["state"]=="complete" and x["limited_recorded"] is False for x in added[:-1]))
        return added
    def active(self,path):
        need(type(self.ordinal)is int and 0<=self.ordinal<6 and self.intent["requests"][self.ordinal]["method"]==path)
        UnixStore.active(self,path);expected=self.intent["requests"][self.ordinal]["request"]
        conn=self._connect()
        try:
            with conn,conn.cursor() as cur:
                self.verify(cur,False);cur.execute("SELECT request::text FROM wokker_iiko_admission.account")
                need(cur.fetchone()==(expected,))
        finally:conn.close()

class Boundary(qualifier.Boundary):
    proposal=None
    def validate(self,path,payload,token):
        self.arm.current(require_day=True)
        need(not self.failed and self.calls<6 and PATHS[self.calls]==path and self.store.ordinal==self.calls)
        if self.calls in (0,4):need(token is None and type(payload)is dict and payload==self.values)
        else:
            admission._bind_token(token,self.token_scope)
            if self.calls==1:need(payload=={})
            elif self.calls==2:need(payload=={"reportType":"SALES"})
            else:need(self.proposal is not None and payload==self.proposal["payment" if self.calls==3 else "hour"])
        self.payload=payload
    def open(self,request,*,timeout):
        path=urlsplit(request.full_url).path
        try:
            self.arm.current(require_day=True)
            need(not self.failed and self.calls<6 and PATHS[self.calls]==path and self.store.ordinal==self.calls
                 and request.full_url==access.ORIGIN+path and request.get_method()=="POST" and 0<timeout<=16
                 and now()+timedelta(seconds=timeout)<self.arm.expires and json.loads(request.data)==self.payload)
            self.store.active(path);self.calls+=1
            return self.opener.open(request,timeout=timeout)
        except BaseException:self.failed=True;raise

class Failure(Exception):
    def __init__(self,code,method=None,status=None):self.code,self.method,self.status=code,method,status

def wait_stage(arm,store,ordinal,sleep):
    while True:
        arm.current(require_day=True);g=store.read();t=now()
        need(not g["held"] and not g["reserved"] and len(g["added"])==ordinal and all(x["state"]=="complete" and x["limited_recorded"] is False for x in g["added"]))
        buckets={k:p.deadline(v,t) for k,v in g["buckets"]};account=p.deadline(g["account_due"],t)
        a=refresh.permitted_next(ordinal,list(refresh.STAGES[:ordinal]),buckets,account,t,arm.expires)
        if a["action"]=="CLAIM_NEW_ORDINAL_INTENT":return
        if a["action"]!="WAIT_DURABLE_COOLDOWN":raise Failure("STOP_POLICY_OR_COOLDOWN",PATHS[ordinal])
        print("WAIT_METRIC_DURABLE_COOLDOWN "+refresh.STAGES[ordinal],flush=True)
        sleep(max(0,min(30,(p.utc(a["until"])-t).total_seconds())))

class Call:
    def __init__(self,arm,store,values,sleep):
        self.boundary=Boundary(arm,store,values);self.store=store;self.arm=arm;self.sleep=sleep;self.gate=GateCore(store,fixture_only=False,enabled=admission.enabled)
    def invoke(self,ordinal,payload,token=None,timeout=12):
        b=self.boundary;need(b.calls==ordinal);path=PATHS[ordinal]
        wait_stage(self.arm,self.store,ordinal,self.sleep)
        self.store.ordinal=ordinal;b.validate(path,payload,token)
        expected=self.store.intent["requests"][ordinal];need(expected["method"]==path and expected["ordinal"]==ordinal)
        req=UUID(expected["request"]);deadline=time.monotonic()+3;permit=None
        for _ in range(7):
            status,permit=self.gate.claim(self.store.authority,"sales",path,req,short_wait=True)
            if status=="granted" and permit is not None:break
            if status!="cooldown" or time.monotonic()>=deadline:raise Failure("PRECLAIM_HOLD",path)
            time.sleep(min(.5,max(0,deadline-time.monotonic())))
        else:raise Failure("PRECLAIM_HOLD",path)
        need(permit.request==req)
        try:result=access._iiko_request_legacy(b,INDICES[ordinal],payload,token,timeout=timeout)
        except BaseException as e:
            out,delay,code=runtime.failure(e)
            try:
                done=self.gate.finish(self.store.authority,permit,out,retry_after=delay);need(done in ("complete","limited","uncertain"))
            except BaseException:raise Failure("COMPLETION_UNCONFIRMED",path) from None
            status=e.status if isinstance(e,access.ProbeHTTPError) and type(e.status)is int and 100<=e.status<=599 else None
            raise Failure(code,path,status) from None
        need(self.gate.finish(self.store.authority,permit,"complete")=="complete")
        if ordinal in (0,4):admission._bind_token(access.report_token(result),b.token_scope,remember=True)
        return result

def collect(arm,store,values,connect,stage_partial,sleep=time.sleep):
    call=Call(arm,store,values,sleep);prev=socket.create_connection
    access._manual_fields_cache=None;socket.create_connection=connect
    try:
        token=access.report_token(call.invoke(0,values,timeout=8));tree=call.invoke(1,{},token,timeout=12)
        cols=access.report_columns(call.invoke(2,{"reportType":"SALES"},token,timeout=12))
        try:proposal=combined.plan(tree,list(arm.cards),cols,arm.days)
        except Exception:raise Failure("METRIC_METADATA_HOLD_NO_OLAP",PATHS[2]) from None
        call.boundary.proposal=proposal
        payment=call.invoke(3,proposal["payment"],token,timeout=16)
        # Exact response validation before spending second OLAP slot.
        partial=refresh.payment_revenue_only(payment,proposal,list(arm.cards),arm.days);stage_partial(partial)
        # Do not keep using the old 300-second local token across the 600-second OLAP wait.
        token=access.report_token(call.invoke(4,values,timeout=8))
        hour=call.invoke(5,proposal["hour"],token,timeout=16)
        out=combined.combine(payment,hour,proposal,list(arm.cards),arm.days)
        need(call.boundary.calls==6);return out
    except Failure:raise
    except BaseException:raise Failure("METRIC_SCOPE_OR_RESULT_HOLD",PATHS[min(call.boundary.calls,5)]) from None
    finally:
        socket.create_connection=prev;access._manual_fields_cache=None;admission._TOKENS.clear();call.boundary.values.clear()

def intent(arm,g,batch):
    need(not g["held"] and not g["reserved"])
    ident=p.sha(p.enc([arm.pin,g["snapshot"],batch,"COMBINED_METRICS_AUTH_REFRESH"]))
    requests=[dict(ordinal=i,stage=refresh.STAGES[i],method=x,request=str(uuid5(NAMESPACE_URL,"CORE-metrics-refresh:"+ident+":"+str(i)+":"+x))) for i,x in enumerate(PATHS)]
    need(not any(x["request"] in {v["request"] for v in g["history"]} for x in requests))
    return dict(policy_sha256=arm.pin,batch=batch,before_snapshot_sha256=g["snapshot"],requests=requests,publication_allowed=False,metrics_qualified=False,no_retry=True)

class Runner:
    def __init__(self,arm,values,connect,journal,relay_ready=lambda:True,handoff_wait=lambda *_:True):
        self.arm,self.values,self.connect,self.j=arm,values,connect,journal;self.relay_ready=relay_ready;self.handoff_wait=handoff_wait
        self.store=Store(arm,arm.doc["prior_rows"]);self.expected=arm.doc["released_snapshot_sha256"];self.batch=0;self.next=now();self.safe_clean=False;self.recent=[(p.utc(x["completed_at"]),x["count"]) for x in self.arm.doc["prior_recent"]]
    def step(self,sleep=time.sleep):
        self.arm.current(require_day=False);g=self.store.read();t=now()
        need(g["snapshot"]==self.expected and not g["held"] and not g["reserved"] and self.store.intent is None)
        self.safe_clean=True
        if self.arm.control()=="DRAIN":return "STOP_APPROVED_UPDATE_DRAIN",None
        if self.batch>=self.arm.doc["max_generations"] or len(g["history"])+6>p.PACING[3]:return "STOP_BOUNDED_POLICY",None
        ready=runtime.due(g,self.next,t)
        midnight=datetime.combine(t.astimezone(ZoneInfo("Europe/Moscow")).date()+timedelta(days=1),wall_time.min,tzinfo=ZoneInfo("Europe/Moscow")).astimezone(timezone.utc)
        if ready==datetime.max.replace(tzinfo=timezone.utc):return "STOP_DURABLE_INDEFINITE_HOLD",None
        if self.arm.standing["active_until"] is not None and ready+timedelta(seconds=750)>=p.utc(self.arm.standing["active_until"]):return "STOP_STANDING_AUTHORITY_EXPIRING",None
        if ready+timedelta(seconds=750)>=midnight:return "WAIT_MOSCOW_ROLLOVER",max(midnight,ready)
        self.recent=[x for x in self.recent if x[0]>t-timedelta(hours=1)]
        if sum(x[1] for x in self.recent)+6>self.arm.standing["max_calls_rolling_hour"]:return "WAIT_ROLLING_BUDGET",t+timedelta(seconds=60)
        if ready>t:return "WAIT_DURABLE_COOLDOWN",ready
        if not self.relay_ready():return "WAIT_RELAY_NO_PROVIDER",t+timedelta(seconds=5)
        self.arm.start_cycle(t)
        doc=intent(self.arm,g,self.batch);h=self.j.begin_runtime(doc);self.store.intent=doc
        self.safe_clean=False;self.batch+=1;outcome="SUCCESS";candidate=None;method=None;status=None;partial_sha=None
        try:
            def stage_partial(payload):
                nonlocal partial_sha
                need(partial_sha is None)
                partial=p.enc(dict(payload,policy_sha256=self.arm.pin,intent_sha256=h,account=str(self.arm.scope.account),revision=str(self.arm.scope.revision),observed_at=now().isoformat()))
                need(0<len(partial)<8000000);partial_sha=p.sha(partial);self.j._put(partial_sha+".payment-partial",r.decode(partial))
                print("PRIVATE_PAYMENT_REVENUE_PARTIAL_STAGED",flush=True)
            result=collect(self.arm,self.store,self.values,self.connect,stage_partial,sleep)
            raw=p.enc(dict(result,policy_sha256=self.arm.pin,intent_sha256=h,account=str(self.arm.scope.account),revision=str(self.arm.scope.revision),observed_at=now().isoformat()))
            need(0<len(raw)<8000000);candidate=p.sha(raw);self.j._put(candidate+".candidate",r.decode(raw))
        except Failure as e:outcome=e.code;method=e.method;status=e.status
        after=self.store.read();prefix=after["added"];clean=not after["held"] and not after["reserved"]
        if outcome=="SUCCESS":need(len(prefix)==6 and clean and all(x["state"]=="complete" and x["limited_recorded"] is False for x in prefix))
        if not prefix:raise Failure("NO_DURABLE_ATTEMPT_REVIEW_REQUIRED")
        result=dict(outcome=outcome,after_snapshot_sha256=after["snapshot"],history=after["history"],candidate_sha256=candidate,payment_partial_sha256=partial_sha,
          publication_allowed=False,metrics_qualified=False,held=after["held"],reserved=after["reserved"],failure_method=method,http_status=status)
        self.j.finish_runtime(h,result)
        self.store.history=after["history"];self.store.intent=None;self.store.ordinal=None;self.expected=after["snapshot"];self.safe_clean=clean
        self.recent.append((now(),len(prefix)))
        if outcome!="SUCCESS":return "STOP_ERROR_NO_RETRY",None
        if not self.handoff_wait(self.batch-1,p.sha(p.enc(result))):return "STOP_HANDOFF_ACK_HOLD_NO_REPLAY",None
        self.next=now()+timedelta(seconds=p.TARGET_NETWORK_SECONDS);return "PRIVATE_COMBINED_METRICS_STAGED",None
    def serve(self,sleep=time.sleep):
        need(set(os.listdir(self.j.fd))=={"owner.lock"})
        with runtime.enabled(),self.store.batch():
            terminal=False;last=None
            try:
                while True:
                    if terminal:
                        # Keep process alive in explicit provider HOLD; no
                        # automatic replay or session/credential refresh.
                        if self.arm.control()=="DRAIN":return
                        sleep(30);continue
                    try:state,until=self.step(sleep)
                    except Exception:
                        state,until="STOP_PERSISTENT_PROVIDER_HOLD_NO_REPLAY",None
                    if state!=last or state=="PRIVATE_COMBINED_METRICS_STAGED":print(state,flush=True)
                    last=state
                    if state=="STOP_APPROVED_UPDATE_DRAIN":return
                    if state.startswith("STOP"):
                        if self.safe_clean and self.store.intent is None:
                            closed=self.store.rehold_clean(self.expected);self.j._put("standing-stop.receipt",dict(after_snapshot_sha256=closed["snapshot"],held=True,publication_allowed=False));self.safe_clean=False
                        terminal=True;continue
                    if until is not None:sleep(max(0,min(30,(until-now()).total_seconds())))
            finally:
                if self.safe_clean and self.store.intent is None:
                    closed=self.store.rehold_clean(self.expected);self.j._put("standing-stop.receipt",dict(after_snapshot_sha256=closed["snapshot"],held=True,publication_allowed=False))
def serve_actual(policy_path,policy_pin):
    qualifier.check_env();need(os.getuid()==os.getgid()==10011 and len(Path("/proc/swaps").read_text().splitlines())==1
         and {n for _,n in socket.if_nameindex()}=={"lo"} and not Path("/var/run/docker.sock").exists())
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));arm=Arm(policy_path,policy_pin);values=old_worker.bundle(arm,CRED,mount=True)
    logging.disable(logging.CRITICAL)
    try:
        with runtime.Journal(arm.state_dir) as j:
            def relay_ready():
                try:
                    st=Path("/egress/https.sock").lstat();return stat.S_ISSOCK(st.st_mode) and st.st_uid==0 and st.st_gid==10011 and stat.S_IMODE(st.st_mode)==0o660
                except FileNotFoundError:return False
            def handoff_wait(batch,result_pin):return handoff_ack.wait("/handoff-ack",batch,result_pin,arm.expires) is not None
            Runner(arm,values,bridge.via_unix("/egress/https.sock"),j,relay_ready,handoff_wait).serve()
    finally:values.clear()
if __name__=="__main__":
    try:need(len(sys.argv)==4 and sys.argv[1]=="--serve");serve_actual(*sys.argv[2:])
    except BaseException:print("CORE_COMBINED_REFRESH_HOLD_NO_REPLAY",flush=True);raise SystemExit(78) from None
