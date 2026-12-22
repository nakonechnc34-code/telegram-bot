"""Offline, positive-only projection of official iiko attendance onto today's roster.

The caller, not this pure helper, authenticates the supervisor, enforces the active
restaurant scope and supplies vetted mappings and a complete fresh read. This
module has no production caller, network, secrets, database or payroll imports.
"""
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

_MOSCOW = ZoneInfo("Europe/Moscow")
_MAX_AGE = timedelta(minutes=5)
_MAX_ROWS = 1000


@dataclass(frozen=True)
class ScopedEmployee:
    user_id: int
    restaurant_key: str
    iiko_employee_id: str
    name: str
    position: str


@dataclass(frozen=True)
class ConfirmedArrival:
    user_id: int
    name: str
    position: str
    arrived_at: datetime
    outside_schedule: bool
    closed_at: datetime | None = None


def _uuid(value):
    if not isinstance(value, str) or len(value) != 36:
        return None
    try:
        identifier = UUID(value)
    except ValueError:
        return None
    return identifier if identifier.int and str(identifier) == value.lower() else None


def _time(value):
    if not isinstance(value, str) or not 19 <= len(value) <= 42 or "T" not in value:
        return None
    try:
        value = datetime.fromisoformat(value)
        return value if value.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def _aware(value):
    return isinstance(value, datetime) and value.utcoffset() is not None


def confirmed_arrivals(
    *, now: datetime, roster_date: date, restaurant_key: str, iiko_organization_id: str,
    fetched_at: datetime, complete: bool, records: Sequence[Mapping],
    employees: Sequence[ScopedEmployee], work_type_ids: Sequence[str],
    published_shift_user_ids: Sequence[int] | None, historical: bool = False,
) -> tuple[ConfirmedArrival, ...]:
    """Accept only confirmed positive evidence; never infer absence or personal checkout.

    The caller must pass the latest published plan for this restaurant/day. An
    empty sequence is a known empty plan. None means unavailable/unpublished:
    in that case never claim someone worked outside the plan. Employee names and
    positions come exclusively from the caller's scoped WOKKER identity mapping.
    """
    if (complete is not True or not _aware(now) or not _aware(fetched_at)
            or not timedelta(0) <= now - fetched_at <= _MAX_AGE
            or type(roster_date) is not date
            or not 0 <= (now.astimezone(_MOSCOW).date()-roster_date).days <= (7 if historical else 0)
            or fetched_at.astimezone(_MOSCOW).date() != now.astimezone(_MOSCOW).date()
            or not restaurant_key or published_shift_user_ids is None
            or len(records) > _MAX_ROWS or len(employees) > _MAX_ROWS):
        return ()
    organization = _uuid(iiko_organization_id)
    work_types = {_uuid(key) for key in work_type_ids}
    if organization is None or not work_types or None in work_types:
        return ()
    planned = set(published_shift_user_ids)
    if any(type(user_id) is not int or user_id < 1 for user_id in planned):
        return ()

    links = [(key, employee) for employee in employees
             if employee.restaurant_key == restaurant_key
             and type(employee.user_id) is int and employee.user_id > 0
             and isinstance(employee.name, str) and employee.name.strip()
             and isinstance(employee.position, str) and employee.position.strip()
             and (key := _uuid(employee.iiko_employee_id)) is not None]
    ids = Counter(key for key, _ in links)
    users = Counter(employee.user_id for _, employee in links)
    scoped = {key: employee for key, employee in links
              if ids[key] == 1 and users[employee.user_id] == 1}

    # Conflicting payloads under one attendance UUID invalidate the implicated
    # identities for the snapshot; an exact duplicate is harmless.
    seen = {}
    ambiguous = set()
    for row in records:
        if not isinstance(row, Mapping):
            return ()
        event = _uuid(row.get("id"))
        employee = _uuid(row.get("employeeId"))
        if event is None:
            if employee in scoped:
                ambiguous.add(employee)
            continue
        shape = (employee, _uuid(row.get("organizationId")), _uuid(row.get("attendanceTypeId")),
                 _time(row.get("startAt")), _time(row.get("endAt")),
                 row.get("endAt") is None, row.get("isClosed"),
                 row.get("isDeleted") is True)
        if event in seen and seen[event] != shape:
            ambiguous.update((employee, seen[event][0]))
        seen[event] = shape

    first = {}
    intervals = {}
    for employee, org, kind, start, end, end_is_null, closed, deleted in seen.values():
        if (employee not in scoped or employee in ambiguous or org != organization
                or kind not in work_types or deleted or type(closed) is not bool
                or start is None or start > fetched_at or start.astimezone(_MOSCOW).date() != roster_date):
            continue
        if (closed and (end is None or end <= start or end > fetched_at)
                or not closed and not end_is_null):
            continue
        local = start.astimezone(_MOSCOW)
        intervals.setdefault(employee, set()).add((start, end))
        if employee not in first or local < first[employee]:
            first[employee] = local
    def single_same_day_close(key):
        if len(intervals[key]) != 1:
            return None
        _, end = next(iter(intervals[key]))
        if end is None:
            return None
        local_end = end.astimezone(_MOSCOW)
        return local_end if local_end.date() == roster_date else None

    return tuple(
        ConfirmedArrival(scoped[key].user_id, scoped[key].name, scoped[key].position,
                         arrived_at, scoped[key].user_id not in planned, single_same_day_close(key))
        for key, arrived_at in sorted(first.items(), key=lambda pair: (pair[1], scoped[pair[0]].user_id))
    )
