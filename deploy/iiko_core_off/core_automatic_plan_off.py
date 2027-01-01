"""CORE automatic collector planning + private normalization, OFF.

No provider transport, runtime activation, sleeping worker, SQL mutation,
credential read, token storage or Sales publication. Reuses exact grouped
revenue and receipt-metric parsers; future host may only claim requests via
the existing shared GateCore after separate authority qualification.
"""
from datetime import datetime,timedelta,timezone,date
from zoneinfo import ZoneInfo
from uuid import UUID,uuid5,NAMESPACE_URL
from pathlib import Path
import fcntl,hashlib,json,os,re,stat

import core_network_revenue_release as r
import core_network_grouped as group
import core_network_receipt_metrics as metrics
from utils.iiko_shared_admission_core import METHODS

MSK=ZoneInfo("Europe/Moscow")
REVENUE="REVENUE_GROUPED"
PHASES=(REVENUE,metrics.HOURLY,metrics.CHANNEL)
TARGET_NETWORK_SECONDS=180 # exact legacy fast-all scheduler, not provider rule
TARGET_SINGLE_SECONDS=60   # legacy alternate; not authorized in network plan
PACING=(2,600,60,1000)    # unchanged actual dedicated gate
FALLBACK_LIMIT_SECONDS=1800
MAX_KNOWN_RETRY=1
FORMAT="CORE_AUTOMATIC_PRIVATE_PHASE_OFF_NOT_PUBLISHABLE"
BUCKETS=("auth","dictionary","metadata","olap")

def need(ok):
    if not ok:raise ValueError("HOLD")
def enc(x):return r.enc(x)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def pin(s):need(type(s) is str and re.fullmatch("[a-f0-9]{64}",s));return s
def uid(s):need(type(s) is str and str(UUID(s))==s and UUID(s).int);return s
def utc(s):
    t=datetime.fromisoformat(s);need(type(s) is str and t.utcoffset()==timedelta(0));return t
def msk_dates(now):
    today=now.astimezone(MSK).date();return [(today-timedelta(days=1)).isoformat(),today.isoformat()]
def deadline(s,now):
    if s=="-infinity":return now
    if s=="infinity":return datetime.max.replace(tzinfo=timezone.utc)
    return utc(s)
def after_seconds(t,secs):
    return min(datetime.max.replace(tzinfo=timezone.utc),t+timedelta(seconds=secs))

def inspect_sql(commit):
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

def view(g,now,account=None,revision=None):
    need(g["same"] is True and type(g["held"]) is bool and type(g["reserved"]) is bool)
    pin(g["snapshot"]);uid(g["account"]);uid(g["revision"])
    if account is not None:need((g["account"],g["revision"])==(account,revision))
    checked=utc(g["checked_at_utc"]);need(timedelta(0)<=now-checked<=timedelta(seconds=30))
    need(g["observed_at_utc"]=="-infinity" or (g["observed_at_utc"]!="infinity" and utc(g["observed_at_utc"])<=checked))
    deadline(g["account_not_before_utc"],now)
    rows=g["attempts"];need(type(rows) is list and 16<=len(rows)<=1000)
    by={}
    for x in rows:
        need(set(x)=={"digest","request","method","lane","state","limited_recorded"} and
             uid(x["request"]) not in by and pin(x["digest"]) and x["lane"]=="sales" and
             x["method"] in (*r.FOUR,r.ORG) and type(x["limited_recorded"]) is bool and
             x["state"] in ("claimed","complete","uncertain","limited"))
        by[x["request"]]=x
    need(len({x["digest"] for x in rows})==len(rows))
    buckets=g["bucket_times"];need(type(buckets) is list and tuple(x["bucket"] for x in buckets)==BUCKETS)
    for x in buckets:deadline(x["not_before_utc"],now)
    return by

def start_state(g,now,roster_pin,baseline_pin,phase=metrics.HOURLY,scope_pin=None,cycle=None):
    rows=view(g,now)
    need(g["held"] is True and g["reserved"] is False and phase in PHASES and scope_pin is not None)
    # Initial actual #1050 held16 or later separately reconciled source.
    # Preserve all old rows, including historical uncertain attempts.
    need(phase==REVENUE or baseline_pin is not None)
    if baseline_pin is not None:pin(baseline_pin)
    return dict(version=1,state="READY",account=g["account"],revision=g["revision"],
      roster_sha256=pin(roster_pin),scope_sha256=pin(scope_pin),snapshot=g["snapshot"],history=sorted(rows.values(),key=lambda x:x["request"]),
      phase=phase,cycle=uid(cycle) if cycle else str(uuid5(NAMESPACE_URL,"CORE-cycle:"+g["snapshot"]+phase)),
      generation=0,retries=0,dates=msk_dates(now),baseline_sha256=baseline_pin,due_at=now.isoformat(),
      publication_allowed=False,activation_allowed=False)

def _required():
    # A cold batch reuses the already qualified exact four paths. No extra
    # metadata retry even if the old helper attempts one. Existing token
    # binding registry is 300s, so do not claim a cross-600s token cache.
    paths=tuple(r.FOUR)
    need(tuple(METHODS["sales",p] for p in paths)==BUCKETS)
    return paths
def plan(state,g,now,scope_valid_until,*,automatic_approved=False):
    need(state["version"]==1 and state["publication_allowed"] is False and state["activation_allowed"] is False)
    rows=view(g,now,state["account"],state["revision"])
    need(g["snapshot"]==state["snapshot"] and sorted(rows.values(),key=lambda x:x["request"])==state["history"])
    if state["state"]!="READY" or not g["held"] or g["reserved"]:
        return dict(status="HOLD_UNRECONCILED_OR_HELD_FENCE",provider_calls=0,release_allowed=False)
    if state["dates"]!=msk_dates(now):
        return dict(status="HOLD_MOSCOW_DATE_ROLLOVER_REVIEW_NEW_CYCLE",provider_calls=0,release_allowed=False)
    if len(rows)+len(_required())>PACING[3]:
        return dict(status="HOLD_LEDGER_CAP",provider_calls=0,release_allowed=False)
    need(automatic_approved is False) # no production enable path in this draft
    due=max(deadline(state["due_at"],now),deadline(g["account_not_before_utc"],now),
            *(deadline(x["not_before_utc"],now) for x in g["bucket_times"]))
    expiry=utc(scope_valid_until)
    if due==datetime.max.replace(tzinfo=timezone.utc):
        return dict(status="HOLD_INDEFINITE_PROVIDER_DEADLINE",provider_calls=0,release_allowed=False)
    if due+timedelta(seconds=90)>=expiry:
        return dict(status="HOLD_SCOPE_RENEW_BEFORE_DUE",due_at=due.isoformat(),provider_calls=0,release_allowed=False)
    if due>now:return dict(status="WAIT_DURABLE_COOLDOWN",due_at=due.isoformat(),provider_calls=0,release_allowed=False)
    ids=[dict(method=p,bucket=METHODS["sales",p],request=str(uuid5(NAMESPACE_URL,
               ":".join(("CORE-off",state["account"],state["revision"],state["cycle"],state["phase"],str(state["generation"]),p))))) for p in _required()]
    need(not any(x["request"] in rows for x in ids))
    doc=dict(status="PRIVATE_PHASE_PLAN_OFF_REQUIRES_SEPARATE_RELEASE",account=state["account"],
        revision=state["revision"],phase=state["phase"],generation=state["generation"],cycle=state["cycle"],dates=state["dates"],
        roster_sha256=state["roster_sha256"],scope_sha256=state["scope_sha256"],baseline_sha256=state["baseline_sha256"],
        before_snapshot_sha256=g["snapshot"],requests=ids,max_calls=4,policy=list(PACING),
        due_at=due.isoformat(),expires_at=expiry.isoformat(),provider_calls=0,release_allowed=False,publication_allowed=False)
    return dict(doc,plan_sha256=sha(enc(doc)))

def check_plan(p):
    copy=dict(p);h=pin(copy.pop("plan_sha256"));need(h==sha(enc(copy)) and p["status"]=="PRIVATE_PHASE_PLAN_OFF_REQUIRES_SEPARATE_RELEASE"
       and p["provider_calls"]==0 and p["release_allowed"] is False and p["publication_allowed"] is False and p["policy"]==list(PACING)
       and p["phase"] in PHASES and tuple(x["method"] for x in p["requests"])==_required())
    return h

def normalize(p,tree,cards,cols,report,baseline_raw=None):
    """Reuse exact #1050/#1056 algorithms on already obtained private data."""
    check_plan(p);days=[date.fromisoformat(x) for x in p["dates"]]
    need(sha(enc(cards))==p["roster_sha256"])
    if p["phase"]==REVENUE:
        need(baseline_raw is None and p["baseline_sha256"] is None)
        _,entries,meta,_=group.network_scope(tree,cards,cols,days)
        data,coverage=group.parse_network(report,entries,meta,days)
        full=all(coverage[k].get(d)=="PRESENT" for k in coverage for d in p["dates"])
    else:
        need(type(baseline_raw) is bytes and sha(baseline_raw)==pin(p["baseline_sha256"]))
        baseline=r.decode(baseline_raw)
        need(baseline["publication_allowed"] is False and baseline["account"]==p["account"] and baseline["revision"]==p["revision"]
             and baseline["dates"]==p["dates"] and baseline["roster_sha256"]==p["roster_sha256"]
             and baseline["phase"]==(REVENUE if p["phase"]==metrics.HOURLY else metrics.HOURLY))
        _,entries,meta,fields,_=metrics.plan(tree,cards,cols,days,p["phase"])
        data,coverage=metrics.apply(report,entries,meta,fields,days,baseline["days"],p["phase"])
        required="MATCHED_INDEPENDENT_HOURS" if p["phase"]==metrics.HOURLY else "MATCHED_ALL_PAYMENT_ROWS"
        full=all(coverage[k].get(d)==required for k in coverage for d in p["dates"])
    need(set(coverage)=={c["key"] for c in cards} and all(set(x)==set(p["dates"]) for x in coverage.values()))
    obj=dict(format=FORMAT,phase=p["phase"],account=p["account"],revision=p["revision"],cycle=p["cycle"],
      plan_sha256=p["plan_sha256"],roster_sha256=p["roster_sha256"],dates=p["dates"],baseline_sha256=p["baseline_sha256"],
      days=data,coverage=coverage,fully_matched=full,publication_allowed=False)
    return enc(obj)

def historical_baseline(raw,candidate_pin,cards,dates,account,revision):
    """Offline adaptation of exact #1050 private candidate; host must pin full index chain separately."""
    need(sha(raw)==pin(candidate_pin));obj=r.decode(raw)
    need(obj["format"]==group.FORMAT and obj["kind"]=="NETWORK_SCOPED_REVENUE_ONLY" and obj["publication_allowed"] is False
         and obj["account"]==account and obj["revision"]==revision)
    need(len(dates)==2 and all(date.fromisoformat(d).isoformat()==d for d in dates))
    r.validate_network_days(obj["days"],dates,obj["coverage"],cards)
    return enc(dict(format=FORMAT,phase=REVENUE,account=account,revision=revision,dates=dates,
      roster_sha256=sha(enc(cards)),days=obj["days"],coverage=obj["coverage"],publication_allowed=False,
      source_candidate_sha256=candidate_pin,fully_matched=False))

def finish(state,p,after,now,outcome,*,candidate_raw=None,retry_after=None):
    check_plan(p);need(p["before_snapshot_sha256"]==state["snapshot"] and p["cycle"]==state["cycle"] and
       p["phase"]==state["phase"] and p["generation"]==state["generation"])
    rows=view(after,now,state["account"],state["revision"]);old={x["request"]:x for x in state["history"]}
    need(after["snapshot"]!=state["snapshot"] and all(rows.get(k)==v for k,v in old.items()))
    added=set(rows)-set(old);wanted=p["requests"];n=len(added)
    need(0<n<=4 and added=={x["request"] for x in wanted[:n]} and
       all(rows[x["request"]]["method"]==x["method"] for x in wanted[:n]))
    terminal=[rows[x["request"]] for x in wanted[:n]]
    base=dict(state,snapshot=after["snapshot"],history=sorted(rows.values(),key=lambda x:x["request"]))
    if outcome=="SUCCESS":
        need(n==4 and after["held"] and not after["reserved"] and
             all(x["state"]=="complete" and x["limited_recorded"] is False for x in terminal) and type(candidate_raw) is bytes)
        c=r.decode(candidate_raw);need(c["format"]==FORMAT and c["plan_sha256"]==p["plan_sha256"] and c["phase"]==p["phase"]
             and c["account"]==state["account"] and c["revision"]==state["revision"] and c["dates"]==state["dates"]
             and c["cycle"]==p["cycle"] and c["roster_sha256"]==p["roster_sha256"] and c["baseline_sha256"]==p["baseline_sha256"]
             and c["publication_allowed"] is False)
        phase=PHASES[(PHASES.index(state["phase"])+1)%len(PHASES)]
        if phase==REVENUE:
            # At the next complete cycle pin fresh dates and independent scope
            # again; no automatic rollover or publication.
            return dict(base,state="COMPLETE_PRIVATE_REVIEW_REQUIRED",phase=phase,baseline_sha256=None,
                        candidate_sha256=sha(candidate_raw),due_at=after_seconds(now,TARGET_NETWORK_SECONDS).isoformat())
        return dict(base,state="READY",phase=phase,generation=0,retries=0,baseline_sha256=sha(candidate_raw),
                    due_at=now.isoformat())
    need(candidate_raw is None and outcome in ("HTTP_400","HTTP_401","HTTP_403","UNKNOWN_TRANSPORT","SCOPE_MISMATCH","INCOMPLETE","HTTP_429","KNOWN_5XX"))
    # Do not retry 400/401/403, transport uncertainty, scope mismatch or
    # incomplete ledger. No duplicate attempts: new generation on bounded
    # separately qualified known 5xx/429 only.
    if outcome=="HTTP_429":
        need(terminal[-1]["limited_recorded"] is True)
        if terminal[-1]["state"]!="limited":return dict(base,state="HOLD_ERROR_NO_RETRY",outcome=outcome)
    elif outcome=="KNOWN_5XX":need(terminal[-1]["state"]=="complete" and not terminal[-1]["limited_recorded"])
    else:return dict(base,state="HOLD_ERROR_NO_RETRY",outcome=outcome)
    if after["reserved"] or not after["held"] or state["retries"]>=MAX_KNOWN_RETRY or any(x["state"]!="complete" for x in terminal[:-1]):
        return dict(base,state="HOLD_ERROR_NO_RETRY",outcome=outcome)
    need(retry_after is None or type(retry_after) is int and 0<=retry_after<=86400)
    pause=max(FALLBACK_LIMIT_SECONDS,retry_after or 0) if outcome=="HTTP_429" else max(TARGET_NETWORK_SECONDS,retry_after or 0)
    due=max(after_seconds(now,pause),deadline(after["account_not_before_utc"],now),
            *(deadline(x["not_before_utc"],now) for x in after["bucket_times"]))
    if due==datetime.max.replace(tzinfo=timezone.utc):return dict(base,state="HOLD_ERROR_NO_RETRY",outcome=outcome)
    return dict(base,state="READY",generation=state["generation"]+1,retries=state["retries"]+1,due_at=due.isoformat())

class Journal:
    """One local owner, append-only private plan/result pins; no transport.

    An unresolved intent is a HOLD, never reissued. A future host still must
    hold the actual GateCore session lock and live authority independently.
    """
    def __init__(self,path):
        p=Path(path);s=p.lstat()
        need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid()
             and stat.S_IMODE(s.st_mode)==0o700)
        self.fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        self.lock=os.open("owner.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600,dir_fd=self.fd)
        try:
            s=os.fstat(self.lock);need(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1)
            fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BaseException:os.close(self.lock);os.close(self.fd);raise
    def close(self):
        os.close(self.lock);os.close(self.fd)
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
    def _put(self,name,obj):
        raw=enc(obj);f=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=self.fd)
        with os.fdopen(f,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
        os.fsync(self.fd);return sha(raw)
    def unresolved(self):
        names=set(os.listdir(self.fd))
        return sorted(x for x in names if x.endswith(".intent") and x.removesuffix(".intent")+".result" not in names)
    def begin(self,p):
        h=check_plan(p);need(not self.unresolved())
        return self._put(h+".intent",dict(plan=p,provider_started_unknown_until_reconciled=True,publication_allowed=False))
    def complete(self,p,outcome,after_pin):
        h=check_plan(p);need(self.unresolved()==[h+".intent"]);pin(after_pin)
        need(outcome in ("SUCCESS","HTTP_429","KNOWN_5XX","HOLD_ERROR_NO_RETRY"))
        return self._put(h+".result",dict(plan_sha256=h,outcome=outcome,after_snapshot_sha256=after_pin,publication_allowed=False))

if __name__=="__main__":print("CORE_AUTOMATIC_PLAN_OFF_NO_PROVIDER_NO_DATABASE")
