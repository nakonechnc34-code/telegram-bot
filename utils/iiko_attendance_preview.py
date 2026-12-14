"""Read-only iiko attendance preview. Importing this module performs no I/O."""
from collections import defaultdict
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from utils.attendance_rounding import allocate_daily_minutes

ATTENDANCE_LIST = "/api/employees/v1/attendance/list"
_PAGE_SIZE = 200
_MAX_ITEMS = 30_000


def _uuid(value):
    if not isinstance(value, str):
        raise ValueError("Expected UUID string")
    return str(UUID(value))


def read_pages(post, organization_id, start, end):
    """Use an injected authorized transport; never send payment requests or write to iiko."""
    org = _uuid(organization_id)
    if not _aware(start) or not _aware(end) or not start < end or end - start > timedelta(days=32):
        raise ValueError("Expected an offset-aware interval of at most 32 days")
    rows, expected = [], None
    seen = set()
    while True:
        page = post(ATTENDANCE_LIST, {
            "organizationId": org, "startAt": start.isoformat(), "endAt": end.isoformat(),
            "limit": _PAGE_SIZE, "offset": len(rows), "isClosed": True,
        })
        if not isinstance(page, dict):
            raise ValueError("Unexpected attendance envelope")
        total, items = page.get("totalCount"), page.get("items")
        if (type(total) is not int or not len(rows) <= total <= _MAX_ITEMS
                or (expected is not None and total != expected)
                or page.get("offset") != len(rows)
                or not isinstance(items, list) or len(items) > _PAGE_SIZE
                or len(rows) + len(items) > total or (len(rows) < total and not items)):
            raise ValueError("Incomplete or changing attendance pagination")
        try:
            ids = [_uuid(item.get("id")) for item in items if _uuid(item.get("organizationId")) == org]
        except (ValueError, AttributeError) as error:
            raise ValueError("Invalid organization or attendance UUID in pagination") from error
        if len(set(ids)) != len(items) or seen.intersection(ids):
            raise ValueError("Duplicate or foreign organization in pagination")
        seen.update(ids)
        expected = total
        rows.extend(items)
        if len(rows) == total:
            return rows


def _aware(value):
    return isinstance(value, datetime) and value.utcoffset() is not None


def preview(rows, *, employee_ids, restaurant_ids, presence_types, from_day, thru_day,
            locked, rounding_step, zone="Europe/Moscow"):
    """Build draft daily totals only. Inputs are explicit mappings and authorised scope snapshots.

    Overnight shifts belong to their local start date, like the existing import.
    Unmapped, overlapping, conflicting or locked records are never included in totals.
    """
    lookup_zone = ZoneInfo(zone)
    errors = defaultdict(int)
    by_id, conflicted = {}, set()
    for entry in rows:
        try:
            if not isinstance(entry, dict):
                raise ValueError("Expected record")
            identifier = _uuid(entry.get("id"))
            employee, org, kind = (_uuid(entry.get(key)) for key in ("employeeId", "organizationId", "attendanceTypeId"))
            if entry.get("isClosed") is not True or not entry.get("endAt"):
                errors["open"] += 1
                continue
            start, end = (datetime.fromisoformat(entry[key]) for key in ("startAt", "endAt"))
            if not (_aware(start) and _aware(end)) or not timedelta(0) < end - start <= timedelta(hours=24):
                raise ValueError("Invalid confirmed interval")
        except (ValueError, KeyError, TypeError, OverflowError):
            errors["invalid"] += 1
            continue
        payload = (employee, org, kind, start, end)
        if identifier in by_id and by_id[identifier] != payload:
            conflicted.add(identifier)
        by_id[identifier] = payload
    errors["conflicting_id"] += len(conflicted)
    by_user = defaultdict(list)
    for identifier, (employee, org, kind, start, end) in by_id.items():
        if identifier in conflicted:
            continue
        if employee not in employee_ids or org not in restaurant_ids:
            errors["unmapped"] += 1
            continue
        if kind not in presence_types.get(org, ()):
            errors["unclassified_type"] += 1
            continue
        user, restaurant = employee_ids[employee], restaurant_ids[org]
        day = start.astimezone(lookup_zone).date()
        if from_day - timedelta(days=1) <= day <= thru_day + timedelta(days=1):
            by_user[user].append((start, end, day, restaurant))
    result = []
    for user, entries in sorted(by_user.items()):
        entries.sort()
        incomplete, sums = set(), defaultdict(lambda: defaultdict(int))
        # Compare absolute times, including across day/restaurant boundaries.
        leading = None
        for start, end, day, restaurant in entries:
            if leading is not None and start < leading[0]:
                incomplete.update((day, leading[1]))
            if leading is None or end > leading[0]:
                leading = end, day
            if from_day <= day <= thru_day:
                sums[day][restaurant] += int((end-start).total_seconds())
        for day, allocations in sorted(sums.items()):
            if (user, day) in locked:
                errors["locked"] += 1
                continue
            if day in incomplete:
                errors["overlap"] += 1
                continue
            raw = {restaurant: seconds // 60 for restaurant, seconds in allocations.items()}
            if sum(raw.values()) > 1440:
                errors["daily_limit"] += 1
                continue
            rounded = allocate_daily_minutes(raw, rounding_step)
            result += [{"user_id": user, "date": day.isoformat(), "restaurant_key": restaurant,
                        "minutes": raw[restaurant], "rounded_minutes": rounded[restaurant]}
                       for restaurant in sorted(raw)]
    return {"preview": True, "records": result,
            "issues": {key: count for key, count in sorted(errors.items()) if count}}
