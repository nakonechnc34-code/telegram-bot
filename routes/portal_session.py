"""Private browser sessions for the unified WOKKER web portal.

The cookie secret is never a legacy bearer token. Only its domain-separated
keyed digest is stored in web_sessions, so staff password resets and session
revocation also cover this browser session without a schema migration.
"""
import hashlib
import hmac
import os
import re
import secrets

from aiohttp import web
from psycopg2.extras import RealDictCursor

from config import SESSION_TTL_DAYS
from db import _run, get_conn
from middleware.rate_limit import get_client_ip
from routes.auth import _sync_get_user_by_login
from utils.auth_helpers import (
    _sync_delete_session,
    _sync_get_session_user,
    _sync_get_user,
)
from utils.security import (
    _check_rate_limit,
    _reset_rate_limit,
    validate_login_data,
    verify_password,
)


PORTAL_HOST = "wokkeruser.ru"
PORTAL_ORIGIN = f"https://{PORTAL_HOST}"
PORTAL_COOKIE_NAME = "__Host-wokker_portal"
_COOKIE_MAX_AGE = SESSION_TTL_DAYS * 86400
_SECRET_RE = re.compile(r"[0-9a-fA-F]{64}")
_COOKIE_VALUE_RE = re.compile(r"(?:[mg]\.)?[A-Za-z0-9_-]{43}")
_READ_METHODS = frozenset({"GET", "HEAD"})
routes = web.RouteTableDef()


def _staff_account(user):
    return bool(
        user
        and not user.get("is_fired")
        and (user.get("position") or "").strip().casefold() != "тайный гость"
    )


def is_portal_host(request):
    return request.host.lower() == PORTAL_HOST


def is_portal_same_origin(request):
    """For browser mutations, never trust forwarded host or subdomain Origins."""
    return (
        is_portal_host(request)
        and request.headers.getall("Origin", []) == [PORTAL_ORIGIN]
        and request.headers.getall("Sec-Fetch-Site", []) in ([], ["same-origin"])
    )


def _portal_secret():
    configured = os.getenv("WOKKER_PORTAL_SESSION_SECRET", "")
    return bytes.fromhex(configured) if _SECRET_RE.fullmatch(configured) else None


def _session_db_key(cookie, secret):
    if secret is None or not isinstance(cookie, str) or not _COOKIE_VALUE_RE.fullmatch(cookie):
        return None
    return hmac.new(secret, b"wokker-web-portal-v1\x00" + cookie.encode("ascii"), hashlib.sha256).hexdigest()


def _request_db_key(request):
    if not is_portal_host(request):
        return None
    return _session_db_key(request.cookies.get(PORTAL_COOKIE_NAME), _portal_secret())


def is_mobile_portal_session(request):
    """The mobile marker is part of the authenticated session key, not a UA hint."""
    cookie = request.cookies.get(PORTAL_COOKIE_NAME, "")
    return is_portal_host(request) and cookie.startswith("m.") and bool(_COOKIE_VALUE_RE.fullmatch(cookie))


def _guest_account(user):
    from routes.control import control_allowed, is_mystery_guest
    return bool(user and is_mystery_guest(user) and control_allowed(user))


def _sync_rotate_portal_session(user_id, password_hash, previous_key, secret, *, mobile=False, control_guest=False):
    cookie = ("g." if control_guest else "m." if mobile else "") + secrets.token_urlsafe(32)
    key = _session_db_key(cookie, secret)
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Serialize session issuance with password changes/revocation.
            cur.execute(
                "SELECT password_hash, is_fired, position, permissions, is_admin, is_super_admin "
                "FROM users WHERE user_id = %s FOR UPDATE",
                (user_id,),
            )
            account = cur.fetchone()
            eligible = _guest_account(account) if control_guest else _staff_account(account)
            if not eligible or account["password_hash"] != password_hash:
                return None
            cur.execute(
                "INSERT INTO web_sessions (token, user_id, last_used_at) "
                "VALUES (%s, %s, NOW())",
                (key, user_id),
            )
            if previous_key:
                cur.execute("DELETE FROM web_sessions WHERE token = %s", (previous_key,))
    return cookie


async def get_portal_session_user(request):
    """Return a live, staff-only account, or None; never reads legacy tokens.

    Cookie authentication on writes is deliberately unavailable without an
    exact same-origin browser request, including when called by another route.
    """
    if request.cookies.get(PORTAL_COOKIE_NAME, "").startswith("g."):
        return None
    current_user = await _portal_cookie_user(request)
    return current_user if _staff_account(current_user) else None


async def get_control_guest_session_user(request):
    from routes.control import portal_control_mobile_enabled
    if not request.cookies.get(PORTAL_COOKIE_NAME, "").startswith("g.") or not portal_control_mobile_enabled(request):
        return None
    current_user = await _portal_cookie_user(request)
    return current_user if _guest_account(current_user) else None


async def _portal_cookie_user(request):
    if request.method not in _READ_METHODS and not is_portal_same_origin(request):
        return None
    key = _request_db_key(request)
    if not key:
        return None
    user_id = await _run(_sync_get_session_user, key)
    if user_id is None:
        return None
    return await _run(_sync_get_user, user_id)


def _json(body, *, status=200):
    return web.json_response(body, status=status, headers={"Cache-Control": "no-store"})


def _set_cookie(response, value, max_age):
    response.set_cookie(
        PORTAL_COOKIE_NAME, value, secure=True, httponly=True,
        samesite="Lax", path="/", max_age=max_age,
    )
    return response


@routes.post("/api/portal/mobile/login")
@routes.post("/api/portal/login")
async def handle_portal_login(request):
    mobile = request.path == "/api/portal/mobile/login"
    if mobile:
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request):
            return _json({"error": "portal_unavailable"}, status=404)
    if not is_portal_same_origin(request):
        return _json({"error": "forbidden_origin"}, status=403)
    secret = _portal_secret()
    if secret is None:
        return _json({"error": "portal_unavailable"}, status=503)
    if request.content_type != "application/json":
        return _json({"error": "invalid_json"}, status=400)
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return _json({"error": "invalid_json"}, status=400)
    data, error = validate_login_data(body)
    if error:
        return _json({"error": error}, status=400)
    ip = get_client_ip(request)
    if not _check_rate_limit(ip):
        return _json({"error": "too_many_attempts"}, status=429)
    user = await _run(_sync_get_user_by_login, data["login"])
    stored_hash = (user or {}).get("password_hash") or ""
    if not user or not await _run(verify_password, data["password"], stored_hash):
        return _json({"error": "invalid_credentials"}, status=401)
    from routes.control import portal_control_mobile_enabled
    control_guest = portal_control_mobile_enabled(request) and _guest_account(user)
    if not (_staff_account(user) or control_guest):
        return _json({"error": "forbidden"}, status=403)
    _reset_rate_limit(ip)
    previous_key = _request_db_key(request)
    if control_guest:
        from functools import partial
        rotate = partial(_sync_rotate_portal_session, control_guest=True)
    elif mobile or is_mobile_portal_session(request):
        from functools import partial
        # A re-login from the desktop endpoint must not upgrade a mobile cookie.
        rotate = partial(_sync_rotate_portal_session, mobile=True)
    else:
        rotate = _sync_rotate_portal_session
    cookie = await _run(rotate, user["user_id"], stored_hash, previous_key, secret)
    if cookie is None:
        return _json({"error": "invalid_credentials"}, status=401)
    return _set_cookie(_json({"ok": True}), cookie, 12 * 60 * 60 if control_guest else _COOKIE_MAX_AGE)


@routes.get("/api/portal/session", allow_head=False)
async def handle_portal_session(request):
    if await get_portal_session_user(request) is None:
        return _json({"error": "unauthorized"}, status=401)
    return _json({"ok": True})


@routes.post("/api/portal/logout")
async def handle_portal_logout(request):
    if not is_portal_same_origin(request):
        return _json({"error": "forbidden_origin"}, status=403)
    key = _request_db_key(request)
    if key:
        await _run(_sync_delete_session, key)
    return _set_cookie(_json({"ok": True}), "", 0)


def register_portal_session_routes(app):
    app.add_routes(routes)
