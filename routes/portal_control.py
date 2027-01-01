"""Registry and completed ordinary audits in the opt-in corporate portal."""
import json

from aiohttp import web

import db
from routes.control import (
    control_allowed, control_network_view, control_permission, is_mystery_guest, report_sections,
)
from routes.portal_access import role_for
from routes.portal_session import get_portal_session_user, is_mobile_portal_session, is_portal_host
from utils.portal_policy import Role, Scope, action_scope
from utils.sales_restaurant_status import active_sql

PREFIX = "/portal-pilot/control"
STANDARDS_REPORTS = "/control/reports"
API = "/api/portal/control"
_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    ),
}

# A missing or malformed category is not proof this was an ordinary audit.
_ORDINARY = f"""
    FROM control_checks c
    JOIN restaurants r ON r.key=c.restaurant_key
    JOIN control_template_versions v ON v.id=c.version_id
    WHERE ($1::bigint IS NULL OR r.territory_manager_id=$1)
      AND {active_sql('r.force_status')}
      AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
      AND c.guest_id IS NULL AND v.definition->>'category' IN ('audit','checklist')
"""


def territory_mobile_reports_allowed(user):
    """Network-wide ordinary reports only, never legacy CONTROL execution."""
    return bool(user and not user.get("is_fired") and type(user.get("user_id")) is int
                and user["user_id"] > 0 and not is_mystery_guest(user)
                and role_for(user.get("position"), user.get("is_super_admin") is True) is Role.TERRITORY
                and action_scope(Role.TERRITORY, "control.reports") is Scope.TERRITORY)


def standards_reports_allowed(user):
    from routes.sales import is_ordinary_standards_specialist

    return bool(is_ordinary_standards_specialist(user) and user.get("login")
                and not user.get("is_fired") and type(user.get("user_id")) is int
                and user["user_id"] > 0 and not is_mystery_guest(user))


def control_scope(user):
    if not control_allowed(user) or is_mystery_guest(user):
        return Scope.NONE
    role = role_for(user.get("position"), user.get("is_super_admin") is True)
    if role != Role.OWNER and not control_permission(user, "control_access"):
        return Scope.NONE
    scope = action_scope(role, "control.reports")
    if scope == Scope.NETWORK and not control_network_view(user):
        return Scope.NONE
    return scope


def _response(body, status=200):
    return web.json_response(body, status=status, headers=_HEADERS)


def _summary(row):
    return {"id": str(row["id"]), "restaurant": row["restaurant_name"], "title": row["title"],
            "category": row["category"],
            "score": float(row["score"]) if row["score"] is not None else None,
            "state": row["report_state"],
            "due_at": row["due_at"].isoformat() if row["due_at"] else None,
            "completed_at": row["completed_at"].isoformat() if row["completed_at"] else None}


async def registry(conn, user, scope, body):
    if set(body) - {"mode", "search", "offset"}:
        raise ValueError()
    mode, search, offset = body.get("mode", "pending"), body.get("search", ""), body.get("offset", 0)
    if (mode not in ("pending", "completed") or not isinstance(search, str) or len(search) > 160
            or "\x00" in search or type(offset) is not int or not 0 <= offset <= 10000):
        raise ValueError()
    role = role_for(user.get("position"), user.get("is_super_admin") is True)
    rows = await conn.fetch("""
        SELECT c.id,c.report_state,c.score,c.due_at,c.completed_at,r.name AS restaurant_name,
               v.definition->>'title' AS title,v.definition->>'category' AS category
        """ + _ORDINARY + """
          AND (CASE WHEN $2='completed' THEN c.completed_at IS NOT NULL AND c.report_state='active'
             ELSE c.completed_at IS NULL
               AND (c.report_state='active' OR (c.report_state='rework' AND ($5 OR c.rework_by=$4)))
               AND ($5 OR c.self_started_by IS NULL OR c.self_started_by=$4) END)
          AND ($3::text='' OR strpos(lower(r.name),lower($3))>0 OR
               strpos(lower(v.definition->>'title'),lower($3))>0 OR c.id::text=$3)
        ORDER BY COALESCE(c.completed_at,c.due_at) DESC,c.id DESC LIMIT 51 OFFSET $6
    """, user["user_id"] if scope == Scope.TERRITORY else None, mode, search.strip(),
        user["user_id"], role == Role.OWNER or (role == Role.HR and user.get("is_admin") is True), offset)
    return _response({"checks": [_summary(row) for row in rows[:50]], "more": len(rows) > 50})


async def report(conn, user, scope, body):
    ident = body.get("id")
    if (set(body) != {"id"} or not isinstance(ident, str) or not 1 <= len(ident) <= 19
            or not ident.isascii() or not ident.isdecimal() or not 0 < int(ident) < 2**63):
        raise ValueError()
    row = await conn.fetchrow("""
        SELECT c.id,c.report_state,c.score,c.due_at,c.completed_at,r.name AS restaurant_name,
               v.definition->>'title' AS title,v.definition->>'category' AS category,v.definition,c.answers,
               ARRAY(SELECT DISTINCT p.question_key FROM control_check_photos p WHERE p.check_id=c.id) AS evidence
        """ + _ORDINARY + """
          AND c.id=$2 AND c.completed_at IS NOT NULL AND c.report_state='active'
    """, user["user_id"] if scope == Scope.TERRITORY else None, int(ident))
    if row is None:
        return _response({"error": "Отчёт не найден."}, 404)
    definition, answers = (json.loads(row[name]) if isinstance(row[name], str) else row[name]
                           for name in ("definition", "answers"))
    # Reuse CONTROL's section counters, without returning free text answers,
    # evidence, actor identities, file URLs or photo IDs.
    sections = report_sections(definition, answers or {}, dict.fromkeys(row["evidence"], True))
    return _response({"check": _summary(row), "sections": [
        {key: section[key] for key in ("title", "earned", "possible", "score", "passed", "failed", "unanswered")}
        for section in sections
    ]})


def register_control(app, frontend):
    async def page(request):
        if not is_portal_host(request):
            return web.Response(status=404, headers=_HEADERS)
        if control_scope(await get_portal_session_user(request)) not in {Scope.TERRITORY, Scope.NETWORK}:
            return web.Response(status=303, headers={**_HEADERS, "Location": "/portal-pilot"})
        return web.Response(body=(frontend / "portal-control.html").read_bytes(),
                            content_type="text/html", charset="utf-8", headers=_HEADERS)

    async def standards_page(request):
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request) or is_mobile_portal_session(request):
            return web.Response(status=404, headers=_HEADERS)
        if not standards_reports_allowed(await get_portal_session_user(request)):
            return web.Response(status=403, headers=_HEADERS)
        body = (frontend / "portal-control.html").read_bytes()
        body = body.replace(b"<body>", b"<body data-completed-only>", 1)
        body = body.replace(b'href="/portal-pilot"', b'href="/"', 1)
        return web.Response(body=body, content_type="text/html", charset="utf-8", headers=_HEADERS)

    async def action(request):
        user = await get_portal_session_user(request)
        if user is None:
            return _response({"error": "Войди через рабочий портал."}, 401)
        from routes.portal_pilot import primary_enabled
        standards = primary_enabled(request) and standards_reports_allowed(user)
        from routes.portal_control_mobile import executor_kind
        mobile_kind = (executor_kind(user) if primary_enabled(request) and is_mobile_portal_session(request) else None)
        scope = (Scope.NETWORK if standards or mobile_kind in ("network","territory") else control_scope(user))
        if scope not in {Scope.TERRITORY, Scope.NETWORK}:
            return _response({"error": "Control недоступен."}, 403)
        if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 8192:
            return _response({"error": "Некорректный запрос."}, 400)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError()
            reader = registry if request.match_info["operation"] == "registry" else report
            if (standards or mobile_kind == "network") and reader is registry:
                if body.get("mode", "completed") != "completed":
                    return _response({"error": "Доступны только завершённые проверки."}, 403)
                body = {**body, "mode": "completed"}
            from utils.closed_read_gateway_off import dispatch_if_bound
            proxied = await dispatch_if_bound(request, user, scope=scope.value, body=body)
            if proxied is not None:
                return proxied
            async with db.get_pool(request.app).acquire() as conn:
                return await reader(conn, user, scope, body)
        except (ValueError, TypeError, RecursionError):
            return _response({"error": "Проверь данные запроса."}, 400)

    app.router.add_get(PREFIX, page)
    app.router.add_get(STANDARDS_REPORTS, standards_page)
    app.router.add_post(API + "/{operation:registry|report}", action)
