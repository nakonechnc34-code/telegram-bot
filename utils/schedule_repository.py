"""Transactional scheduling repository. Caller supplies an authenticated actor ID.

The database rechecks actor and restaurant ownership on every operation.
No writes to attendance, employee records, or Sales.
"""
from datetime import date, timedelta
from psycopg2.extras import RealDictCursor, Json
from db import get_conn
from utils.schedule_calculations import minute


class ScheduleForbidden(Exception):
    pass


class ScheduleConflict(Exception):
    pass


class ScheduleInvalid(ValueError):
    pass


def _access(cur, actor_id, key, *, write=False):
    cur.execute("""SELECT user_id, position, is_admin, is_super_admin, is_fired
                   FROM users WHERE user_id=%s FOR SHARE""", (actor_id,))
    actor = cur.fetchone()
    if not actor or actor["is_fired"]:
        raise ScheduleForbidden()
    position = (actor["position"] or "").strip().casefold()
    hr = bool(actor["is_admin"] and position == "hr")
    superadmin = bool(actor["is_super_admin"])
    tu = "территориальный" in position and not (hr or superadmin)
    if position == "тайный гость" or not (hr or superadmin or tu):
        raise ScheduleForbidden()
    if write and not tu:
        raise ScheduleForbidden()
    cur.execute("""SELECT key, name, territory_manager_id FROM restaurants
                   WHERE key=%s AND COALESCE(force_status,'open') <> 'closed'
                     AND lower(btrim(key)) <> 'office'
                     AND lower(btrim(name)) <> 'офис' FOR SHARE""", (key,))
    rest = cur.fetchone()
    if not rest or (tu and rest["territory_manager_id"] != actor_id):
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


def read_week(actor_id, key, monday):
    _validate_date(monday)
    if monday.weekday() != 0:
        raise ScheduleInvalid("Выберите понедельник")
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        _access(cur, actor_id, key)
        cur.execute("""SELECT work_date, revision, shifts, updated_at
                       FROM schedule_days WHERE restaurant_key=%s
                       AND work_date BETWEEN %s AND %s ORDER BY work_date""",
                    (key,monday,monday+timedelta(days=6)))
        stored = {r["work_date"]: dict(r) for r in cur.fetchall()}
        return [stored.get(monday+timedelta(days=i), {
            "work_date": monday+timedelta(days=i), "revision": 0, "shifts": [],
            "updated_at": None}) for i in range(7)]


def save_day(actor_id, key, day, expected_revision, shifts):
    _validate_date(day)
    if type(expected_revision) is not int or not 0 <= expected_revision < 2**31-1:
        raise ScheduleInvalid("Некорректная версия расписания")
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        _access(cur, actor_id, key, write=True)
        # Serialize first inserts as well as updates; no shared lock upgrade.
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s), %s)",
                    ("wokker-schedule:"+key, day.toordinal()))
        cur.execute("""SELECT revision,shifts FROM schedule_days
                       WHERE restaurant_key=%s AND work_date=%s FOR UPDATE""", (key,day))
        old = cur.fetchone()
        revision = old["revision"] if old else 0
        if revision != expected_revision:
            raise ScheduleConflict("Расписание изменилось. Обновите день.")
        if old:
            ids = sorted({s["employee_id"] for s in old["shifts"]})
            cur.execute("""SELECT 1 FROM users u WHERE u.user_id=ANY(%s::bigint[])
                           AND lower(btrim(COALESCE(u.position,'')))='тайный гость'
                           UNION ALL SELECT 1 FROM control_guest_identity_history g
                           WHERE g.user_id=ANY(%s::bigint[]) LIMIT 1""", (ids,ids))
            if cur.fetchone():
                raise ScheduleConflict("Изменение дня недоступно. Обратитесь к администратору.")
            try:
                _validate_directory(cur,key,old["shifts"])
            except ScheduleInvalid as exc:
                raise ScheduleConflict("Изменение дня недоступно. Обратитесь к администратору.") from exc

        cur.execute("""SELECT open_minute,close_minute FROM schedule_restaurant_hours
                       WHERE restaurant_key=%s AND weekday=%s FOR SHARE""", (key,day.weekday()))
        hours = cur.fetchone()
        if not hours:
            raise ScheduleInvalid("Сначала настройте режим работы ресторана")
        normalized = _validate_shifts(shifts,hours["open_minute"],hours["close_minute"])
        _validate_directory(cur,key,normalized)
        if old and old["shifts"] == normalized:
            return {"revision": revision, "shifts": normalized}
        revision += 1
        cur.execute("""INSERT INTO schedule_days(restaurant_key,work_date,revision,shifts,updated_by)
                       VALUES (%s,%s,%s,%s,%s)
                       ON CONFLICT(restaurant_key,work_date) DO UPDATE SET
                         revision=EXCLUDED.revision,shifts=EXCLUDED.shifts,
                         updated_by=EXCLUDED.updated_by,updated_at=NOW()""",
                    (key,day,revision,Json(normalized),actor_id))
        cur.execute("""INSERT INTO schedule_day_history(restaurant_key,work_date,revision,shifts,actor_id)
                       VALUES (%s,%s,%s,%s,%s)""", (key,day,revision,Json(normalized),actor_id))
        return {"revision": revision, "shifts": normalized}
