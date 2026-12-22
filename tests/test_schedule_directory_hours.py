import pytest
from utils.schedule_directory_hours import resolve_hours, reviewed_hours


@pytest.mark.parametrize("value,expected", [
    ("Ежедневно: 10:00–22:00", (600, 1320)),
    ("10:00–22:00", (600, 1320)),
    (" ежедневно 11:15 — 24:00 ", (675, 1440)),
    ("Ежедневно: 00:00-20:30", (0, 1230)),
])
def test_daytime_hours(value, expected):
    assert resolve_hours(value, None, allow_directory=True) == (expected, "directory")


@pytest.mark.parametrize("value", [None, "", "ежедневно 10:00-02:00", "ежедневно 10:00-24:01",
    "Пн 10:00-22:00, Вс выходной", "выходной", "31.12 10:00-18:00",
    "10:00-11:00 / 12:00-20:00", "10:00-10:00", "25:00-26:00"])
def test_unknown_hours_do_not_override_legacy(value):
    assert resolve_hours(value, (540, 1020), allow_directory=True) == ((540, 1020), "schedule")
    assert resolve_hours(value, None, allow_directory=True) == (None, "unconfigured")


def test_past_rules_keep_legacy():
    assert resolve_hours("ежедневно 10:00-22:00", (540, 1020), allow_directory=False) == ((540, 1020), "schedule")


def test_outside_admin_hours_keeps_legacy_for_saved_shifts():
    shifts = [{"start": 600, "end": 1320}]
    assert reviewed_hours("ежедневно 11:00–21:00", (540, 1380), shifts, allow_directory=True) == (
        (540, 1380), (540, 1380), "schedule", True
    )
    assert reviewed_hours("ежедневно 11:00–21:00", None, shifts, allow_directory=True) == (
        (600, 1320), None, "review", True
    )

def test_admin_full_week_prefix_and_distinct_hours():
    from utils.schedule_directory_hours import format_weekly_hours
    assert resolve_hours("Пн–Вс: 10:00–22:00", None, allow_directory=True) == ((600, 1320), "directory")
    week = [["10:00", "22:00"] for _ in range(7)]
    week[4] = ["11:30", "24:00"]
    week[6] = None
    formatted = format_weekly_hours(week)
    for i, expected in enumerate([(600, 1320)] * 4 + [(690, 1440), (600, 1320), None]):
        assert resolve_hours(formatted, (540, 1020), allow_directory=True, weekday=i) == (
            expected, "directory" if expected else "directory_closed"
        )
    assert resolve_hours(formatted, (540, 1020), allow_directory=False, weekday=6) == ((540,1020), "schedule")
    assert reviewed_hours(formatted, None, [{"start":600,"end":900}], allow_directory=True, weekday=6) == (
        (600,900),None,"directory_closed",True
    )
    assert format_weekly_hours([["10:00","22:00"]] * 7) == "10:00–22:00"


@pytest.mark.parametrize("bad", [
    [], [None] * 8, [["22:00","02:00"]] * 7, [["11:00","24:01"]] * 7,
    [["11:00","11:00"]] * 7, [{"open": "10:00"}] * 7,
])
def test_bad_admin_week_rejected(bad):
    from utils.schedule_directory_hours import format_weekly_hours
    with pytest.raises(ValueError):
        format_weekly_hours(bad)


def test_past_directory_only_fallback_keeps_saved_times_visible():
    from utils.schedule_directory_hours import shift_bounds
    shifts = [{"start": 570, "end": 1350}]
    result = reviewed_hours("Пн–Вс: 10:00–22:00", None, shifts, allow_directory=False, weekday=0)
    assert result == ((600, 1320), (600, 1320), "directory_history", False)
    assert shift_bounds(result[0], result[2]) == (570, 1350)
    assert reviewed_hours("10:00–22:00", (540, 1380), shifts, allow_directory=False, weekday=0) == (
        (540, 1380), (540, 1380), "schedule", False
    )
    assert reviewed_hours("11:00–21:00", None, shifts, allow_directory=False, weekday=0) == (
        (570, 1350), None, "review", True
    )
    assert reviewed_hours(None, None, shifts, allow_directory=False, weekday=0) == (
        (570, 1350), None, "review", True
    )
    assert reviewed_hours(None, None, [], allow_directory=False, weekday=0) == (
        None, None, "unconfigured", False
    )
