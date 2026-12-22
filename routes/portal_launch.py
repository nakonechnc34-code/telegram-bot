"""Portal-only browser document entry; existing module APIs keep their own rules."""
import hashlib
import hmac
import os
import re
import secrets
import time

from aiohttp import web

from routes.portal_original import SALES_WORKSPACE
from routes.portal_session import (
    PORTAL_ORIGIN, _COOKIE_MAX_AGE, _portal_secret, _request_db_key, get_portal_session_user,
    is_mobile_portal_session, is_portal_host, is_portal_same_origin,
)

DESTINATIONS = {"/sales": "sales", "/sales/mobile": "sales", "/admin": "admin",
                "/schedule": "schedule", "/timesheet": "time", "/mobile/control": "control"}
LEGACY_CONTROL_MOBILE = "/control/mobile"
_ALIASES = frozenset({"/portal-pilot/sales", "/portal-pilot/schedule", "/portal-pilot/timesheet"})
_COOKIE = "__Host-wokker_open"
_TICKET_TTL = 20
_SALES_LEASE_COOKIE = "__Host-wokker_sales_workspace"
_SCHEDULE_LEASE_COOKIE = "__Host-wokker_schedule_workspace"
# The continuation cannot authorize anything beyond the existing live portal session.
# Its browser deadline must not expire earlier than that session just because Sales opened.
_SALES_LEASE_TTL = _COOKIE_MAX_AGE
_TICKET = re.compile(r"[0-9]{1,12}\.[A-Za-z0-9_-]{22}\.[0-9a-f]{64}")
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def _redirect(location="/"):
    return web.Response(status=303, headers={**_HEADERS, "Location": location})


def _set_ticket(response, ticket, *, age):
    response.set_cookie(_COOKIE, ticket, max_age=age, httponly=True, secure=True,
                        samesite="Strict", path="/")
    return response


def _mac(secret, session_key, destination, signed):
    payload = "\x00".join(("wokker-module-entry-v1", session_key, destination, signed)).encode("ascii")
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


def _issue_ticket(secret, session_key, destination):
    signed = f"{int(time.time()) + _TICKET_TTL}.{secrets.token_urlsafe(16)}"
    return f"{signed}.{_mac(secret, session_key, destination, signed)}"


def _valid_ticket(request):
    secret, session_key = _portal_secret(), _request_db_key(request)
    ticket = request.cookies.get(_COOKIE, "")
    if not (secret and session_key and _TICKET.fullmatch(ticket)):
        return False
    deadline, _, digest = ticket.split(".")
    return (0 < int(deadline) - int(time.time()) <= _TICKET_TTL and
            hmac.compare_digest(digest, _mac(secret, session_key, request.path, ticket.rsplit(".", 1)[0])))


def _set_sales_lease(response, value, *, age):
    response.set_cookie(_SALES_LEASE_COOKIE, value, max_age=age, httponly=True, secure=True,
                        samesite="Strict", path="/")
    response.headers.update(_HEADERS)
    return response


def _sales_lease_mac(secret, session_key, signed):
    payload = "\x00".join(("wokker-sales-workspace-v1", session_key, SALES_WORKSPACE, signed)).encode("ascii")
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


def _issue_sales_lease(request, response):
    secret, key = _portal_secret(), _request_db_key(request)
    if not secret or not key or is_mobile_portal_session(request):
        return _redirect()
    signed = f"{int(time.time()) + _SALES_LEASE_TTL}.{secrets.token_urlsafe(16)}"
    lease = f"{signed}.{_sales_lease_mac(secret, key, signed)}"
    return _set_sales_lease(response, lease, age=_SALES_LEASE_TTL)


def _valid_sales_lease(request):
    secret, key = _portal_secret(), _request_db_key(request)
    lease = request.cookies.get(_SALES_LEASE_COOKIE, "")
    if not (secret and key and not is_mobile_portal_session(request) and _TICKET.fullmatch(lease)):
        return False
    deadline, _, digest = lease.split(".")
    return (0 < int(deadline) - int(time.time()) <= _SALES_LEASE_TTL and
            hmac.compare_digest(digest, _sales_lease_mac(secret, key, lease.rsplit(".", 1)[0])))


def _set_schedule_lease(response, value, *, age):
    response.set_cookie(_SCHEDULE_LEASE_COOKIE, value, max_age=age, httponly=True, secure=True,
                        samesite="Strict", path="/")
    response.headers.update(_HEADERS)
    return response


def _schedule_lease_mac(secret, session_key, signed):
    # Separate signing purpose: a reload grant is never a module launch ticket.
    return _mac(secret, session_key, "/schedule", "desktop-reload:" + signed)


def _issue_schedule_lease(request, response):
    secret, key = _portal_secret(), _request_db_key(request)
    if response.status != 200 or not secret or not key or is_mobile_portal_session(request):
        return response
    signed = f"{int(time.time()) + _COOKIE_MAX_AGE}.{secrets.token_urlsafe(16)}"
    lease = f"{signed}.{_schedule_lease_mac(secret, key, signed)}"
    return _set_schedule_lease(response, lease, age=_COOKIE_MAX_AGE)


def _valid_schedule_lease(request):
    secret, key = _portal_secret(), _request_db_key(request)
    lease = request.cookies.get(_SCHEDULE_LEASE_COOKIE, "")
    if not (secret and key and not is_mobile_portal_session(request) and _TICKET.fullmatch(lease)):
        return False
    deadline, _, digest = lease.split(".")
    return (0 < int(deadline) - int(time.time()) <= _COOKIE_MAX_AGE and
            hmac.compare_digest(digest, _schedule_lease_mac(secret, key, lease.rsplit(".", 1)[0])))


def _entry_active():
    from routes.portal_pilot import pilot_enabled
    return pilot_enabled() and os.getenv("WOKKER_PORTAL_PRIMARY") == "1"


async def _module_allowed(request, destination):
    if is_mobile_portal_session(request) and destination in {"/admin", "/sales"}:
        return False
    user = await get_portal_session_user(request)
    if user is None:
        return False
    if destination in {"/sales", "/sales/mobile"}:
        from routes.sales import is_ordinary_standards_specialist, standards_sales_read_allowed
        if is_ordinary_standards_specialist(user):
            return destination == "/sales/mobile" and standards_sales_read_allowed(user)
    if destination == "/mobile/control":
        from routes.portal_control import standards_reports_allowed, territory_mobile_reports_allowed
        from routes.portal_control_mobile import allowed
        return is_mobile_portal_session(request) and (
            allowed(user) or territory_mobile_reports_allowed(user) or standards_reports_allowed(user))
    if destination == LEGACY_CONTROL_MOBILE:
        from routes.control import control_allowed, is_mystery_guest
        from routes.portal_control import territory_mobile_reports_allowed
        from routes.portal_control_mobile import allowed
        from routes.portal_pilot import connected_for
        # Mirror workspace_payload in portal_pilot. Its desktop-cookie payload can
        # expose this fallback to the coarse-pointer view of the primary home.
        # The owner and territorial read-only bridge replaces it for mobile cookies.
        if not control_allowed(user) or is_mystery_guest(user):
            return False
        if is_mobile_portal_session(request) and (allowed(user) or territory_mobile_reports_allowed(user)):
            return False
        modules, _ = connected_for(user, primary=True)
        return "control" in modules
    from routes.portal_original import original_links
    from routes.portal_pilot import connected_for
    key = DESTINATIONS[destination]
    _, connected = connected_for(user, primary=True)
    return original_links(user, connected).get(key) == ("/sales" if destination == "/sales/mobile" else destination)


async def launch_module(request):
    if not _entry_active() or not is_portal_host(request):
        return web.Response(status=404, headers=_HEADERS)
    if (not is_portal_same_origin(request) or
            request.headers.getall("Sec-Fetch-Mode", []) not in ([], ["navigate"])):
        return web.Response(status=403, headers=_HEADERS)
    if request.content_type != "application/x-www-form-urlencoded" or not 0 < (request.content_length or 0) <= 128:
        return _redirect()
    data = await request.post()
    destinations = data.getall("destination", [])
    if (set(data) != {"destination"} or len(destinations) != 1
            or (destinations[0] not in DESTINATIONS and destinations[0] != LEGACY_CONTROL_MOBILE)):
        return _redirect()
    destination = destinations[0]
    if not await _module_allowed(request, destination):
        return _redirect()
    secret, session_key = _portal_secret(), _request_db_key(request)
    if not secret or not session_key:
        return _redirect()
    return _set_ticket(_redirect(destination), _issue_ticket(secret, session_key, destination), age=_TICKET_TTL)


async def return_from_sales(request):
    if not _entry_active() or not is_portal_host(request):
        return web.Response(status=404, headers=_HEADERS)
    if not is_portal_same_origin(request) or request.query_string:
        return web.Response(status=403, headers=_HEADERS)
    return _set_sales_lease(_redirect(), "", age=0)


@web.middleware
async def browser_portal_gate(request, handler):
    read = request.method in {"GET", "HEAD"}
    path = request.path.rstrip("/") or "/"
    if path == SALES_WORKSPACE:
        if not is_portal_host(request):
            return _redirect(PORTAL_ORIGIN + "/")
        if (read and request.method == "GET" and request.path == SALES_WORKSPACE
                and _entry_active() and not request.query_string and _valid_sales_lease(request)
                and await _module_allowed(request, "/sales")):
            request["portal_module_launch"] = True
            return await handler(request)
        return _redirect()
    if (request.method == "POST" and path == "/api/portal/logout"
            and is_portal_same_origin(request)
            and any(request.cookies.get(c) for c in (_SALES_LEASE_COOKIE, _SCHEDULE_LEASE_COOKIE))):
        response = await handler(request)
        if request.cookies.get(_SALES_LEASE_COOKIE):
            _set_sales_lease(response, "", age=0)
        if request.cookies.get(_SCHEDULE_LEASE_COOKIE):
            _set_schedule_lease(response, "", age=0)
        return response
    if not read or not _entry_active():
        return await handler(request)
    legacy_mobile = path == LEGACY_CONTROL_MOBILE
    if path not in DESTINATIONS and path not in _ALIASES and not legacy_mobile:
        return await handler(request)
    home = "/mobile" if legacy_mobile else "/"
    if not is_portal_host(request):
        return _redirect(PORTAL_ORIGIN + home)
    if path == "/admin" and is_mobile_portal_session(request):
        return await handler(request)
    launch = _valid_ticket(request) if request.method == "GET" else False
    schedule_reload = (request.method == "GET" and request.path == "/schedule"
                       and not request.query_string and not launch and _valid_schedule_lease(request))
    if (request.method == "GET" and (request.path in DESTINATIONS or request.path == LEGACY_CONTROL_MOBILE)
            and not request.query_string and (launch or schedule_reload) and await _module_allowed(request, request.path)):
        if request.path == "/sales":
            response = _issue_sales_lease(request, _redirect(SALES_WORKSPACE))
        else:
            request["portal_module_launch"] = True
            response = await handler(request)
            if request.path == "/schedule":
                response.headers.update(_HEADERS)
                if launch:
                    _issue_schedule_lease(request, response)
    else:
        response = _redirect(home)
    if request.cookies.get(_COOKIE):
        return _set_ticket(response, "", age=0)
    return response
