"""Opt-in corporate portal; primary entry has a separate rollout switch."""
import json
import logging
import os
import time
from html import escape
from pathlib import Path
from routes.portal_desktop_holiday import desktop_holiday_window, with_desktop_holiday
from routes.portal_holiday import WEB_START, iphone_vitrine_policy, mobile_vitrine_policy, mobile_vitrine_enabled
from routes.portal_winter_art import REVISIONS as _PUBLIC_MOBILE_ART_REVISIONS, artwork, decorate, preload, winter_styles

from aiohttp import web

from routes import mobile_week, schedule_roster
from routes.mobile_medbooks import capability as medbooks_capability, register_pwa_medbooks

from routes.portal_access import role_for
from routes.portal_academy import PREFIX as ACADEMY_PATH, register_academy
from routes.portal_control import PREFIX as CONTROL_PATH, control_scope, register_control
from routes.portal_orders import PREFIX as ORDERS_PATH, orders_role_allowed, register_orders
from routes.portal_control_mobile import (
    PATH as CONTROL_MOBILE_PORTAL_PATH, allowed as control_mobile_portal_allowed, register_portal_control_mobile,
)
from routes.portal_sales import PREFIX as SALES_PATH, register_sales, sales_allowed
from routes.portal_schedule import PREFIX as SCHEDULE_PATH, register_schedule
from utils.schedule_access import schedule_allowed
from routes.portal_timesheet import PREFIX as TIMESHEET_PATH, register_timesheet
from routes.timesheet import portal_timesheet_allowed
from routes.portal_staff import PREFIX as STAFF_PATH, register_staff
from utils.auth_helpers import academy_allowed
from routes.portal_session import (
    _portal_secret, _request_db_key, get_portal_session_user, is_portal_host, is_mobile_portal_session,
    register_portal_session_routes,
)
from utils.portal_policy import ENTRY_ACTION, Role, Scope, action_scope
from utils.portal_staff_orders_policy import staff_module_allowed


_MOBILE_ASSETS = {
    "/mobile": ("portal-mobile.html", "text/html"),
    "/portal-mobile.css": ("portal-mobile.css", "text/css"),
    "/portal-mobile.js": ("portal-mobile.js", "application/javascript"),
    "/portal-vitrine-v1.js": ("portal-vitrine-v1.js", "application/javascript"),
    "/portal-vitrine-v1.css": ("portal-vitrine-v1.css", "text/css"),
    "/portal-vitrine-v1/tree.webp": ("workdesk-fir-cutout.webp", "image/webp"),
    **{f"/portal-vitrine-v1/{name}.png": (f"{name}.png", "image/png")
       for name in ("login-fir", "home-fir", "login-gifts", "home-gifts")},
}
# Exact immutable public artwork only. This allowlist must not include working data or shells.
_DESKTOP_HOLIDAY_ASSETS = {
    "/portal-desktop-holiday-v1.css": ("portal-desktop-holiday-v1.css", "text/css"),
    "/portal-desktop-holiday-v1.js": ("portal-desktop-holiday-v1.js", "application/javascript"),
    "/portal-desktop-holiday-v1/tree.webp": ("workdesk-fir-cutout.webp", "image/webp"),
    **{f"/portal-desktop-holiday-v1/{name}.png": (f"{name}.png", "image/png")
       for name in ("login-fir", "home-fir", "login-gifts", "home-gifts")},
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
    if key == "staff":
        return staff_module_allowed(user)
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


_LOG = logging.getLogger(__name__)
_DIRECTORY = Path(__file__).resolve().parents[1] / "frontend"
_MOBILE_BOOT = b'<meta name="wokker-mobile-boot" content="">'
_MOBILE_KITCHEN_POSITIONS = {"повар холодного цеха", "повар горячего цеха"}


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
    document, holiday = with_desktop_holiday((_DIRECTORY / "portal-pilot.html").read_bytes(), home=bool(_request_db_key(request)))
    if holiday:
        headers["Content-Security-Policy"] += "; img-src 'self'"
    return web.Response(body=document, content_type="text/html", charset="utf-8", headers=headers)


def connected_for(user, *, primary=False):
    modules = [key for key in ENTRY_ACTION if module_allowed(user, key)
               and (key != "sales" or sales_allowed(user))
               and (key != "control" or control_scope(user) in {Scope.TERRITORY, Scope.NETWORK})]
    connected = {"academy": ACADEMY_PATH} if "academy" in modules else {}
    if "staff" in modules:
        connected["staff"] = STAFF_PATH
    if orders_allowed(user, "orders"):
        connected["orders"] = ORDERS_PATH
    from routes.sales import standards_sales_read_allowed
    if sales_allowed(user) and (primary or not standards_sales_read_allowed(user)):
        connected["sales"] = SALES_PATH
    if "control" in modules:
        connected["control"] = CONTROL_PATH
    if schedule_allowed(user):
        connected["schedule"] = SCHEDULE_PATH
    if portal_timesheet_allowed(user):
        connected["time"] = TIMESHEET_PATH
    return modules, connected


def register_portal_pilot(app, frontend=None, *, upload_dir=None, owner_pilot=None, employee_pilot=None, employee_workspace_filter=None, isolated_sales_mount=False, employee_personal_navigation=None, employee_module_registry=None):
    if type(isolated_sales_mount) is not bool or (isolated_sales_mount and (employee_pilot is None or employee_workspace_filter is None)):
        raise TypeError('isolated Sales requires explicit native employee scope')
    if employee_workspace_filter is not None and employee_pilot is None:
        raise TypeError('employee workspace scope requires native employee auth')
    if employee_personal_navigation is not None and (employee_pilot is None or not callable(employee_personal_navigation)):
        raise TypeError('employee personal navigation requires native employee auth')
    if employee_module_registry is not None and (employee_pilot is None or not callable(getattr(employee_module_registry,'web',None))):
        raise TypeError('employee module registry requires native employee auth')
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

    def winter_css(request, mobile, data, headers):
        if request.query_string == "bundle=1":
            base = "portal-mobile.css" if mobile else "portal-pilot.css"
            data = (directory / base).read_bytes() + b"\n" + data
        # Compression is negotiated once by app.gzip_middleware. Scheduling
        # aiohttp compression here would compress that already encoded body again.
        return web.Response(body=data + artwork(mobile)[1], content_type="text/css", headers=headers)

    async def desktop_holiday_asset(request):
        if not primary_enabled(request):
            return web.Response(status=404, headers=_HEADERS)
        name, mime = _DESKTOP_HOLIDAY_ASSETS[request.path]
        data = (directory / name).read_bytes()
        if mime == "text/css":
            return winter_css(request, False, data, _HEADERS)
        return web.Response(body=data, content_type=mime, headers=_HEADERS)

    async def desktop_holiday_status(request):
        if not primary_enabled(request) or _phone_entry(request):
            return web.Response(status=404, headers=_HEADERS)
        now = time.time_ns() // 1_000_000
        window = desktop_holiday_window(now)
        return web.json_response({"serverNowMs": now, "window": window}, headers=_HEADERS)

    async def mobile_asset(request):
        if not primary_enabled(request):
            return web.Response(status=404, headers=_HEADERS)
        name, mime = _MOBILE_ASSETS[request.path]
        csp = _HEADERS["Content-Security-Policy"] + "; img-src 'self'; manifest-src 'self'; worker-src 'self'"
        headers = {**_HEADERS, "Content-Security-Policy": csp}
        revision = _PUBLIC_MOBILE_ART_REVISIONS.get(request.path)
        if (revision and request.query_string == f"v={revision}"
                and "Authorization" not in request.headers):
            headers["Cache-Control"] = "public, max-age=31536000, immutable"
        if request.path == "/mobile":
            headers["Vary"] = "Cookie"
        document = (directory / name).read_bytes()
        if name == "portal-vitrine-v1.css":
            return winter_css(request, True, document, headers)
        if request.path == "/mobile" and request.method == "GET" and _MOBILE_BOOT in document:
            # Fresh mobile-session check; no identity or working data in the document.
            # No-store and an inert escaped attribute, never inline executable JSON.
            payload = None
            if is_mobile_portal_session(request):
                try:
                    user = await get_portal_session_user(request)
                except Exception as exc:
                    # Preserve the static shell and the existing API retry/error
                    # behavior if the session store is temporarily unavailable.
                    _LOG.warning("Mobile workspace bootstrap failed (%s)", type(exc).__name__)
                    return web.Response(body=document, content_type=mime, charset="utf-8",
                                        headers=headers)
                if user is not None:
                    workspace = await workspace_payload(user, primary=True, mobile=True,
                                                        session_key=_request_db_key(request))
                    position = " ".join(workspace["position"].lower().split())
                    payload = {
                        "workdesk_role": workspace["workdesk_role"],
                        "connected_modules": workspace["connected_modules"],
                        **({"held_modules": workspace["held_modules"]} if employee_pilot is not None else {}),
                        **({"personal_navigation": workspace["personal_navigation"]} if "personal_navigation" in workspace else {}),
                        "kitchen_schedule_preview": employee_pilot is None and position in _MOBILE_KITCHEN_POSITIONS,
                        **({"control_mobile": workspace["control_mobile"]}
                           if "control_mobile" in workspace else {}),
                    }
            ua = request.headers.get("User-Agent", "")
            if ("iPhone" in ua or "iPod" in ua) and mobile_vitrine_enabled(time.time_ns()//1_000_000):
                headers["Vary"] = "Cookie, User-Agent"
                document = winter_styles(decorate(document, True), True)
                document = document.replace(b"<!--winter:policy-->", b'<script defer src="/portal-vitrine-v1.js?v=7"></script>')
                now = time.time_ns() // 1_000_000
                if now >= WEB_START:
                    scene = "home" if payload is not None else "login"
                    attrs = f'<html data-winter-now="{now}" data-vitrine="{scene}" data-portal-iphone-entry '
                    document = document.replace(b"<html ", attrs.encode("ascii"), 1)
                    document = document.replace(b"</head>", preload(payload is not None, True) + b"</head>", 1)
            encoded = escape(json.dumps(payload, ensure_ascii=True, separators=(",", ":")), quote=True)
            document = document.replace(_MOBILE_BOOT,
                                        f'<meta name="wokker-mobile-boot" content="{encoded}">'.encode("ascii"), 1)
        # Do not enable a second compression pass after gzip_middleware.
        return web.Response(body=document, content_type=mime, charset="utf-8", headers=headers)

    async def workspace_payload(user, *, primary, mobile, session_key):
        modules, connected = connected_for(user, primary=primary)
        # Native employee pilot has no legacy operational reads. Apply the same
        # filter before BOTH workspace JSON and mobile embedded bootstrap.
        if employee_pilot is not None:
            from routes.portal_original import original_links
            prior_links = original_links(user, connected) if primary else connected
            if employee_module_registry is not None:
                registered=await employee_module_registry.web(user,prior_links,mobile)
                return {"name":user.get("full_name") or "","position":user.get("position") or "",
                    "workdesk_role":role_for(user.get("position"),user.get("is_super_admin") is True).value,
                    **registered,
                    **({"personal_navigation":employee_personal_navigation(user,mobile)} if employee_personal_navigation is not None else {})}
            prior = prior_links.get("sales")
            released = {}
            if employee_workspace_filter is not None and prior in ("/sales", "/sales/mobile"):
                link = await employee_workspace_filter(user, prior, mobile)
                if link in ("/sales", "/sales/mobile"):
                    released["sales"] = link
            return {"name": user.get("full_name") or "", "position": user.get("position") or "",
                    "workdesk_role": role_for(user.get("position"), user.get("is_super_admin") is True).value,
                    "preview_modules": list(released), "connected_modules": released,
                    **({"personal_navigation": employee_personal_navigation(user,mobile)} if employee_personal_navigation is not None else {}),
                    "held_modules": sorted(set(prior_links).intersection({"staff","academy","orders","sales","time","schedule","control","medbooks","admin"})-set(released))}
        extras = {}
        if primary:
            from routes.control import control_allowed, is_mystery_guest
            from routes.portal_original import original_links
            connected = original_links(user, connected)
            if not mobile:
                from routes.portal_control import STANDARDS_REPORTS, standards_reports_allowed
                from routes.sales import standards_sales_read_allowed
                if standards_sales_read_allowed(user) and "sales" in connected:
                    connected["sales"] = "/sales/mobile"
                if standards_reports_allowed(user):
                    connected["control"] = STANDARDS_REPORTS
                    if "control" not in modules:
                        modules.append("control")
            if "control" in modules and control_allowed(user) and not is_mystery_guest(user):
                extras["control_mobile"] = (
                    CONTROL_MOBILE_PORTAL_PATH if mobile and control_mobile_portal_allowed(user) else "/control/mobile"
                )
        if primary and mobile:
            from routes.portal_control_mobile import executor_kind
            if executor_kind(user) is not None:
                connected["control"] = CONTROL_MOBILE_PORTAL_PATH
                if "control" not in modules:
                    modules.append("control")
                extras["control_mobile"] = CONTROL_MOBILE_PORTAL_PATH
        if mobile:
            connected.pop("admin", None)
            if primary and session_key and "staff" in connected:
                from routes.portal_ios_news import public_key_for, schedule_enrollment
                key = public_key_for(user)
                if key:
                    connected["ios_news_push"] = {"public_key": key}
                    if schedule_enrollment() and mobile_week.candidate(user):
                        connected["ios_news_push"]["schedule"] = True
                        from utils.wokker_notification_contract import V7_POINT_CAPABILITY, v7_point_enabled
                        if v7_point_enabled(os.environ):
                            connected["ios_news_push"]["point_capability"] = V7_POINT_CAPABILITY
            if primary and session_key and "staff" in connected and schedule_roster.candidate(user):
                connected["team_schedule"] = schedule_roster.API_PATH
                connected["team_schedule_today"] = True
            from routes import schedule_roster_v7 as v7
            if primary and session_key and "staff" in connected and v7.candidate(user):
                connected["team_schedule_v7"] = v7.API_PATH
                if v7.is_manager(user):
                    connected["team_schedule_v7_single_restaurant"] = True
        if primary and (mobile or "schedule" not in connected) and await mobile_week.advertised(
                user, session_key, legacy_possible=mobile and "staff" in connected):
            connected["personal_week"] = ("/api/portal/mobile/personal-week" if mobile
                                          else "/api/portal/desktop/personal-week")
        if primary and medbooks_capability(user):
            connected["medbooks"] = "/mobile/medbooks" if mobile else "/medbooks"
        return {
            "name": user.get("full_name") or "",
            "position": user.get("position") or "",
            **({"workdesk_role": role_for(user.get("position"), user.get("is_super_admin") is True).value}
               if primary else {}),
            "preview_modules": modules,
            "connected_modules": connected,
            **extras,
        }

    async def workspace(request):
        mobile = is_mobile_portal_session(request)
        if request.path == "/api/portal/mobile/workspace" and (
                not primary_enabled(request) or not mobile):
            return web.json_response({"error": "unauthorized"}, status=401, headers=_HEADERS)
        user = await get_portal_session_user(request)
        if user is None:
            return web.json_response({"error": "unauthorized"}, status=401, headers=_HEADERS)
        primary = primary_enabled(request)
        return web.json_response(await workspace_payload(user, primary=primary, mobile=mobile,
                                                         session_key=_request_db_key(request)), headers=_HEADERS)

    async def personal_week(request):
        desktop = request.path.startswith("/api/portal/desktop/")
        mobile = is_mobile_portal_session(request)
        if not primary_enabled(request) or desktop == mobile:
            return web.json_response({"error": "unauthorized"}, status=401, headers=_HEADERS)
        if desktop and not mobile_week.broader_enabled():
            return web.json_response({"error": "unavailable"}, status=404, headers=_HEADERS)
        user = await get_portal_session_user(request)
        if user and not desktop and not module_allowed(user, "staff") and not mobile_week.expanded_candidate(user):
            return web.json_response({"error": "forbidden"}, status=403, headers=_HEADERS)
        return await mobile_week.serve(request, user, _request_db_key(request))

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
    app.router.add_get("/api/portal/desktop/vitrine", desktop_holiday_status, allow_head=False)
    for path in _DESKTOP_HOLIDAY_ASSETS:
        app.router.add_get(path, desktop_holiday_asset)
    for path in _MOBILE_ASSETS:
        app.router.add_get(path, mobile_asset)
    app.router.add_get("/api/portal/workspace", workspace, allow_head=False)
    app.router.add_get("/api/portal/mobile/workspace", workspace, allow_head=False)
    app.router.add_get("/api/portal/mobile/personal-week/{week:current|next}", personal_week, allow_head=False)
    app.router.add_get("/api/portal/desktop/personal-week/{week:current|next}", personal_week, allow_head=False)
    app.router.add_get("/api/portal/mobile/vitrine", mobile_vitrine_policy, allow_head=False)
    app.router.add_get("/api/portal/mobile/iphone-vitrine", iphone_vitrine_policy, allow_head=False)
    app.router.add_get("/api/portal/workdesk/events", workdesk_events, allow_head=False)
    register_portal_session_routes(app, owner_pilot=owner_pilot, employee_pilot=employee_pilot)
    from routes.portal_ios_news import register as register_ios_news
    register_ios_news(app)
    register_pwa_medbooks(app, directory, primary_enabled)
    register_academy(app, directory, module_allowed, upload_dir)
    register_orders(app, directory, orders_allowed)
    register_staff(app, directory, module_allowed, upload_dir)
    register_control(app, directory)
    register_portal_control_mobile(app, directory)
    # An explicitly mounted native scoped Sales reader owns its routes. The
    # legacy mobile page and home-preview would otherwise win aiohttp resolution.
    if not isolated_sales_mount:
        register_sales(app, directory)
    register_schedule(app, directory)
    register_timesheet(app, directory)
    return True
