"""Transactional scheduling repository. Caller supplies an authenticated actor ID.

The database rechecks actor and restaurant ownership on every operation.
No writes to attendance, employee records, or Sales.
"""

from utils.wokker_notification_contract import Event, Kind, event_enabled, enqueue_if_enabled, restaurant_ref
from datetime import date, timedelta
import os
from psycopg2.extras import RealDictCursor, Json
from db import get_conn
from utils.schedule_calculations import minute
from utils.schedule_directory_hours import reviewed_hours, shift_bounds
from utils.schedule_access import schedule_allowed, schedule_network_scope


class ScheduleForbidden(Exception):
    pass


class ScheduleConflict(Exception):
    pass


class ScheduleInvalid(ValueError):
    pass


ACTIVE_RESTAURANT = """lower(btrim(COALESCE(r.force_status,'open')))
                        NOT IN ('closed','temporary_closed','temporarily_closed')
                        AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'"""


def _access(cur, actor_id, key, *, write=False, week_end=None):
    cur.execute("""SELECT user_id, position, is_admin, is_super_admin, is_fired
                   FROM users WHERE user_id=%s FOR SHARE""", (actor_id,))
    actor = cur.fetchone()
    if not schedule_allowed(actor, "schedule.write" if write else "schedule.open"):
        raise ScheduleForbidden()
    network = schedule_network_scope(actor)
    # Only an explicitly requested finished week can be read during a temporary closure.
    # No settings or write call supplies week_end. Recheck the locked point on every save.
    cur.execute(f"""SELECT r.key, r.name, r.territory_manager_id, r.hours AS directory_hours,
                           (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date AS local_today,
                           ({ACTIVE_RESTAURANT}) AS active
                    FROM restaurants r WHERE r.key=%s AND (
                       ({ACTIVE_RESTAURANT}) OR (
                           %s::date < (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date
                           AND lower(btrim(r.force_status)) IN ('temporary_closed','temporarily_closed')
                           AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
                       )) FOR SHARE""", (key, None if write else week_end))
    rest = cur.fetchone()
    if not rest or (not network and rest["territory_manager_id"] != actor_id):
        raise ScheduleForbidden()
    return rest


def _validate_date(day):
    if type(day) is not date or not 2000 <= day.year <= 2100:
        raise ScheduleInvalid("Некорректная дата")


def _validate_shifts(shifts, opening, closing):
    if not isinstance(shifts, list) or len(shifts) > 250:
        raise ScheduleInvalid("Некорректный список смен")
    result, employees = [], {}
    for item in shifts:
        if not isinstance(item, dict):
            raise ScheduleInvalid("Некорректная смена")
        try:
            employee, role = item["employee_id"], item["role_id"]
            start, end = minute(item["start"]), minute(item["end"])
            if type(employee) is not int or not 0 < employee < 2**63:
                raise ValueError()
            if type(role) is not int or not 0 < role < 2**31:
                raise ValueError()
            if not opening <= start < end <= closing:
                raise ValueError()
            raw_breaks = item.get("breaks", [])
            if not isinstance(raw_breaks, list) or len(raw_breaks) > 24:
                raise ValueError()
            breaks = sorted((minute(a), minute(b)) for a,b in raw_breaks)
            cursor = start
            for a,b in breaks:
                if not cursor <= a < b <= end:
                    raise ValueError()
                cursor = b
        except (KeyError, ValueError, TypeError) as exc:
            raise ScheduleInvalid("Некорректное время, сотрудник или должность") from exc
        previous = employees.setdefault(employee, [])
        if any(start < b and a < end for a,b in previous):
            raise ScheduleInvalid("Пересекающиеся смены сотрудника")
        previous.append((start,end))
        result.append(dict(employee_id=employee, role_id=role, start=start, end=end,
                           breaks=[list(b) for b in breaks]))
    return sorted(result, key=lambda x: (x["employee_id"], x["start"], x["end"], x["role_id"]))


_EXCLUDED_SHIFT_TITLES = {"", "тайный гость", "специалист по стандартам"}


def _title(value):
    return " ".join((value or "").casefold().split())


def cross_assignments_enabled():
    return os.getenv("WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED") == "1"


def assignment_staff(cur, actor_id, network, *, employee_ids=None, lock=False):
    """Eligible active staff in the actor's current source scope, never returned to employees."""
    if employee_ids == []:
        return {}
    suffix = " FOR SHARE OF u,r,p" if lock else ""
    cur.execute(f"""SELECT u.user_id,u.full_name,u.restaurant_key AS home_key,r.name AS home_name,
                           p.id AS role_id,p.name AS role_name
                    FROM users u JOIN restaurants r ON r.key=u.restaurant_key
                    JOIN positions p ON lower(btrim(p.name))=lower(btrim(u.position))
                    WHERE {ACTIVE_RESTAURANT}
                      AND (%s OR r.territory_manager_id=%s)
                      AND (%s::bigint[] IS NULL OR u.user_id=ANY(%s::bigint[]))
                      AND NOT COALESCE(u.is_fired,FALSE)
                      AND NOT COALESCE(u.office_employee,FALSE)
                      AND NOT COALESCE(u.is_super_admin,FALSE)
                      AND NOT COALESCE(p.is_archived,FALSE)
                      AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                    ORDER BY u.user_id,p.id""" + suffix, (network,actor_id,employee_ids,employee_ids))
    staff, duplicate = {}, set()
    for row in cur.fetchall():
        if _title(row["role_name"]) in _EXCLUDED_SHIFT_TITLES or not row["full_name"]:
            continue
        uid = row["user_id"]
        if uid in staff:
            duplicate.add(uid)
        staff[uid] = dict(row)
    for uid in duplicate:
        staff.pop(uid,None)
    return staff


def assignment_roles(cur, role_ids, *, lock=False):
    suffix = " FOR SHARE" if lock else ""
    cur.execute("""SELECT id,name FROM positions
                   WHERE id=ANY(%s::integer[]) AND NOT COALESCE(is_archived,FALSE)
                   ORDER BY id""" + suffix, (sorted(role_ids),))
    return {r["id"] for r in cur.fetchall() if _title(r["name"]) not in _EXCLUDED_SHIFT_TITLES}


def assignment_visible(shift, staff, role_ids):
    employee = staff.get(shift["employee_id"])
    return (employee is not None and shift["role_id"] in role_ids
            and shift.get("assignment_home") == employee["home_key"])


def _authorize_assignments(cur, actor_id, key, shifts, *, existing=False, publishing=False):
    if not shifts:
        return shifts
    cur.execute("SELECT user_id,position,is_admin,is_super_admin,is_fired FROM users WHERE user_id=%s", (actor_id,))
    network = schedule_network_scope(cur.fetchone())
    staff = assignment_staff(cur, actor_id, network or publishing, employee_ids=sorted({s["employee_id"] for s in shifts}), lock=True)
    roles = assignment_roles(cur, {s["role_id"] for s in shifts}, lock=True)
    for s in shifts:
        employee = staff.get(s["employee_id"])
        if not employee or s["role_id"] not in roles:
            raise ScheduleInvalid("Сотрудник или должность недоступны для ресторана")
        different = employee["home_key"] != key or employee["role_id"] != s["role_id"]
        if existing:
            if "assignment_home" in s:
                if not assignment_visible(s,staff,roles):
                    raise ScheduleInvalid("Изменилась основная карточка сотрудника")
            elif different:
                raise ScheduleInvalid("Сотрудник или должность недоступны для ресторана")
        elif different:
            # The editor never supplies trusted provenance. The server verifies
            # both scopes and writes the employee's actual home from locked rows.
            s["assignment_home"] = employee["home_key"]
    return shifts


def _check_other_points(cur, key, day, shifts):
    ranges = {}
    for shift in shifts:
        ranges.setdefault(shift["employee_id"], []).append((shift["start"],shift["end"]))
    if not ranges:
        return
    cur.execute("""SELECT shifts FROM schedule_days WHERE work_date=%s AND restaurant_key<>%s
                   UNION ALL
                   SELECT shifts FROM (
                       SELECT DISTINCT ON (restaurant_key) shifts,restaurant_key
                       FROM schedule_day_publications
                       WHERE work_date=%s AND restaurant_key<>%s
                       ORDER BY restaurant_key,revision DESC
                   ) AS current_publications""", (day,key,day,key))
    for row in cur.fetchall():
        for other in row["shifts"]:
            if any(start < other["end"] and other["start"] < end
                   for start,end in ranges.get(other["employee_id"], ())):
                # Do not reveal the other restaurant or shift to a manager
                # outside its scope.
                raise ScheduleConflict("У сотрудника уже есть пересекающаяся смена в другом ресторане.")


def _lock_day(cur, key, day):
    # Date-wide fence before any point/day-specific locks; covers first inserts
    # at different restaurants and both draft and publication mutations.
    cur.execute("SELECT pg_advisory_xact_lock(hashtext('wokker-schedule-network'), %s)", (day.toordinal(),))
    cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s), %s)", ("wokker-schedule:"+key, day.toordinal()))


def _validate_directory(cur, key, shifts):
    if not shifts:
        return
    employee_ids = sorted({s["employee_id"] for s in shifts})
    role_ids = sorted({s["role_id"] for s in shifts})
    cur.execute("""SELECT user_id, position FROM users WHERE user_id=ANY(%s::bigint[])
                   AND restaurant_key=%s AND NOT COALESCE(is_fired,FALSE)
                   AND lower(btrim(COALESCE(position,''))) <> 'тайный гость'
                   AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=users.user_id)
                   ORDER BY user_id FOR SHARE""", (employee_ids, key))
    employees = {r["user_id"]: (r["position"] or "").strip().casefold() for r in cur.fetchall()}
    cur.execute("""SELECT id,name FROM positions WHERE id=ANY(%s::integer[])
                   AND NOT COALESCE(is_archived,FALSE)
                   AND lower(btrim(name)) <> 'тайный гость'
                   ORDER BY id FOR SHARE""", (role_ids,))
    roles = {r["id"]: r["name"].strip().casefold() for r in cur.fetchall()}
    for shift in shifts:
        employee, role = shift["employee_id"], shift["role_id"]
        if employee not in employees or role not in roles or employees[employee] != roles[role]:
            raise ScheduleInvalid("Сотрудник или должность недоступны для ресторана")


def transferred_assignments(cur, key, shifts):
    """Only an ordinary transfer with unchanged, active role may be preserved in place."""
    if not shifts:
        return set()
    cur.execute(f"""SELECT u.user_id, p.id, p.name
                    FROM users u JOIN restaurants r ON r.key=u.restaurant_key
                    JOIN positions p ON lower(btrim(p.name))=lower(btrim(u.position))
                    WHERE u.user_id=ANY(%s::bigint[]) AND u.restaurant_key <> %s
                      AND {ACTIVE_RESTAURANT}
                      AND NOT COALESCE(u.is_fired,FALSE) AND NOT COALESCE(p.is_archived,FALSE)
                      AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                    ORDER BY u.user_id,p.id FOR SHARE OF u,p,r""",
                (sorted({s["employee_id"] for s in shifts}),key))
    return {(r["user_id"],r["id"]) for r in cur.fetchall()
            if " ".join(r["name"].casefold().split()) != "тайный гость"}


def read_week(actor_id, key, monday):
    _validate_date(monday)
    if monday.weekday() != 0:
        raise ScheduleInvalid("Выберите понедельник")
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        _access(cur, actor_id, key, week_end=monday+timedelta(days=6))
        cur.execute("""SELECT work_date, revision, shifts, updated_at
                       FROM schedule_days WHERE restaurant_key=%s
                       AND work_date BETWEEN %s AND %s ORDER BY work_date""",
                    (key,monday,monday+timedelta(days=6)))
        stored = {r["work_date"]: dict(r) for r in cur.fetchall()}
        return [stored.get(monday+timedelta(days=i), {
            "work_date": monday+timedelta(days=i), "revision": 0, "shifts": [],
            "updated_at": None}) for i in range(7)]


def save_day(actor_id, key, day, expected_revision, shifts, visible_before=None):
    _validate_date(day)
    if type(expected_revision) is not int or not 0 <= expected_revision < 2**31-1:
        raise ScheduleInvalid("Некорректная версия расписания")
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        rest = _access(cur, actor_id, key, write=True)
        cross = cross_assignments_enabled()
        _lock_day(cur, key, day)
        cur.execute("""SELECT revision,shifts FROM schedule_days
                       WHERE restaurant_key=%s AND work_date=%s FOR UPDATE""", (key,day))
        old = cur.fetchone()
        revision = old["revision"] if old else 0
        if revision != expected_revision:
            raise ScheduleConflict("Расписание изменилось. Обновите день.")
        preserved = []
        if old:
            ids = sorted({s["employee_id"] for s in old["shifts"]})
            cur.execute("""SELECT 1 FROM users u WHERE u.user_id=ANY(%s::bigint[])
                           AND lower(btrim(COALESCE(u.position,'')))='тайный гость'
                           UNION ALL SELECT 1 FROM control_guest_identity_history g
                           WHERE g.user_id=ANY(%s::bigint[]) LIMIT 1""", (ids,ids))
            if cur.fetchone():
                raise ScheduleConflict("Изменение дня недоступно. Обратитесь к администратору.")
            moved = transferred_assignments(cur,key,old["shifts"])
            explicit = [s for s in old["shifts"] if "assignment_home" in s] if cross else []
            ids = sorted({s["employee_id"] for s in explicit})
            if ids:
                cur.execute("SELECT user_id,position,is_admin,is_super_admin,is_fired FROM users WHERE user_id=%s", (actor_id,))
                network = schedule_network_scope(cur.fetchone())
                current_scope = assignment_staff(cur,actor_id,network,employee_ids=ids,lock=True)
                protected_staff = assignment_staff(cur,actor_id,True,employee_ids=ids,lock=True)
                protected_roles = assignment_roles(cur,{s["role_id"] for s in explicit},lock=True)
            visible = []
            for shift in old["shifts"]:
                if "assignment_home" in shift:
                    keep = bool(ids and shift["employee_id"] not in current_scope
                                and assignment_visible(shift,protected_staff,protected_roles))
                else:
                    keep = (shift["employee_id"],shift["role_id"]) in moved
                (preserved if keep else visible).append(shift)
            # Transfers do not bump schedule revision. Reject stale or legacy partial drafts,
            # including the case where a previously hidden employee returned before save.
            if preserved or visible_before is not None:
                if (not preserved or not isinstance(visible_before,list)
                        or any(type(i) is not int for i in visible_before)
                        or visible_before != [s["employee_id"] for s in visible]):
                    raise ScheduleConflict("Состав команды изменился. Обновите день.")
            try:
                if cross:
                    _authorize_assignments(cur,actor_id,key,visible,existing=True)
                else:
                    _validate_directory(cur,key,visible)
            except ScheduleInvalid as exc:
                raise ScheduleConflict("Изменение дня недоступно. Обратитесь к администратору.") from exc

        cur.execute("""SELECT open_minute,close_minute FROM schedule_restaurant_hours
                       WHERE restaurant_key=%s AND weekday=%s FOR SHARE""", (key,day.weekday()))
        hours = cur.fetchone()
        legacy = (hours["open_minute"], hours["close_minute"]) if hours else None
        period, _, hours_source, conflict = reviewed_hours(rest["directory_hours"], legacy, old["shifts"] if old else [],
                                                allow_directory=day >= rest["local_today"], weekday=day.weekday())
        if conflict:
            raise ScheduleConflict("Часы в справочнике не покрывают сохранённые смены. Проверьте часы ресторана.")
        if not period:
            raise ScheduleInvalid("Сначала настройте режим работы ресторана")
        normalized = _validate_shifts(shifts, *shift_bounds(period, hours_source))
        if cross:
            _authorize_assignments(cur,actor_id,key,normalized)
            _check_other_points(cur,key,day,normalized)
        else:
            _validate_directory(cur,key,normalized)
        # Hidden rows never come from the client and never appear in the response.
        combined = sorted(normalized + preserved,
                          key=lambda s: (s["employee_id"],s["start"],s["end"],s["role_id"]))
        if len(combined)>250:
            raise ScheduleInvalid("Некорректный список смен")
        if cross:
            _validate_shifts(combined, 0, 1440)
        if old and old["shifts"] == combined:
            return {"revision": revision, "shifts": normalized}
        revision += 1
        cur.execute("""INSERT INTO schedule_days(restaurant_key,work_date,revision,shifts,updated_by)
                       VALUES (%s,%s,%s,%s,%s)
                       ON CONFLICT(restaurant_key,work_date) DO UPDATE SET
                         revision=EXCLUDED.revision,shifts=EXCLUDED.shifts,
                         updated_by=EXCLUDED.updated_by,updated_at=NOW()""",
                    (key,day,revision,Json(combined),actor_id))
        cur.execute("""INSERT INTO schedule_day_history(restaurant_key,work_date,revision,shifts,actor_id)
                       VALUES (%s,%s,%s,%s,%s)""", (key,day,revision,Json(combined),actor_id))
        return {"revision": revision, "shifts": normalized}


def publish_day(actor_id, key, day, expected_revision):
    """Snapshot an explicit draft revision; optional inactive-by-default outbox only."""
    _validate_date(day)
    if type(expected_revision) is not int or not 1 <= expected_revision < 2**31:
        raise ScheduleInvalid("Некорректная версия расписания")
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        _access(cur, actor_id, key, write=True)
        _lock_day(cur, key, day)
        cur.execute("""SELECT revision,shifts,
                              work_date >= (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date AS current_day
                       FROM schedule_days WHERE restaurant_key=%s AND work_date=%s FOR UPDATE""", (key,day))
        draft = cur.fetchone()
        if not draft or draft["revision"] != expected_revision:
            raise ScheduleConflict("Расписание изменилось. Обновите день.")
        if not draft["current_day"]:
            raise ScheduleConflict("Нельзя публиковать прошедший день.")
        if cross_assignments_enabled():
            _authorize_assignments(cur,actor_id,key,draft["shifts"],existing=True,publishing=True)
            _check_other_points(cur,key,day,draft["shifts"])
        else:
            if any("assignment_home" in shift for shift in draft["shifts"]):
                raise ScheduleConflict("Временные назначения выключены.")
            _validate_directory(cur, key, draft["shifts"])
        cur.execute("""INSERT INTO schedule_day_publications
                          (restaurant_key,work_date,revision,shifts,published_by)
                       VALUES (%s,%s,%s,%s,%s)
                       ON CONFLICT(restaurant_key,work_date,revision) DO NOTHING
                       RETURNING revision""", (key,day,expected_revision,Json(draft["shifts"]),actor_id))
        published=cur.fetchone() is not None
        if published and event_enabled(Kind.SCHEDULE_PUBLISHED):
            enqueue_if_enabled(cur,Event(Kind.SCHEDULE_PUBLISHED,
                f"pub:{restaurant_ref(key)}:{day.isoformat()}:{expected_revision}",key))
        return {"revision":expected_revision,"published":published}
