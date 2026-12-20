"""Company role rules and restaurant settings, separate from payroll."""
from decimal import Decimal
from psycopg2.extras import RealDictCursor, Json
from utils import schedule_repository as store
from utils.schedule_calculations import minute, number, money


def _revision(value):
    if type(value) is not int or not 0 <= value < 2147483647:
        raise store.ScheduleInvalid("Некорректная версия настроек")
    return value


def _decimal(value, maximum):
    if value is None:
        return None
    result = number(value)
    if result > maximum or result != money(result):
        raise store.ScheduleInvalid("Некорректная сумма или процент")
    return str(money(result))


def _rules(items):
    if not isinstance(items,list) or len(items)>500:
        raise store.ScheduleInvalid("Некорректный список должностей")
    result = []
    seen = set()
    for item in items:
        pid = item["position_id"]
        minimum = minute(item["min_shift_minutes"])
        maximum = minute(item["max_shift_minutes"])
        present = item["minimum_present"]
        if (type(pid) is not int or not 0 < pid < 2**31 or pid in seen or
                not 0 < maximum or minimum > maximum or
                type(present) is not int or not 0 <= present <= 100):
            raise store.ScheduleInvalid("Некорректный норматив должности")
        seen.add(pid)
        result.append(dict(position_id=pid,hourly_rate=_decimal(item["hourly_rate"],Decimal("9999999999.99")),
                           min_shift_minutes=minimum,max_shift_minutes=maximum,minimum_present=present))
    return sorted(result,key=lambda r:r["position_id"])


def _hours(items):
    if not isinstance(items,list) or len(items)!=7:
        raise store.ScheduleInvalid("Укажите режим работы всех семи дней")
    result = []
    seen = set()
    for item in items:
        day = item["weekday"]
        a,b = minute(item["open_minute"]),minute(item["close_minute"])
        if type(day) is not int or day not in range(7) or day in seen or a>=b:
            raise store.ScheduleInvalid("Некорректный режим работы")
        seen.add(day)
        result.append(dict(weekday=day,open_minute=a,close_minute=b))
    return sorted(result,key=lambda r:r["weekday"])


def _privileged(cur,actor_id):
    cur.execute("SELECT is_super_admin FROM users WHERE user_id=%s AND NOT COALESCE(is_fired,FALSE) FOR SHARE", (actor_id,))
    actor = cur.fetchone()
    if not actor or actor["is_super_admin"] is not True:
        raise store.ScheduleForbidden()


def _company(cur):
    cur.execute("""SELECT p.id AS position_id,p.name,r.hourly_rate,r.min_shift_minutes,
                          r.max_shift_minutes,r.minimum_present
                   FROM positions p LEFT JOIN schedule_role_rules r ON r.position_id=p.id
                   WHERE NOT COALESCE(p.is_archived,FALSE) AND lower(btrim(p.name)) <> 'тайный гость'
                   ORDER BY p.id""")
    return [dict(r) for r in cur.fetchall()]


def _snapshot(rows):
    return [dict(position_id=r["position_id"],
                 hourly_rate=str(money(r["hourly_rate"])) if r["hourly_rate"] is not None else None,
                 min_shift_minutes=r["min_shift_minutes"],max_shift_minutes=r["max_shift_minutes"],
                 minimum_present=r["minimum_present"])
            for r in rows if r["minimum_present"] is not None]


def _restaurant(cur,key):
    cur.execute("SELECT fot_percent,revision FROM schedule_restaurant_settings WHERE restaurant_key=%s",(key,))
    row = cur.fetchone()
    cur.execute("""SELECT weekday,open_minute,close_minute FROM schedule_restaurant_hours
                   WHERE restaurant_key=%s ORDER BY weekday""",(key,))
    return {"revision":row["revision"] if row else 0,
            "fot_percent":str(money(row["fot_percent"])) if row and row["fot_percent"] is not None else None,
            "hours":[dict(r) for r in cur.fetchall()]}


def read(actor_id,key=None):
    with store.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        _privileged(cur,actor_id)
        cur.execute("SELECT revision FROM schedule_company_settings WHERE singleton FOR SHARE")
        result = {"company_revision":cur.fetchone()["revision"],"roles":_company(cur)}
        if key is not None:
            store._access(cur,actor_id,key)
            result["restaurant"] = _restaurant(cur,key)
        return result


def _history(cur,scope,key,revision,before,after,actor):
    cur.execute("""INSERT INTO schedule_settings_history
                   (scope,target_key,revision,before_data,after_data,actor_id)
                   VALUES (%s,%s,%s,%s,%s,%s)""",(scope,key,revision,Json(before),Json(after),actor))


def save_company(actor_id,revision,items):
    revision = _revision(revision)
    normalized = _rules(items)
    with store.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        _privileged(cur,actor_id)
        cur.execute("SELECT revision FROM schedule_company_settings WHERE singleton FOR UPDATE")
        if cur.fetchone()["revision"] != revision:
            raise store.ScheduleConflict("Настройки изменились. Обновите страницу.")
        cur.execute("""SELECT id FROM positions WHERE id=ANY(%s::integer[])
                       AND NOT COALESCE(is_archived,FALSE) AND lower(btrim(name)) <> 'тайный гость'
                       ORDER BY id FOR SHARE""",([r["position_id"] for r in normalized],))
        if {r["id"] for r in cur.fetchall()} != {r["position_id"] for r in normalized}:
            raise store.ScheduleInvalid("Должность недоступна")
        before = _snapshot(_company(cur))
        merged = {r["position_id"]:r for r in before}
        merged.update({r["position_id"]:r for r in normalized})
        after = sorted(merged.values(),key=lambda r:r["position_id"])
        if before == after:
            return {"revision":revision}
        for row in normalized:
            cur.execute("""INSERT INTO schedule_role_rules
                           (position_id,hourly_rate,min_shift_minutes,max_shift_minutes,minimum_present)
                           VALUES (%(position_id)s,%(hourly_rate)s,%(min_shift_minutes)s,
                                   %(max_shift_minutes)s,%(minimum_present)s)
                           ON CONFLICT(position_id) DO UPDATE SET hourly_rate=EXCLUDED.hourly_rate,
                             min_shift_minutes=EXCLUDED.min_shift_minutes,max_shift_minutes=EXCLUDED.max_shift_minutes,
                             minimum_present=EXCLUDED.minimum_present,updated_at=NOW()""",row)
        revision += 1
        cur.execute("UPDATE schedule_company_settings SET revision=%s WHERE singleton",(revision,))
        _history(cur,"company","company",revision,before,after,actor_id)
        return {"revision":revision}


def save_restaurant(actor_id,key,revision,fot_percent,hours=None):
    revision = _revision(revision)
    percent = _decimal(fot_percent,Decimal(100))
    update_hours = hours is not None
    normalized = _hours(hours) if update_hours else None
    with store.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        _privileged(cur,actor_id)
        store._access(cur,actor_id,key)
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s),0)",("wokker-schedule-settings:"+key,))
        before = _restaurant(cur,key)
        if before["revision"] != revision:
            raise store.ScheduleConflict("Настройки изменились. Обновите страницу.")
        if normalized is None:
            normalized = before["hours"]
        after = {"revision":revision,"fot_percent":percent,"hours":normalized}
        if before == after:
            return {"revision":revision}
        revision += 1
        after["revision"] = revision
        cur.execute("""INSERT INTO schedule_restaurant_settings(restaurant_key,fot_percent,revision)
                       VALUES (%s,%s,%s) ON CONFLICT(restaurant_key) DO UPDATE SET
                         fot_percent=EXCLUDED.fot_percent,revision=EXCLUDED.revision,updated_at=NOW()""",
                    (key,percent,revision))
        for row in normalized if update_hours else []:
            cur.execute("""INSERT INTO schedule_restaurant_hours
                           (restaurant_key,weekday,open_minute,close_minute) VALUES (%s,%s,%s,%s)
                           ON CONFLICT(restaurant_key,weekday) DO UPDATE SET
                             open_minute=EXCLUDED.open_minute,close_minute=EXCLUDED.close_minute""",
                        (key,row["weekday"],row["open_minute"],row["close_minute"]))
        _history(cur,"restaurant",key,revision,before,after,actor_id)
        return {"revision":revision}
