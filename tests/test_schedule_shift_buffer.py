from datetime import date, timedelta
from decimal import Decimal

from utils.schedule_calculations import summarize_week
from utils.schedule_directory_hours import reviewed_hours, shift_bounds


def test_directory_buffer_does_not_change_opening_or_required_coverage():
    monday = date(2026, 12, 21)
    period = (600, 1320)
    bounds = shift_bounds(period, "directory")
    assert bounds == (570, 1350)
    assert shift_bounds((10, 1435), "directory") == (0, 1440)
    shift = {"employee_id": 1, "role_id": 1, "start": 570, "end": 1350}
    assert reviewed_hours("Пн–Вс: 10:00–22:00", None, [shift], allow_directory=True) == (
        period, period, "directory", False
    )
    days = [{"date": monday + timedelta(days=i), "open": 600, "close": 1320,
             "shift_bounds": bounds, "plan": 1000, "shifts": [shift] if i == 0 else []}
            for i in range(7)]
    summary = summarize_week(monday, days, 10, {1: 100}, {1: {"minimum_present": 1}})
    assert summary["days"][0]["scheduled_cost"] == Decimal("1300.00")
    assert all(w["date"] != monday.isoformat() for w in summary["warnings"] if w["code"] == "required_coverage")
    coverage = [w for w in summary["warnings"] if w["code"] == "required_coverage"]
    assert len(coverage) == 6 and all((w["start"], w["end"]) == period for w in coverage)
