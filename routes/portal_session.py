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
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor

from config import SESSION_TTL_DAYS
from db import _run, get_conn
from middleware.rate_limit import get_client_ip
from routes.auth import _sync_get_user_by_login
from utils import employee_first_login as first
from utils import employee_auth_pool
from utils import employee_browser_challenge as challenge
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
_COOKIE_VALUE_RE = re.compile(r"(?:m\.)?[A-Za-z0-9_-]{43}")
_READ_METHODS = frozenset({"GET", "HEAD"})
routes = web.RouteTableDef()
# Dedicated pilots only. Never set on the legacy app.
_OWNER_PILOT = web.AppKey('native_owner_pilot', object)
_EMPLOYEE_PILOT = web.AppKey('native_employee_pilot', object)

def _native_pilot(request):
    owner=request.app.get(_OWNER_PILOT)
    employee=request.app.get(_EMPLOYEE_PILOT)
    if owner is not None and employee is not None:
        raise RuntimeError("HOLD two native auth modes")
    return owner if owner is not None else employee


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


def _sync_rotate_portal_session(user_id, password_hash, previous_key, secret, *, mobile=False):
    cookie = ("m." if mobile else "") + secrets.token_urlsafe(32)
    key = _session_db_key(cookie, secret)
    with employee_auth_pool.sync_connection(get_conn) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Serialize session issuance with password changes/revocation.
            cur.execute(
                "SELECT password_hash, is_fired, position FROM users WHERE user_id = %s FOR UPDATE",
                (user_id,),
            )
            account = cur.fetchone()
            if (not _staff_account(account) or account["password_hash"] != password_hash
                    or first.campaign_pending_locked(cur, user_id)):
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
    if request.method not in _READ_METHODS and not is_portal_same_origin(request):
        return None
    key = _request_db_key(request)
    if not key:
        return None
    pilot = _native_pilot(request)
    if pilot is not None:
        if not pilot.allowed():
            return None
        try:
            return await _run(pilot.session_user, key)
        except DatabaseError:
            return None
    user_id = await _run(_sync_get_session_user, key)
    if user_id is None:
        return None
    current_user = await _run(_sync_get_user, user_id)
    return current_user if _staff_account(current_user) else None


def _json(body, *, status=200):
    return web.json_response(body, status=status, headers={"Cache-Control": "no-store"})


def _set_cookie(response, value, max_age):
    response.set_cookie(
        PORTAL_COOKIE_NAME, value, secure=True, httponly=True,
        samesite="Lax", path="/", max_age=max_age,
    )
    return response


def _set_challenge(response, value, max_age):
    response.set_cookie(challenge.COOKIE, value, secure=True, httponly=True,
                        samesite="Strict", path="/", max_age=max_age)
    return response


async def _first_login_response(request, user, data, secret, mobile):
    if not challenge.enabled() or mobile or is_mobile_portal_session(request) or not _staff_account(user):
        return _json({"error": "first_login_required"}, status=409)
    try:
        if request.cookies.get(challenge.COOKIE):
            await _run(challenge.cancel, request.cookies.get(challenge.COOKIE), secret)
        cookie = await _run(challenge.issue, user["user_id"], data["login"],
                            data["password"], secret, _request_db_key(request))
    except DatabaseError:
        return _json({"error": "portal_unavailable"}, status=503)
    if cookie is None:
        return _json({"error": "invalid_credentials"}, status=401)
    response = _set_cookie(_json({"error": "first_login_required", "browser_challenge": True}, status=409), "", 0)
    return _set_challenge(response, cookie, challenge.TTL)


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
    pilot = _native_pilot(request)
    if pilot is not None:
        if not pilot.allowed():
            return _json({"error": "portal_unavailable"}, status=503)
        try:
            user = await _run(pilot.login_user, data["login"])
            stored_hash = (user or {}).get("password_hash") or ""
            if (not user or stored_hash == first.PENDING_PASSWORD
                    or not await _run(verify_password, data["password"], stored_hash)):
                return _json({"error": "invalid_credentials"}, status=401)
            cookie = await _run(pilot.rotate, user["user_id"], stored_hash,
                                _request_db_key(request), secret,
                                mobile or is_mobile_portal_session(request))
            if cookie is None:
                return _json({"error": "invalid_credentials"}, status=401)
            _reset_rate_limit(ip)
            return _set_cookie(_json({"ok": True}), cookie, _COOKIE_MAX_AGE)
        except DatabaseError:
            return _json({"error": "portal_unavailable"}, status=503)
    user = await _run(_sync_get_user_by_login, data["login"])
    stored_hash = (user or {}).get("password_hash") or ""
    if first.enabled() and stored_hash == first.PENDING_PASSWORD:
        try:
            if await _run(first.matches, user, data["password"]):
                return await _first_login_response(request, user, data, secret, mobile)
        except DatabaseError:
            return _json({"error": "portal_unavailable"}, status=503)
        return _json({"error": "invalid_credentials"}, status=401)
    if not user or not await _run(verify_password, data["password"], stored_hash):
        return _json({"error": "invalid_credentials"}, status=401)
    if first.campaign_enabled() and await _run(first.campaign_required, user):
        return await _first_login_response(request, user, data, secret, mobile)
    old_challenge = request.cookies.get(challenge.COOKIE) if challenge.enabled() else None
    if old_challenge:
        try:
            await _run(challenge.cancel, old_challenge, secret)
        except DatabaseError:
            return _set_challenge(_json({"error": "portal_unavailable"}, status=503), "", 0)
    if not _staff_account(user):
        from routes.control import issue_portal_guest_session, set_resume_cookie
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request):
            return _json({"error": "forbidden"}, status=403)
        token = await issue_portal_guest_session(request, user)
        if not token:
            return _json({"error": "forbidden"}, status=403)
        previous_key = _request_db_key(request)
        if previous_key:
            await _run(_sync_delete_session, previous_key)
        _reset_rate_limit(ip)
        response = _set_cookie(_json({"ok": True, "control_guest": True}), "", 0)
        if old_challenge:
            _set_challenge(response, "", 0)
        return set_resume_cookie(response, "mobile", token)
    _reset_rate_limit(ip)
    previous_key = _request_db_key(request)
    if mobile or is_mobile_portal_session(request):
        from functools import partial
        # A re-login from the desktop endpoint must not upgrade a mobile cookie.
        rotate = partial(_sync_rotate_portal_session, mobile=True)
    else:
        rotate = _sync_rotate_portal_session
    cookie = await _run(rotate, user["user_id"], stored_hash, previous_key, secret)
    if cookie is None:
        return _json({"error": "invalid_credentials"}, status=401)
    response = _set_cookie(_json({"ok": True}), cookie, _COOKIE_MAX_AGE)
    return _set_challenge(response, "", 0) if old_challenge else response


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
    pilot = _native_pilot(request)
    if pilot is not None:
        try:
            if key:
                await _run(pilot.logout, key)
        except DatabaseError:
            return _json({"error": "portal_unavailable"}, status=503)
        return _set_cookie(_json({"ok": True}), "", 0)
    if key:
        await _run(_sync_delete_session, key)
    response = _set_cookie(_json({"ok": True}), "", 0)
    if challenge.enabled() and request.cookies.get(challenge.COOKIE):
        try:
            await _run(challenge.cancel, request.cookies.get(challenge.COOKIE), _portal_secret())
        except DatabaseError:
            return _set_challenge(_set_cookie(_json({"error": "portal_unavailable"}, status=503), "", 0), "", 0)
        return _set_challenge(response, "", 0)
    return response


def register_portal_session_routes(app, *, owner_pilot=None, employee_pilot=None):
    if owner_pilot is not None and employee_pilot is not None:
        raise TypeError("two native auth modes")
    if employee_pilot is not None:
        from utils.native_employee_pilot import NativeEmployeePilot
        if not isinstance(employee_pilot, NativeEmployeePilot):
            raise TypeError("invalid native employee auth")
        app[_EMPLOYEE_PILOT] = employee_pilot
    if owner_pilot is not None:
        from utils.native_owner_pilot import NativeOwnerPilot
        if not isinstance(owner_pilot, NativeOwnerPilot):
            raise TypeError('invalid native owner pilot')
        app[_OWNER_PILOT] = owner_pilot
    app.add_routes(routes)
