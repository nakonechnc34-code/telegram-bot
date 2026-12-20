"""Private weekly schedule for the two mobile clients, never the planning editor."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiohttp import web
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor

from config import SESSION_TTL_DAYS
from db import _run, get_conn
from utils.schedule_access import publication_start

# Exact normalized titles, never fuzzy matches, user-supplied position IDs or grants.
_TITLES = frozenset({
    "холодный цех", "повар холодного цеха",
    "горячий цех", "повар горячего цеха",
    "управляющий смены", "управляющий сменой",
})


def _norm(name):
    return " ".join((name or "").casefold().split())


def candidate(account):
    return bool(publication_start() and account and not account.get("is_fired")
                and not account.get("is_super_admin") and not account.get("office_employee")
                and account.get("restaurant_key") and _norm(account.get("position")) in _TITLES)


def _today():
    return datetime.now(ZoneInfo("Europe/Moscow")).date()


def _locked_week_role(cur, account, session_key):
    uid, point = account["user_id"], account["restaurant_key"]
    cur.execute("""SELECT u.position,r.name,r.force_status FROM users u
                  JOIN restaurants r ON r.key=u.restaurant_key
                  JOIN web_sessions w ON w.user_id=u.user_id
                  WHERE u.user_id=%s AND w.token=%s
                    AND w.last_used_at > NOW() - %s * INTERVAL '1 day'
                    AND u.login=%s AND u.restaurant_key=%s
                    AND NOT u.is_fired AND NOT u.is_super_admin AND NOT u.office_employee
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                  FOR SHARE OF u, r, w""",
                (uid, session_key, SESSION_TTL_DAYS, account.get("login"), point))
    current = cur.fetchone()
    if (not current or _norm(current["position"]) != _norm(account["position"])
            or _norm(current["force_status"]) not in ("", "open")
            or {_norm(point), _norm(current["name"])} & {"", "office", "офис"}):
        return None
    # Python normalization also works on databases where lower() is ASCII-only.
    cur.execute("SELECT id,name FROM positions WHERE NOT is_archived ORDER BY id FOR SHARE")
    roles = [row["id"] for row in cur.fetchall() if _norm(row["name"]) == _norm(current["position"])]
    return (current, roles[0]) if len(roles) == 1 else None


def read_published_day_notice(cur, account, session_key, day, revision):
    """Return only the current personal assignment for a published day notice."""
    start = publication_start()
    if not start or not candidate(account) or not session_key:
        return None
    today = _today()
    monday = today - timedelta(days=today.weekday())
    if not max(start, today) <= day <= monday + timedelta(days=13):
        return None
    point, uid = account["restaurant_key"], account["user_id"]
    context = _locked_week_role(cur, account, session_key)
    if not context:
        return None
    _, role_id = context
    # The publisher locks this row before it inserts a revision. Take our
    # snapshot in a separate statement after obtaining the shared lock.
    cur.execute("""SELECT 1 FROM schedule_days
                   WHERE restaurant_key=%s AND work_date=%s FOR SHARE""", (point, day))
    if not cur.fetchone():
        return None
    cur.execute("""WITH latest AS (
                      SELECT revision, shifts FROM schedule_day_publications
                      WHERE restaurant_key=%s AND work_date=%s
                      ORDER BY revision DESC LIMIT 1
                   )
                   SELECT s.item->'start' AS begin_at, s.item->'end' AS end_at
                   FROM latest CROSS JOIN LATERAL jsonb_array_elements(shifts) AS s(item)
                   WHERE revision=%s AND s.item->'employee_id'=to_jsonb(%s::bigint)
                     AND s.item->'role_id'=to_jsonb(%s::integer)""",
                (point, day, revision, uid, role_id))
    shifts = []
    for row in cur.fetchall():
        begin, end = row["begin_at"], row["end_at"]
        if not (type(begin) is int and type(end) is int and 0 <= begin < end <= 1440):
            return None
        shifts.append([begin, end])
    return sorted(shifts)[:16] or None


def read_week(account, session_key, week):
    """Lock the live identity, assignment and session. No client identity selectors."""
    start = publication_start()
    if not start or not candidate(account) or not session_key or week not in ("current", "next"):
        return None
    today = _today()
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=int(week == "next"))
    uid, point = account["user_id"], account["restaurant_key"]
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        context = _locked_week_role(cur, account, session_key)
        if not context:
            return None
        current, role_id = context
        # Pick the last publication BEFORE matching the employee, so an empty
        # revision cancels the previous shift. Only project the employee's times.
        cur.execute("""WITH latest AS (
                          SELECT DISTINCT ON (work_date) work_date,shifts
                          FROM schedule_day_publications
                          WHERE restaurant_key=%s AND work_date BETWEEN %s AND %s
                          ORDER BY work_date,revision DESC
                       )
                       SELECT work_date, s.item->'start' AS begin_at, s.item->'end' AS end_at,
                              s.item IS NOT NULL AS assigned
                       FROM latest LEFT JOIN LATERAL jsonb_array_elements(shifts) AS s(item)
                         ON s.item->'employee_id'=to_jsonb(%s::bigint)
                         AND s.item->'role_id'=to_jsonb(%s::integer)
                       ORDER BY work_date,begin_at""",
                    (point, max(monday, start), monday + timedelta(days=6), uid, role_id))
        by_day = {}
        for row in cur.fetchall():
            shifts = by_day.setdefault(row["work_date"], [])
            if row["assigned"]:
                begin, end = row["begin_at"], row["end_at"]
                if not (type(begin) is int and type(end) is int and 0 <= begin < end <= 1440):
                    return None
                shifts.append([begin, end])
        days = [monday + timedelta(days=i) for i in range(7)]
        return {"restaurant": current["name"], "today": today.isoformat(),
                "days": [{"date": d.isoformat(), "shifts": by_day.get(d)} for d in days]}


async def serve(request, account, session_key):
    def reply(data, status):
        return web.json_response(data, status=status, headers={"Cache-Control": "no-store",
                                 "Referrer-Policy": "no-referrer"})
    if not account or not session_key:
        return reply({"error": "unauthorized"}, 401)
    if request.query_string or request.can_read_body:
        return reply({"error": "invalid_request"}, 400)
    if not publication_start():
        return reply({"error": "unavailable"}, 404)
    try:
        data = await _run(read_week, account, session_key, request.match_info["week"])
    except DatabaseError:
        return reply({"error": "unavailable"}, 503)
    return reply(data, 200) if data is not None else reply({"error": "forbidden"}, 403)
