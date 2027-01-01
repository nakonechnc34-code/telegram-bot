"""CORE standing bounded revenue-only runtime, OFF until exact root qualification.

The callable service path is exercised only against disposable PG17/TLS
fixtures here. The real host policy assembler/isolated relay supervisor and
one exact reviewed release are separate prerequisites. No default startup.
"""
from datetime import datetime,timedelta,timezone,date
from uuid import UUID,uuid5,NAMESPACE_URL
from pathlib import Path
from contextlib import contextmanager
import os,json,stat,socket,resource,sys,time

if __name__=="__main__" and len(sys.argv)==1:
    print("CORE_STANDING_RUNTIME_OFF_NO_PROVIDER_NO_DATABASE")
    raise SystemExit(0)

sys.path[:0]=["/opt/core","/network","/diagnostic","/bridge","/runtime"]
from contract import UnixStore,private,absolute,decode,hexvalue,public_ca,need
from utils import iiko_shared_admission as admission,iiko_sales
from utils.iiko_shared_admission_core import GateCore
from utils.modular_iiko_kernel import Scope
from scripts import check_iiko_sales_access as access
import core_network_revenue_release as r
import core_network_revenue_worker as old_worker
import core_network_grouped as group
import revenue_warmup_fixture as f
import core_automatic_plan_off as p
import private_tls_bridge as bridge
import qualifier

FORMAT="CORE_STANDING_REVENUE_PRIVATE_V1_NOT_PUBLISHABLE"
MODE="CORE_STANDING_BOUNDED_REVENUE_READ_ONLY"
MAX_BATCHES=12
MAX_POLICY=timedelta(hours=2)
CRED="/reconciled/credentials.json"
PATHS=tuple(r.FOUR)
INDICES=dict(zip(PATHS,(0,4,2,3)))

def now():return datetime.now(timezone.utc)
def pin(x):return p.pin(x)
def history(cur):
    f.stable_format(cur)
    cur.execute("""SELECT encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex'),
        request::text,method,lane,state,limited_recorded
        FROM wokker_iiko_admission.attempt t ORDER BY request""")
    return [dict(zip(("digest","request","method","lane","state","limited_recorded"),row)) for row in cur.fetchall()]

def validate_policy(d,t):
    keys="version mode checked_at expires_at owner_reference scope_sha256 network_index_sha256 reconciliation_index_sha256 account revision credential_fingerprint company_fingerprint binding_sha256 released_snapshot_sha256 prior_rows cards anchor ca_path ca_sha256 socket_dir port device inode socket_uid database_oid state_dir provider_ipv4 limits max_batches max_calls_per_batch exact_paths network_target_seconds owner_standing_read_only_approved all_known_other_callers_fenced unknown_external_callers_accepted roster_frozen no_publication no_metrics no_stoplists no_extra_history".split()
    need(set(d)==set(keys) and d["version"]==1 and d["mode"]==MODE)
    checked=p.utc(d["checked_at"]);expiry=p.utc(d["expires_at"])
    need(checked<=t<expiry<=checked+MAX_POLICY and p.utc(d["checked_at"])<=t
         and type(d["owner_reference"]) is str and 0<len(d["owner_reference"])<=160 and d["owner_reference"].isprintable()
         and type(d["max_batches"]) is int and 1<=d["max_batches"]<=MAX_BATCHES
         and d["max_calls_per_batch"]==4 and d["exact_paths"]==list(PATHS)
         and d["limits"]==list(p.PACING) and d["network_target_seconds"]==p.TARGET_NETWORK_SECONDS)
    need(all(d[k] is True for k in ("owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted",
       "roster_frozen","no_publication","no_metrics","no_stoplists","no_extra_history")))
    for k in ("scope_sha256","network_index_sha256","reconciliation_index_sha256","credential_fingerprint",
               "company_fingerprint","binding_sha256","released_snapshot_sha256","ca_sha256"):pin(d[k])
    p.uid(d["account"]);p.uid(d["revision"])
    cards=d["cards"];need(type(cards)is list and 1<=len(cards)<=50 and d["anchor"] in cards)
    for c in cards:r.mapping_digest(c)
    need(len({c["key"] for c in cards})==len(cards)==len({(c["name"],c["code"]) for c in cards}))
    rows=d["prior_rows"]
    need(type(rows)is list and len(rows)==16 and len({p.uid(x["request"]) for x in rows})==16 and
         len({pin(x["digest"]) for x in rows})==16 and sorted(rows,key=lambda x:x["request"])==rows)
    need(all(set(x)=={"digest","request","method","lane","state","limited_recorded"} and
         x["lane"]=="sales" and x["method"] in (*PATHS,r.ORG) and x["state"] in ("complete","uncertain")
         and x["limited_recorded"] is False for x in rows))
    need(type(d["database_oid"])is int and d["database_oid"]>0 and d["port"]==5432 and d["socket_uid"]==999
         and all(type(d[x])is int and d[x]>0 for x in ("device","inode")))
    need(bridge.safe_ip(d["provider_ipv4"])==d["provider_ipv4"])
    need(d["socket_dir"]=="/run/postgresql" and d["ca_path"]=="/qualification/provider-ca.pem" and d["state_dir"]=="/runtime-state")
    return d

class Arm:
    """Actual mode needs root-minted immutable standing policy and fixed mounts."""
    def __init__(self,path,digest):
        self.path=absolute(path);self.pin=pin(digest)
        need(str(self.path)=="/qualification/runtime-policy.json")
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

class Store(UnixStore):
    def __init__(self,arm,prior_rows):
        super().__init__(arm);self.history=prior_rows;self.intent=None
    def verify(self,cur,lock):
        super().verify(cur,lock);self.checked(cur)
    def checked(self,cur):
        rows=history(cur);old={x["request"]:x for x in self.history};found={x["request"]:x for x in rows}
        need(all(found.get(k)==v for k,v in old.items()))
        new=set(found)-set(old)
        if self.intent is None:need(not new);return []
        want=self.intent["requests"];n=len(new);need(n<=4 and new=={x["request"] for x in want[:n]})
        added=[found[x["request"]] for x in want[:n]]
        need(all(y["method"]==x["method"] and y["lane"]=="sales" and y["state"] in ("complete","claimed","limited","uncertain") for x,y in zip(want,added))
             and all(x["state"]=="complete" and x["limited_recorded"] is False for x in added[:-1]))
        return added
    def active(self,path):
        super().active(path)
        # Exact deterministic UUID for the durable permit. Not merely method.
        expected=next(x["request"] for x in self.intent["requests"] if x["method"]==path)
        conn=self._connect()
        try:
            with conn,conn.cursor() as cur:
                self.verify(cur,False)
                cur.execute("SELECT request::text FROM wokker_iiko_admission.account")
                need(cur.fetchone()==(expected,))
        finally:conn.close()
    def read(self):
        self.locked();conn=self._connect()
        try:
            conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
            with conn,conn.cursor() as cur:
                self.verify(cur,False);added=self.checked(cur);rows=history(cur);snap=f.ledger_snapshot(cur)
                cur.execute("SELECT held,owner IS NOT NULL OR request IS NOT NULL OR lease_until IS NOT NULL,not_before::text FROM wokker_iiko_admission.account")
                held,reserved,account_due=cur.fetchone()
                cur.execute("SELECT bucket,not_before::text FROM wokker_iiko_admission.method ORDER BY bucket")
                buckets=cur.fetchall();need(tuple(x[0] for x in buckets)==p.BUCKETS)
                return dict(snapshot=snap,history=rows,added=added,held=held,reserved=reserved,account_due=account_due,buckets=buckets)
        finally:conn.close()
    def rehold_clean(self,expected):
        self.locked();need(self.intent is None)
        first=self.read();need(first["snapshot"]==expected and not first["reserved"])
        if first["held"]:return first
        with self.transaction() as cur:
            need(f.ledger_snapshot(cur)==expected)
            cur.execute("UPDATE wokker_iiko_admission.account SET held=true WHERE account=%s AND revision=%s AND NOT held AND owner IS NULL AND request IS NULL AND lease_until IS NULL",
                        (str(self.arm.scope.account),str(self.arm.scope.revision)))
            need(cur.rowcount==1)
        after=self.read();need(after["held"] and not after["reserved"] and after["history"]==first["history"]
          and after["account_due"]==first["account_due"] and after["buckets"]==first["buckets"])
        return after

def release_review_sql(commit,seed):
    """Rollback-only exact initial held16 release rehearsal; no executor."""
    need(seed["held"] is True and seed["reserved"] is False and seed["same"] is True and len(seed["attempts"])==16)
    need(seed["account"]==commit["account"] and seed["revision"]==commit["new_revision"])
    snap=pin(seed["snapshot"]);ac=p.uid(commit["account"]);rev=p.uid(commit["new_revision"])
    hashes=sorted(pin(x["digest"]) for x in seed["attempts"]);need(len(set(hashes))==16)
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

class PhaseFailure(Exception):
    def __init__(self,code,retry_after=None):
        self.code=code;self.retry_after=retry_after
def failure(e):
    if isinstance(e,access.ProbeHTTPError):
        if e.status in (400,401,403):return ("denied" if e.status in (401,403) else "complete",None,"HTTP_"+str(e.status))
        if e.status==429 or e.retry_after:return "limited",e.retry_after_seconds,"HTTP_429_OR_RETRY_AFTER"
        if e.status in (500,502,503,504):return "complete",None,"KNOWN_5XX"
        return "complete",None,"HTTP_OTHER_NO_RETRY"
    return "unknown",None,"UNKNOWN_TRANSPORT"

class Call:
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
            if status!="cooldown" or time.monotonic()>=deadline:raise PhaseFailure("PRECLAIM_HOLD")
            time.sleep(min(.5,max(0,deadline-time.monotonic())))
        else:raise PhaseFailure("PRECLAIM_HOLD")
        need(permit.request==req)
        try:
            result=access._iiko_request_legacy(b,INDICES[path],body,token,timeout=timeout)
        except BaseException as e:
            out,delay,code=failure(e)
            try:
                done=self.gate.finish(self.store.authority,permit,out,retry_after=delay)
                need(done in ("complete","limited","uncertain"))
            except BaseException:raise PhaseFailure("COMPLETION_UNCONFIRMED") from None
            raise PhaseFailure(code,delay) from None
        need(self.gate.finish(self.store.authority,permit,"complete")=="complete")
        if path==PATHS[0]:admission._bind_token(access.report_token(result),b.token_scope,remember=True)
        return result

def collect(arm,store,values,connect):
    """Old exact grouped parser and transport, four deterministic admitted requests."""
    call=Call(arm,store,values);previous=socket.create_connection
    access._manual_fields_cache=None;socket.create_connection=connect
    try:
        token=access.report_token(call.invoke(PATHS[0],values,timeout=8))
        tree=call.invoke(PATHS[1],{},token,timeout=12)
        cols=access.report_columns(call.invoke(PATHS[2],{"reportType":"SALES"},token,timeout=12))
        _,entries,meta,payload=group.network_scope(tree,list(arm.cards),cols,arm.days)
        call.boundary.expected_payload=payload
        report=call.invoke(PATHS[3],payload,token,timeout=16)
        days,coverage=group.parse_network(report,entries,meta,arm.days)
        need(call.boundary.calls==4)
        return days,coverage
    except PhaseFailure:raise
    except BaseException:raise PhaseFailure("SCOPE_OR_RESULT_HOLD") from None
    finally:
        socket.create_connection=previous;access._manual_fields_cache=None;admission._TOKENS.clear();call.boundary.values.clear()

def plan_intent(arm,read,batch):
    need(not read["held"] and not read["reserved"])
    ident=p.sha(p.enc([arm.pin,read["snapshot"],batch]))
    requests=[dict(method=x,request=str(uuid5(NAMESPACE_URL,"CORE-standing:"+ident+":"+x))) for x in PATHS]
    need(not any(x["request"] in {v["request"] for v in read["history"]} for x in requests))
    return dict(policy_sha256=arm.pin,batch=batch,before_snapshot_sha256=read["snapshot"],requests=requests,
                publication_allowed=False,metrics_allowed=False,stoplists_allowed=False)

class Journal(p.Journal):
    def begin_runtime(self,doc):
        h=p.sha(p.enc(doc));need(not self.unresolved())
        self._put(h+".intent",dict(intent=doc,unknown_until_reconciled=True));return h
    def finish_runtime(self,h,result):
        need(self.unresolved()==[h+".intent"]);return self._put(h+".result",result)

@contextmanager
def enabled():
    need(admission.FLAG not in os.environ)
    os.environ[admission.FLAG]="1"
    try:yield
    finally:os.environ.pop(admission.FLAG,None)

def due(read,schedule,t):
    return max(schedule,p.deadline(read["account_due"],t),*(p.deadline(x[1],t) for x in read["buckets"]))

class Runner:
    """One bounded standing policy; after crash, any journal blocks restart."""
    def __init__(self,arm,values,connect,journal,relay_ready=lambda:True):
        self.arm,self.values,self.connect,self.j=arm,values,connect,journal
        self.relay_ready=relay_ready
        self.store=Store(arm,arm.doc["prior_rows"]);self.expected=arm.doc["released_snapshot_sha256"]
        self.batch=0;self.retries=0;self.next=now();self.safe_clean=False
    def step(self):
        self.arm.current();g=self.store.read();t=now()
        need(g["snapshot"]==self.expected and not g["held"] and not g["reserved"] and self.store.intent is None)
        self.safe_clean=True
        if self.batch>=self.arm.doc["max_batches"] or len(g["history"])+4>p.PACING[3]:return "STOP_BOUNDED_POLICY",None
        ready=due(g,self.next,t)
        if ready==datetime.max.replace(tzinfo=timezone.utc) or ready+timedelta(seconds=90)>=self.arm.expires:
            return "STOP_POLICY_OR_COOLDOWN",None
        if ready>t:return "WAIT_DURABLE_COOLDOWN",ready
        self.arm.current()
        if not self.relay_ready():return "WAIT_RELAY_NO_PROVIDER",t+timedelta(seconds=5)
        doc=plan_intent(self.arm,g,self.batch);h=self.j.begin_runtime(doc);self.store.intent=doc
        self.safe_clean=False;self.batch+=1;outcome="SUCCESS";retry=None;candidate=None
        try:
            days,coverage=collect(self.arm,self.store,self.values,self.connect)
            raw=p.enc(dict(format=FORMAT,policy_sha256=self.arm.pin,intent_sha256=h,account=str(self.arm.scope.account),revision=str(self.arm.scope.revision),
                dates=[x.isoformat() for x in self.arm.days],days=days,coverage=coverage,publication_allowed=False,metrics_qualified=False))
            need(0<len(raw)<8000000)
            candidate=p.sha(raw);self.j._put(candidate+".candidate",r.decode(raw))
        except PhaseFailure as e:outcome=e.code;retry=e.retry_after
        # A local publication/write failure is unknown and leaves unresolved intent.
        after=self.store.read();prefix=after["added"];clean=not after["held"] and not after["reserved"]
        if outcome=="SUCCESS":need(len(prefix)==4 and clean and all(x["state"]=="complete" and x["limited_recorded"] is False for x in prefix))
        if not prefix:raise PhaseFailure("NO_DURABLE_ATTEMPT_REVIEW_REQUIRED")
        self.j.finish_runtime(h,dict(outcome=outcome,after_snapshot_sha256=after["snapshot"],history=after["history"],candidate_sha256=candidate,
                                     publication_allowed=False,held=after["held"],reserved=after["reserved"]))
        self.store.history=after["history"];self.store.intent=None;self.expected=after["snapshot"];self.safe_clean=clean
        if outcome=="SUCCESS":
            self.retries=0;self.next=now()+timedelta(seconds=p.TARGET_NETWORK_SECONDS)
            return "PRIVATE_REVENUE_STAGED",None
        retryable=(clean and self.retries<1 and ((outcome=="HTTP_429_OR_RETRY_AFTER" and prefix[-1]["state"]=="limited" and prefix[-1]["limited_recorded"] is True)
          or (outcome=="KNOWN_5XX" and prefix[-1]["state"]=="complete" and prefix[-1]["limited_recorded"] is False)))
        if not retryable:return "STOP_ERROR_NO_RETRY",None
        self.retries+=1;wait=p.FALLBACK_LIMIT_SECONDS if outcome=="HTTP_429_OR_RETRY_AFTER" else p.TARGET_NETWORK_SECONDS
        # Huge Retry-After is already handled by GateCore as indefinite.
        self.next=now()+timedelta(seconds=max(wait,min(retry or 0,86400)))
        return "WAIT_NEW_GENERATION_NO_REPLAY",self.next
    def serve(self,*,sleep=time.sleep):
        # Root protected persistent state directory must be new per approved
        # policy, never clear existing journal to replay a committed grant.
        need(set(os.listdir(self.j.fd))=={"owner.lock"})
        with enabled(),self.store.batch():
            try:
                while True:
                    if now()+timedelta(seconds=90)>=self.arm.expires:
                        print("STOP_POLICY_EXPIRING",flush=True);return
                    status,until=self.step();print(status,flush=True)
                    if status.startswith("STOP"):return
                    if until is not None:
                        # Keep the one session owner lock, recheck policy at
                        # most 30 seconds; no provider calls during wait.
                        sleep(max(0,min(30,(until-now()).total_seconds())))
            finally:
                # Any unknown/incomplete intent stays held by GateCore or
                # requires root review; do not clear a stale reservation.
                if self.safe_clean and self.store.intent is None:
                    closed=self.store.rehold_clean(self.expected)
                    self.j._put("standing-stop.receipt",dict(after_snapshot_sha256=closed["snapshot"],held=True,publication_allowed=False))

def serve_actual(policy_path,policy_pin):
    qualifier.check_env();need(os.getuid()==os.getgid()==10011 and len(Path("/proc/swaps").read_text().splitlines())==1)
    need({name for _,name in socket.if_nameindex()}=={"lo"})
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    arm=Arm(policy_path,policy_pin)
    # Exact credential file must be a read-only mount, not copied/printed.
    values=old_worker.bundle(arm,CRED,mount=True)
    try:
        with Journal(arm.state_dir) as j:
            # Host must supply bounded same-UID private TLS relay. No direct
            # network and no fallback when absent. A fresh exact relay window
            # is required before each phase by host supervisor.
            def relay_ready():
                try:
                    st=Path("/egress/https.sock").lstat()
                    return stat.S_ISSOCK(st.st_mode) and st.st_uid==0 and st.st_gid==10011 and stat.S_IMODE(st.st_mode)==0o660
                except FileNotFoundError:return False
            Runner(arm,values,bridge.via_unix("/egress/https.sock"),j,relay_ready).serve()
    finally:values.clear()

if __name__=="__main__":
    try:
        need(len(sys.argv)==4 and sys.argv[1]=="--serve")
        serve_actual(*sys.argv[2:])
    except BaseException:
        print("CORE_STANDING_RUNTIME_HOLD_NO_REPLAY",flush=True);raise SystemExit(78) from None
