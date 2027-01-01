"""Same-owner CORE stoplist capability rehearsal, OFF and fixture-only.

Consumes the existing owner plan intent plus independently verified Cloud
dictionary mapping. Uses the SAME GateCore account/ledger/permit as Sales;
no credentials, token, auth, HTTP client, sender or production entry.
"""
from dataclasses import dataclass,replace
from datetime import datetime,timedelta,timezone
from uuid import UUID,uuid5
import re

from utils.iiko_shared_admission_core import Authority,Permit,METHODS
from utils.iiko_shared_admission_fixture import Gate
from utils.iiko_stoplists_adapter import (Plan,Method,Reply,Snapshot,MAX_BYTES,MAX_GROUPS,
    _alive,_snapshot,_query,_scope_key)
from utils.iiko_stoplists_handoff import Batch,central_candidate
from utils.iiko_stoplists_source import Scope,SourceError,_aware
from utils.stoplists_central_plan_off import Intent

POLL_MAX_AGE=timedelta(seconds=90)
DICTIONARY_MAX_AGE=timedelta(minutes=30) # fixture ceiling, not provider claim
HEX=re.compile(r"[0-9a-f]{64}\Z")
LANE="stoplists"
PHASES=(Method.ALIVE,Method.STOP_LISTS)

@dataclass(frozen=True)
class DictionaryReceipt:
    """Already-qualified immutable central Cloud dictionary cache, not POS
    freshness, not Sales Department.Id and not a token."""
    plan:Plan
    groups:tuple[Scope,...]
    sleeping:tuple[Scope,...]
    observed_at:datetime
    valid_until:datetime
    source_pin:str
    independently_verified:bool=False

@dataclass(frozen=True)
class Capability:
    authority:Authority
    dictionary:DictionaryReceipt
    cycle_id:UUID # durable existing scheduler poll claim, not per-route ID
    central_owner_verified:bool=False
    token_owner_verified:bool=False

@dataclass(frozen=True)
class Poll:
    capability:Capability
    started_at:datetime
    method:Method|None
    alive:tuple[Scope,...]=()
    halted:bool=False
    snapshot:Snapshot|None=None

    @property
    def plan(self):return self.capability.dictionary.plan
    @property
    def groups(self):return self.capability.dictionary.groups
    @property
    def sleeping(self):return self.capability.dictionary.sleeping

@dataclass(frozen=True)
class Result:
    status:str
    state:Poll|None=None
    candidate:Batch|None=None
    activation_allowed:bool=False
    sends:int=0

def _valid(cap,now):
    if (type(cap) is not Capability or type(cap.authority) is not Authority
        or cap.authority.fixture_only is not True
        or cap.authority.owner_verified is not True or cap.authority.shared_verified is not True
        or type(cap.authority.account) is not UUID or not cap.authority.account.int
        or type(cap.authority.revision) is not UUID or not cap.authority.revision.int
        or type(cap.cycle_id) is not UUID or not cap.cycle_id.int
        or cap.central_owner_verified is not True or cap.token_owner_verified is not True):return False
    d=cap.dictionary
    if (type(d) is not DictionaryReceipt or d.independently_verified is not True
        or type(d.source_pin) is not str or not HEX.fullmatch(d.source_pin)
        or type(d.plan) is not Plan or not d.plan.valid(now)
        or d.plan.authority_revision!=str(cap.authority.revision)
        or type(d.groups) is not tuple or type(d.sleeping) is not tuple):return False
    p=d.plan;mapping=dict(p.organizations);expected=set(p.expected_scopes)
    active=set(d.groups);sleeping=set(d.sleeping)
    if (not active or len(expected)>MAX_GROUPS or len(active)!=len(d.groups) or len(sleeping)!=len(d.sleeping)
        or active&sleeping or active|sleeping!=expected
        or len(set(mapping.values()))!=len(mapping)
        or {s.organization_id for s in expected}!=set(mapping)
        or len({s.terminal_group_id for s in expected})!=len(expected)
        or any(type(s) is not Scope for s in (*d.groups,*d.sleeping))
        or tuple(sorted(active,key=_scope_key))!=d.groups or tuple(sorted(sleeping,key=_scope_key))!=d.sleeping):return False
    observed,expiry=_aware(d.observed_at),_aware(d.valid_until)
    return observed<=now<expiry<=min(observed+DICTIONARY_MAX_AGE,_aware(p.valid_until))

def begin(intent,cap,*,enabled=False,clock=lambda:datetime.now(timezone.utc)):
    if enabled is not True:return Result("disabled")
    try:
        now=_aware(clock())
        if (type(intent) is not Intent or intent.activation_allowed is not False
            or intent.source_calls!=0 or intent.sends!=0 or intent.reason!="planned_only"
            or not (intent.monitor_routes>0 or intent.due_summary_routes>0)
            or intent.next_stoplist_not_before is None or _aware(intent.next_stoplist_not_before)>now
            or not _valid(cap,now) or intent.source_plan!=cap.dictionary.plan
            or intent.cloud_groups!=len(cap.dictionary.plan.expected_scopes)
            or intent.target_points!=len(cap.dictionary.plan.organizations)):
            return Result("unqualified")
        return Result("ready",Poll(cap,now,Method.ALIVE))
    except (ValueError,TypeError,AttributeError):return Result("unqualified")

def _permit_matches(permit,state,request):
    a=state.capability.authority
    return (type(permit) is Permit and permit.account==a.account and permit.revision==a.revision
            and permit.request==request and permit.lane==LANE and permit.method==state.method.value
            and type(permit.owner) is UUID and bool(permit.owner.int))

def advance(state,gate,resolve,broker,*,enabled=False,clock=lambda:datetime.now(timezone.utc)):
    """One synchronous synthetic tick, one already admitted central read at most.

    The broker callback receives permit and fixed JSON geometry, no token.
    It belongs to the existing common core. Actual core mode is deliberately
    refused here; a separately reviewed runtime must enforce bounded TLS,
    token binding and root policy. No side gate or raw provider invocation.
    """
    if enabled is not True:return Result("disabled",state)
    if type(gate) is not Gate or gate.fixture_only is not True:return Result("runtime_hold",state)
    if type(state) is not Poll or state.halted:return Result("halted",state)
    def halted(reason):return Result(reason,replace(state,halted=True))
    def current():
        now=_aware(clock())
        return (timedelta()<=now-state.started_at<POLL_MAX_AGE
            and _valid(state.capability,now) and resolve()==state.capability
            and state.method in PHASES and set(state.alive)<=set(state.groups)
            and len(set(state.alive))==len(state.alive)
            and (state.method is Method.ALIVE and not state.alive or state.method is Method.STOP_LISTS and state.alive))
    permit=None
    a=None
    try:
        if not current():return halted("unqualified")
        a=state.capability.authority
        method=state.method
        if METHODS.get((LANE,method.value)) not in ("availability","stoplists"):
            return halted("unsupported")
        body=_query(state)
        request=uuid5(state.capability.cycle_id,method.value)
        status,permit=gate.claim(a,LANE,method.value,request,short_wait=True)
        if status!="granted":return Result(status,state) if status in ("cooldown","waiting","busy") else halted(status)
        if not _permit_matches(permit,state,request):return halted("permit_unqualified")
        if not current():
            gate.finish(a,permit,"denied");return halted("authority_changed")
        reply=broker(permit,body)
        if type(reply) is not Reply or type(reply.status) is not int:
            gate.finish(a,permit,"unknown");return halted("response_unavailable")
        if reply.status==429:
            outcome=gate.finish(a,permit,"limited",retry_after=reply.retry_after_seconds)
            return halted("rate_limited" if outcome=="limited" else "account_hold_unconfirmed")
        if reply.status in (401,403):
            gate.finish(a,permit,"denied");return halted("permission_denied")
        if reply.status!=200 or type(reply.byte_count) is not int or not 1<=reply.byte_count<=MAX_BYTES:
            gate.finish(a,permit,"unknown");return halted("response_unavailable")
        if not current():
            gate.finish(a,permit,"denied");return halted("authority_changed")
        now=_aware(clock())
        if method is Method.ALIVE:
            alive=_alive(reply.payload,set(state.groups))
            updated=replace(state,method=Method.STOP_LISTS if alive else None,alive=alive)
            candidate=None
        else:
            snapshot=_snapshot(state,reply.payload,now)
            candidate=central_candidate(snapshot,approved_plan=state.plan,now=now,enabled=True)
            if candidate.status!="freshness_unverified":
                gate.finish(a,permit,"unknown");return halted("snapshot_unqualified")
            updated=replace(state,method=None,snapshot=snapshot)
        if gate.finish(a,permit,"complete")!="complete":return halted("completion_unconfirmed")
        if candidate is not None:return Result("candidate_only",updated,candidate)
        return Result("ready" if updated.method else "no_confirmed_groups",updated)
    except Exception:
        if permit is not None:
            try:gate.finish(a,permit,"unknown")
            except Exception:pass
        return halted("unavailable")
