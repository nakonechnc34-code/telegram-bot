"""Opt-in corporate portal; primary entry has a separate rollout switch."""
import os
from pathlib import Path

from aiohttp import web

from routes.portal_access import role_for
from routes.portal_academy import PREFIX as ACADEMY_PATH, register_academy
from routes.portal_control import PREFIX as CONTROL_PATH, control_scope, register_control
from routes.portal_orders import PREFIX as ORDERS_PATH, orders_role_allowed, register_orders
from routes.portal_sales import PREFIX as SALES_PATH, register_sales, sales_allowed
from routes.portal_schedule import PREFIX as SCHEDULE_PATH, register_schedule, schedule_allowed, primary_shift_manager
from routes.portal_timesheet import PREFIX as TIMESHEET_PATH, register_timesheet
from routes.timesheet import portal_timesheet_allowed
from routes.portal_staff import PREFIX as STAFF_PATH, register_staff
from utils.auth_helpers import academy_allowed
from routes.portal_session import (
    _portal_secret, get_control_guest_session_user, get_portal_session_user, is_portal_host, is_mobile_portal_session,
    register_portal_session_routes,
)
from utils.portal_policy import ENTRY_ACTION, Role, Scope, action_scope


_MOBILE_ASSETS = {
    "/mobile": ("portal-mobile.html", "text/html"),
    "/portal-mobile.css": ("portal-mobile.css", "text/css"),
    "/portal-mobile.js": ("portal-mobile.js", "application/javascript"),
}
_ASSETS = {
    "/portal-pilot": ("portal-pilot.html", "text/html"),
    "/portal-pilot.css": ("portal-pilot.css", "text/css"),
    "/portal-module-launch.js": ("portal-module-launch.js", "application/javascript"),
    "/portal-module.css": ("portal-module.css", "text/css"),
    "/portal-module.js": ("portal-module.js", "application/javascript"),
    "/portal-pilot.js": ("portal-pilot.js", "application/javascript"),
    "/employee-workspace.css": ("employee-workspace.css", "text/css"),
    "/employee-workspace.js": ("employee-workspace.js", "application/javascript"),
    "/portal-pilot/control.js": ("portal-control.js", "application/javascript"),
    "/portal-pilot/control.css": ("portal-control.css", "text/css"),
    "/portal-pilot/sales.js": ("portal-sales.js", "application/javascript"),
    "/portal-pilot/sales.css": ("portal-sales.css", "text/css"),
    "/portal-pilot/timesheet.js": ("portal-timesheet.js", "application/javascript"),
    "/portal-pilot/timesheet.css": ("portal-timesheet.css", "text/css"),
}
_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    ),
}



def module_allowed(user, key):
    role = role_for(user.get("position"), user.get("is_super_admin") is True)
    if key not in ENTRY_ACTION or action_scope(role, ENTRY_ACTION[key]) == Scope.NONE:
        return False
    return key != "academy" or academy_allowed(user)


def orders_allowed(user, key):
    role = role_for(user.get("position"), user.get("is_super_admin") is True)
    return orders_role_allowed(role) and module_allowed(user, key)


def pilot_enabled():
    return os.getenv("WOKKER_PORTAL_PILOT") == "1" and _portal_secret() is not None


def primary_enabled(request):
    return is_portal_host(request) and pilot_enabled() and os.getenv("WOKKER_PORTAL_PRIMARY") == "1"


_DIRECTORY = Path(__file__).resolve().parents[1] / "frontend"


def _phone_entry(request):
    """Choose the default UI only. Browser hints are never an authorization rule."""
    if request.headers.get("Sec-CH-UA-Mobile") == "?1":
        return True
    user_agent = request.headers.get("User-Agent", "")
    return "iPhone" in user_agent or "iPod" in user_agent or (
        "Android" in user_agent and "Mobile" in user_agent
    )


def primary_portal_page(request):
    if not primary_enabled(request):
        return None
    if _phone_entry(request):
        return web.Response(status=303, headers={
            **_HEADERS, "Location": "/mobile", "Vary": "User-Agent, Sec-CH-UA-Mobile",
        })
    headers = {**_HEADERS, "Vary": "User-Agent, Sec-CH-UA-Mobile",
               "Content-Security-Policy": _HEADERS["Content-Security-Policy"] + "; worker-src 'self'; manifest-src 'self'"}
    return web.Response(body=(_DIRECTORY / "portal-pilot.html").read_bytes(),
                        content_type="text/html", charset="utf-8", headers=headers)


def connected_for(user, *, primary=False):
    modules = [key for key in ENTRY_ACTION if module_allowed(user, key)
               and (key != "sales" or sales_allowed(user))
               and (key != "control" or control_scope(user) in {Scope.TERRITORY, Scope.NETWORK})]
    connected = {"academy": ACADEMY_PATH} if "academy" in modules else {}
    if "staff" in modules:
        connected["staff"] = STAFF_PATH
    if orders_allowed(user, "orders"):
        connected["orders"] = ORDERS_PATH
    if sales_allowed(user):
        connected["sales"] = SALES_PATH
    if "control" in modules:
        connected["control"] = CONTROL_PATH
    if schedule_allowed(user) or (primary and primary_shift_manager(user)):
        connected["schedule"] = SCHEDULE_PATH
    if portal_timesheet_allowed(user):
        connected["time"] = TIMESHEET_PATH
    return modules, connected


def register_portal_pilot(app, frontend=None, *, upload_dir=None):
    if not pilot_enabled():
        return False

    directory = frontend or _DIRECTORY

    async def asset(request):
        if not is_portal_host(request):
            return web.Response(status=404, headers=_HEADERS)
        if request.path == "/portal-pilot" and primary_enabled(request):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/"})
        name, mime = _ASSETS[request.path]
        return web.Response(body=(directory / name).read_bytes(), content_type=mime,
                            charset="utf-8", headers=_HEADERS)

    async def mobile_asset(request):
        if not primary_enabled(request):
            return web.Response(status=404, headers=_HEADERS)
        name, mime = _MOBILE_ASSETS[request.path]
        csp = _HEADERS["Content-Security-Policy"] + "; img-src 'self'; manifest-src 'self'; worker-src 'self'"
        return web.Response(body=(directory / name).read_bytes(), content_type=mime,
                            charset="utf-8", headers={**_HEADERS, "Content-Security-Policy": csp})

    async def workspace(request):
        guest = await get_control_guest_session_user(request)
        if guest:
            from routes.control import PORTAL_CONTROL_MOBILE
            return web.json_response({"control_guest": True, "control_mobile": PORTAL_CONTROL_MOBILE},
                                     headers=_HEADERS)
        mobile = is_mobile_portal_session(request)
        if request.path == "/api/portal/mobile/workspace" and (
                not primary_enabled(request) or not mobile):
            return web.json_response({"error": "unauthorized"}, status=401, headers=_HEADERS)
        user = await get_portal_session_user(request)
        if user is None:
            return web.json_response({"error": "unauthorized"}, status=401, headers=_HEADERS)
        primary = primary_enabled(request)
        modules, connected = connected_for(user, primary=primary)
        mobile_link = {}
        if primary:
            from routes.control import (PORTAL_CONTROL_MOBILE, control_allowed, is_mystery_guest,
                                        portal_control_mobile_allowed, portal_control_mobile_enabled)
            from routes.portal_original import original_links
            connected = original_links(user, connected)
            if portal_control_mobile_enabled(request) and portal_control_mobile_allowed(user):
                mobile_link = {"control_mobile": PORTAL_CONTROL_MOBILE}
            elif "control" in modules and control_allowed(user) and not is_mystery_guest(user):
                mobile_link = {"control_mobile": "/control/mobile"}
        if mobile:
            connected.pop("admin", None)
        return web.json_response({
            "name": user.get("full_name") or "",
            "position": user.get("position") or "",
            **({"workdesk_role": role_for(user.get("position"), user.get("is_super_admin") is True).value}
               if primary else {}),
            "preview_modules": modules,
            "connected_modules": connected,
            **mobile_link,
        }, headers=_HEADERS)

    async def workdesk_events(request):
        from db import _run
        from routes.portal_original import original_links
        from routes.portal_workdesk_events import recent_workdesk_events
        from utils.auth_helpers import operations_admin
        user = await get_portal_session_user(request)
        if user is None:
            return web.json_response({"error": "unauthorized"}, status=401, headers=_HEADERS)
        role = role_for(user.get("position"), user.get("is_super_admin") is True)
        if not primary_enabled(request) or role not in {Role.TERRITORY, Role.HR} or (
                role == Role.HR and not operations_admin(user)):
            return web.json_response({"error": "forbidden"}, status=403, headers=_HEADERS)
        _, connected = connected_for(user, primary=True)
        visible = original_links(user, connected)
        return web.json_response({"events": await _run(recent_workdesk_events, user["user_id"],
                                                  role == Role.HR, visible)}, headers=_HEADERS)

    for path in _ASSETS:
        app.router.add_get(path, asset)
    for path in _MOBILE_ASSETS:
        app.router.add_get(path, mobile_asset)
    app.router.add_get("/api/portal/workspace", workspace, allow_head=False)
    app.router.add_get("/api/portal/mobile/workspace", workspace, allow_head=False)
    app.router.add_get("/api/portal/workdesk/events", workdesk_events, allow_head=False)
    register_portal_session_routes(app)
    register_academy(app, directory, module_allowed, upload_dir)
    register_orders(app, directory, orders_allowed)
    register_staff(app, directory, module_allowed, upload_dir)
    register_control(app, directory)
    register_sales(app, directory)
    register_schedule(app, directory)
    register_timesheet(app, directory)
    return True
