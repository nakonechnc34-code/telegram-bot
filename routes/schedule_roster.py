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


def native_enabled():
    return os.getenv("WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED") == "1" and publication_start() is not None


def candidate(account, *, native=False):
    return bool((native_enabled() if native else enabled()) and account and _norm(account.get("position")) not in
                {"тайный гость", "специалист по стандартам"} and schedule_role(account) in _ROLES)


def _actor(cur, uid, session_key):
    cur.execute("""SELECT u.user_id,u.position,u.is_fired,u.is_super_admin,u.login FROM users u
                   JOIN web_sessions s ON s.user_id=u.user_id
                   WHERE u.user_id=%s AND s.token=%s
                     AND s.last_used_at>NOW()-%s*INTERVAL '1 day'
                     AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                   FOR SHARE OF u,s""",(uid,session_key,SESSION_TTL_DAYS))
    return cur.fetchone()


def native_session_account(session_key):
    """Authenticated native key only; read without refreshing session activity."""
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT u.user_id,u.login,u.position,u.is_fired,u.is_super_admin
                       FROM web_sessions s JOIN users u ON u.user_id=s.user_id
                       WHERE s.token=%s AND s.last_used_at>NOW()-%s*INTERVAL '1 day'
                         AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)""",
                    (session_key, SESSION_TTL_DAYS))
        return cur.fetchone()


def _same_supplied_acl(actor, account, native):
    # Native login allowlisting was checked on the supplied account. Bind it
    # to the actual locked row, so a concurrent reassignment cannot reuse it.
    return candidate(actor, native=native) and (not native or actor["login"] == account.get("login"))


def restaurants(account, session_key, *, native=False):
    if not candidate(account, native=native) or not session_key:
        return None
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        actor = _actor(cur, account["user_id"], session_key)
        if not _same_supplied_acl(actor, account, native):
            return None
        network = schedule_role(actor) != Role.TERRITORY
        cur.execute(f"""SELECT r.key,r.name FROM restaurants r
                        WHERE {_ACTIVE} AND (%s OR r.territory_manager_id=%s)
                        ORDER BY r.sort,r.name,r.key""",(network,actor["user_id"]))
        return [{"key":row["key"],"name":row["name"]} for row in cur.fetchall()
                if _norm(row["key"]) not in ("","office","офис") and
                   _norm(row["name"]) not in ("","office","офис")]


def _projection(restaurant, monday, today, rows):
    days = {}
    for row in rows:
        day = row["work_date"]
        projected = days.setdefault(day, [])
        # A previously valid assignment may no longer correspond to the same
        # active employee/position. Do not retain or infer an old identity.
        if (not row["full_name"] or _norm(row["position"]) != _norm(row["role_title"])
                or _norm(row["position"]) in ("", "тайный гость", "специалист по стандартам")):
            continue
        a,b = row["begin_at"],row["end_at"]
        if type(a) is int and type(b) is int and 0 <= a < b <= 1440:
            projected.append({"employee":row["full_name"],"position":row["role_title"],"start":a,"end":b})
    return {"restaurant":restaurant,"today":today.isoformat(),
            "days":[{"date":day.isoformat(),"shifts":days.get(day)}
                    for day in (monday+timedelta(days=i) for i in range(7))]}


def week(account, session_key, key, which, *, native=False):
    if (not candidate(account, native=native) or not session_key or which not in ("current","next")
            or not isinstance(key,str) or not 1<=len(key)<=200):
        return None
    today = _today()
    monday = today-timedelta(days=today.weekday())+timedelta(weeks=int(which=="next"))
    start = publication_start()
    if start is None:
        return None
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        actor = _actor(cur, account["user_id"], session_key)
        if not _same_supplied_acl(actor, account, native):
            return None
        network = schedule_role(actor) != Role.TERRITORY
        cur.execute(f"""SELECT r.key,r.name FROM restaurants r
                        WHERE r.key=%s AND {_ACTIVE} AND (%s OR r.territory_manager_id=%s)
                        FOR SHARE OF r""",(key,network,actor["user_id"]))
        restaurant = cur.fetchone()
        if (restaurant is None or _norm(restaurant["key"]) in ("","office","офис")
                or _norm(restaurant["name"]) in ("","office","офис")):
            return None
        cur.execute("""WITH latest AS (
                          SELECT DISTINCT ON (work_date) work_date,shifts
                          FROM schedule_day_publications
                          WHERE restaurant_key=%s AND work_date BETWEEN %s AND %s
                          ORDER BY work_date,revision DESC
                       )
                       SELECT l.work_date,s.item->'start' AS begin_at,s.item->'end' AS end_at,
                              worker.full_name,worker.position,worker.role_title
                       FROM latest l LEFT JOIN LATERAL jsonb_array_elements(l.shifts) s(item) ON TRUE
                       LEFT JOIN LATERAL (
                         SELECT u.full_name,u.position,p.name AS role_title
                         FROM users u JOIN positions p ON s.item->'role_id'=to_jsonb(p.id)
                         WHERE s.item->'employee_id'=to_jsonb(u.user_id) AND u.restaurant_key=%s
                           AND NOT COALESCE(u.is_fired,FALSE) AND NOT COALESCE(u.office_employee,FALSE)
                           AND NOT COALESCE(p.is_archived,FALSE)
                           AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                         FOR SHARE OF u,p
                       ) worker ON TRUE
                       ORDER BY l.work_date,begin_at,worker.full_name,worker.role_title""",
                    (key,max(monday,start),monday+timedelta(days=6),key))
        return _projection(restaurant["name"],monday,today,cur.fetchall())
