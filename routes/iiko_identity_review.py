"""Optional desktop HR/superadmin preparation for WOKKER/iiko identity matching.

No sender, writes, staff import, iiko client, or general anchor lookup. Locally
supplied iiko data is untrusted: the preview is aggregates only and never marks
someone as a confirmed missing account.
"""
from datetime import datetime
import json
import os
from zoneinfo import ZoneInfo

from aiohttp import web
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor

from config import SESSION_TTL_DAYS
from db import _run, get_conn
from routes.portal_pilot import primary_enabled
from routes.portal_session import _request_db_key, is_mobile_portal_session, is_portal_same_origin
from routes.roster_coverage_eligibility import is_restaurant_entry, is_roster_position
from scripts.wokker_iiko_map import build
from utils.auth_helpers import portal_admin_allowed, portal_admin_request

_PREFIX = "/api/admin/iiko-identity-review"
_FLAGS = "WOKKER_IIKO_IDENTITY_REVIEW_ENABLED"
_LIMIT = 5000
_MAX_BODY = 520 * 1024
_MOSCOW = ZoneInfo("Europe/Moscow")
_HEADERS = {"Cache-Control":"no-store", "Referrer-Policy":"no-referrer",
            "X-Content-Type-Options":"nosniff"}
_ACTIVE = """lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
             AND lower(btrim(r.key)) NOT IN ('','office','офис')
             AND lower(btrim(r.name)) NOT IN ('','office','офис')"""


def _response(body, status=200):
    return web.json_response(body, status=status, headers=_HEADERS)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value
    return result


def _keys(values):
    if (type(values) is not list or not 1 <= len(values) <= 50
            or any(type(value) is not str or not 1 <= len(value) <= 200 or value != value.strip()
                   or any(ord(char) < 32 or ord(char) == 127 or 0xd800 <= ord(char) <= 0xdfff for char in value)
                   for value in values)
            or len(set(values)) != len(values)):
        raise ValueError("Expected distinct selected active restaurants")
    return values


def _preview(body):
    if type(body) is not dict or set(body) != {"locations", "employees"}:
        raise ValueError("Unexpected preview shape")
    locations, employees = body["locations"], body["employees"]
    if (type(locations) is not list or not 1 <= len(locations) <= 50
            or type(employees) is not list or len(employees) > _LIMIT):
        raise ValueError("Unexpected preview size")
    loc_rows, iiko_rows = [], []
    for row in locations:
        if (type(row) is not dict or set(row) != {"restaurant_key", "organization_id", "attendance_type_ids"}
                or type(row["restaurant_key"]) is not str or type(row["organization_id"]) is not str
                or type(row["attendance_type_ids"]) is not list or not 1 <= len(row["attendance_type_ids"]) <= 8
                or any(type(item) is not str or len(item) != 36 for item in row["attendance_type_ids"])):
            raise ValueError("Unexpected location")
        loc_rows.append((row["restaurant_key"], row["organization_id"], ";".join(row["attendance_type_ids"])))
    for row in employees:
        if (type(row) is not dict or set(row) != {"organization_id", "iiko_employee_id", "personnel_number", "is_fired"}
                or any(type(row[key]) is not str or len(row[key]) != 36 for key in ("organization_id", "iiko_employee_id"))
                or type(row["personnel_number"]) is not str or len(row["personnel_number"]) > 50
                or row["is_fired"] is not None and type(row["is_fired"]) is not bool):
            raise ValueError("Unexpected employee")
        fired = "" if row["is_fired"] is None else str(row["is_fired"]).lower()
        iiko_rows.append((row["organization_id"], row["iiko_employee_id"], row["personnel_number"].strip(), fired))
    return _keys([row[0] for row in loc_rows]), loc_rows, iiko_rows


def _admin_actor(cur, session_key, *, lock=True):
    # Restrict to a live desktop portal session, without a heartbeat write.
    cur.execute("""SELECT u.user_id,u.position,u.is_admin,u.is_super_admin,u.is_fired,u.permissions
                   FROM web_sessions s JOIN users u ON u.user_id=s.user_id
                   WHERE s.token=%s AND s.last_used_at>NOW()-%s*INTERVAL '1 day'
                     AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                   """ + ("FOR SHARE OF u,s" if lock else ""), (session_key,SESSION_TTL_DAYS))
    actor = cur.fetchone()
    return actor


def _status(actor):
    if actor is None or actor.get("is_fired"):
        return 401
    return 200 if portal_admin_allowed(actor) else 403


def _actor_status(cur, session_key):
    return _status(_admin_actor(cur,session_key))


def _read_scope(session_key):
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        actor = _admin_actor(cur, session_key)
        status = _status(actor)
        if status != 200:
            return status, None
        cur.execute(f"""SELECT r.key,r.name FROM restaurants r
                         WHERE {_ACTIVE} ORDER BY r.sort,r.name,r.key LIMIT 201""")
        rows = cur.fetchall()
        if len(rows)>200: return 409,None
        data={"restaurants":[r for r in rows if is_restaurant_entry(r["key"], r["name"])]}
        if actor.get("is_super_admin") is True and actor.get("is_fired") is False:
            data["runtime_role_check"]=True
            data["dedicated_link_check"]=True
        if actor.get("is_super_admin") is True and os.getenv("WOKKER_IIKO_ROSTER_LINK_REVIEW_ENABLED")=="1":
            from routes.iiko_same_point_review import admin_enabled
            if admin_enabled():
                data["same_point_review"]=True
        return 200,data


def _check_backend_role(session_key, dedicated=False):
    from utils import iiko_runtime_preflight as probe
    from utils import iiko_review_connection as isolated

    # A new short READ ONLY transaction cannot lock actor rows; two READ
    # COMMITTED checks observe a revoke/session deletion during the catalog read.
    # No heartbeat, employee data, role names, or catalog result leaves this route.
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ ONLY")
        cur.execute("SET LOCAL statement_timeout = '2s'")
        start = _admin_actor(cur, session_key, lock=False)
        status = _status(start)
        if status != 200:
            return status, None
        if start.get("is_super_admin") is not True or start.get("is_fired") is not False:
            return 403, None
        if not probe.acquire():
            return 429, None
        try:
            verdict = isolated.preflight(cur) if dedicated else probe.inspect(cur)
            final = _admin_actor(cur, session_key, lock=False)
            status = _status(final)
            if status != 200:
                return status, None
            if (final.get("is_super_admin") is not True or final.get("is_fired") is not False
                    or final.get("user_id") != start.get("user_id")
                    or os.getenv(_FLAGS) != "1"):
                return 403, None
            allowed = (("not_configured","dedicated_candidate","dedicated_ready","operator_review") if dedicated
                       else ("restricted_candidate","privileged_or_shared","operator_review"))
            if type(verdict) is not str or verdict not in allowed:
                return 503, None
            return 200, {"verdict":verdict}
        except probe.PreflightBusy:
            return 429, None
        except (probe.PreflightUnavailable,isolated.DedicatedUnavailable):
            return 503, None
        finally:
            probe.release()


def _export_rows(session_key, selected):
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        status = _actor_status(cur, session_key)
        if status != 200:
            return status, None
        cur.execute(f"""SELECT r.key,r.name FROM restaurants r
                         WHERE r.key=ANY(%s) AND {_ACTIVE} FOR SHARE OF r""", (selected,))
        if {r["key"] for r in cur.fetchall() if is_restaurant_entry(r["key"], r["name"])} != set(selected):
            return 403, None
        cur.execute(f"""SELECT u.user_id::text AS wokker_user_id, u.restaurant_key, u.position,
                                btrim(u.personnel_number) AS personnel_number
                         FROM users u JOIN restaurants r ON r.key=u.restaurant_key
                         WHERE r.key=ANY(%s) AND {_ACTIVE}
                           AND NOT COALESCE(u.is_fired,FALSE)
                           AND NOT COALESCE(u.office_employee,FALSE)
                           AND regexp_replace(lower(btrim(COALESCE(u.position,''))), '[[:space:]]+', ' ', 'g')
                               NOT IN ('','тайный гость','специалист по стандартам')
                           AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                           AND NULLIF(btrim(u.personnel_number),'') IS NOT NULL
                         ORDER BY u.restaurant_key,u.user_id LIMIT %s""",(selected,_LIMIT+1))
        rows = cur.fetchall()
        if len(rows)>_LIMIT:
            return 409, None
        # SQL lower() may leave Cyrillic unchanged in a C locale. Apply the
        # roster exclusions again and explicitly allow only the export fields.
        fields = ("wokker_user_id", "restaurant_key", "personnel_number")
        return 200, [{k: row[k] for k in fields} for row in rows
                     if is_roster_position(row["position"])]


async def _review(request, *, preview=False, scope=False):
    if os.getenv(_FLAGS) != "1" or not primary_enabled(request):
        return _response({"error":"not_found"}, 404)
    if not portal_admin_request(request) or not is_portal_same_origin(request) or is_mobile_portal_session(request):
        return _response({"error":"forbidden"},403)
    key = _request_db_key(request)
    if not key:
        return _response({"error":"unauthorized"},401)
    if (request.content_type != "application/json"
            or request.headers.getall("Content-Encoding", []) not in ([], ["identity"])
            or not 0 < (request.content_length or 0) <= _MAX_BODY):
        return _response({"error":"invalid_request"},400)
    try:
        body = json.loads((await request.read()).decode("utf-8"), object_pairs_hook=_unique_pairs)
        if scope:
            if type(body) is not dict or (body and body not in ({"check":"backend_role"},{"check":"dedicated_link_store"})):
                raise ValueError("Unexpected scope shape")
        elif preview:
            selected, locations, employees = _preview(body)
        else:
            if type(body) is not dict or set(body) != {"restaurants"}:
                raise ValueError("Unexpected export shape")
            selected = _keys(body["restaurants"])
    except (ValueError, RecursionError):
        return _response({"error":"invalid_request"},400)
    try:
        if scope:
            if body:
                status, rows = await _run(_check_backend_role, key, body["check"] == "dedicated_link_store")
            else:
                status, rows = await _run(_read_scope, key)
        else:
            status, rows = await _run(_export_rows, key, selected)
    except DatabaseError:
        return _response({"error":"unavailable"},503)
    if status != 200:
        return _response({"error":{401:"unauthorized",403:"forbidden",409:"export_too_large",
                                   429:"busy",503:"unavailable"}[status]},status)
    if scope:
        return _response(rows)
    if not preview:
        return _response({"items":rows})
    today = datetime.now(_MOSCOW).date().isoformat()
    wk = [(row["wokker_user_id"],row["restaurant_key"],row["personnel_number"]) for row in rows]
    try:
        _, counts, _ = build(wk, employees, locations, today, today)
    except ValueError:
        return _response({"error":"invalid_mapping"},400)
    # Client-provided rows don't authorize a global anchor comparison or draft.
    return _response({"counts":dict(counts),"onboarding_verified":False})


async def _scope(request):
    return await _review(request, scope=True)


async def _export(request):
    return await _review(request, preview=False)


async def _show_preview(request):
    return await _review(request, preview=True)


def register_iiko_identity_review(app):
    from routes.iiko_same_point_review import register_same_point_review
    register_same_point_review(app)
    app.router.add_post(_PREFIX + "/scope", _scope)
    app.router.add_post(_PREFIX + "/export", _export)
    app.router.add_post(_PREFIX + "/preview", _show_preview)
