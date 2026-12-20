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
