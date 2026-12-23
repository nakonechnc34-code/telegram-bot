"""Read-only receipt breakdown diagnostics: never use yesterday's match for today."""
from datetime import date
from decimal import Decimal

import pytest

from utils.iiko_sales import DAY_FIELD, NET_FIELD, _attach_channel_checks


@pytest.mark.parametrize(
    ("today_total", "today_checks", "reason"),
    [
        (100, 4, "matched"),
        (101, 4, "payment_turnover_mismatch"),
        (100, 5, "hourly_check_mismatch"),
    ],
)
def test_channel_reconciliation_reports_each_day_separately(today_total, today_checks, reason):
    yesterday, today = date(2026, 12, 20), date(2026, 12, 21)
    snapshots = {
        day: [{"opening_hour": 11, "payment_method": "Тестовая оплата",
               "total_amount": Decimal(100), "iiko_hour_checks_contribution": 4}]
        for day in (yesterday, today)
    }
    raw = {"data": [
        {DAY_FIELD: day.isoformat(), NET_FIELD: turnover,
         "hour": 11, "payment": "Тестовая оплата", "checks": count}
        for day, turnover, count in [(yesterday, 100, 4), (today, today_total, today_checks)]
    ]}
    diagnostics = {}
    matched_days = _attach_channel_checks(snapshots, raw, {}, None, False,
                                          "hour", "payment", "checks", day_diagnostics=diagnostics)
    assert diagnostics == {yesterday.isoformat(): "matched", today.isoformat(): reason}
    assert snapshots[yesterday][0]["iiko_verified_payment_checks"] == 4
    if reason == "matched":
        assert matched_days == 2
        assert snapshots[today][0]["iiko_verified_payment_checks"] == 4
    else:
        assert matched_days == 1
        assert snapshots[today][0]["iiko_payment_checks_rejected"] is True
        assert "iiko_verified_payment_checks" not in snapshots[today][0]


def test_only_fully_reconciled_hours_survive_mismatched_day():
    day = date(2026, 12, 23)
    snapshots = {day: [
        {"opening_hour": hour, "payment_method": label, "total_amount": Decimal(amount),
         "iiko_hour_checks_contribution": count}
        for hour, label, amount, count in [(10, "A", 30, 2), (10, "B", 20, 0), (11, "A", 50, 3), (11, "B", 50, 0)]
    ]}
    report = {"data": [
        {DAY_FIELD: day.isoformat(), NET_FIELD: amount, "hour": hour, "payment": label, "checks": count}
        for hour, label, amount, count in [(10, "A", 30, 1), (10, "B", 20, 1), (11, "A", 50, 2), (11, "B", 50, 2)]
    ]}
    diagnostics, hours = {}, {}
    assert _attach_channel_checks(snapshots, report, {}, None, False, "hour", "payment", "checks",
                                  day_diagnostics=diagnostics, hour_diagnostics=hours) == 0
    assert diagnostics[day.isoformat()] == "partial"
    assert hours[day.isoformat()] == dict(verified_hours=1, observed_hours=2,
        payment_turnover_mismatch_hours=0, hourly_check_mismatch_hours=1, extra_hours=0, extra_payment_buckets=0)
    assert [row.get("iiko_verified_payment_checks") for row in snapshots[day]] == [1, 1, None, None]
    assert sum(row["iiko_hour_checks_contribution"] for row in snapshots[day]) == 5
    assert all(row.get("iiko_payment_checks_rejected") for row in snapshots[day][2:])


def test_new_payment_bucket_cannot_make_absent_channel_look_complete():
    day = date(2026, 12, 23)
    snapshots = {day: [
        {"opening_hour": hour, "payment_method": "A", "total_amount": Decimal(100),
         "iiko_hour_checks_contribution": 2} for hour in (10, 11)
    ]}
    report = {"data": [
        {DAY_FIELD: day.isoformat(), NET_FIELD: amount, "hour": hour, "payment": label, "checks": count}
        for hour, label, amount, count in [(10, "A", 100, 2), (11, "A", 90, 1), (11, "new", 10, 1)]
    ]}
    diagnostics, hours = {}, {}
    assert _attach_channel_checks(snapshots, report, {}, None, False, "hour", "payment", "checks",
                                  day_diagnostics=diagnostics, hour_diagnostics=hours) == 0
    assert diagnostics[day.isoformat()] == "payment_turnover_mismatch"
    assert hours[day.isoformat()]["extra_payment_buckets"] == 1
    assert hours[day.isoformat()]["verified_hours"] == 0
    assert all(row.get("iiko_payment_checks_rejected") for row in snapshots[day])
    assert all("iiko_verified_payment_checks" not in row for row in snapshots[day])
