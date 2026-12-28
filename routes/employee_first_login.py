"""Desktop/iPhone activation; Android can use this page before app sign-in."""
from pathlib import Path

from aiohttp import web
from psycopg2 import Error as DatabaseError

from db import _run
from middleware.rate_limit import get_client_ip
from routes.auth import _sync_get_user_by_login
from routes.portal_session import (is_portal_host, is_portal_same_origin, _portal_secret,
                                   _session_db_key, _set_cookie, _set_challenge, _COOKIE_MAX_AGE)
from utils import login_shared_limit
from utils import employee_first_login as first
from utils import employee_browser_challenge as challenge
import secrets
from utils.security import _check_rate_limit, validate_login_data

routes = web.RouteTableDef()
_FRONT = Path(__file__).resolve().parents[1] / "frontend"
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def reply(body, status=200):
    return web.json_response(body, status=status, headers=_HEADERS)


@routes.get("/first-login")
async def first_login_page(request):
    if not (first.enabled() or first.campaign_enabled()) or not is_portal_host(request):
        return reply({"error": "unavailable"}, 404)
    return web.FileResponse(_FRONT / "employee-first-login.html", headers=_HEADERS)


@routes.get("/employee-first-login.js")
async def first_login_script(request):
    if not (first.enabled() or first.campaign_enabled()) or not is_portal_host(request):
        return reply({"error": "unavailable"}, 404)
    return web.FileResponse(_FRONT / "employee-first-login.js", headers=_HEADERS)


@routes.post("/api/portal/first-login")
async def set_first_password(request):
    if not (first.enabled() or first.campaign_enabled()) or not is_portal_host(request):
        return reply({"error": "unavailable"}, 404)
    if not is_portal_same_origin(request):
        return reply({"error": "forbidden_origin"}, 403)
    if request.content_type != "application/json":
        return reply({"error": "invalid_data"}, 400)
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return reply({"error": "invalid_data"}, 400)
    if not isinstance(body, dict) or set(body) != {"login", "password", "new_password"}:
        return reply({"error": "invalid_data"}, 400)
    data, error = validate_login_data(body)
    permanent = body["new_password"]
    if error or len(data["password"]) > 1024:
        return reply({"error": "invalid_credentials"}, 401)
    if (not isinstance(permanent, str) or not 12 <= len(permanent) <= 128
            or not permanent.strip() or permanent == data["password"]):
        return reply({"error": "invalid_new_password"}, 400)
    allowed, _reservation, unavailable = await login_shared_limit.admit(
        get_client_ip(request), _check_rate_limit)
    if unavailable:
        return reply({"error": "unavailable"}, 503)
    if not allowed:
        return reply({"error": "too_many_attempts"}, 429)
    # First-login attempts historically stay charged even after success.
    # Do not reset the shared quota here.
    try:
        user = await _run(_sync_get_user_by_login, data["login"])
        if user and user.get("password_hash") == first.PENDING_PASSWORD:
            ok = first.enabled() and await _run(first.activate, user, data["password"], permanent)
        else:
            ok = await _run(first.activate_campaign, user, data["password"], permanent)
    except DatabaseError:
        return reply({"error": "unavailable"}, 503)
    return reply({"ok": True}) if ok else reply({"error": "invalid_credentials"}, 401)


def _browser_enabled(request):
    return challenge.enabled() and is_portal_host(request)


@routes.get("/first-login/change")
async def browser_change_page(request):
    if not _browser_enabled(request):
        return reply({"error": "unavailable"}, 404)
    return web.FileResponse(_FRONT / "employee-first-login-browser.html", headers=_HEADERS)


@routes.get("/employee-first-login-browser.js")
async def browser_change_script(request):
    if not _browser_enabled(request):
        return reply({"error": "unavailable"}, 404)
    return web.FileResponse(_FRONT / "employee-first-login-browser.js", headers=_HEADERS)


@routes.get("/api/portal/first-login-challenge", allow_head=False)
async def browser_change_status(request):
    if not _browser_enabled(request):
        return reply({"error": "unavailable"}, 404)
    # Status is not a session and contains no identity or private account data.
    try:
        ok = await _run(challenge.available, request.cookies.get(challenge.COOKIE), _portal_secret())
    except DatabaseError:
        return reply({"error": "unavailable"}, 503)
    return reply({"ok": True}) if ok else _set_challenge(reply({"error": "invalid_challenge"}, 401), "", 0)


@routes.delete("/api/portal/first-login-challenge")
async def browser_change_cancel(request):
    if not _browser_enabled(request):
        return reply({"error": "unavailable"}, 404)
    if not is_portal_same_origin(request):
        return reply({"error": "forbidden_origin"}, 403)
    try:
        await _run(challenge.cancel, request.cookies.get(challenge.COOKIE), _portal_secret())
    except DatabaseError:
        return reply({"error": "unavailable"}, 503)
    return _set_challenge(reply({"ok": True}), "", 0)


@routes.post("/api/portal/first-login-challenge")
async def browser_change_complete(request):
    if not _browser_enabled(request):
        return reply({"error": "unavailable"}, 404)
    if not is_portal_same_origin(request):
        return reply({"error": "forbidden_origin"}, 403)
    secret = _portal_secret()
    if secret is None:
        return reply({"error": "unavailable"}, 503)
    if request.content_type != "application/json":
        return reply({"error": "invalid_data"}, 400)
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return reply({"error": "invalid_data"}, 400)
    permanent = body.get("new_password") if isinstance(body, dict) and set(body)=={"new_password"} else None
    if not isinstance(permanent,str) or not 12<=len(permanent)<=128 or not permanent.strip():
        return reply({"error": "invalid_new_password"}, 400)
    allowed, _reservation, unavailable = await login_shared_limit.admit(
        get_client_ip(request), _check_rate_limit)
    if unavailable:
        return reply({"error": "unavailable"}, 503)
    if not allowed:
        return reply({"error": "too_many_attempts"}, 429)
    # First-login attempts historically stay charged even after success.
    # Do not reset the shared quota here.
    session_cookie = secrets.token_urlsafe(32)
    session_key = _session_db_key(session_cookie, secret)
    try:
        outcome = await _run(challenge.complete, request.cookies.get(challenge.COOKIE),
                             permanent, secret, session_key)
    except DatabaseError:
        return reply({"error": "unavailable"}, 503)
    if outcome == "ok":
        response = _set_cookie(reply({"ok": True}),session_cookie,_COOKIE_MAX_AGE)
        return _set_challenge(response,"",0)
    if outcome == "same":
        return reply({"error": "invalid_new_password"},400)
    return _set_challenge(reply({"error": "invalid_challenge"},401),"",0)
