from datetime import date, timedelta
from decimal import Decimal
import pytest

from utils.schedule_calculations import hourly_forecast, summarize_week

MONDAY = date(2026, 12, 7)


def days(shifts=None):
    return [{"date": MONDAY+timedelta(days=i), "open": 600, "close": 1380,
             "plan": 100000, "shifts": list(shifts or [])} for i in range(7)]


def shift(employee, role, start=600, end=1380, breaks=()):
    return dict(employee_id=employee, role_id=role, start=start, end=end, breaks=breaks)


def test_weekly_fot_and_no_daily_overrun_warning():
    d = days()
    d[0]["shifts"] = [shift(1, "hot")]
    result = summarize_week(MONDAY, d, 5, {"hot": 400}, {})
    assert result["scheduled_cost"] == Decimal("5200")
    assert result["budget"] == Decimal("35000")
    assert result["difference"] == Decimal("-29800")
    assert not result["warnings"]


def test_weekly_overrun():
    result = summarize_week(MONDAY, days([shift(1, "hot")]), 5, {"hot": 400}, {})
    assert result["scheduled_cost"] == Decimal("36400")
    assert result["warnings"] == [{"code": "weekly_fot_overrun", "amount": Decimal("1400")}]


def test_required_coverage_and_break_exact_intervals():
    d = days([shift(1, "hot", end=1320, breaks=[(720,750)])])
    result = summarize_week(MONDAY, d, 18, {"hot": 400},
                            {"hot": {"minimum_present": 1}, "cold": {"minimum_present": 1}})
    warnings = [w for w in result["warnings"] if w["date"] == str(MONDAY)]
    assert [(w["role_id"],w["start"],w["end"]) for w in warnings] == [
        ("hot",720,750),("hot",1320,1380),("cold",600,1380)]
    assert result["days"][0]["minutes"] == 690


def test_duration_warning_is_advisory():
    result = summarize_week(MONDAY, days([shift(1, "hot", end=1320)]), 18,
                            {"hot": 400}, {"hot": {"min_shift_minutes": 780}})
    assert result["scheduled_cost"] == Decimal("33600")
    assert len(result["warnings"]) == 7
    assert all(w["code"] == "shift_duration" for w in result["warnings"])


def test_missing_sales_plan_and_rate_are_not_zero():
    d = days([shift(1, "hot")])
    d[0]["plan"] = None
    result = summarize_week(MONDAY, d, 18, {}, {})
    assert result["budget"] is None
    assert result["scheduled_cost"] is None
    assert result["difference"] is None


def test_overlapping_employee_shift_invalid_even_different_roles():
    d = days([shift(1, "hot"), shift(1, "cold")])
    with pytest.raises(ValueError, match="Пересекающиеся"):
        summarize_week(MONDAY,d,18,{"hot":400,"cold":350},{})


def test_forecast_missing_is_not_zero():
    a, b = [None]*24, [None]*24
    a[10], b[10] = 10000, 20000
    a[11] = 0
    result = hourly_forecast([a,b,None])
    assert result["hours"][10] == Decimal("15000")
    assert result["sample_counts"][10] == 2
    assert result["hours"][11] == Decimal("0")
    assert result["hours"][12] is None
