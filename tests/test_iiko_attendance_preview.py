from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from unittest import TestCase

from utils.iiko_attendance_preview import ATTENDANCE_LIST, preview, read_pages


def uid(n):
    return str(UUID(int=n))


def event(n=1, **change):
    return {"id": uid(n), "employeeId": uid(2), "organizationId": uid(3),
            "attendanceTypeId": uid(4), "startAt": "2026-12-01T22:58:00+03:00",
            "endAt": "2026-12-02T03:01:00+03:00", "isClosed": True, **change}


def inspect(rows, **change):
    return preview(rows, **({"employee_ids": {uid(2): "u"}, "restaurant_ids": {uid(3): "r", uid(5): "s"},
                            "presence_types": {uid(3): {uid(4)}, uid(5): {uid(4)}},
                            "from_day": date(2026, 12, 1), "thru_day": date(2026, 12, 2),
                            "locked": set(), "rounding_step": 5} | change))


def test_preview_is_repeatable_and_keeps_overnight_on_workday():
    rows = [event(), event()]
    expected = {"preview": True, "issues": {}, "records": [
        {"user_id": "u", "restaurant_key": "r", "date": "2026-12-01", "minutes": 243, "rounded_minutes": 245}
    ]}
    assert inspect(rows) == inspect(list(reversed(rows))) == expected


def test_rejects_open_unknown_invalid_and_locked():
    rows = [event(), event(2, employeeId=uid(19)), event(3, isClosed=False, endAt=None),
            event(4, attendanceTypeId=uid(8)), event(5, startAt="2026-12-01T22:58"),
            event(6, organizationId=uid(7))]
    result = inspect(rows, locked={("u", date(2026, 12, 1))})
    assert result["records"] == []
    assert result["issues"] == {"invalid": 1, "locked": 1, "open": 1, "unclassified_type": 1, "unmapped": 2}


def test_conflicting_uuid_and_cross_restaurant_overnight_overlap_are_not_import_candidates():
    assert inspect([event(), event(endAt="2026-12-02T02:01:00+03:00")])["issues"] == {"conflicting_id": 1}
    after_midnight = event(2, organizationId=uid(5), startAt="2026-12-02T02:58:00+03:00",
                           endAt="2026-12-02T09:00:00+03:00")
    assert inspect([event(), after_midnight]) == {"preview": True, "records": [], "issues": {"overlap": 2}}
    assert inspect([event(), after_midnight], from_day=date(2026, 12, 2))["records"] == []


def test_rounding_is_shared_across_restaurants_on_one_day():
    second = event(2, organizationId=uid(5), startAt="2026-12-01T20:01:00+03:00",
                   endAt="2026-12-01T20:04:00+03:00")
    result = inspect([event(), second])["records"]
    assert sum(r["minutes"] for r in result) == 246
    assert sum(r["rounded_minutes"] for r in result) == 245


def test_pagination_requires_exact_completion_without_payment_details():
    calls = []
    def post(path, payload):
        assert path == ATTENDANCE_LIST
        assert payload["isClosed"] and "shouldIncludePaymentDetails" not in payload
        calls.append(payload["offset"])
        count = 200 if payload["offset"] == 0 else 1
        return {"items": [event(payload["offset"] + i + 1) for i in range(count)], "offset": payload["offset"], "totalCount": 201}

    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert len(read_pages(post, uid(3), start, start + timedelta(days=2))) == 201
    assert calls == [0, 200]
    with TestCase().assertRaisesRegex(ValueError, "foreign organization"):
        read_pages(lambda *_: {"items": [event(organizationId=uid(6))], "offset": 0, "totalCount": 1},
                   uid(3), start, start + timedelta(days=2))
    with TestCase().assertRaisesRegex(ValueError, "pagination"):
        read_pages(lambda *_: {"items": [], "offset": 0, "totalCount": 1},
                   uid(3), start, start + timedelta(days=2))
