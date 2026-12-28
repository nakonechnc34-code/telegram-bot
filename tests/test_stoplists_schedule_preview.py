from datetime import datetime,timezone
import pytest
from utils.stoplists_schedule_preview import planned_summary_slot,immediate_preview_allowed

RID="55555555-5555-5555-5555-555555555555"
POINTS=[{"key":"city","territory":"10"},{"key":"other","territory":"20"}]
PLAN={"territory":"10","restaurants":["city"],"chat":"-100123","topic":"","time":"14:32","days":[2],"report":True,"monitor":False}

def test_moscow_slot_due_once_and_dedup_without_revision():
    before=datetime(2026,12,29,11,31,tzinfo=timezone.utc)
    due=datetime(2026,12,29,11,32,tzinfo=timezone.utc)
    assert planned_summary_slot(RID,PLAN,POINTS,before) is None
    slot=planned_summary_slot(RID,PLAN,POINTS,due)
    assert slot.key==(RID,"2026-12-29")
    assert slot.planned_time=="14:32"
    assert planned_summary_slot(RID,PLAN,POINTS,due,{slot.key}) is None
    assert planned_summary_slot(RID,{**PLAN,"time":"14:00"},POINTS,due,{slot.key}) is None
    assert planned_summary_slot(RID,PLAN,POINTS,datetime(2026,12,29,15,tzinfo=timezone.utc)).key==slot.key
    assert planned_summary_slot(RID,PLAN,POINTS,datetime(2026,12,30,11,32,tzinfo=timezone.utc)) is None

def test_independent_modes_and_scope():
    now=datetime(2026,12,29,11,32,tzinfo=timezone.utc)
    assert not immediate_preview_allowed(PLAN,POINTS,"city")
    assert planned_summary_slot(RID,PLAN,POINTS,now)
    only_events={**PLAN,"report":False,"monitor":True,"time":"","days":[]}
    assert not planned_summary_slot(RID,only_events,POINTS,now)
    assert immediate_preview_allowed(only_events,POINTS,"city")
    assert not immediate_preview_allowed(only_events,POINTS,"other")
    with pytest.raises(ValueError):
        immediate_preview_allowed({**only_events,"restaurants":["other"]},POINTS,"other")
