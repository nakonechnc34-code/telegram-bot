"""Real disposable PostgreSQL shared gate plus mock broker; no HTTP/Telegram."""
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from tests.test_iiko_shared_admission_fixture import lab,claim,pytestmark
from tests.test_iiko_stoplists_adapter import PLAN,SCOPES,T,LABELS,alive_response,stops_response,proof
from utils.iiko_stoplists_adapter import Reply,Method,reconcile_inputs
from utils.iiko_stoplists_source import reconcile
from utils.stoplists_central_plan_off import Intent
from utils.stoplists_core_capability_off import Capability,DictionaryReceipt,begin,advance

def setup(lab,*,sleeping=()):
    gate,a=lab
    plan=replace(PLAN,authority_revision=str(a.revision))
    groups=tuple(s for s in SCOPES if s not in sleeping)
    d=DictionaryReceipt(plan,groups,tuple(sleeping),T,T+timedelta(minutes=30),"a"*64,True)
    c=Capability(a,d,uuid4(),True,True)
    intent=Intent("planned_only",planned_routes=1,monitor_routes=1,target_points=len(plan.organizations),
         cloud_groups=len(plan.expected_scopes),next_stoplist_not_before=T,source_plan=plan)
    return gate,c,intent

def account_due(gate):
    with gate.store.transaction() as cur:
        # Advance only disposable account cooldown, never method bucket.
        cur.execute("UPDATE public.iiko_shared_fixture_account SET not_before='-infinity'")

def ledger(g):
    with g.store.transaction() as cur:
        cur.execute("SELECT lane,method,state FROM public.iiko_shared_fixture_attempt ORDER BY lane,method")
        return cur.fetchall()

class Broker:
    def __init__(self,c):self.c=c;self.calls=[];self.now=T;self.reply=None;self.withdraw=False
    def resolve(self):return self.c
    def clock(self):return self.now
    def __call__(self,p,body):
        self.calls.append((p,body))
        if self.withdraw:self.c=None
        if self.reply is not None:return self.reply
        if p.method==Method.ALIVE.value:return Reply(200,alive_response(alive=SCOPES[:1]),100)
        return Reply(200,stops_response(scopes=SCOPES[:1]),100)
    def step(self,g,state,enabled=True):
        return advance(state,g,self.resolve,self,enabled=enabled,clock=self.clock)

def test_defaults_and_mapping_hold(lab):
    g,c,intent=setup(lab);b=Broker(c)
    assert begin(intent,c,clock=b.clock).status=="disabled"
    for bad in (replace(c,central_owner_verified=False),replace(c,token_owner_verified=False),
       replace(c,dictionary=replace(c.dictionary,independently_verified=False)),
       replace(c,dictionary=replace(c.dictionary,groups=SCOPES[:-1])),
       replace(c,dictionary=replace(c.dictionary,valid_until=T)),
       replace(c,dictionary=replace(c.dictionary,source_pin="no"))):
        assert begin(intent,bad,enabled=True,clock=b.clock).status=="unqualified"
    assert begin(replace(intent,reason="core_held"),c,enabled=True,clock=b.clock).status=="unqualified"
    assert begin(replace(intent,monitor_routes=0),c,enabled=True,clock=b.clock).status=="unqualified"
    state=begin(intent,c,enabled=True,clock=b.clock).state
    assert b.step(g,state,False).status=="disabled"
    assert b.step(object(),state).status=="runtime_hold"
    assert not b.calls and not ledger(g)

def test_same_account_sales_busy_and_two_read_candidate_no_false_clear(lab):
    g,c,intent=setup(lab);b=Broker(c)
    state=begin(intent,c,enabled=True,clock=b.clock).state
    _,sales=claim(g,c.authority,"sales","/api/reporting/v1/olap/get")
    assert b.step(g,state).status=="busy" and not b.calls
    assert g.finish(c.authority,sales,"complete")=="complete"
    account_due(g)
    first=b.step(g,state)
    assert first.status=="ready" and first.state.method is Method.STOP_LISTS
    assert b.calls[0][0].account==sales.account
    assert b.calls[0][0].lane=="stoplists"
    assert set(b.calls[0][1])=={"organizationIds","terminalGroupIds"}
    assert len(b.calls)==1
    # Replaying exact same phase ID cannot produce another physical call.
    assert b.step(g,state).status=="duplicate" and len(b.calls)==1
    account_due(g)
    end=b.step(g,first.state)
    assert end.status=="candidate_only" and end.activation_allowed is False and end.sends==0
    assert end.candidate.freshness_proven==0 and end.candidate.expected==len(SCOPES)
    assert b.calls[-1][1]=={"organizationIds":[SCOPES[0].organization_id],
         "terminalGroupsIds":[SCOPES[0].terminal_group_id],"returnSize":True}
    assert {x[:2] for x in ledger(g)}=={("sales","/api/reporting/v1/olap/get"),("stoplists",Method.ALIVE.value),("stoplists",Method.STOP_LISTS.value)}
    inputs=reconcile_inputs(end.candidate.snapshot,current_plan=c.dictionary.plan,now=T)
    assert not inputs["proven_live_complete"]
    observations=reconcile(**inputs,previous={},labels=LABELS)
    assert all(x.state is None and not x.transitions for x in observations)
    # Independent fixture proof establishes baseline, never outbound message.
    snapshot=end.candidate.snapshot
    inputs=reconcile_inputs(snapshot,(proof(snapshot,SCOPES[0]),),current_plan=c.dictionary.plan,now=T)
    observations=reconcile(**inputs,previous={},labels=LABELS)
    first_state=next(x.state for x in observations if x.scope==SCOPES[0])
    assert first_state.entries[0].status=="STOP"
    assert all(not x.transitions for x in observations)
    # A missing group on subsequent fresh core read must NOT become cleared.
    b.now=T+timedelta(minutes=10)
    c=replace(c,cycle_id=uuid4());b.c=c
    intent=replace(intent,next_stoplist_not_before=b.now)
    # Only for isolated test, simulate both bucket cooldowns having elapsed.
    with g.store.transaction() as cur:
        cur.execute("UPDATE public.iiko_shared_fixture_method SET not_before='-infinity'")
    account_due(g)
    first=b.step(g,begin(intent,c,enabled=True,clock=b.clock).state)
    account_due(g)
    b.reply=Reply(200,stops_response(scopes=()),100)
    end=b.step(g,first.state)
    inputs=reconcile_inputs(end.candidate.snapshot,current_plan=c.dictionary.plan,now=b.now)
    obs=reconcile(**inputs,previous={SCOPES[0]:first_state},labels=LABELS)
    assert not any(x.transitions for x in obs)
    assert next(x.state for x in obs if x.scope==SCOPES[0])==first_state
    # Explicit qualified empty group, in contrast to absent group, removes stop.
    b.now=T+timedelta(minutes=20);c=replace(c,cycle_id=uuid4());b.c=c;b.reply=None
    intent=replace(intent,next_stoplist_not_before=b.now)
    with g.store.transaction() as cur:
        cur.execute("UPDATE public.iiko_shared_fixture_method SET not_before='-infinity'")
    account_due(g)
    first=b.step(g,begin(intent,c,enabled=True,clock=b.clock).state)
    account_due(g)
    b.reply=Reply(200,stops_response(scopes=SCOPES[:1],rows={SCOPES[0]:[]}),100)
    end=b.step(g,first.state);snap=end.candidate.snapshot
    inp=reconcile_inputs(snap,(proof(snap,SCOPES[0]),),current_plan=c.dictionary.plan,now=b.now)
    obs=reconcile(**inp,previous={SCOPES[0]:first_state},labels=LABELS)
    changes=[tr for x in obs for tr in x.transitions]
    assert len(changes)==1 and (changes[0].before,changes[0].after)==("STOP","AVAILABLE")

def test_missing_availability_bucket_and_rate_limit_cross_lane(lab):
    g,c,intent=setup(lab);b=Broker(c);state=begin(intent,c,enabled=True,clock=b.clock).state
    with g.store.transaction() as cur:
        cur.execute("DELETE FROM public.iiko_shared_fixture_method WHERE bucket='availability'")
    stopped=b.step(g,state)
    assert stopped.status=="unqualified" and not b.calls
    assert b.step(g,stopped.state).status=="halted"
    with g.store.transaction() as cur:
        cur.execute("INSERT INTO public.iiko_shared_fixture_method(account,bucket) VALUES(%s,'availability')",(str(c.authority.account),))
    c=replace(c,cycle_id=uuid4());b.c=c
    state=begin(intent,c,enabled=True,clock=b.clock).state
    b.reply=Reply(429,{},10,120)
    assert b.step(g,state).status=="rate_limited"
    assert len(b.calls)==1 and ledger(g)==[("stoplists",Method.ALIVE.value,"limited")]
    assert claim(g,c.authority,"sales","/api/v2/access_token")[0]=="held"

def test_revocation_after_claim_holds_shared_account(lab):
    g,c,intent=setup(lab);b=Broker(c);state=begin(intent,c,enabled=True,clock=b.clock).state
    b.withdraw=True
    assert b.step(g,state).status=="authority_changed"
    assert ledger(g)==[("stoplists",Method.ALIVE.value,"uncertain")]
    assert claim(g,c.authority,"sales","/api/v2/access_token")[0] in ("busy","uncertain")
