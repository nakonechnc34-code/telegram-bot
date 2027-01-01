from dataclasses import replace
from datetime import timedelta
from copy import deepcopy
from uuid import UUID

from tests.test_iiko_stoplists_adapter import PLAN, ORGS, SCOPES, T
from utils.stoplists_central_plan_off import CoreGateView, plan_central_stoplists
from utils.iiko_stoplists_adapter import Plan

KEYS=tuple(k for _,k in ORGS[:14])
POINTS=[dict(key=k,name=k,territory="11",territory_name="fixture") for k in KEYS]
A=str(UUID(int=5))
B=str(UUID(int=6))
NOW=T+timedelta(hours=8)  # 11 Moscow, weekday
PLAN_CLOUD=Plan(ORGS[:6],SCOPES[:6],"independent-cloud-revision",NOW+timedelta(hours=1))
DRAFTS=dict(active=False,drafts=[
    dict(id=A,revision=2,needs_recheck=False,
         plan=dict(territory="11",restaurants=list(KEYS[:6]),chat="-1234",topic="42",
                  time="10:00",days=list(range(1,8)),report=True,monitor=True))
])
GATE=CoreGateView(False,False,NOW,(("auth",NOW),("dictionary",NOW),
                                  ("availability",NOW),("stoplists",NOW),("olap",NOW)))


def plan(drafts=DRAFTS,points=POINTS,keys=KEYS,cloud=PLAN_CLOUD,gate=GATE,now=NOW,**kwargs):
    return plan_central_stoplists(drafts,points,keys,cloud,gate,now,enabled=True,**kwargs)


def test_existing_six_point_plan_preserved_and_no_recipient_data_or_activation():
    old=deepcopy(DRAFTS)
    result=plan()
    assert (result.reason,result.planned_routes,result.monitor_routes,result.due_summary_routes)==("planned_only",1,1,1)
    assert (result.target_points,result.cloud_groups)==(6,6)
    assert result.source_plan==PLAN_CLOUD and result.next_stoplist_not_before==NOW
    assert DRAFTS==old
    assert (result.activation_allowed,result.source_calls,result.sends)==(False,0,0)
    assert "-1234" not in repr(result) and "topic" not in repr(result)
    blocked=plan(claimed_summary_slots=((A,NOW.astimezone(__import__("zoneinfo").ZoneInfo("Europe/Moscow")).date().isoformat()),))
    assert blocked.due_summary_routes==0 and blocked.monitor_routes==1


def test_directory_and_saved_plan_drift_fail_closed():
    assert plan(keys=KEYS[:-1]).reason=="directory_or_owner_view_unqualified"
    changed=deepcopy(DRAFTS)
    changed["drafts"][0]["needs_recheck"]=True
    assert plan(drafts=changed).reason=="saved_plan_needs_recheck"
    changed=deepcopy(DRAFTS)
    changed["drafts"][0]["plan"]["restaurants"].append(ORGS[14][1])
    assert plan(drafts=changed).reason=="saved_plan_or_mapping_unqualified"
    changed=deepcopy(DRAFTS)
    changed["drafts"].append(deepcopy(changed["drafts"][0]))
    assert plan(drafts=changed).reason=="duplicate_saved_route"
    changed["drafts"][1]["id"]=B
    assert plan(drafts=changed).reason=="duplicate_saved_destination"


def test_cloud_namespace_scope_required_and_no_fabricated_missing_group():
    assert plan(cloud=None).reason=="cloud_mapping_unqualified"
    assert plan(cloud=replace(PLAN_CLOUD,expected_scopes=SCOPES[:5])).reason=="cloud_mapping_unqualified"
    # Same key count, wrong org set: no name/Department fallback.
    bad=replace(PLAN_CLOUD,organizations=(*ORGS[:5],(ORGS[7][0],ORGS[5][1])))
    assert plan(cloud=bad).reason=="cloud_mapping_unqualified"


def test_actual_held_core_and_existing_four_buckets_never_schedule():
    assert plan(gate=replace(GATE,held=True,stopped=True)).reason=="core_held"
    assert plan(gate=replace(GATE,bucket_not_before=(("auth",NOW),("dictionary",NOW),("metadata",NOW),("olap",NOW)))).reason=="core_bucket_unqualified"
    result=plan(gate=replace(GATE,previous_observed_at=NOW-timedelta(seconds=300)))
    assert result.reason=="core_cooldown" and result.next_stoplist_not_before==NOW+timedelta(seconds=300)
    result=plan(gate=replace(GATE,account_not_before=NOW+timedelta(minutes=20)))
    assert result.next_stoplist_not_before==NOW+timedelta(minutes=20)
    assert not result.activation_allowed


def test_modes_independent_and_off_default():
    change=deepcopy(DRAFTS)
    change["drafts"][0]["plan"].update(monitor=False)
    assert plan(drafts=change).monitor_routes==0
    assert plan(drafts=change).due_summary_routes==1
    change["drafts"][0]["plan"].update(report=False)
    assert plan(drafts=change,cloud=None).reason=="no_planned_routes"
    assert plan_central_stoplists(DRAFTS,POINTS,KEYS,PLAN_CLOUD,GATE,NOW).reason=="disabled"
