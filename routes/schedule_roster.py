"""Private, read-only view of published teams for approved scheduling supervisors."""
import os
from datetime import timedelta

from psycopg2.extras import RealDictCursor

from config import SESSION_TTL_DAYS
from db import get_conn
from routes.mobile_week import _norm, _today
from utils.portal_policy import Role
from utils.schedule_access import publication_start, schedule_role

API_PATH = "/api/portal/employee/mobile/team-schedule"
_ROLES = {Role.TERRITORY, Role.HR, Role.PROJECT, Role.OWNER}
_ACTIVE = """lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
             AND lower(btrim(r.key)) NOT IN ('','office','офис')
             AND lower(btrim(r.name)) NOT IN ('','office','офис')"""


def enabled():
    return os.getenv("WOKKER_SCHEDULE_SUPERVISOR_ROSTER") == "1" and publication_start() is not None


def candidate(account):
    return bool(enabled() and account and _norm(account.get("position")) not in
                {"тайный гость", "специалист по стандартам"} and schedule_role(account) in _ROLES)


def _actor(cur, uid, session_key):
    cur.execute("""SELECT u.user_id,u.position,u.is_fired,u.is_super_admin FROM users u
                   JOIN web_sessions s ON s.user_id=u.user_id
                   WHERE u.user_id=%s AND s.token=%s
                     AND s.last_used_at>NOW()-%s*INTERVAL '1 day'
                     AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                   FOR SHARE OF u,s""",(uid,session_key,SESSION_TTL_DAYS))
    return cur.fetchone()


def restaurants(account, session_key):
    if not candidate(account) or not session_key:
        return None
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        actor = _actor(cur, account["user_id"], session_key)
        if not candidate(actor):
            return None
        network = schedule_role(actor) != Role.TERRITORY
        cur.execute(f"""SELECT r.key,r.name FROM restaurants r
                        WHERE {_ACTIVE} AND (%s OR r.territory_manager_id=%s)
                        ORDER BY r.sort,r.name,r.key""",(network,actor["user_id"]))
        return [{"key":row["key"],"name":row["name"]} for row in cur.fetchall()
                if _norm(row["key"]) not in ("","office","офис") and
                   _norm(row["name"]) not in ("","office","офис")]


def _projection(restaurant, monday, today, rows, *, pilot_user_id=None):
    days = {}
    raw_today_matches = 0
    pilot_indexes = []
    for row in rows:
        day = row["work_date"]
        projected = days.setdefault(day, [])
        if pilot_user_id is not None and day == today and row.get("planned_user_id") == pilot_user_id:
            raw_today_matches += 1
        # A previously valid assignment may no longer correspond to the same
        # active employee/position. Do not retain or infer an old identity.
        if (not row["full_name"] or _norm(row["position"]) != _norm(row["role_title"])
                or _norm(row["position"]) in ("", "тайный гость", "специалист по стандартам")):
            continue
        a,b = row["begin_at"],row["end_at"]
        if type(a) is int and type(b) is int and 0 <= a < b <= 1440:
            if pilot_user_id is not None and day == today and row.get("worker_id") == pilot_user_id:
                pilot_indexes.append(len(projected))
            projected.append({"employee":row["full_name"],"position":row["role_title"],"start":a,"end":b})
    result = {"restaurant":restaurant,"today":today.isoformat(),
              "days":[{"date":day.isoformat(),"shifts":days.get(day)}
                      for day in (monday+timedelta(days=i) for i in range(7))]}
    if pilot_user_id is None:
        return result
    # A missing/draft plan or an ambiguous/stale planned row cannot justify
    # the outside-plan label, even if an official attendance is available.
    indexes = pilot_indexes if today in days and raw_today_matches == len(pilot_indexes) <= 1 else None
    return result, indexes


def week(account, session_key, key, which):
    return _read_week(account, session_key, key, which)


def pilot_week(account, session_key, key, who):
    """Internal, same locked scope; return private approved mapping separately."""
    if type(who) is not int or who < 1:
        return None
    return _read_week(account, session_key, key, "current", pilot_user_id=who)


def _read_week(account, session_key, key, which, *, pilot_user_id=None):
    if (not candidate(account) or not session_key or which not in ("current","next")
            or not isinstance(key,str) or not 1<=len(key)<=200):
        return None
    today = _today()
    monday = today-timedelta(days=today.weekday())+timedelta(weeks=int(which=="next"))
    start = publication_start()
    if start is None:
        return None
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        actor = _actor(cur, account["user_id"], session_key)
        if not candidate(actor):
            return None
        network = schedule_role(actor) != Role.TERRITORY
        cur.execute(f"""SELECT r.key,r.name FROM restaurants r
                        WHERE r.key=%s AND {_ACTIVE} AND (%s OR r.territory_manager_id=%s)
                        FOR SHARE OF r""",(key,network,actor["user_id"]))
        restaurant = cur.fetchone()
        if (restaurant is None or _norm(restaurant["key"]) in ("","office","офис")
                or _norm(restaurant["name"]) in ("","office","офис")):
            return None
        employee = None
        if pilot_user_id is not None:
            cur.execute("""SELECT u.user_id,u.full_name,u.position FROM users u
                           WHERE u.user_id=%s AND u.restaurant_key=%s
                             AND NOT COALESCE(u.is_fired,FALSE)
                             AND NOT COALESCE(u.office_employee,FALSE)
                             AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                           FOR SHARE OF u""", (pilot_user_id, key))
            employee = cur.fetchone()
            if (not employee or not employee["full_name"] or _norm(employee["position"])
                    in ("", "тайный гость", "специалист по стандартам")):
                return None
        cur.execute("""WITH latest AS (
                          SELECT DISTINCT ON (work_date) work_date,shifts
                          FROM schedule_day_publications
                          WHERE restaurant_key=%s AND work_date BETWEEN %s AND %s
                          ORDER BY work_date,revision DESC
                       )
                       SELECT l.work_date,s.item->'start' AS begin_at,s.item->'end' AS end_at,
                              worker.full_name,worker.position,worker.role_title,
                              s.item->'employee_id' AS planned_user_id, worker.user_id AS worker_id
                       FROM latest l LEFT JOIN LATERAL jsonb_array_elements(l.shifts) s(item) ON TRUE
                       LEFT JOIN LATERAL (
                         SELECT u.user_id,u.full_name,u.position,p.name AS role_title
                         FROM users u JOIN positions p ON s.item->'role_id'=to_jsonb(p.id)
                         WHERE s.item->'employee_id'=to_jsonb(u.user_id) AND u.restaurant_key=%s
                           AND NOT COALESCE(u.is_fired,FALSE) AND NOT COALESCE(u.office_employee,FALSE)
                           AND NOT COALESCE(p.is_archived,FALSE)
                           AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                         FOR SHARE OF u,p
                       ) worker ON TRUE
                       ORDER BY l.work_date,begin_at,worker.full_name,worker.role_title""",
                    (key,max(monday,start),monday+timedelta(days=6),key))
        result = _projection(restaurant["name"],monday,today,cur.fetchall(), pilot_user_id=pilot_user_id)
        if pilot_user_id is None:
            return result
        payload, indexes = result
        return payload, indexes, employee
