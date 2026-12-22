"""Portal-bound mobile Control for the already-authorized owner account."""
import hashlib
import hmac
import re
import secrets
import time

from aiohttp import web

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


def _signed(secret, key, uid, payload):
    fields = ("wokker-portal-control-mobile-v1", key, str(uid), payload)
    return hmac.new(secret, "\x00".join(fields).encode("ascii"), hashlib.sha256).hexdigest()


def _issue(secret, key, uid):
    nonce = secrets.token_hex(16)
    payload = f"{int(time.time()) + _TTL}.{nonce}"
    return nonce, f"{payload}.{_signed(secret, key, uid, payload)}"


async def bound_user(request, nonce):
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
    if not allowed(user):
        return None
    if not hmac.compare_digest(digest, _signed(secret, key, user["user_id"], grant.rsplit(".", 1)[0])):
        return None
    return {**user, "control_client_kind": "mobile", "control_portal_bound": True}


def _render_shell(frontend, nonce=None, *, completed_only=False):
    raw = (frontend / "control-mobile-v3.html").read_text(encoding="utf-8")
    raw = raw.replace("<body>", f'<body data-portal-control-context="{nonce or ""}"'
                      + (' data-portal-control-readonly=""' if nonce is None else '')
                      + (' data-portal-control-completed-only=""' if completed_only and nonce is None else '') + '>', 1)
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
    raw = re.sub(r'src="/control-mobile-v3\.js(?:\?[^"]*)?"', 'src="/control-mobile-v3.js?v=journal-readonly-3"', raw, count=1)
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
        from routes.portal_control import standards_reports_allowed, territory_mobile_reports_allowed
        if standards_reports_allowed(user):
            return _render_shell(frontend, completed_only=True)
        if territory_mobile_reports_allowed(user):
            return _render_shell(frontend)
        if not secret or not key or not allowed(user):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/mobile"})
        nonce, grant = _issue(secret, key, user["user_id"])
        response = _render_shell(frontend, nonce)
        if response.status != 200:
            return response
        response.set_cookie(COOKIE, grant, max_age=_TTL, path="/api/control",
                            secure=True, httponly=True, samesite="Strict")
        return response

    app.router.add_get(PATH, page)
