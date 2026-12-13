"""Canonical links render the established workspaces, never replacement screens."""

from pathlib import Path

from aiohttp import web

from routes.portal_session import get_portal_session_user, is_mobile_portal_session


DOCUMENTS = {
    "staff": ("/employer", "index.html", "/portal-pilot/employee"),
    "academy": ("/academy", "academy.html", "/portal-pilot/academy"),
    "orders": ("/orders", "procurement.html", "/portal-pilot/orders"),
    "sales": ("/sales", "sales.html", "/portal-pilot/sales"),
    "time": ("/timesheet", "timesheet.html", "/portal-pilot/timesheet"),
    "schedule": ("/schedule", "schedule.html", "/portal-pilot/schedule"),
    "control": ("/control", "control.html", "/portal-pilot/control"),
    "admin": ("/admin", "admin.html", None),
}
_DIRECTORY = Path(__file__).resolve().parents[1] / "frontend"
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def original_links(user, connected):
    from routes.control import portal_control_desktop_allowed
    from utils.auth_helpers import portal_admin_allowed
    links = {key: DOCUMENTS[key][0] for key in connected if key in DOCUMENTS}
    if not portal_control_desktop_allowed(user):
        links.pop("control", None)
    if portal_admin_allowed(user):
        links["admin"] = DOCUMENTS["admin"][0]
    return links


async def original_document(request, key):
    """Return None for the separate legacy login, if no compatible portal session exists."""
    from routes.portal_pilot import connected_for, primary_enabled
    if not primary_enabled(request):
        return None
    user = await get_portal_session_user(request)
    if user is None:
        return web.Response(status=303, headers={**_HEADERS, "Location": "/"}) if request.get("portal_module_launch") else None
    canonical, filename, _ = DOCUMENTS[key]
    _, connected = connected_for(user, primary=True)
    if original_links(user, connected).get(key) != canonical:
        return web.Response(status=303, headers={**_HEADERS, "Location": "/"}) if request.get("portal_module_launch") else None
    if request.path != canonical:
        return web.Response(status=303, headers={**_HEADERS, "Location": canonical})
    if key == "staff" and request.query.get("view") not in {"team", "legacy"}:
        filename = "employee-workspace.html"
    raw = (_DIRECTORY / filename).read_text(encoding="utf-8")
    mode = "timesheet" if key == "time" else key
    raw = raw.replace("<head>", f'<head><meta name="wokker-portal" content="{mode}">\n', 1)
    if request.get("portal_module_launch"):
        raw = raw.replace("</head>", '<link rel="stylesheet" href="/portal-module.css"><script defer src="/portal-module.js"></script></head>', 1)
    if key == "sales":
        from routes.sales_network_turnover import network_turnover_allowed
        if network_turnover_allowed(user):
            raw = raw.replace("</head>", '<script defer src="/portal-module-launch.js"></script></head>', 1)
            raw = raw.replace('<a class="nav-link portal-return"', '<a class="nav-link" '
                              'href="/sales/network-turnover">ТО сети</a><a class="nav-link portal-return"', 1)
    if key == "control":
        raw = raw.replace('<section id="login" class="login">', '<section id="login" class="login" hidden>', 1)
    if key == "orders":
        raw = raw.replace('<section id="login" class="card entry">',
                          '<section id="login" class="card entry" hidden>', 1)
    return web.Response(text=raw, content_type="text/html", headers=_HEADERS)


def _mobile_staff_redirect(request):
    view = request.query.get("view")
    if view == "restaurants":
        view = "directory"
    if view not in {"team", "news", "standards", "directory", "profile"}:
        view = "profile"
    return web.Response(status=303, headers={**_HEADERS, "Location": f"/mobile/{view}"})


async def employee_document(request):
    from routes.portal_pilot import _phone_entry, primary_enabled
    if primary_enabled(request) and (is_mobile_portal_session(request) or _phone_entry(request)):
        return _mobile_staff_redirect(request)
    response = await original_document(request, "staff")
    if response is not None:
        return response
    return web.Response(status=303, headers={**_HEADERS, "Location": "/"})


@web.middleware
async def retire_pilot_documents(request, handler):
    from routes.portal_pilot import _phone_entry, primary_enabled
    path = request.path.rstrip("/")
    mobile = is_mobile_portal_session(request)
    if (request.method in {"GET", "HEAD"} and path == "/portal-pilot/employee"
            and primary_enabled(request) and (mobile or _phone_entry(request))):
        return _mobile_staff_redirect(request)
    if mobile:
        if request.method in {"GET", "HEAD"} and request.path == "/" and primary_enabled(request):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/mobile"})
        if path == "/admin":
            return web.Response(status=403, text="Админ-панель доступна на компьютере.", headers=_HEADERS)
        if path == "/api/admin" or path.startswith("/api/admin/"):
            return web.json_response({"error": "desktop_session_required"}, status=403, headers=_HEADERS)
    if request.method in {"GET", "HEAD"} and primary_enabled(request):
        destination = next((path for path, _, prior in DOCUMENTS.values()
                            if prior is not None and request.path.removesuffix("/") == prior), None)
        if destination is not None:
            return web.Response(status=303, headers={**_HEADERS, "Location": destination})
    return await handler(request)
