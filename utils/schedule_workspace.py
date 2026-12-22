"""Read-only workspace data; reuse the SALES hourly report semantics."""
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
from psycopg2.extras import RealDictCursor
from utils import schedule_repository as store
from utils.schedule_access import schedule_allowed, schedule_network_scope
from utils.schedule_directory_hours import reviewed_hours, shift_bounds
from utils.schedule_calculations import summarize_week, money


def comparable_dates(day, today):
    """Three most recent complete dates of the same weekday; no hindsight."""
    limit = min(day, today)
    return sorted(d for d in (limit-timedelta(days=i) for i in range(1,22))
                  if d.weekday() == day.weekday())


def _week_date(monday):
    store._validate_date(monday)
    if monday.weekday() != 0:
        raise store.ScheduleInvalid("Выберите понедельник")


def _actor(cur, actor_id):
    cur.execute("""SELECT position,is_admin,is_super_admin,is_fired
                   FROM users WHERE user_id=%s FOR SHARE""", (actor_id,))
    actor = cur.fetchone()
    if not schedule_allowed(actor):
        raise store.ScheduleForbidden()
    return schedule_network_scope(actor)


def _restaurant_directory(cur, actor_id, privileged, monday):
    cur.execute(f"""SELECT r.key,r.name,COUNT(s.work_date)::int AS saved_days
                   FROM restaurants r LEFT JOIN schedule_days s ON s.restaurant_key=r.key
                     AND s.work_date BETWEEN %s AND %s
                   WHERE {store.ACTIVE_RESTAURANT}
                     AND (%s OR r.territory_manager_id=%s)
                   GROUP BY r.key,r.name,r.sort ORDER BY r.sort,r.name,r.key""",
                (monday,monday+timedelta(days=6),privileged,actor_id))
    return [dict(row) for row in cur.fetchall()]


def restaurants(actor_id, monday):
    _week_date(monday)
    with store.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        privileged = _actor(cur, actor_id)
        return {"can_edit": True, "restaurants": _restaurant_directory(cur, actor_id, privileged, monday)}

def _forecast(cur, key, days, today):
    expected = {day: comparable_dates(day,today) for day in days}
    dates = sorted({d for history in expected.values() for d in history})
    cur.execute("""SELECT sale_date,hour,SUM(total_amount) AS sales FROM (
                       SELECT sale_date,total_amount,
                         (COALESCE(extra_data::jsonb->>'check_count', '') ~ '^[1-9][0-9]*$'
                          OR COALESCE(extra_data::jsonb->>'iiko_hour_checks_contribution', '') ~ '^[1-9][0-9]*$')
                         AS has_checks,
                         CASE WHEN (extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                         THEN (extra_data::jsonb->>'opening_hour')::int END AS hour
                       FROM sales_records WHERE restaurant_key=%s AND sale_date=ANY(%s::date[])
                   ) records WHERE hour IS NOT NULL AND total_amount IS NOT NULL GROUP BY 1,2
                   HAVING BOOL_OR(total_amount <> 0 OR has_checks)""",(key,dates))
    values = {(r["sale_date"],r["hour"]): r["sales"] for r in cur.fetchall()}
    covered = {d for d,h in values}
    result = {}
    for day, expected_dates in expected.items():
        available = [d for d in expected_dates if d in covered]
        # An absent hour is not evidence of zero turnover. A recorded zero is
        # usable only with checks or nonzero components that netted to zero.
        hours = []
        for hour in range(24):
            samples = [values[d, hour] for d in available if (d, hour) in values]
            hours.append(money(sum(samples, Decimal(0)) / len(samples)) if samples else None)
        result[day] = {"dates":expected_dates,"available":available,"hours":hours,
                       "complete":len(available)==3}
    return result


def week(actor_id, key, monday, include_assignment_options=True, include_navigation=False, *, today=None):
    _week_date(monday)
    today = today or datetime.now(ZoneInfo("Europe/Moscow")).date()
    dates = [monday+timedelta(days=i) for i in range(7)]
    with store.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        # A consistent read snapshot, not multiple disconnected HTTP calls.
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        privileged = _actor(cur,actor_id)
        rest = store._access(cur,actor_id,key,week_end=dates[-1])
        cur.execute("""SELECT fot_percent,revision FROM schedule_restaurant_settings
                       WHERE restaurant_key=%s""",(key,))
        settings = cur.fetchone()
        cur.execute("""SELECT weekday,open_minute,close_minute FROM schedule_restaurant_hours
                       WHERE restaurant_key=%s""",(key,))
        hours = {r["weekday"]:(r["open_minute"],r["close_minute"]) for r in cur.fetchall()}
        cur.execute("""SELECT p.id,p.name,r.hourly_rate,r.min_shift_minutes,
                             r.max_shift_minutes,r.minimum_present
                       FROM positions p LEFT JOIN schedule_role_rules r ON r.position_id=p.id
                       WHERE NOT COALESCE(p.is_archived,FALSE)
                         AND lower(btrim(p.name)) <> 'тайный гость'
                       ORDER BY p.sort,p.name,p.id""")
        roles = [dict(r) for r in cur.fetchall()]
        cur.execute("""SELECT u.user_id,u.full_name,p.id AS role_id
                       FROM users u JOIN positions p ON lower(btrim(p.name))=lower(btrim(u.position))
                       WHERE u.restaurant_key=%s AND NOT COALESCE(u.is_fired,FALSE)
                         AND NOT COALESCE(p.is_archived,FALSE)
                         AND lower(btrim(p.name)) <> 'тайный гость'
                         AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                       ORDER BY u.full_name,u.user_id,p.id""",(key,))
        employees = [dict(r) for r in cur.fetchall()]
        allowed = {(r["user_id"],r["role_id"]) for r in employees}
        cross = store.cross_assignments_enabled()
        staff = store.assignment_staff(cur,actor_id,privileged) if cross else {}
        assignment_role_ids = {r["id"] for r in roles if store._title(r["name"]) not in store._EXCLUDED_SHIFT_TITLES}
        def visible_shift(s):
            if "assignment_home" in s:
                return store.assignment_visible(s,staff,assignment_role_ids)
            return (s["employee_id"],s["role_id"]) in allowed
        cur.execute("""SELECT work_date,revision,shifts FROM schedule_days
                       WHERE restaurant_key=%s AND work_date BETWEEN %s AND %s""",(key,dates[0],dates[-1]))
        stored = {r["work_date"]:r for r in cur.fetchall()}
        cur.execute("""SELECT plan_date,amount FROM sales_daily_plans WHERE restaurant_key=%s
                       AND plan_date BETWEEN %s AND %s""",(key,dates[0],dates[-1]))
        plans = {r["plan_date"]:r["amount"] for r in cur.fetchall()}
        forecast = _forecast(cur,key,dates,today)
        hidden = [s for row in stored.values() for s in row["shifts"]
                  if not visible_shift(s) and "assignment_home" not in s]
        moved = store.transferred_assignments(cur,key,hidden)
        protected = store.assignment_staff(cur,actor_id,True,employee_ids=sorted({
            s["employee_id"] for row in stored.values() for s in row["shifts"]
            if "assignment_home" in s and s["employee_id"] not in staff
        })) if cross else {}
        output, calculation, warnings = [], [], []
        for day in dates:
            row = stored.get(day)
            raw = row["shifts"] if row else []
            visible = [s for s in raw if visible_shift(s)]
            unavailable = len(visible)!=len(raw)
            out_of_scope = any(store.assignment_visible(s,protected,assignment_role_ids) for s in raw
                               if "assignment_home" in s)
            transfers_only = unavailable and all(
                visible_shift(s) or (store.assignment_visible(s,protected,assignment_role_ids) if "assignment_home" in s
                                     else (s["employee_id"],s["role_id"]) in moved)
                for s in raw)
            if unavailable:
                code = ("protected_schedule_data" if out_of_scope else "transferred_schedule_data") if transfers_only else "unavailable_schedule_data"
                warnings.append({"code":code,"date":day.isoformat()})
            period, calculation_period, hours_source, hours_conflict = reviewed_hours(
                rest["directory_hours"], hours.get(day.weekday()), raw, allow_directory=day >= today, weekday=day.weekday())
            if unavailable:
                # Hidden shifts may block the day but must not set the visible timeline bounds.
                period, _, hours_source, _ = reviewed_hours(
                    rest["directory_hours"], hours.get(day.weekday()), visible, allow_directory=day >= today, weekday=day.weekday())
            if hours_conflict:
                warnings.append({"code":"directory_hours_conflict","date":day.isoformat()})
            if not period and hours_source != "directory_closed":
                warnings.append({"code":"missing_working_hours","date":day.isoformat()})
            if not forecast[day]["complete"]:
                warnings.append({"code":"incomplete_sales_history","date":day.isoformat()})
            bounds = shift_bounds(period, hours_source)
            output.append({"date":day,"revision":row["revision"] if row else 0,
                           "shifts":[{k:v for k,v in s.items() if k != "assignment_home"} for s in visible],"can_edit":rest["active"] and hours_source != "directory_closed" and not hours_conflict and (not unavailable or transfers_only),
                           "hours_conflict":hours_conflict,
                           "has_transfers":transfers_only,
                           "open":period[0] if period else None,"close":period[1] if period else None,
                           "hours_source":hours_source,
                           "shift_open":bounds[0] if bounds else None,"shift_close":bounds[1] if bounds else None,
                           "plan":plans.get(day),"forecast":forecast[day]})
            if calculation_period and not unavailable:
                calculation.append({"date":day,"open":calculation_period[0],"close":calculation_period[1],
                                    "shift_bounds":shift_bounds(calculation_period, hours_source),
                                    "plan":plans.get(day),"shifts":visible})
        rules = {r["id"]:{"min_shift_minutes":r["min_shift_minutes"],
                           "max_shift_minutes":r["max_shift_minutes"],
                           "minimum_present":r["minimum_present"]}
                 for r in roles if r["minimum_present"] is not None}
        rates = {r["id"]:r["hourly_rate"] for r in roles}
        summary = None
        if len(calculation)==7:
            try:
                summary = summarize_week(monday,calculation,settings["fot_percent"] if settings else None,rates,rules)
            except ValueError:
                # A changed configuration must not erase a historical schedule.
                warnings.append({"code":"schedule_configuration_conflict"})
        if summary:
            warnings.extend(summary["warnings"])
        return {"restaurant":{"key":rest["key"],"name":rest["name"]},"monday":monday,
                "can_edit":rest["active"],"employees":employees,"roles":roles,
                "fot_percent":settings["fot_percent"] if settings else None,
                "days":output,"summary":summary,"warnings":warnings,
                **({"navigation":{"restaurants":_restaurant_directory(cur,actor_id,privileged,monday)}} if include_navigation else {}),
                **({"assignment_staff":list(staff.values()), "assignment_role_ids":sorted(assignment_role_ids)} if cross and rest["active"] and include_assignment_options else {})}


def overview(actor_id,monday, *, today=None):
    """Batch weekly status without querying hourly SALES or exposing employee IDs."""
    _week_date(monday)
    today = today or datetime.now(ZoneInfo("Europe/Moscow")).date()
    dates = [monday+timedelta(days=i) for i in range(7)]
    with store.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        privileged = _actor(cur,actor_id)
        cur.execute(f"""SELECT r.key,r.name,r.hours AS directory_hours,s.fot_percent FROM restaurants r
                       LEFT JOIN schedule_restaurant_settings s ON s.restaurant_key=r.key
                       WHERE {store.ACTIVE_RESTAURANT}
                         AND (%s OR r.territory_manager_id=%s)
                       ORDER BY r.sort,r.name,r.key""",(privileged,actor_id))
        rests = [dict(r) for r in cur.fetchall()]
        keys = [r["key"] for r in rests]
        if not keys:
            return {"can_edit":True,"restaurants":[]}
        cur.execute("""SELECT restaurant_key,weekday,open_minute,close_minute
                       FROM schedule_restaurant_hours WHERE restaurant_key=ANY(%s::text[])""",(keys,))
        hours = {(r["restaurant_key"],r["weekday"]):(r["open_minute"],r["close_minute"]) for r in cur.fetchall()}
        cur.execute("""SELECT restaurant_key,plan_date,amount FROM sales_daily_plans
                       WHERE restaurant_key=ANY(%s::text[]) AND plan_date BETWEEN %s AND %s""",(keys,dates[0],dates[-1]))
        plans = {(r["restaurant_key"],r["plan_date"]):r["amount"] for r in cur.fetchall()}
        cur.execute("""SELECT p.id,r.hourly_rate,r.min_shift_minutes,r.max_shift_minutes,r.minimum_present
                       FROM positions p LEFT JOIN schedule_role_rules r ON r.position_id=p.id
                       WHERE NOT COALESCE(p.is_archived,FALSE) AND lower(btrim(p.name)) <> 'тайный гость'""")
        roles = [dict(r) for r in cur.fetchall()]
        rates = {r["id"]:r["hourly_rate"] for r in roles}
        rules = {r["id"]:{k:r[k] for k in ("min_shift_minutes","max_shift_minutes","minimum_present")}
                 for r in roles if r["minimum_present"] is not None}
        cur.execute("""SELECT u.restaurant_key,u.user_id,p.id AS role_id
                       FROM users u JOIN positions p ON lower(btrim(p.name))=lower(btrim(u.position))
                       WHERE u.restaurant_key=ANY(%s::text[]) AND NOT COALESCE(u.is_fired,FALSE)
                         AND NOT COALESCE(p.is_archived,FALSE) AND lower(btrim(p.name)) <> 'тайный гость'
                         AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)""",(keys,))
        allowed = {(r["restaurant_key"],r["user_id"],r["role_id"]) for r in cur.fetchall()}
        cross = store.cross_assignments_enabled()
        staff = store.assignment_staff(cur,actor_id,privileged) if cross else {}
        assignment_role_ids = store.assignment_roles(cur,rates) if cross else set()
        def visible_at(key, s):
            if "assignment_home" in s:
                return store.assignment_visible(s,staff,assignment_role_ids)
            return (key,s["employee_id"],s["role_id"]) in allowed
        cur.execute("""SELECT restaurant_key,work_date,revision,shifts FROM schedule_days
                       WHERE restaurant_key=ANY(%s::text[]) AND work_date BETWEEN %s AND %s""",(keys,dates[0],dates[-1]))
        stored = {(r["restaurant_key"],r["work_date"]):r for r in cur.fetchall()}
        result = []
        for rest in rests:
            key = rest["key"]
            days, warnings, day_states = [], [], []
            saved_count = 0
            for day in dates:
                row = stored.get((key,day))
                if row:
                    saved_count += 1
                shifts = row["shifts"] if row else []
                period, calculation_period, hours_source, hours_conflict = reviewed_hours(
                    rest["directory_hours"], hours.get((key,day.weekday())), shifts, allow_directory=day >= today, weekday=day.weekday())
                if hours_conflict:
                    warnings.append({"code":"directory_hours_conflict","date":day.isoformat()})
                visible = all(visible_at(key,s) for s in shifts)
                if not period and hours_source != "directory_closed":
                    warnings.append({"code":"missing_working_hours","date":day.isoformat()})
                if not visible:
                    warnings.append({"code":"unavailable_schedule_data","date":day.isoformat()})
                if calculation_period and visible:
                    days.append({"date":day,"open":calculation_period[0],"close":calculation_period[1],
                                 "shift_bounds":shift_bounds(calculation_period, hours_source),
                                 "plan":plans.get((key,day)),"shifts":shifts})
                day_states.append({"date":day,"saved":bool(row)})
            summary = None
            if len(days)==7:
                try:
                    summary = summarize_week(monday,days,rest["fot_percent"],rates,rules)
                except ValueError:
                    warnings.append({"code":"schedule_configuration_conflict"})
            if summary:
                warnings.extend({k:v for k,v in w.items() if k!="employee_id"} for w in summary["warnings"])
            # Financial result is provisional until the entire week has been saved.
            for state in day_states:
                state["has_warnings"] = any(w.get("date")==state["date"].isoformat() for w in warnings)
            status = ("not_created" if saved_count==0 else "needs_attention" if warnings
                      else "ready" if saved_count==7 else "in_progress")
            result.append({"key":key,"name":rest["name"],"saved_days":saved_count,"status":status,
                           "days":day_states,"warnings":warnings,"warning_count":len(warnings),
                           "fot":{"budget":summary["budget"],"scheduled_cost":summary["scheduled_cost"],
                                  "difference":summary["difference"],"scheduled_percent":summary["scheduled_percent"],
                                  "complete":saved_count==7} if summary else None})
        return {"can_edit":True,"restaurants":result}
