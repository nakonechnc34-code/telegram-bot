"""Portal-bound mobile Control: owner and limited ordinary audit executors."""
import hashlib
import hmac
import re
import secrets
import time

from aiohttp import web

import db
from utils.sales_restaurant_status import active_sql

from routes.portal_session import (
    _portal_secret, _request_db_key, get_portal_session_user, is_mobile_portal_session,
    is_portal_same_origin,
)

PATH = "/mobile/control"
API_HEADER = "control-mobile"
CONTEXT_HEADER = "X-Wokker-Control-Context"
COOKIE = "__Secure-wokker_portal_control_mobile"
_TTL = 12 * 60 * 60
_GRANT = re.compile(r"[0-9]{1,12}\.[a-f0-9]{32}\.[a-f0-9]{64}")
_HEADERS = {
    "Cache-Control":"no-store", "Referrer-Policy":"no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob: data:; connect-src 'self'; frame-ancestors 'none'; "
        "form-action 'self'; base-uri 'none'"
    ),
}


def allowed(user):
    from routes.control import control_allowed, is_mystery_guest
    from routes.portal_control import control_scope
    from utils.portal_policy import Scope
    # Owner is the only proven rollout scope for execution. Do not map the
    # portal's restricted territorial report access to legacy network execution.
    return bool(user and type(user.get("user_id")) is int and user["user_id"] > 0
                and user.get("is_super_admin") is True
                and control_allowed(user) and not is_mystery_guest(user)
                and control_scope(user) is Scope.NETWORK)


# Non-owner execution uses a distinct, purpose-bound grant and a narrower API.
from routes.control_mobile_archive import PATHS as MOBILE_ARCHIVE_PATHS

AUDIT_PATHS = frozenset({
    "/api/control/me", "/api/control/checks", "/api/control/checks/self-catalog",
    "/api/control/checks/self-start", "/api/control/checks/draft", "/api/control/checks/draft/save",
    "/api/control/checks/draft/photo", "/api/control/checks/draft/photo/delete",
    "/api/control/checks/draft/receipt", "/api/control/checks/photo", "/api/control/checks/complete",
    "/api/control/checks/report", "/api/control/checks/report/photo",
    "/api/control/checks/operational", "/api/control/checks/operational/pdf",
    "/api/control/checks/operational/download",
}) | MOBILE_ARCHIVE_PATHS


def executor_kind(user):
    from routes.control import control_permission, is_mystery_guest
    from routes.portal_control import standards_reports_allowed, territory_mobile_reports_allowed
    from routes.portal_access import role_for
    from utils.auth_helpers import admin_panel_allowed
    from utils.portal_policy import Role
    if not user or user.get("is_fired") or type(user.get("user_id")) is not int or user["user_id"] <= 0 or is_mystery_guest(user):
        return None
    if allowed(user):
        return "owner"
    if user.get("is_super_admin") is True:
        return None
    if territory_mobile_reports_allowed(user):
        return "territory"
    if standards_reports_allowed(user) or role_for(user.get("position")) in (Role.HR, Role.PROJECT):
        return "network"
    # A legacy admin bit alone does not grant network audit access.
    position = " ".join((user.get("position") or "").casefold().split())
    if position in ("администратор", "админ") and admin_panel_allowed(user) and control_permission(user, "control_access"):
        return "network" if control_permission(user, "control_view_all") else "own"
    return None


async def execution_account(conn, user, *, lock_scope=False):
    kind = executor_kind(user)
    if kind is None:
        return None
    if kind == "owner":
        return {**user, "control_client_kind": "mobile", "control_portal_bound": True}
    scope = None
    if kind in ("territory", "own"):
        field = "territory_manager_id" if kind == "territory" else "key"
        value = user["user_id"] if kind == "territory" else user.get("restaurant_key")
        rows = await conn.fetch(f"""SELECT key FROM restaurants WHERE {field}=$1
            AND {active_sql()} AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'
            ORDER BY key""" + (" FOR SHARE" if lock_scope else ""), value)
        scope = [r["key"] for r in rows]
    return {**user, "control_client_kind": "mobile", "control_portal_bound": True,
            "control_portal_audit_only": True, "control_portal_execution_kind": kind,
            "control_portal_execution_scope": scope}


def _signed(secret, key, uid, payload, kind="owner"):
    purpose = "wokker-portal-control-mobile-v1" if kind == "owner" else "wokker-portal-control-audit-v1:" + kind
    fields = (purpose, key, str(uid), payload)
    return hmac.new(secret, "\x00".join(fields).encode("ascii"), hashlib.sha256).hexdigest()


def _issue(secret, key, uid, kind="owner"):
    nonce = secrets.token_hex(16)
    payload = f"{int(time.time()) + _TTL}.{nonce}"
    return nonce, f"{payload}.{_signed(secret, key, uid, payload, kind)}"


async def bound_user(request, nonce):
    from deploy.control_full_off.native_authority import is_private, private_user
    if is_private(request):
        user = private_user(request)
        return user if user and user.get("control_client_kind") == "mobile" and isinstance(nonce,str) and 1 <= len(nonce) <= 64 else None
    from routes.portal_pilot import primary_enabled
    if (request.method != "POST" or not primary_enabled(request)
            or not is_portal_same_origin(request) or not is_mobile_portal_session(request)
            or "Authorization" in request.headers or not isinstance(nonce, str)):
        return None
    secret, key = _portal_secret(), _request_db_key(request)
    grant = request.cookies.get(COOKIE, "")
    if not secret or not key or not _GRANT.fullmatch(grant):
        return None
    deadline, expected_nonce, digest = grant.split(".")
    if len(nonce) != 32 or not nonce.isascii() or not hmac.compare_digest(nonce, expected_nonce):
        return None
    if not 0 < int(deadline) - int(time.time()) <= _TTL:
        return None
    user = await get_portal_session_user(request)
    kind = executor_kind(user)
    if kind is None or (kind != "owner" and request.path not in AUDIT_PATHS):
        return None
    if not hmac.compare_digest(digest, _signed(secret, key, user["user_id"], grant.rsplit(".", 1)[0], kind)):
        return None
    if kind == "owner":
        return {**user, "control_client_kind": "mobile", "control_portal_bound": True}
    async with db.get_pool(request.app).acquire() as conn:
        return await execution_account(conn, user)


def _render_shell(frontend, nonce=None, *, completed_only=False, audit_only=False, shared_reports=False):
    raw = (frontend / "control-mobile-v3.html").read_text(encoding="utf-8")
    raw = raw.replace("<body>", f'<body data-portal-control-context="{nonce or ""}"'
                      + (' data-portal-control-readonly=""' if nonce is None else '')
                      + (' data-portal-control-completed-only=""' if completed_only and nonce is None else '')
                      + (' data-portal-control-audit-only=""' if audit_only else '')
                      + (' data-portal-control-shared-reports=""' if shared_reports else '') + '>', 1)
    raw = raw.replace('</header>', '<a id="portalReturn" class="quiet" href="/mobile">На портал</a></header>', 1)
    # Exact source markers deliberately fail closed if the legacy shell is edited.
    start = raw.find('<section id="login">')
    end = raw.find('</section>', start)
    if start < 0 or end < 0:
        return web.Response(status=503, headers=_HEADERS)
    raw = raw[:start] + '<section id="login" hidden></section>' + raw[end+len('</section>'):]
    raw = raw.replace('<script defer src="/control-mobile-pwa.js"></script>', '', 1)
    raw = raw.replace('<link rel="manifest" href="/control-mobile.webmanifest">', '', 1)
    if nonce is None:
        raw = re.sub(r'<script defer src="/control-report-v3\.js[^"]*"></script>', '', raw, count=1)
    raw = re.sub(r'src="/control-mobile-v3\.js(?:\?[^"]*)?"', 'src="/control-mobile-v3.js?v=audit-execution-1-photo-removal-1-archive-3-points"', raw, count=1)
    return web.Response(text=raw, content_type="text/html", headers=_HEADERS)


def register_portal_control_mobile(app, frontend):
    async def page(request):
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request):
            return web.Response(status=404, headers=_HEADERS)
        if not request.get("portal_module_launch") or not is_mobile_portal_session(request):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/mobile"})
        secret, key = _portal_secret(), _request_db_key(request)
        user = await get_portal_session_user(request)
        kind = executor_kind(user)
        if not secret or not key or kind is None:
            return web.Response(status=303, headers={**_HEADERS, "Location": "/mobile"})
        nonce, grant = _issue(secret, key, user["user_id"], kind)
        # Preserve the existing redacted network reports for standards and TU.
        # Other newly admitted actors get their own full reports only.
        shared = kind in ("network", "territory")
        response = _render_shell(frontend, nonce, audit_only=kind != "owner", shared_reports=shared)
        if response.status != 200:
            return response
        response.set_cookie(COOKIE, grant, max_age=_TTL, path="/api/control",
                            secure=True, httponly=True, samesite="Strict")
        return response

    app.router.add_get(PATH, page)
