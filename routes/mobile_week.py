"""Private weekly schedule for the two mobile clients, never the planning editor."""
from datetime import date, datetime, timedelta
import os
from zoneinfo import ZoneInfo

from aiohttp import web
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor

from config import SESSION_TTL_DAYS
from db import _run, get_conn
from utils.portal_policy import Role
from utils.schedule_access import publication_start, schedule_role
from utils.schedule_repository import cross_assignments_enabled

# Exact normalized titles, never fuzzy matches, user-supplied position IDs or grants.
_TITLES = frozenset({
    "холодный цех", "повар холодного цеха",
    "горячий цех", "повар горячего цеха",
    "управляющий смены", "управляющий сменой",
})


def _norm(name):
    return " ".join((name or "").casefold().split())


def broader_enabled():
    return os.getenv("WOKKER_SCHEDULE_PERSONAL_ALL_STAFF") == "1"


def _eligible_assignment(account):
    return bool(account and not account.get("is_fired") and not account.get("is_super_admin")
                and not account.get("office_employee") and isinstance(account.get("restaurant_key"), str)
                and _norm(account["restaurant_key"]) not in ("", "office", "офис"))


def expanded_candidate(account):
    if not broader_enabled() or not publication_start() or not _eligible_assignment(account):
        return False
    return (_norm(account.get("position")) not in ("", "тайный гость", "специалист по стандартам")
            and schedule_role(account) not in {Role.TERRITORY, Role.HR, Role.PROJECT, Role.OWNER, Role.GUEST})


def candidate(account):
    return bool(publication_start() and account and not account.get("is_fired")
                and not account.get("is_super_admin") and not account.get("office_employee")
                and account.get("restaurant_key") and _norm(account.get("position")) in _TITLES)


def personal_candidate(account):
    return candidate(account) or expanded_candidate(account)


def _active_point(cur, account, session_key):
    cur.execute("""SELECT u.position,r.name,r.force_status FROM users u
                  JOIN restaurants r ON r.key=u.restaurant_key
                  JOIN web_sessions w ON w.user_id=u.user_id
                  WHERE u.user_id=%s AND w.token=%s
                    AND w.last_used_at > NOW() - %s * INTERVAL '1 day'
                    AND u.login=%s AND u.restaurant_key=%s
                    AND NOT u.is_fired AND NOT u.is_super_admin AND NOT u.office_employee
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                  FOR SHARE OF u, r, w""",
                (account["user_id"], session_key, SESSION_TTL_DAYS, account.get("login"), account["restaurant_key"]))
    current = cur.fetchone()
    if (not current or _norm(current["position"]) != _norm(account["position"])
            or _norm(current["force_status"]) not in ("", "open")
            or {_norm(account["restaurant_key"]), _norm(current["name"])} & {"", "office", "офис"}):
        return None
    return current


def _unique_role(cur, position):
    # Python normalization also works on databases where lower() is ASCII-only.
    cur.execute("SELECT id,name FROM positions WHERE NOT is_archived ORDER BY id FOR SHARE")
    roles = [row["id"] for row in cur.fetchall() if _norm(row["name"]) == _norm(position)]
    return roles[0] if len(roles) == 1 else None


async def advertised(account, session_key, *, legacy_possible):
    # Preserve the already deployed three-role capability as long as its
    # established portal/native home gate remains present. Only expanded
    # visibility incurs the extra assignment and position read.
    if legacy_possible and candidate(account):
        return True
    if not expanded_candidate(account) or not session_key:
        return False

    def valid():
        with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
            current = _active_point(cur, account, session_key)
            return current is not None and _unique_role(cur, current["position"]) is not None

    try:
        return await _run(valid)
    except DatabaseError:
        return False


def _today():
    return datetime.now(ZoneInfo("Europe/Moscow")).date()


def _notice_role(cur, account, session_key, day):
    start = publication_start()
    if not start or not candidate(account) or not session_key:
        return None
    today = _today()
    monday = today - timedelta(days=today.weekday())
    if not max(start, today) <= day <= monday + timedelta(days=13):
        return None
    point = account["restaurant_key"]
    current = _active_point(cur, account, session_key)
    if current is None:
        return None
    role_id = _unique_role(cur, current["position"])
    if role_id is None:
        return None
    # The publisher locks this row before it inserts a revision. Take our
    # snapshot in a separate statement after obtaining the shared lock.
    cur.execute("""SELECT 1 FROM schedule_days
                   WHERE restaurant_key=%s AND work_date=%s FOR SHARE""", (point, day))
    if not cur.fetchone():
        return None
    return role_id


def read_confirmed_cancellation(cur, account, session_key, day, revision):
    """Only after unified live() verified the delivered target and its consent.

    A gap between published revisions may contain drafts. Recheck the
    immediate published predecessor and every publication since removal.
    """
    role_id = _notice_role(cur, account, session_key, day)
    if role_id is None:
        return False
    cur.execute("""WITH publications AS (
                     SELECT revision,shifts FROM schedule_day_publications
                     WHERE restaurant_key=%s AND work_date=%s
                   ), prior AS (
                     SELECT shifts FROM publications WHERE revision<%s ORDER BY revision DESC LIMIT 1
                   )
                   SELECT 1 WHERE EXISTS (SELECT FROM publications WHERE revision=%s)
                     AND EXISTS (SELECT FROM prior, jsonb_array_elements(shifts) x
                         WHERE x->'employee_id'=to_jsonb(%s::bigint) AND x->'role_id'=to_jsonb(%s::int))
                     AND NOT EXISTS (SELECT FROM publications p, jsonb_array_elements(p.shifts) x
                         WHERE p.revision>=%s AND x->'employee_id'=to_jsonb(%s::bigint))""",
                (account["restaurant_key"], day, revision, revision, account["user_id"], role_id,
                 revision, account["user_id"]))
    return cur.fetchone() is not None


def read_published_day_notice(cur, account, session_key, day, revision):
    """Return only the current personal assignment for a published day notice."""
    role_id = _notice_role(cur, account, session_key, day)
    if role_id is None:
        return None
    point, uid = account["restaurant_key"], account["user_id"]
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


# Staged V7 notification projection. It is intentionally not wired to dispatch
# or to a public API: only a later, separately tested capability-aware delivery
# engine may call this reader after proving the target and its consent.
V7_NOTICE_CAPABILITY = "personal_schedule_point_v7"


def read_v7_notice_projection(cur, account, session_key, day, destination, revision,
                              *, capability, cancelled_from=None):
    """Project one authenticated point event, never infer an entire day is empty.

    destination/revision/cancelled_from must come from the verified delivery
    record, not from client fields. A capability is compatibility only, not ACL.
    Legacy v16/v18 never call this reader.
    """
    if (os.getenv("WOKKER_NOTIFICATION_V7_POINT_PROJECTION") != "1"
            or capability != V7_NOTICE_CAPABILITY or not cross_assignments_enabled()
            or not personal_candidate(account) or not session_key
            or type(day) is not date or not isinstance(destination, str) or not destination.strip()
            or type(revision) is not int or not 1 <= revision < 2**31
            or (cancelled_from is not None and
                (type(cancelled_from) is not int or not 1 <= cancelled_from < revision))):
        return None
    today = _today()
    monday = today - timedelta(days=today.weekday())
    if not max(publication_start(), today) <= day <= monday + timedelta(days=13):
        return None
    current = _active_point(cur, account, session_key)
    if current is None:
        return None
    home_role = _unique_role(cur, current["position"])
    if home_role is None:
        return None
    cur.execute("""SELECT name, force_status FROM restaurants WHERE key=%s FOR SHARE""",
                (destination,))
    point = cur.fetchone()
    if (not point or _norm(point["force_status"]) not in ("", "open")
            or {_norm(destination), _norm(point["name"])} & {"", "office", "офис"}):
        return None
    cur.execute("""SELECT 1 FROM schedule_days
                   WHERE restaurant_key=%s AND work_date=%s FOR SHARE""", (destination, day))
    if not cur.fetchone():
        return None
    cur.execute("""SELECT id,name FROM positions WHERE NOT is_archived ORDER BY id FOR SHARE""")
    roles = {row["id"]: row["name"] for row in cur.fetchall()}
    cur.execute("""SELECT revision,shifts FROM schedule_day_publications
                   WHERE restaurant_key=%s AND work_date=%s AND revision >= %s
                   ORDER BY revision DESC FOR SHARE""",
                (destination, day, cancelled_from if cancelled_from is not None else revision))
    publications = cur.fetchall()
    if not publications:
        return None

    def own(rows):
        if not isinstance(rows, list):
            return None
        shifts = []
        for item in rows:
            if not isinstance(item, dict):
                return None
            if type(item.get("employee_id")) is not int or item["employee_id"] != account["user_id"]:
                continue
            role_id, begin, end = item.get("role_id"), item.get("start"), item.get("end")
            position = roles.get(role_id) if type(role_id) is int else None
            if (_norm(position) in ("", "тайный гость", "специалист по стандартам")
                    or not (type(begin) is int and type(end) is int and 0 <= begin < end <= 1440)
                    or ("assignment_home" in item and item["assignment_home"] != account["restaurant_key"])
                    or ("assignment_home" not in item and
                        (destination != account["restaurant_key"] or role_id != home_role))):
                return None
            shifts.append({"restaurant": point["name"], "position": position,
                           "start": begin, "end": end})
        return sorted(shifts, key=lambda x: (x["start"], x["end"], x["position"]))

    if cancelled_from is None:
        if publications[0]["revision"] != revision:
            return None
        shifts = own(publications[0]["shifts"])
        if not shifts or len(shifts)>16:
            return None
        cancelled = False
    else:
        by_revision = {row["revision"]: row["shifts"] for row in publications}
        if revision not in by_revision or cancelled_from not in by_revision:
            return None
        previous = max((value for value in by_revision if value < revision), default=None)
        if previous != cancelled_from:
            return None
        shifts = own(by_revision[cancelled_from])
        if not shifts or len(shifts)>16:
            return None
        # A later reappearance invalidates the historical cancellation even if
        # removed again. Unknown/invalid data also fails closed.
        for value, rows in by_revision.items():
            if value >= revision and own(rows) != []:
                return None
        cancelled = True
    return {"target": "personal_schedule", "capability": V7_NOTICE_CAPABILITY,
            "day": day.isoformat(), "week": "next" if day >= monday + timedelta(days=7) else "current",
            "restaurant": point["name"], "cancelled_at_point": cancelled, "point_shifts": shifts}


def read_week(account, session_key, week, include_position=False):
    """Lock the live identity, assignment and session. No client identity selectors."""
    start = publication_start()
    if not start or not personal_candidate(account) or not session_key or week not in ("current", "next"):
        return None
    today = _today()
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=int(week == "next"))
    uid, point = account["user_id"], account["restaurant_key"]
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        current = _active_point(cur, account, session_key)
        if current is None:
            return None
        role = _unique_role(cur, current["position"])
        if role is None:
            return None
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
                         AND NOT (s.item ? 'assignment_home')
                       ORDER BY work_date,begin_at""",
                    (point, max(monday, start), monday + timedelta(days=6), uid, role))
        by_day = {}
        for row in cur.fetchall():
            shifts = by_day.setdefault(row["work_date"], [])
            if row["assigned"]:
                begin, end = row["begin_at"], row["end_at"]
                if not (type(begin) is int and type(end) is int and 0 <= begin < end <= 1440):
                    return None
                shifts.append([begin, end])
        assigned = {}
        if cross_assignments_enabled():
            cur.execute("""WITH latest AS (
                              SELECT DISTINCT ON (p.restaurant_key,p.work_date)
                                  p.work_date,p.shifts,r.name AS restaurant
                              FROM schedule_day_publications p
                              JOIN restaurants r ON r.key=p.restaurant_key
                              WHERE p.work_date BETWEEN %s AND %s
                                AND lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
                                AND lower(btrim(r.key)) NOT IN ('','office','офис')
                                AND lower(btrim(r.name)) NOT IN ('','office','офис')
                              ORDER BY p.restaurant_key,p.work_date,p.revision DESC
                           )
                           SELECT l.work_date,l.restaurant,p.name AS position,
                                  s.item->'start' AS begin_at,s.item->'end' AS end_at
                           FROM latest l CROSS JOIN LATERAL jsonb_array_elements(l.shifts) s(item)
                           JOIN positions p ON s.item->'role_id'=to_jsonb(p.id)
                           WHERE s.item->'employee_id'=to_jsonb(%s::bigint)
                             AND s.item->>'assignment_home'=%s AND NOT p.is_archived
                           ORDER BY l.work_date,begin_at,l.restaurant,p.name""",
                        (max(monday,start),monday+timedelta(days=6),uid,point))
            for row in cur.fetchall():
                begin, end = row["begin_at"], row["end_at"]
                if (_norm(row["position"]) in ("", "тайный гость", "специалист по стандартам")
                        or not (type(begin) is int and type(end) is int and 0 <= begin < end <= 1440)):
                    continue
                assigned.setdefault(row["work_date"], []).append(
                    {"restaurant":row["restaurant"],"position":row["position"],"start":begin,"end":end})
        days = [monday + timedelta(days=i) for i in range(7)]
        return {"restaurant": current["name"], "today": today.isoformat(),
                **({"position": current["position"]} if include_position else {}),
                # Old binaries keep their legacy home-only view; they never
                # label a shift at a new destination as a shift at home.
                "days": [{"date": d.isoformat(), "shifts": by_day.get(d),
                          **({"assignments":assigned[d]} if d in assigned else {})} for d in days]}


def next_published_shift(cur, account, now):
    """Desktop workdesk preview in the expanded mode; never fall back to drafts."""
    start = publication_start()
    if not start or not personal_candidate(account):
        return None
    role = _unique_role(cur, account["position"])
    if role is None:
        return None
    today = now.date()
    minute = now.hour * 60 + now.minute
    cur.execute("""WITH latest AS (
                      SELECT DISTINCT ON (p.restaurant_key,p.work_date)
                             p.restaurant_key,p.work_date,p.shifts,r.name AS restaurant
                      FROM schedule_day_publications p JOIN restaurants r ON r.key=p.restaurant_key
                      WHERE (%s OR p.restaurant_key=%s) AND p.work_date BETWEEN %s AND %s
                        AND lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
                        AND lower(btrim(r.key)) NOT IN ('','office','офис')
                        AND lower(btrim(r.name)) NOT IN ('','office','офис')
                        AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=%s)
                      ORDER BY p.restaurant_key,p.work_date,p.revision DESC
                   ), mine AS (
                      SELECT d.work_date,d.restaurant,
                             CASE WHEN jsonb_typeof(s.item->'start')='number'
                                       AND s.item->>'start' ~ '^[0-9]{1,4}$'
                                  THEN (s.item->>'start')::int END AS start,
                             CASE WHEN jsonb_typeof(s.item->'end')='number'
                                       AND s.item->>'end' ~ '^[0-9]{1,4}$'
                                  THEN (s.item->>'end')::int END AS stop
                      FROM latest d CROSS JOIN LATERAL jsonb_array_elements(d.shifts) s(item)
                      WHERE s.item->'employee_id'=to_jsonb(%s::bigint) AND (
                          (NOT (s.item ? 'assignment_home') AND d.restaurant_key=%s
                           AND s.item->'role_id'=to_jsonb(%s::integer)) OR
                          (%s AND s.item->>'assignment_home'=%s AND EXISTS (
                              SELECT 1 FROM positions p WHERE s.item->'role_id'=to_jsonb(p.id)
                                  AND NOT p.is_archived
                                  AND lower(btrim(p.name)) NOT IN ('','тайный гость','специалист по стандартам')
                          ))
                      )
                   )
                   SELECT work_date,restaurant,start,stop FROM mine
                   WHERE start>=0 AND start<stop AND stop<=1440 AND (work_date>%s OR start>=%s)
                   ORDER BY work_date,start LIMIT 1""",
                (cross_assignments_enabled(),account["restaurant_key"],max(today,start),today+timedelta(days=31),
                 account["user_id"],account["user_id"],account["restaurant_key"],role,
                 cross_assignments_enabled(),account["restaurant_key"],today,minute))
    result = cur.fetchone()
    return result if result and _norm(result["restaurant"]) not in ("", "office", "офис") else None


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
        # Add the locked home position only for mobile clients; the desktop
        # response contract remains unchanged, and older mobile binaries
        # ignore the additive metadata without relabelling external shifts.
        mobile = request.path.startswith(("/api/portal/mobile/personal-week/",
                                          "/api/wokker/native/v1/personal-week/"))
        data = await _run(read_week, account, session_key, request.match_info["week"], mobile)
    except DatabaseError:
        return reply({"error": "unavailable"}, 503)
    return reply(data, 200) if data is not None else reply({"error": "forbidden"}, 403)
