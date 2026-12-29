from datetime import date
from routes import schedule_roster_v7 as v7


def test_retired_source_never_invents_zero_or_actual_counts():
    point={"key":"a","name":"A"}
    for planned,count in ((None,None),(set(),0),({1,2},2)):
        assert v7._summary(point,planned)=={"key":"a","name":"A","planned_count":count,
            "confirmed_count":None,"attendance_state":"plan_only","observed_at":None}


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


