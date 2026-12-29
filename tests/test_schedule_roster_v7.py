from datetime import date, datetime, timezone
from routes import schedule_roster_v7 as v7
from utils.iiko_roster_sync_store import Fact, Result

def test_summary_partial_does_not_invent_zero_or_include_offplan():
    point={"key":"a","name":"A"}
    now=datetime(2026,12,23,12,tzinfo=timezone.utc)
    people={1:([0,1],{}),2:([],{}),3:(None,{})}
    result=Result("ready",now,(Fact(1,now),Fact(2,now)),(2,2))
    partial=v7._summary(point,None,{1,4},people,result,True)
    assert partial["planned_count"]==2 and partial["confirmed_count"]==1
    assert partial["attendance_state"]=="partial"
    empty=v7._summary(point,None,{4},people,Result("empty",now,(),(0,0)),True)
    assert empty["confirmed_count"] is None and empty["attendance_state"]=="partial"
    complete=v7._summary(point,None,{1},people,result,True)
    assert complete["confirmed_count"]==1 and complete["attendance_state"]=="ready"
    verified=v7._summary(point,None,{1},people,Result("empty",now,(),(0,0)),True)
    assert verified["confirmed_count"]==0 and verified["attendance_state"]=="empty"
    unknown=v7._summary(point,None,None,people,result,True)
    assert unknown["planned_count"] is None and unknown["confirmed_count"] is None
    forbidden=v7._summary(point,None,{1},people,result,False)
    assert forbidden["confirmed_count"] is None and forbidden["observed_at"] is None

def test_v7_dates_and_default_gates(monkeypatch):
    today=date(2026,12,23)
    assert v7.parse_body({"date":"2026-12-16"},today)==(date(2026,12,16),None,False)
    assert v7.parse_body({"date":"2027-01-03","plan_only":True},today)[2] is True
    import pytest
    for body in ({"date":"2026-12-15"},{"date":"2027-01-04"},{"date":"2026-12-23","user_id":1},
                 {"date":"2026-12-23","restaurant":None},{"date":"2026-12-23","plan_only":False}):
        with pytest.raises(ValueError):
            v7.parse_body(body,today)
    monkeypatch.delenv("WOKKER_SCHEDULE_ROSTER_V7_ENABLED",raising=False)
    assert not v7.enabled()


def test_no_plan_reports_only_known_positive_actual_count():
    point={"key":"a","name":"A"}
    now=datetime(2026,12,23,12,tzinfo=timezone.utc)
    people={1:([],{}),2:([],{}),3:(None,{})}
    result=Result("ready",now,(Fact(1,now),Fact(2,now)),(2,2))
    actual=v7._summary(point,None,None,people,result,True)
    assert actual["planned_count"] is None and actual["confirmed_count"] is None
    assert actual["attendance_state"]=="partial"
    assert actual["confirmed_actual_count"]==2
    for hit,wanted in ((Result("empty",now,(),(0,0)),True),
                       (Result("stale",now,(Fact(1,now),)),True),
                       (None,True),(result,False)):
        summary=v7._summary(point,None,None,people,hit,wanted)
        assert "confirmed_actual_count" not in summary
    assert "confirmed_actual_count" not in v7._summary(point,None,{1},people,result,True)
