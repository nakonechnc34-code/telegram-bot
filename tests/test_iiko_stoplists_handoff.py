"""Disconnected central-consumer shape checks; no credentials/broker in consumer."""
from dataclasses import replace
from datetime import timedelta

from tests.test_iiko_stoplists_adapter import MockBroker, PLAN, ORGS, SCOPES
from utils.iiko_stoplists_adapter import reconcile_inputs
from utils.iiko_stoplists_handoff import Batch, central_candidate
from utils.iiko_stoplists_cloud import Batch as LegacyBatch
from utils.stoplists_multi_route_fixture import Batch as WorkerBatch
from utils.iiko_stoplists_source import Scope

import asyncio


def test_same_candidate_contract_and_no_source_or_freshness_promotion():
    broker=MockBroker()
    answer=asyncio.run(broker.complete())
    snapshot=answer.state.snapshot
    assert LegacyBatch is Batch is WorkerBatch
    assert central_candidate(snapshot,approved_plan=PLAN,now=broker.now).status=="disabled"
    before=tuple(broker.calls)
    result=central_candidate(snapshot,approved_plan=PLAN,now=broker.now,enabled=True)
    assert result==Batch("freshness_unverified",18,18,0,snapshot)
    assert tuple(broker.calls)==before
    assert not reconcile_inputs(result.snapshot,current_plan=PLAN,now=broker.now)["proven_live_complete"]


def test_scope_and_time_fail_closed():
    broker=MockBroker()
    snapshot=asyncio.run(broker.complete()).state.snapshot
    def accept(s,p=PLAN,now=broker.now):
        return central_candidate(s,approved_plan=p,now=now,enabled=True)
    for bad in (
        replace(snapshot,requested=snapshot.requested+(snapshot.requested[0],)),
        replace(snapshot,requested=snapshot.requested[:-1]),
        replace(snapshot,requested=((SCOPES[0],"other restaurant"),)+snapshot.requested[1:]),
        replace(snapshot,groups=snapshot.groups+(snapshot.groups[0],)),
        replace(snapshot,terminal_candidates=snapshot.terminal_candidates+(SCOPES[0],)),
        replace(snapshot,terminal_candidates=(Scope(ORGS[0][0],SCOPES[1].terminal_group_id),)),
        replace(snapshot,organization_exceptions=(SCOPES[0].terminal_group_id,)),
    ):
        result=accept(bad)
        assert result.snapshot is None and result.freshness_proven == 0
    assert accept(snapshot,replace(PLAN,authority_revision="other")).status=="authority_changed"
    assert accept(snapshot,now=snapshot.observed_at+timedelta(minutes=3)).status=="snapshot_stale"
    assert accept(snapshot,now=snapshot.observed_at-timedelta(seconds=1)).status=="snapshot_stale"


def test_missing_group_is_unknown_not_empty_and_shared_restaurant_mapping_is_hold():
    broker=MockBroker()
    snapshot=asyncio.run(broker.complete()).state.snapshot
    absent=SCOPES[0]
    missing=replace(snapshot,groups=tuple(x for x in snapshot.groups if x[0]!=absent),
                    terminal_candidates=tuple(x for x in snapshot.terminal_candidates if x!=absent))
    result=central_candidate(missing,approved_plan=PLAN,now=broker.now,enabled=True)
    assert result.expected==18 and result.candidates==17 and result.freshness_proven==0
    inputs=reconcile_inputs(result.snapshot,current_plan=PLAN,now=broker.now)
    assert inputs["requested"][absent]==ORGS[0][1] and not inputs["proven_live_complete"]
    plan=replace(PLAN,organizations=(ORGS[0],(ORGS[1][0],ORGS[0][1]),*ORGS[2:]))
    assert central_candidate(snapshot,approved_plan=plan,now=broker.now,enabled=True).status=="scope_unqualified"
