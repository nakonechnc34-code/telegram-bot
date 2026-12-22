"""Narrow mobile access to the existing medbook dates; no file API."""
import datetime
import os
import re
from zoneinfo import ZoneInfo

from aiohttp import web
from psycopg2.extras import Json, RealDictCursor

from db import _run, get_conn
from routes.medbooks import (
    _entry_date, _medbook_dict, _read_medbook_refs, _test_required,
    compute_medbook_status, entry_status, parse_date_ddmmYYYY,
)

from routes.portal_access import role_for
from utils.auth_helpers import admin_panel_allowed
from utils.portal_policy import Role

_HEADERS = {"Cache-Control": "no-store, private", "Referrer-Policy": "no-referrer"}
_SPECIALIST = "специалист по стандартам"
_PERMISSION = "mobile_medbooks_network"
_FLAGGED_PERMISSION = "mobile_medbooks_network_flagged"
_SECTIONS = ("doctors", "tests", "vaccines")
_REFERENCE = {section: "medbook_" + section for section in _SECTIONS}
_PAGE = 30
_SCOPE = """u.login IS NOT NULL AND NOT coalesce(u.is_fired,false)
    AND NOT coalesce(u.is_admin,false) AND NOT coalesce(u.is_super_admin,false)
    AND lower(regexp_replace(btrim(coalesce(u.position,'')), '\\s+', ' ', 'g')) <> 'тайный гость'
    AND lower(btrim(r.key)) NOT IN ('office','офис') AND lower(btrim(r.name)) <> 'офис'
    AND lower(coalesce(r.force_status,'open')) NOT IN ('closed','temporary_closed','temporarily_closed')"""


def feature_on():
    return os.getenv("WOKKER_MOBILE_MEDBOOKS_ENABLED") == "1"


def flagged_specialist_enabled():
    return os.getenv("WOKKER_MOBILE_MEDBOOKS_FLAGGED_SPECIALIST_ENABLED") == "1"


def flagged_policy_ready(cur):
    cur.execute("SELECT to_regprocedure(format('%I.wokker_medbook_flagged_policy_v1()', current_schema())) IS NOT NULL AS ready")
    return cur.fetchone()["ready"] is True


def capability(user):
    """The specialist grant is independent of every existing platform right."""
    if not feature_on() or not user or not user.get("login") or user.get("is_fired"):
        return None
    position = " ".join((user.get("position") or "").casefold().split())
    if position in {"тайный гость", "аудитор"}:
        return None
    if user.get("is_super_admin") is True:
        return "network_read"
    perms = user.get("permissions")
    if position == _SPECIALIST:
        key = _PERMISSION
        if user.get("is_admin") and flagged_specialist_enabled():
            if admin_panel_allowed(user):
                return None
            key = _FLAGGED_PERMISSION
        return "network_edit" if (isinstance(perms, dict) and perms.get(key) is True) else None
    role = role_for(position)
    if role == Role.TERRITORY:
        return "territory_read"
    if role in {Role.HR, Role.PROJECT}:
        return "network_read"
    return None


def _ident(value, limit=9007199254740991):
    return type(value) is int and 0 < value <= limit


def _iso(value):
    old = parse_date_ddmmYYYY(value) if isinstance(value, str) else None
    return old.isoformat() if old else None


def _valid_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return None
    try:
        date = datetime.date.fromisoformat(value)
    except ValueError:
        return None
    today = datetime.datetime.now(ZoneInfo("Europe/Moscow")).date()
    return date if 2000 <= date.year and date <= today else None


def _entries(refs, citizenship):
    return {section: {row["id"]: row for row in rows
            if section != "tests" or _test_required(row, citizenship)}
            for section, rows in zip(_SECTIONS, refs)}


def _audit(cur, actor, target):
    # No names, medical values, reference IDs or request bodies in the log.
    cur.execute("""INSERT INTO mobile_medbook_audit (actor_user_id, target_user_id)
                 VALUES (%s, %s)""", (actor, target))


def execute(actor, op, body):
    """Single transaction, current role recheck, and object-scoped SQL."""
    invalid = 400, {"error": "invalid_request"}
    ident = body.get("id")
    if op == "list":
        offset = body.get("offset", 0)
        search = body.get("query", "")
        restaurant = body.get("restaurant", "")
        if (set(body) - {"offset", "query", "restaurant"} or type(offset) is not int
                or not 0 <= offset <= 100000 or not isinstance(search, str)
                or len(search) > 80 or not isinstance(restaurant, str) or len(restaurant) > 120
                or any(ord(char) < 32 or ord(char) == 127 for char in search + restaurant)):
            return invalid
        search = search.strip()
    elif op == "get":
        if set(body) != {"id"} or not _ident(ident):
            return invalid
    elif op == "date":
        section, item = body.get("section"), body.get("reference")
        date = _valid_date(body.get("date"))
        expected = body.get("expected")
        if (set(body) != {"id", "section", "reference", "date", "expected"} or not _ident(ident)
                or section not in _SECTIONS or not _ident(item, 2147483647)
                or not date or (expected is not None and not _valid_date(expected))):
            return invalid
    else:
        return invalid
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        if op == "date":
            # Use a deterministic order even if two specialists edit each other's records.
            cur.execute("SELECT user_id FROM users WHERE user_id = ANY(%s) ORDER BY user_id FOR UPDATE",
                        ([actor, ident],))
        cur.execute("""SELECT login,position,is_fired,is_admin,is_super_admin,permissions
                      FROM users WHERE user_id=%s FOR SHARE""", (actor,))
        current_actor = cur.fetchone()
        access = capability(current_actor)
        if not access or (op == "date" and access != "network_edit"):
            return 403, {"error": "forbidden"}
        if (access == "network_edit" and current_actor.get("is_admin")
                and flagged_specialist_enabled() and not flagged_policy_ready(cur)):
            return 403, {"error": "forbidden"}
        if op == "date":
            # The interpolated table is strictly from the internal allowlist.
            cur.execute(f"SELECT id FROM {_REFERENCE[section]} WHERE id=%s FOR SHARE", (item,))
            if cur.fetchone() is None:
                return 404, {"error": "not_found"}
        refs = _read_medbook_refs(cur)
        scope = " FROM users u JOIN restaurants r ON r.key=u.restaurant_key WHERE " + _SCOPE
        scope += " AND u.user_id<>%s"
        params = (actor,)
        if access == "territory_read":
            scope += " AND r.territory_manager_id=%s"
            params += (actor,)
        query = "SELECT u.user_id,u.full_name,u.medbook,u.citizenship_id,r.name AS restaurant" + scope
        if op == "list":
            # Use the same current object scope for choices and all search results.
            cur.execute("SELECT DISTINCT r.key,r.name" + scope + " ORDER BY r.name,r.key", params)
            restaurants = [dict(row) for row in cur.fetchall()]
            if restaurant:
                query += " AND r.key=%s"
                params += (restaurant,)
            if search:
                query += " AND strpos(lower(u.full_name),lower(%s)) > 0"
                params += (search,)
            cur.execute(query + " ORDER BY u.full_name,u.user_id LIMIT %s OFFSET %s", params + (_PAGE+1, offset))
            rows = cur.fetchall()
            return 200, {"items": [{"id": row["user_id"], "name": row["full_name"],
                "restaurant": row["restaurant"], "status": compute_medbook_status(row["medbook"], *refs, row["citizenship_id"])}
                for row in rows[:_PAGE]], "restaurants": restaurants,
                "next_offset": offset+_PAGE if len(rows) > _PAGE else None}
        cur.execute(query + " AND u.user_id=%s" + (" FOR UPDATE OF u FOR SHARE OF r" if op == "date" else ""), params + (ident,))
        row = cur.fetchone()
        if row is None:
            return 404, {"error": "not_found"}
        book = _medbook_dict(row["medbook"])
        entries = _entries(refs, row["citizenship_id"])
        if op == "get":
            return 200, {"id": ident, "name": row["full_name"], "restaurant": row["restaurant"],
                "editable": access == "network_edit",
                "entries": [{"section": k, "reference": rid, "label": ref["name"],
                    "status": entry_status(_entry_date(book,k,rid), ref["validity_months"]),
                    "date": _iso(_entry_date(book,k,rid))}
                    for k,g in entries.items() for rid,ref in g.items()]}
        if item not in entries[section]:
            return 404, {"error": "not_found"}
        # Reject malformed historical sections rather than erasing anything.
        if row["medbook"] is not None and (not isinstance(row["medbook"], dict)
                or not isinstance(book.get(section, {}), dict)):
            return 409, {"error": "record_conflict"}
        prior = _entry_date(book, section, item)
        formatted = date.strftime("%d.%m.%Y")
        if prior == formatted:
            return 200, {"ok": True}
        if (prior and not _iso(prior)) or _iso(prior) != expected:
            return 409, {"error": "record_conflict"}
        book.setdefault(section, {})[str(item)] = formatted
        cur.execute("UPDATE users SET medbook=%s WHERE user_id=%s", (Json(book), ident))
        _audit(cur, actor, ident)
        return 200, {"ok": True}


def response(data, status=200):
    return web.json_response(data, status=status, headers=_HEADERS)


async def serve(request, actor, *, read_only=False):
    if not feature_on():
        return response({"error": "unavailable"}, 404)
    if not capability(actor):
        return response({"error": "forbidden"}, 403)
    if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 1024:
        return response({"error": "invalid_request"}, 400)
    try:
        body = await request.json()
    except (ValueError, UnicodeError, RecursionError):
        return response({"error": "invalid_request"}, 400)
    if not isinstance(body, dict):
        return response({"error": "invalid_request"}, 400)
    operation = request.match_info["operation"]
    if read_only and operation not in {"list", "get"}:
        return response({"error": "forbidden"}, 403)
    status, payload = await _run(execute, actor["user_id"], operation, body)
    if read_only and status == 200 and operation == "get":
        payload = {**payload, "editable": False}
    return response(payload, status)


def register_pwa_medbooks(app, frontend, primary_enabled):
    from routes.portal_session import get_portal_session_user, is_mobile_portal_session, is_portal_same_origin

    async def user(request, *, mobile):
        if primary_enabled(request) and is_mobile_portal_session(request) == mobile:
            return await get_portal_session_user(request)
        return None

    async def document(request):
        mobile = request.path == "/mobile/medbooks"
        if not feature_on() or not capability(await user(request, mobile=mobile)):
            return response({"error": "unavailable"}, 404)
        body = (frontend / "portal-medbooks.html").read_bytes()
        if not mobile:
            body = body.replace(b'href="/mobile"', b'href="/"', 1)
        headers = _HEADERS if mobile else {**_HEADERS, "Referrer-Policy": "same-origin"}
        return web.Response(body=body, content_type="text/html", charset="utf-8", headers=headers)

    async def asset(request):
        if not primary_enabled(request) or not feature_on():
            return response({"error": "unavailable"}, 404)
        ext = request.match_info["ext"]
        mime = "application/javascript" if ext == "js" else "text/css"
        return web.Response(body=(frontend / f"portal-medbooks.{ext}").read_bytes(),
                            content_type=mime, charset="utf-8", headers=_HEADERS)

    async def data(request):
        if not feature_on():
            return response({"error": "unavailable"}, 404)
        mobile = request.path.startswith("/api/portal/employee/mobile/medbooks/")
        actor = await user(request, mobile=mobile)
        if not actor:
            return response({"error": "unauthorized"}, 401)
        desktop_edit = (not mobile and capability(actor) == "network_edit"
                        and is_portal_same_origin(request))
        return await serve(request, actor, read_only=not mobile and not desktop_edit)

    app.router.add_get("/mobile/medbooks", document, allow_head=False)
    app.router.add_get("/medbooks", document, allow_head=False)
    app.router.add_get("/portal-medbooks.{ext:css|js}", asset, allow_head=False)
    app.router.add_post("/api/portal/employee/mobile/medbooks/{operation:list|get|date}", data)
    app.router.add_post("/api/portal/employee/medbooks/{operation:list|get|date}", data)
