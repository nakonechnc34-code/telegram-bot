"""Private, read-only view of published teams for approved scheduling supervisors."""
import hashlib
import hmac
import json
import os
from datetime import date, datetime, timedelta, timezone

from psycopg2.extras import RealDictCursor

from config import SESSION_TTL_DAYS
from db import get_conn
from routes.mobile_week import _norm, _today
from utils.portal_policy import Role
from utils.schedule_access import publication_start, schedule_role
from utils.schedule_repository import cross_assignments_enabled

_DETACHED_ROLE = object()  # Internal placement, never a public ID or a shift index.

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
    cur.execute("""SELECT u.user_id,u.position,u.is_fired,u.is_super_admin,u.login,u.restaurant_key FROM users u
                   JOIN web_sessions s ON s.user_id=u.user_id
                   WHERE u.user_id=%s AND s.token=%s
                     AND s.last_used_at>NOW()-%s*INTERVAL '1 day'
                     AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                   FOR SHARE OF u,s""",(uid,session_key,SESSION_TTL_DAYS))
    return cur.fetchone()


def _private_actor(cur, actor, *, require_superadmin=False):
    if not candidate(actor) or actor["is_fired"]:
        return False
    if actor["is_super_admin"] is True:
        return True
    expected = os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NAK85_USER_ID", "")
    if require_superadmin or expected != str(actor["user_id"]):
        return False
    cur.execute("""SELECT user_id FROM users WHERE lower(btrim(login))='nak85'
                   ORDER BY user_id LIMIT 2 FOR SHARE""")
    return [r["user_id"] for r in cur.fetchall()] == [actor["user_id"]]


def private_iiko_viewer(account, session_key, *, require_superadmin=False):
    """Reuse the active DB session and bind the pilot login to its verified ID."""
    if not candidate(account) or not session_key:
        return False
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        return _private_actor(cur, _actor(cur, account["user_id"], session_key),
                              require_superadmin=require_superadmin)


def native_session_account(session_key):
    """Native bearer session; do not extend its lifetime with a roster read."""
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT u.user_id,u.login,u.position,u.is_fired,u.is_super_admin
                       FROM web_sessions s JOIN users u ON u.user_id=s.user_id
                       WHERE s.token=%s AND s.last_used_at>NOW()-%s*INTERVAL '1 day'
                         AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)""",
                    (session_key, SESSION_TTL_DAYS))
        return cur.fetchone()


def _same_supplied_acl(actor, account, native):
    if not candidate(actor, native=native):
        return False
    # _actor holds the user row's share lock through this projection.
    return not native or bool(actor["login"] and actor["login"] == account.get("login"))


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


_WEEK_OFFSETS = {"previous":-1, "current":0, "next":1}


def roster_monday(today, which):
    return today-timedelta(days=today.weekday())+timedelta(weeks=_WEEK_OFFSETS[which])


def parse_attendance_date(raw, which):
    if type(raw) is not str or len(raw) != 10 or which not in ("previous","current"):
        raise ValueError("Invalid attendance date")
    target = date.fromisoformat(raw)
    today = _today()
    monday = roster_monday(today, which)
    if (target.isoformat() != raw or not monday <= target < monday + timedelta(days=7)
            or not 0 <= (today-target).days <= 7):
        raise ValueError("Invalid attendance date")
    return target


_MAPPING_MAX_SHIFTS = 200
_MAPPING_TOKEN = "mapping_plan"


def _mapping_context(actor, key, session_key, today):
    # The current network is the only supported source of verified association.
    # This gate adds no DB or upstream reads to the ordinary roster path.
    if (actor["is_super_admin"] is True and not actor["is_fired"]
            and os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED") == "1"):
        from routes.portal_session import _portal_secret

        secret = _portal_secret()
        if secret is not None and type(session_key) is str and session_key:
            return (key, session_key, secret, today)
    return None


def _mapping_token(context, day, identities):
    """Opaque per-session seal of the exact ordered visible plan generation.

    Internal publication revision and identities are never returned. Even two
    employees with identical display fields cannot be interchanged undetected.
    """
    if not context or not 1 <= len(identities) <= _MAPPING_MAX_SHIFTS:
        return None
    key, session_key, secret, today = context
    # Moscow day rollover invalidates the seal even if the selected historical
    # publication is unchanged. Current session validity is independently checked.
    value = json.dumps(["wokker:roster-mapping-plan:v1", session_key, key, today.isoformat(), day.isoformat(), identities],
                       ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("ascii")
    return hmac.new(secret, value, hashlib.sha256).hexdigest()


def _projection(restaurant, monday, today, rows, *, private_ids=(), fact_date=None, allow_no_plan=False, allow_split=False, allow_detached=False,
                mapping_context=None, mapping_rows=None):
    fact_date = today if fact_date is None else fact_date
    days, diagnostic_rows = {}, {}
    raw_today_matches = dict.fromkeys(private_ids, 0)
    indexes_by_user = {uid: [] for uid in private_ids}
    detached = set()
    for row in rows:
        day = row["work_date"]
        projected = days.setdefault(day, [])
        scheduled_uid = row.get("planned_user_id")
        if type(scheduled_uid) is int and day == fact_date and scheduled_uid in raw_today_matches:
            raw_today_matches[scheduled_uid] += 1
        # A previously valid assignment may no longer correspond to the same
        # active employee/position. Do not retain or infer an old identity.
        position, title = _norm(row["position"]), _norm(row["role_title"])
        a,b = row["begin_at"],row["end_at"]
        if (allow_detached and type(scheduled_uid) is int and scheduled_uid in indexes_by_user
                and day == fact_date and type(row.get("worker_id")) is int and row["worker_id"] == scheduled_uid
                and row.get("explicit_assignment") is False and row.get("assignment_same_home") is True
                and row["full_name"] and position != title
                and position not in ("", "тайный гость", "специалист по стандартам")
                and title not in ("", "тайный гость", "специалист по стандартам")
                and type(a) is int and type(b) is int and 0 <= a < b <= 1440):
            # Current same-home identity and work role are verified by the SQL join.
            # Only the obsolete implicit planned role cannot be trusted.
            detached.add(scheduled_uid)
        if (not row["full_name"]
                or (not row.get("explicit_assignment") and position != title)
                or position in ("", "тайный гость", "специалист по стандартам")
                or title in ("", "тайный гость", "специалист по стандартам")):
            continue
        if type(a) is int and type(b) is int and 0 <= a < b <= 1440:
            matched_uid = row.get("worker_id")
            if (day == fact_date and matched_uid in indexes_by_user
                    and (not row.get("explicit_assignment") or row.get("assignment_same_home") is True)):
                indexes_by_user[matched_uid].append(len(projected))
            shift = {"employee":row["full_name"],"position":row["role_title"],"start":a,"end":b}
            projected.append(shift)
            if mapping_context and 0 <= (today-day).days <= 7:
                collected = diagnostic_rows.setdefault(day, [])
                # Keep at most one overflow sentinel; do not seal unbounded rows.
                if len(collected) <= _MAPPING_MAX_SHIFTS:
                    collected.append((row.get("publication_revision"), scheduled_uid, matched_uid,
                                      row.get("explicit_assignment"), row.get("assignment_same_home"), row.get("position"), shift))
    result = {"restaurant":restaurant,"today":today.isoformat(),
              "days":[{"date":day.isoformat(),"shifts":days.get(day)}
                      for day in (monday+timedelta(days=i) for i in range(7))]}
    if mapping_context:
        for projected_day in result["days"]:
            day = date.fromisoformat(projected_day["date"])
            identities = diagnostic_rows.get(day, ())
            if len(identities) != len(projected_day["shifts"] or ()) or any(
                    type(item[0]) is not int or item[0]<1 or type(item[1]) is not int
                    or type(item[2]) is not int or item[1]!=item[2] for item in identities):
                continue
            token = _mapping_token(mapping_context, day, identities)
            if token is not None:
                projected_day[_MAPPING_TOKEN] = token
                if mapping_rows is not None:
                    mapping_rows[day] = tuple(item[2] for item in identities)
    if not private_ids:
        return result
    # Never associate an ambiguous or stale planned row with an actual event.
    # The network caller may elect to show facts alone for an unpublished day.
    def safe_indexes(uid, group):
        if uid in detached and raw_today_matches[uid] == 1 and not group:
            return _DETACHED_ROLE
        if (fact_date not in days and not allow_no_plan) or raw_today_matches[uid] != len(group):
            return None
        if len(group) <= 1:
            return group
        # The editor allows several non-overlapping shifts. Every source row must
        # project to this same active home employee; never guess one shift index.
        if not allow_split:
            return None
        rows = [days[fact_date][i] for i in group]
        return group if all(a["end"] <= b["start"] for a, b in zip(rows, rows[1:])) else None

    indexes = {uid: safe_indexes(uid, group) for uid, group in indexes_by_user.items()}
    return result, indexes


def week(account, session_key, key, which, *, native=False):
    if native and which not in ("current", "next"):
        return None
    return _read_week(account, session_key, key, which, native=native)


def compact_plan(account,session_key,key,*,entry=False):
    """Authenticated current-day published plan, no iiko map, cache or provider."""
    if (not candidate(account) or not session_key
            or not ((entry and key is None) or (isinstance(key,str) and 1<=len(key)<=200))):
        return None
    today=_today()
    start=publication_start()
    if start is None:
        return None
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("SET LOCAL statement_timeout = '500ms'")
        cur.execute("SET LOCAL lock_timeout = '100ms'")
        actor=_actor(cur,account["user_id"],session_key)
        if not _same_supplied_acl(actor,account,False) or actor["is_fired"]:
            return None
        choices=None
        if entry:
            cur.execute(f"""SELECT r.key,r.name FROM restaurants r
                            WHERE {_ACTIVE} AND (%s OR r.territory_manager_id=%s)
                            ORDER BY r.sort,r.name,r.key LIMIT 101 FOR SHARE OF r""",
                        (schedule_role(actor)!=Role.TERRITORY,actor["user_id"]))
            raw=cur.fetchall()
            if len(raw)>100:
                return {"entry_fallback":True}
            choices=[{"key":r["key"],"name":r["name"]} for r in raw
                     if _norm(r["key"]) not in ("","office","офис") and
                        _norm(r["name"]) not in ("","office","офис")]
            if not choices:
                return {"restaurants":[]}
            restaurant=next((r for r in choices if r["key"]==key),choices[0])
            key=restaurant["key"]
        else:
            restaurant=_read_restaurant(cur,key,schedule_role(actor)!=Role.TERRITORY,actor["user_id"])
        if restaurant is None:
            return None
        rows=_read_published_rows(cur,key,max(start,today),today)
        value=_projection(restaurant["name"],roster_monday(today,"current"),today,rows)
        if today!=_today() or not enabled() or start!=publication_start():
            return None
        selected=next(item for item in value["days"] if item["date"]==today.isoformat())
        result={"restaurant":restaurant["name"],"restaurant_key":key,"today":today.isoformat(),"day":selected}
        if choices is not None:
            result["restaurants"]=choices
        return result


def pilot_week(account, session_key, key, who):
    """Internal, same locked scope; return private approved mapping separately."""
    if type(who) is not int or who < 1:
        return None
    selected = network_week(account, session_key, key, (who,))
    if selected is None or who not in selected[1]:
        return None
    data, people = selected
    indexes, employee = people[who]
    return data, indexes, employee


def network_week(account, session_key, key, user_ids, which="current", fact_date=None, allow_no_plan=False):
    """Internal, scope-checked projection with private IDs kept out of response."""
    if (type(user_ids) is not tuple or not 1 <= len(user_ids) <= 100
            or any(type(uid) is not int or uid < 1 for uid in user_ids)
            or len(set(user_ids)) != len(user_ids)):
        return None
    return _read_week(account, session_key, key, which, private_ids=user_ids, fact_date=fact_date, allow_no_plan=allow_no_plan)


def _read_week(account, session_key, key, which, *, private_ids=(), fact_date=None, allow_no_plan=False, native=False):
    if native and (private_ids or fact_date is not None or allow_no_plan):
        return None
    if (not candidate(account, native=native) or not session_key or which not in _WEEK_OFFSETS
            or not isinstance(key,str) or not 1<=len(key)<=200):
        return None
    today = _today()
    monday = roster_monday(today, which)
    if fact_date is not None and (not monday <= fact_date < monday + timedelta(days=7)
                                  or not 0 <= (today-fact_date).days <= 7):
        return None
    start = publication_start()
    if start is None:
        return None
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        actor = _actor(cur, account["user_id"], session_key)
        if not _same_supplied_acl(actor, account, native):
            return None
        network = schedule_role(actor) != Role.TERRITORY
        restaurant = _read_restaurant(cur, key, network, actor["user_id"])
        if restaurant is None:
            return None
        employees = _read_workers(cur, key, private_ids)
        rows = _read_published_rows(cur, key, max(monday, start), monday+timedelta(days=6))
        result = _projection(restaurant["name"],monday,today,rows, private_ids=private_ids, fact_date=fact_date,
                             allow_no_plan=allow_no_plan, allow_split=allow_no_plan and actor["is_super_admin"] is True,
                             allow_detached=allow_no_plan and actor["is_super_admin"] is True,
                             mapping_context=None if native or not private_ids else _mapping_context(actor,key,session_key,today))
        if not private_ids:
            return result
        payload, indexes = result
        return payload, {uid:(indexes[uid],employee) for uid,employee in employees.items()}

def _read_restaurant(cur, key, network, actor_uid):
    cur.execute(f"""SELECT r.key,r.name FROM restaurants r
                    WHERE r.key=%s AND {_ACTIVE} AND (%s OR r.territory_manager_id=%s)
                    FOR SHARE OF r""",(key, network, actor_uid))
    restaurant = cur.fetchone()
    if (restaurant is None or _norm(restaurant["key"]) in ("","office","офис")
            or _norm(restaurant["name"]) in ("","office","офис")):
        return None
    return restaurant


def _read_workers(cur, key, private_ids):
    employees = {}
    if private_ids:
        cur.execute("""SELECT u.user_id,u.full_name,u.position FROM users u
                       WHERE u.user_id=ANY(%s) AND u.restaurant_key=%s
                         AND NOT COALESCE(u.is_fired,FALSE)
                         AND NOT COALESCE(u.office_employee,FALSE)
                         AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                       FOR SHARE OF u""", (list(private_ids), key))
        employees = {row["user_id"]:row for row in cur.fetchall() if row["full_name"] and
                     _norm(row["position"]) not in ("", "тайный гость", "специалист по стандартам")}
    return employees


def _read_published_rows(cur, key, first, last):
    cur.execute("""WITH latest AS (
                      SELECT DISTINCT ON (work_date) work_date,revision,shifts
                      FROM schedule_day_publications
                      WHERE restaurant_key=%s AND work_date BETWEEN %s AND %s
                      ORDER BY work_date,revision DESC
                   )
                   SELECT l.work_date,l.revision AS publication_revision,s.item->'start' AS begin_at,s.item->'end' AS end_at,
                          worker.full_name,worker.position,worker.role_title,
                          s.item->'employee_id' AS planned_user_id, worker.user_id AS worker_id,
                          worker.explicit_assignment,worker.assignment_same_home
                   FROM latest l LEFT JOIN LATERAL jsonb_array_elements(l.shifts) s(item) ON TRUE
                   LEFT JOIN LATERAL (
                     SELECT u.user_id,u.full_name,u.position,p.name AS role_title,
                            s.item ? 'assignment_home' AS explicit_assignment,
                            u.restaurant_key=%s AS assignment_same_home
                     FROM users u JOIN positions p ON s.item->'role_id'=to_jsonb(p.id)
                     JOIN restaurants home ON home.key=u.restaurant_key
                     WHERE s.item->'employee_id'=to_jsonb(u.user_id) AND (
                         (NOT (s.item ? 'assignment_home') AND u.restaurant_key=%s)
                         OR (%s AND s.item->>'assignment_home'=u.restaurant_key
                             AND lower(btrim(COALESCE(home.force_status,'open'))) IN ('','open')
                             AND lower(btrim(home.key)) NOT IN ('','office','офис')
                             AND lower(btrim(home.name)) NOT IN ('','office','офис')
                             AND NOT COALESCE(u.is_super_admin,FALSE))
                     )
                       AND NOT COALESCE(u.is_fired,FALSE) AND NOT COALESCE(u.office_employee,FALSE)
                       AND NOT COALESCE(p.is_archived,FALSE)
                       AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                     FOR SHARE OF u,p,home
                   ) worker ON TRUE
                   ORDER BY l.work_date,begin_at,worker.full_name,worker.role_title""",
                (key, first, last, key, key, cross_assignments_enabled()))
    return cur.fetchall()


def _service_now():
    return datetime.now(timezone.utc)


def service_eligible_ids(point):
    """Today-only service read for a current verified map point. Never an API."""
    from utils.iiko_roster_network import NetworkPoint, load_network_point

    if (type(point) is not NetworkPoint or not enabled()
            or os.getenv("WOKKER_IIKO_ROSTER_WARMUP_ENABLED") != "1"):
        return ()
    key = point.restaurant_key
    today = _today()
    start = publication_start()
    if (point.date != today or start is None
            or point != load_network_point(key, _service_now())):
        return ()
    private_ids = tuple(uid for uid, _ in point.employees)
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        restaurant = _read_restaurant(cur, key, True, 0)
        if restaurant is None:
            return ()
        employees = _read_workers(cur, key, private_ids)
        if not employees:
            return ()
        rows = _read_published_rows(cur, key, max(start, today), today) if start <= today else ()
        _, indexes = _projection(restaurant["name"], roster_monday(today, "current"), today,
                                 rows, private_ids=private_ids, allow_no_plan=True, allow_split=True, allow_detached=True)
        if (today != _today() or not enabled()
                or os.getenv("WOKKER_IIKO_ROSTER_WARMUP_ENABLED") != "1"
                or point != load_network_point(key, _service_now())):
            return ()
        return tuple(sorted(uid for uid in employees if indexes[uid] is not None))


def snapshot_day_view(account, session_key, key, day, point, now, *, read_snapshot, entry=None, private_only=False,
                      final=None, coverage_hint=False, native_week=None, link_context=False):
    """Bounded private projection for web today or an explicit native date."""
    from utils import iiko_roster_sync_store as store
    from utils.iiko_roster_network import NetworkPoint, load_network_point
    from utils.iiko_roster_pilot import _MOSCOW

    today = _today()
    if (not candidate(account) or not session_key or not ((entry is not None and key is None) or
            (isinstance(key,str) and 1<=len(key)<=200)) or type(day) is not date
            or today != now.astimezone(_MOSCOW).date()):
        return None
    if native_week is None:
        if day != today:
            return None
    else:
        # Native v16 only reads existing snapshots. The web refresh can publish via final.
        if (entry is not None or final is not None or not read_snapshot or not native_enabled()
                or native_week not in ("previous", "current") or not 0 <= (today - day).days <= 7
                or roster_monday(today, native_week) != roster_monday(day, "current")):
            return None
        private_only = True
    start=publication_start()
    if start is None:
        return None
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        # Keep the existing SELECT FOR SHARE session/identity rules. Do not mark
        # this transaction READ ONLY (PostgreSQL forbids the row locks in that mode).
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("SET LOCAL statement_timeout = '500ms'")
        cur.execute("SET LOCAL lock_timeout = '100ms'")
        actor=_actor(cur,account["user_id"],session_key)
        if not candidate(actor) or actor["is_fired"] or (private_only and actor["is_super_admin"] is not True):
            return None
        if native_week is not None and not _same_supplied_acl(actor, account, native=True):
            return None
        choices=None
        if entry is not None:
            # One current authorized directory, same transaction/locks as the day.
            cur.execute(f"""SELECT r.key,r.name FROM restaurants r
                            WHERE {_ACTIVE} AND (%s OR r.territory_manager_id=%s)
                            ORDER BY r.sort,r.name,r.key LIMIT 101 FOR SHARE OF r""",
                        (schedule_role(actor)!=Role.TERRITORY,actor["user_id"]))
            raw=cur.fetchall()
            if len(raw)>100:
                # The original restaurant selector remains available for a larger deployment.
                return ({"entry_fallback":True},False,None,{},None,None)
            choices=[{"key":r["key"],"name":r["name"]} for r in raw
                     if _norm(r["key"]) not in ("","office","офис") and
                        _norm(r["name"]) not in ("","office","офис")]
            if not choices:
                return ({"restaurants":[]},False,None,{},None,None)
            restaurant=next((r for r in choices if r["key"]==key),choices[0])
            key=restaurant["key"]
            point=load_network_point(key,now) if entry and actor["is_super_admin"] is True else None
        else:
            restaurant=_read_restaurant(cur,key,schedule_role(actor)!=Role.TERRITORY,actor["user_id"])
        if restaurant is None:
            return None
        viewer=_private_actor(cur,actor,require_superadmin=private_only)
        if private_only and not viewer:return None
        mapped=(viewer and actor["is_super_admin"] is True and type(point) is NetworkPoint
                and point.date==day and point.restaurant_key==key and point.valid_through is not None)
        base_point=point
        link=None
        if native_week is None and mapped and account.get("is_super_admin") is True:
            from utils import iiko_roster_link_read as reviewed
            if reviewed.enabled():
                link=reviewed.resolve_selected(cur,account=account,actor=actor,session_key=session_key,point=point,now=now)
                if link.status=="unavailable":
                    # Never serve a previous base-only zero/positive for unknown coverage.
                    mapped=False
                elif link.status=="extended":
                    point=link.point
        private_ids=tuple(uid for uid,_ in point.employees) if mapped else ()
        employees=_read_workers(cur,key,private_ids)
        rows=_read_published_rows(cur,key,max(start,day),day)
        value=_projection(restaurant["name"],roster_monday(day,"current"),today,rows,
                          private_ids=private_ids,fact_date=day,allow_no_plan=True,
                          allow_split=actor["is_super_admin"] is True, allow_detached=actor["is_super_admin"] is True,
                          mapping_context=None if native_week is not None else _mapping_context(actor,key,session_key,today))
        scope,people,hit=None,{},None
        if private_ids:
            week,indexes=value
            people={uid:(indexes[uid],employee) for uid,employee in employees.items()}
            authorized=tuple(sorted(uid for uid,(matches,_) in people.items() if matches is not None))
            if authorized:
                scope=store.scope_from_point(point,authorized)
                if link is not None and link.status=="extended":
                    scope=store.with_link_revision(scope,link.revision,point.api_key)
                if read_snapshot:
                    # store.read intentionally takes a tuple cursor, but uses the
                    # same transaction/generation as the locked day projection.
                    with db.cursor() as snapshot_cur:
                        hit=store.read(snapshot_cur,scope,now)
        else:
            week=value
        if today != _today() or not enabled() or (native_week is not None and not native_enabled()):
            return None
        selected=next(item for item in week["days"] if item["date"]==day.isoformat())
        # Pure capability from this same locked session/actor read. No counts,
        # additional query or provider operation until the explicit report request.
        if (coverage_hint is True and not private_only and viewer
                and account.get("is_super_admin") is True and actor["is_super_admin"] is True):
            selected["attendance_cache_coverage_allowed"]=True
        payload={"restaurant":restaurant["name"],"restaurant_key":key,"today":today.isoformat(),"day":selected}
        if link is not None and link.status=="unavailable":
            selected["attendance"]={"version":1,"date":day.isoformat(),"restaurant_key":key,"state":"unavailable"}
        if final is not None:
            # Finalization is internal synchronous SQL only, while this exact authorized
            # session/day/membership is still locked. Never hold the transaction across HTTP.
            if not private_only or entry is not None:raise ValueError("Invalid selected-day finalizer")
            with db.cursor() as result_cur:
                return final(payload,viewer,scope,people,hit,result_cur,*((link,) if link_context else ()))
        if choices is not None:
            payload["restaurants"]=choices
            return payload,viewer,scope,people,hit,base_point,actor["is_super_admin"] is True and entry
        return (payload,viewer,scope,people,hit)+((link,) if link_context else ())


def shift_mapping(account, session_key, key, work_date, token):
    """One explicit private roster lookup. No provider, cache read or writes.

    A digest is only a generation constraint, never authorization. The current
    active session and the superadmin grant are checked again under row locks.
    The returned index order belongs exclusively to the matching plan seal.
    """
    from utils.iiko_roster_network import load_network_point
    from utils.iiko_roster_pilot import _MOSCOW

    if (not account or account.get("is_super_admin") is not True
            or not candidate(account) or not session_key):
        return 403, {"error":"forbidden"}
    today = _today()
    start = publication_start()
    cross = cross_assignments_enabled()
    if (type(work_date) is not date or not 0 <= (today-work_date).days <= 7
            or start is None or type(token) is not str or len(token)!=64
            or any(c not in "0123456789abcdef" for c in token)
            or type(key) is not str or not 1<=len(key)<=200
            or any(ord(c)<32 or ord(c)==127 or 0xd800<=ord(c)<=0xdfff for c in key)
            or os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED")!="1"):
        return 403, {"error":"forbidden"}
    now = _service_now()
    if now.astimezone(_MOSCOW).date()!=today:
        return 409, {"error":"plan_changed"}
    base_point = load_network_point(key, now, attendance_date=work_date)
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("SET LOCAL statement_timeout = '500ms'")
        cur.execute("SET LOCAL lock_timeout = '100ms'")
        actor = _actor(cur, account["user_id"], session_key)
        if not _private_actor(cur, actor, require_superadmin=True):
            return 403, {"error":"forbidden"}
        context = _mapping_context(actor,key,session_key,today)
        restaurant = _read_restaurant(cur, key, True, actor["user_id"])
        if context is None or restaurant is None:
            return 403, {"error":"forbidden"}
        from utils.iiko_roster_link_read import resolve_selected

        try:
            effective = resolve_selected(cur, account=account, actor=actor, session_key=session_key,
                                         point=base_point, now=now) if base_point is not None else None
        except PermissionError:
            return 403, {"error":"forbidden"}
        # Diagnostic must not claim 'нет в карте' when overlay verification failed.
        point = effective.point if effective is not None and effective.status in ("off","base","extended") else None
        mapped_ids = tuple(uid for uid,_ in point.employees) if point is not None else ()
        employees = _read_workers(cur, key, mapped_ids)
        rows = _read_published_rows(cur, key, max(start,work_date), work_date)
        identities = {}
        value = _projection(restaurant["name"], roster_monday(work_date,"current"), today, rows,
                            private_ids=mapped_ids, fact_date=work_date,
                            allow_no_plan=True, allow_split=True, allow_detached=True,
                            mapping_context=context,mapping_rows=identities)
        payload, indexes = value if mapped_ids else (value,{})
        selected = next((item for item in payload["days"] if item["date"]==work_date.isoformat()),None)
        current_token = selected.get(_MAPPING_TOKEN) if selected else None
        if current_token is None or not hmac.compare_digest(token,current_token):
            return 409, {"error":"plan_changed"}
        statuses = []
        for i,uid in enumerate(identities[work_date]):
            if point is None:
                statuses.append("unchecked")
            elif uid not in mapped_ids:
                statuses.append("unmapped")
            elif uid not in employees or not isinstance(indexes.get(uid),list) or i not in indexes[uid]:
                statuses.append("ineligible")
            else:
                statuses.append("mapped")
        # No new plan rows nor source identifiers can leave this response.
        current_actor = _actor(cur, account["user_id"], session_key)
        if not _private_actor(cur, current_actor, require_superadmin=True):
            return 403, {"error":"forbidden"}
        clock = _service_now()
        if (_mapping_context(current_actor,key,session_key,today) != context or today!=_today()
                or clock.astimezone(_MOSCOW).date()!=today or start!=publication_start()
                or cross!=cross_assignments_enabled()
                or base_point!=load_network_point(key,clock,attendance_date=work_date)):
            return 409, {"error":"plan_changed"}
        try:
            current_effective=resolve_selected(cur, account=account, actor=current_actor, session_key=session_key,
                                               point=base_point, now=clock) if base_point is not None else None
        except PermissionError:
            return 403, {"error":"forbidden"}
        if current_effective != effective:
            return 409, {"error":"plan_changed"}
        return 200, {"mapping_plan":current_token,"statuses":statuses}
