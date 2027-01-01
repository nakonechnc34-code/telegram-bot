"""OFF long-lived controller for the single common iiko account.

This controller does not perform provider/host/database operations. Existing
GateCore/qualified six-read worker and exact root live-ledger ACK adapter are
execution authority; this is the durable root scheduler/health contract.
"""
from datetime import datetime,timedelta,timezone,time,date
from zoneinfo import ZoneInfo
from uuid import UUID,uuid5,NAMESPACE_URL
from pathlib import Path
import hashlib,json,os,re,stat

MSK=ZoneInfo("Europe/Moscow")
FORMAT="WOKKER_CORE_STANDING_OWNER_AUTHORITY_V1"
STATUS="WOKKER_CORE_STANDING_SUPERVISOR_STATE_V1"
PATHS=("AUTH","TREE","METADATA","PAYMENT_NET_CHECKS","AUTH_REFRESH","INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT")
BUCKETS={"auth","dictionary","metadata","olap"}
PACING=(2,600,60,1000)
CYCLE_RESERVE=750
LEDGER_WARN=800

def need(v):
    if not v:raise ValueError("HOLD")
def pin(v):
    need(type(v)is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(v):
    need(type(v)is str and str(UUID(v))==v and UUID(v).int);return v
def utc(v):
    t=datetime.fromisoformat(v);need(t.utcoffset()==timedelta(0));return t
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def sha(v):return hashlib.sha256(v if type(v)is bytes else enc(v)).hexdigest()

def validate_authority(a):
    need(set(a)==set("format account revision credential_fingerprint company_fingerprint binding_sha256 owner_reference owner_source_sha256 approved_at active_until revoked same_triplet all_known_other_callers_fenced unknown_external_callers_accepted remaining_capacity_unknown exact_stages limits max_calls_per_cycle max_calls_rolling_hour no_provider_writes no_stoplists no_telegram no_extra_history allow_known_finite_429_new_generation scoped_reader_only allow_live_scoped_reader_transfer".split()))
    need(a["format"]==FORMAT and a["revoked"] is False
      and type(a["owner_reference"])is str and re.fullmatch("[A-Za-z0-9_:-]{10,160}",a["owner_reference"])
      and all(a[k] is True for k in ("same_triplet","all_known_other_callers_fenced","unknown_external_callers_accepted","remaining_capacity_unknown","no_provider_writes","no_stoplists","no_telegram","no_extra_history","scoped_reader_only"))
      and type(a["allow_known_finite_429_new_generation"])is bool and type(a["allow_live_scoped_reader_transfer"])is bool
      and a["exact_stages"]==list(PATHS) and a["limits"]==list(PACING) and a["max_calls_per_cycle"]==6 and a["max_calls_rolling_hour"]==24)
    uid(a["account"]);uid(a["revision"])
    for k in ("credential_fingerprint","company_fingerprint","binding_sha256","owner_source_sha256"):pin(a[k])
    approved=utc(a["approved_at"])
    if a["active_until"] is not None:need(utc(a["active_until"])>approved)
    return a
def current_authority(a,t):
    validate_authority(a);need(utc(a["approved_at"])<=t and (a["active_until"] is None or t<utc(a["active_until"])))
    return sha(enc(a))
def moscow_days(t):
    d=t.astimezone(MSK).date();return [(d-timedelta(days=1)).isoformat(),d.isoformat()]
def midnight(t):
    return datetime.combine(t.astimezone(MSK).date()+timedelta(days=1),time.min,tzinfo=MSK).astimezone(timezone.utc)

def validate_ledger(g,a):
    need(set(g)==set("account revision credential_fingerprint company_fingerprint binding_sha256 snapshot held reserved same attempt_count account_due bucket_due rolling_hour_attempts".split()))
    need(g["same"] is True and all(g[k]==a[k] for k in ("account","revision","credential_fingerprint","company_fingerprint","binding_sha256")) and pin(g["snapshot"])
      and type(g["held"])is bool and type(g["reserved"])is bool and type(g["attempt_count"])is int and 0<=g["attempt_count"]<=PACING[3]
      and type(g["rolling_hour_attempts"])is int and 0<=g["rolling_hour_attempts"]<=g["attempt_count"] and set(g["bucket_due"])==BUCKETS)
    return g
def due(x):
    return datetime.max.replace(tzinfo=timezone.utc) if x=="infinity" else utc(x)

def initial(a,g,t):
    authority=current_authority(a,t);validate_ledger(g,a);need(not g["held"] and not g["reserved"])
    return dict(format=STATUS,authority_sha256=authority,sequence=0,expected_snapshot=g["snapshot"],attempt_count=g["attempt_count"],
       phase="IDLE",pending=None,last_result_sha256=None,last_ack_sha256=None,last_coverage=None,health="READY",next_not_before=t.isoformat())
def validate_state(s,a):
    need(set(s)==set("format authority_sha256 sequence expected_snapshot attempt_count phase pending last_result_sha256 last_ack_sha256 last_coverage health next_not_before".split())
      and s["format"]==STATUS and s["authority_sha256"]==sha(enc(validate_authority(a))) and type(s["sequence"])is int and s["sequence"]>=0
      and type(s["attempt_count"])is int and 0<=s["attempt_count"]<=PACING[3] and pin(s["expected_snapshot"])
      and s["phase"] in ("IDLE","INTENT","HOLD","UPDATE_DRAIN") and (s["pending"] is not None if s["phase"]=="INTENT" else s["pending"] is None))
    for k in ("last_result_sha256","last_ack_sha256"):
        if s[k] is not None:pin(s[k])
    due(s["next_not_before"]);return s
def result_health(s,decision):
    return dict(service="ON",provider_calls_allowed=decision["action"]=="BEGIN_NEW_CYCLE",status=decision["action"],reason=decision.get("reason"),
       attempts=s["attempt_count"],last_coverage=s["last_coverage"],last_result_sha256=s["last_result_sha256"],next_not_before=decision.get("not_before"))
def decide(a,s,g,t):
    """No mutation. Supervisor stays ON waiting/HOLD, never replays intent."""
    try:authority=current_authority(a,t);validate_state(s,a);validate_ledger(g,a)
    except (ValueError,KeyError,TypeError):return dict(action="HOLD_AUTHORITY",reason="REVOKED_EXPIRED_OR_POLICY_CHANGED")
    if s["phase"]=="INTENT":return dict(action="HOLD_UNRESOLVED",reason="NO_REPLAY")
    if s["phase"]=="UPDATE_DRAIN":return dict(action="WAIT_UPDATE",reason="AUTHORIZED_UPDATE_DRAIN")
    if s["phase"]=="HOLD":return dict(action="HOLD_REVIEW",reason=s["health"])
    if g["held"] or g["reserved"] or g["snapshot"]!=s["expected_snapshot"] or g["attempt_count"]!=s["attempt_count"]:
        return dict(action="HOLD_LEDGER",reason="FENCE_OR_HISTORY_CHANGED")
    if g["attempt_count"]+6>PACING[3]:return dict(action="HOLD_LEDGER_CAPACITY",reason="APPEND_ONLY_HISTORY_LIMIT")
    earliest=max(t,due(s["next_not_before"]),due(g["account_due"]),*(due(v) for v in g["bucket_due"].values()))
    if earliest==datetime.max.replace(tzinfo=timezone.utc):return dict(action="HOLD_PROVIDER_LIMIT",reason="INDEFINITE_DURABLE_COOLDOWN")
    if g["rolling_hour_attempts"]+6>a["max_calls_rolling_hour"]:
        return dict(action="WAIT_ROLLING_BUDGET",not_before=(t+timedelta(seconds=60)).isoformat())
    cut=midnight(t)
    if earliest+timedelta(seconds=CYCLE_RESERVE)>=cut:
        return dict(action="WAIT_MOSCOW_ROLLOVER",not_before=max(cut,earliest).isoformat())
    if a["active_until"] is not None and earliest+timedelta(seconds=CYCLE_RESERVE)>=utc(a["active_until"]):
        return dict(action="HOLD_AUTHORITY",reason="NO_COMPLETE_CYCLE_BEFORE_EXPIRY")
    if earliest>t:return dict(action="WAIT_DURABLE_COOLDOWN",not_before=earliest.isoformat())
    return dict(action="BEGIN_NEW_CYCLE",authority_sha256=authority,days=moscow_days(t),cycle_expires_at=cut.isoformat(),capacity_warning=g["attempt_count"]>=LEDGER_WARN)
def begin(a,s,g,t):
    d=decide(a,s,g,t);need(d["action"]=="BEGIN_NEW_CYCLE")
    ident=sha(enc([s["authority_sha256"],s["expected_snapshot"],s["sequence"],d["days"]]))
    req=[dict(ordinal=i,stage=k,request=str(uuid5(NAMESPACE_URL,"CORE-standing:"+ident+":"+str(i)+":"+k))) for i,k in enumerate(PATHS)]
    intent=dict(sequence=s["sequence"],before_snapshot_sha256=s["expected_snapshot"],authority_sha256=s["authority_sha256"],days=d["days"],created_at=t.isoformat(),expires_at=d["cycle_expires_at"],requests=req,no_replay=True)
    return dict(s,phase="INTENT",pending=intent,health="COLLECTING"),intent

def close(a,s,result,ack,t):
    """Root validation of actual ledger and source receipt occurs before this
    transition. Every request is unique; never reopen the same ordinal."""
    validate_state(s,a);need(s["phase"]=="INTENT")
    it=s["pending"];need(result["intent_sha256"]==sha(enc(it)) and result["before_snapshot_sha256"]==s["expected_snapshot"]
      and type(result["new_attempts"])is int and 1<=result["new_attempts"]<=6 and result["attempt_count"]==s["attempt_count"]+result["new_attempts"]
      and result["attempt_count"]<=PACING[3] and pin(result["after_snapshot_sha256"]) and type(result["unreserved"])is bool and type(result["held"])is bool)
    rp=sha(enc(result));worker_pin=pin(result["worker_result_sha256"]);base=dict(s,sequence=s["sequence"]+1,expected_snapshot=result["after_snapshot_sha256"],attempt_count=result["attempt_count"],pending=None,last_result_sha256=rp)
    if result["outcome"]=="SUCCESS":
        need(result["new_attempts"]==6 and result["unreserved"] and not result["held"])
        if ack is None:return dict(base,phase="HOLD",health="COMPLETED_SOURCE_ACK_MISSING_NO_REPLAY",next_not_before="infinity")
        need(type(ack)is dict and ack["result_sha256"]==worker_pin and ack["publication_allowed"] is False and pin(ack["normalized_sha256"]) and pin(ack["stage_result_sha256"]))
        coverage=result["coverage"];need(set(coverage)=={"present","unknown"} and type(coverage["present"])is int and 0<=coverage["present"]<=28 and coverage["unknown"]==28-coverage["present"])
        return dict(base,phase="IDLE",last_ack_sha256=sha(enc(ack)),last_coverage=coverage,health="ACKED",next_not_before=(t+timedelta(seconds=180)).isoformat())
    need(ack is None)
    if result["outcome"]=="KNOWN_LIMITED_429" and a["allow_known_finite_429_new_generation"] is True:
        # A new generation is permitted only after exact known quiescent
        # limited response and durable finite deadline. Never retry same ID.
        if result["unreserved"] and not result["held"] and result.get("limited_recorded") is True and result.get("next_not_before")!="infinity":
            when=due(result["next_not_before"]);need(when>=t)
            return dict(base,phase="IDLE",health="KNOWN_429_WAIT_NEW_GENERATION",next_not_before=when.isoformat())
    return dict(base,phase="HOLD",health="PROVIDER_OR_ACK_REVIEW_NO_REPLAY",next_not_before="infinity")

def owner_update_drain(a,s,approval_ref):
    validate_state(s,a);need(s["phase"]=="IDLE" and type(approval_ref)is str and re.fullmatch("[A-Za-z0-9_:-]{10,160}",approval_ref))
    return dict(s,phase="UPDATE_DRAIN",health="AUTHORIZED_UPDATE_DRAIN")
class StateJournal:
    """Root-only private append-only transition journal. One process lock.
    An orphan transition after crash blocks automatic restart; no intent
    replay or automatic removal. No provider, database or portal writes.
    """
    def __init__(self,path):
        self.path=Path(path);self.lock=None
    def __enter__(self):
        import fcntl
        d=self.path;s=d.lstat();need(d.is_absolute() and d.resolve()==d and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700)
        self.lock=os.open(d/".lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600);s=os.fstat(self.lock)
        need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o600)
        try:fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BaseException:os.close(self.lock);self.lock=None;raise
        return self
    def __exit__(self,*_):
        if self.lock is not None:os.close(self.lock);self.lock=None
    def _read(self,p):
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o400 and s.st_nlink==1 and 0<s.st_size<=1000000)
            b=f.read(1000001);need(len(b)==s.st_size);return b
    def _write(self,p,b):
        fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
        with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
    def _sync(self):
        fd=os.open(self.path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
    def read(self):
        need(self.lock is not None)
        files=list(self.path.glob("*.event"));cur=self.path/"current.json"
        if not os.path.lexists(cur):need(not files);return None
        raw=self._read(cur);head=json.loads(raw);need(set(head)=={"seq","event_sha256","state_sha256"} and type(head["seq"])is int and head["seq"]>=0 and pin(head["event_sha256"]) and pin(head["state_sha256"]))
        # A previous interrupted event must never be treated as current.
        need(len(files)==head["seq"]+1)
        prev=None;state=None
        for seq in range(head["seq"]+1):
            matches=list(self.path.glob(str(seq)+"-*.event"));need(len(matches)==1)
            raw=self._read(matches[0]);e=json.loads(raw);h=sha(raw)
            need(matches[0].name==str(seq)+"-"+h+".event" and set(e)=={"seq","previous_event_sha256","state"} and e["seq"]==seq and e["previous_event_sha256"]==prev)
            prev=h;state=e["state"]
        need(prev==head["event_sha256"] and sha(enc(state))==head["state_sha256"]);return state
    def commit(self,previous,state):
        need(self.lock is not None and self.read()==previous)
        cur=self.path/"current.json"
        old=json.loads(self._read(cur)) if os.path.lexists(cur) else None
        seq=0 if old is None else old["seq"]+1;prev=None if old is None else old["event_sha256"]
        event=enc(dict(seq=seq,previous_event_sha256=prev,state=state));digest=sha(event)
        self._write(self.path/(str(seq)+"-"+digest+".event"),event);self._sync()
        head=enc(dict(seq=seq,event_sha256=digest,state_sha256=sha(enc(state))))
        temp=self.path/(".next-"+digest);self._write(temp,head);os.replace(temp,cur);self._sync()
        return digest
class SupervisorLoop:
    """One long-lived root process; callbacks supplied only by exact reviewed
    local host integration. Worker callback must itself enforce each durable
    GateCore permit and verified ACK. The controller will never replay an
    unfinished journal intent after crash or exceptions.
    """
    def __init__(self,journal,authority,ledger,run_cycle,health,clock=lambda:datetime.now(timezone.utc),sleep=None):
        import time as clock_time
        self.journal,self.authority,self.ledger,self.run_cycle,self.health,self.clock=journal,authority,ledger,run_cycle,health,clock
        self.sleep=sleep or clock_time.sleep
    def step(self):
        a=self.authority();t=self.clock();s=self.journal.read()
        if s is None:
            g=self.ledger();s=initial(a,g,t);self.journal.commit(None,s)
        else:
            # Even in HOLD, retain service health and no new provider call.
            if s["phase"]=="INTENT":
                d=dict(action="HOLD_UNRESOLVED",reason="NO_REPLAY");self.health(result_health(s,d));return d
            g=self.ledger()
        d=decide(a,s,g,t);self.health(result_health(s,d))
        if d["action"]!="BEGIN_NEW_CYCLE":return d
        pending,intent=begin(a,s,g,t);self.journal.commit(s,pending)
        # Intent is durable before worker enables a provider permit. If any
        # exception occurs, leave pending and fail closed on subsequent step.
        try:
            result,ack=self.run_cycle(intent)
            final=close(a,pending,result,ack,self.clock());self.journal.commit(pending,final)
        except Exception:
            d=dict(action="HOLD_UNRESOLVED",reason="WORKER_OR_ROOT_TRANSFER_EXCEPTION");self.health(result_health(pending,d));return d
        d=dict(action="CYCLE_ACKED" if final["phase"]=="IDLE" else "HOLD_REVIEW",reason=final["health"])
        self.health(result_health(final,d));return d
    def serve(self,stopping=lambda:False):
        while not stopping():
            try:d=self.step()
            except Exception:
                # Read/authority/journal errors remain health HOLD; no
                # automatic service restart that could replay a call.
                d=dict(action="HOLD_SUPERVISOR_ERROR",reason="NO_REPLAY");self.health(dict(service="ON",provider_calls_allowed=False,status=d["action"],reason=d["reason"]))
            wait=30
            if d.get("not_before") is not None:wait=max(1,min(30,(utc(d["not_before"])-self.clock()).total_seconds()))
            self.sleep(wait)
if __name__=="__main__":print("CORE_STANDING_SUPERVISOR_OFF_NO_PROVIDER_NO_DATABASE")
