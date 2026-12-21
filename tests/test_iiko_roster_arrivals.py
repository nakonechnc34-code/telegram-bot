"""Synthetic test cases; no iiko calls or production data."""
import unittest
from datetime import date, datetime, timedelta

from utils.iiko_roster_arrivals import ScopedEmployee, confirmed_arrivals


def uid(n):
    return f"00000000-0000-4000-8000-{n:012x}"


NOW = datetime.fromisoformat("2026-12-21T11:40:00+03:00")
START = "2026-12-21T08:13:00+03:00"
ROSTER = date(2026, 12, 21)
ORG, WORK, BREAK = uid(10), uid(11), uid(12)
ALPHA = ScopedEmployee(1, "alpha", uid(21), "Анна К.", "Повар")
EXTRA = ScopedEmployee(2, "alpha", uid(22), "Лена Р.", "Кассир")
OTHER = ScopedEmployee(3, "beta", uid(23), "Вне доступной точки", "Повар")


def row(person=ALPHA, event=101, **fields):
    return {"id": uid(event), "employeeId": person.iiko_employee_id, "organizationId": ORG,
            "attendanceTypeId": WORK, "startAt": START, "endAt": None, "isClosed": False,
            "employeeName": "Имя не из WOKKER", **fields}


class ConfirmedArrivalsTest(unittest.TestCase):
    def project(self, *records, **overrides):
        args = dict(now=NOW, roster_date=ROSTER, restaurant_key="alpha",
                    iiko_organization_id=ORG, fetched_at=NOW-timedelta(seconds=10), complete=True,
                    records=records, employees=(ALPHA, EXTRA, OTHER), work_type_ids=(WORK,),
                    published_shift_user_ids=(1,))
        return confirmed_arrivals(**(args | overrides))

    def test_planned_and_unplanned_open_attendance_from_scoped_names(self):
        facts = self.project(row(), row(EXTRA, 102, startAt="2026-12-21T08:42:00+03:00"))
        self.assertEqual([(i.name, i.position, i.outside_schedule) for i in facts],
                         [("Анна К.", "Повар", False), ("Лена Р.", "Кассир", True)])
        self.assertEqual(facts[1].arrived_at.strftime("%H:%M"), "08:42")

    def test_closed_attendance_is_arrival_only_not_checkout(self):
        facts = self.project(row(endAt="2026-12-21T09:00:00+03:00", isClosed=True))
        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0].arrived_at.strftime("%H:%M"), "08:13")
        self.assertFalse(hasattr(facts[0], "departed_at"))

    def test_explicit_historical_arrival_and_overnight_close_are_not_today(self):
        later = datetime.fromisoformat("2026-12-22T11:40:00+03:00")
        overnight = row(startAt="2026-12-21T22:00:00+03:00",
                        endAt="2026-12-22T02:05:00+03:00", isClosed=True)
        args = {"now":later,"fetched_at":later-timedelta(seconds=1)}
        self.assertEqual(self.project(overnight, **args), ())
        facts = self.project(overnight, **args, historical=True)
        self.assertEqual([x.arrived_at.strftime("%H:%M") for x in facts], ["22:00"])
        self.assertIsNone(facts[0].closed_at)
        still_open = self.project(row(startAt="2026-12-21T21:59:00+03:00"), **args, historical=True)
        self.assertEqual([x.arrived_at.strftime("%H:%M") for x in still_open], ["21:59"])
        self.assertIsNone(still_open[0].closed_at)

    def test_unknown_scope_type_or_unmapped_never_leaks(self):
        self.assertEqual(self.project(
            row(OTHER), row(EXTRA, 102, employeeId=uid(999)), row(ALPHA, 103, organizationId=uid(70)),
            row(ALPHA, 104, attendanceTypeId=BREAK), row(ALPHA, 105, isDeleted=True),
        ), ())

    def test_duplicate_events_conflicting_ids_and_multiple_keys(self):
        sample = row()
        self.assertEqual(len(self.project(sample, sample, row(event=102))), 1)
        self.assertEqual(self.project(sample, row(EXTRA)), ())
        conflicting = ScopedEmployee(4, "alpha", ALPHA.iiko_employee_id, "Дубль", "Повар")
        alias = ScopedEmployee(1, "alpha", uid(28), "Дубль", "Повар")
        for mapping in [(ALPHA, conflicting), (ALPHA, alias)]:
            self.assertEqual(self.project(sample, employees=mapping), ())

    def test_unavailable_stale_future_or_outside_today_never_inferred(self):
        for state in [
            {"complete": False}, {"fetched_at": NOW - timedelta(minutes=6)},
            {"fetched_at": NOW + timedelta(seconds=1)}, {"roster_date": date(2026, 12, 22)},
            {"published_shift_user_ids": None},
        ]:
            with self.subTest(state=state):
                self.assertEqual(self.project(row(), **state), ())
        self.assertEqual(self.project(), ())
        self.assertEqual(self.project(row(startAt="2026-12-21T11:39:55+03:00")), ())
        self.assertEqual(self.project(row(startAt="2026-12-20T23:59:55+03:00")), ())

    def test_timezone_and_open_closed_shape(self):
        self.assertEqual(self.project(row(startAt="2026-12-21T08:13:00")), ())
        self.assertEqual(self.project(row(isClosed=True)), ())
        self.assertEqual(self.project(row(endAt="2026-12-21T09:00:00+03:00")), ())
        self.assertEqual(self.project(row(endAt="2026-12-21T11:00:00+00:00", isClosed=True)), ())
        facts = self.project(row(startAt="2026-12-21T05:13:00Z"), published_shift_user_ids=())
        self.assertTrue(facts[0].outside_schedule)
        self.assertEqual(facts[0].arrived_at.strftime("%H:%M %z"), "08:13 +0300")
