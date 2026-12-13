"""Read-only Sales overview using the common portal cookie, not a Sales bearer."""
from aiohttp import web

import db

from routes.portal_access import role_for
from routes.portal_session import get_portal_session_user, is_portal_host
from routes.sales import (
    _is_tu, _sales_allowed, _sales_user, _sales_restaurant_scope, sales_dashboard_data, sales_plans_data,
)
from routes.sales_rating_board import board
from routes.sales_network_turnover import network_turnover, network_turnover_allowed
from utils.auth_helpers import _explicit_permission
from utils.portal_policy import Role, Scope, action_scope

PREFIX = "/portal-pilot/sales"
API = "/api/portal/sales"
ANDROID_API = "/api/sales/android-mobile"
MOBILE = "/sales/mobile"
_MOBILE_ASSETS = {
    "/manifest.webmanifest": ("sales-mobile.webmanifest", "application/manifest+json"),
    "/app.js": ("sales-mobile.js", "application/javascript"),
    "/app.css": ("sales-mobile.css", "text/css"),
    "/icon-192.png": ("sales-mobile-192.png", "image/png"),
    "/icon-512.png": ("sales-mobile-512.png", "image/png"),
}
_MOBILE_CSP = "img-src 'self'; manifest-src 'self'"
_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    ),
}
_CHANNELS = frozenset({"all", "hall", "delivery", "app", "kiosk", "other"})
_PERIODS = frozenset({"1d", "yesterday", "7d", "30d", "custom"})


def sales_allowed(user):
    if not _sales_allowed(user):
        return False
    role = role_for(user.get("position"), user.get("is_super_admin") is True)
    if action_scope(role, "sales.read") not in {Scope.TERRITORY, Scope.NETWORK}:
        return False
    # Require the existing platform grant for staff. An operations title alone
    # does not enable this pilot. An owner uses the existing owner exception.
    if role != Role.OWNER and not _explicit_permission(user, "sales_access"):
        return False
    # Never call the network reader if the legacy scope would miss a pilot TU.
    return role != Role.TERRITORY or _is_tu(user)


def response(body, status):
    return web.json_response(body, status=status, headers=_HEADERS)

def validate_overview(body):
    if set(body) - {"period", "channel", "date_from", "date_to", "restaurant_key", "mobile_summary", "mobile_refresh", "restaurant_keys"}:
        raise ValueError()
    period, channel = body.get("period", "1d"), body.get("channel", "all")
    if period not in _PERIODS or channel not in _CHANNELS:
        raise ValueError()
    dates = {"date_from", "date_to"} & body.keys()
    if dates != ({"date_from", "date_to"} if period == "custom" else set()):
        raise ValueError()
    if "mobile_summary" in body and body["mobile_summary"] is not True:
        raise ValueError()
    if "mobile_refresh" in body and (body["mobile_refresh"] is not True or
                                      body.get("mobile_summary") is not True or period != "1d"):
        raise ValueError()
    if "restaurant_keys" in body:
        keys = body["restaurant_keys"]
        if (body.get("mobile_summary") is not True or "restaurant_key" in body or
                not isinstance(keys, list) or not 1 <= len(keys) <= 100 or
                any(not isinstance(key, str) or not 1 <= len(key) <= 150 or
                    key != key.strip() or not key.isprintable() for key in keys) or
                len(set(keys)) != len(keys)):
            raise ValueError()
    if "restaurant_key" in body:
        key = body["restaurant_key"]
        if not isinstance(key, str) or not 1 <= len(key) <= 200 or "\x00" in key:
            raise ValueError()


async def _mobile_restaurants(request, user):
    async with db.get_pool(request.app).acquire() as conn:
        keys = await _sales_restaurant_scope(request, conn, user=user, active_only=True)
        rows = await conn.fetch("SELECT key,name FROM restaurants WHERE key=ANY($1::text[]) ORDER BY name,key", keys)
    return response({"restaurants": [dict(row) for row in rows]}, 200)


async def _mobile_report(request, user):
    operation = request.match_info["operation"]
    if operation == "rating":
        allowed = await _sales_restaurant_scope(request, user=user, active_only=True)
        result = await board(request, allowed)
    else:
        if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 8192:
            return response({"error": "Некорректный запрос."}, 400)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError()
            if operation == "plans":
                if set(body) - {"channel", "date_from", "date_to", "restaurant_key", "restaurant_keys"}:
                    raise ValueError()
            else:
                validate_overview(body)
        except (ValueError, TypeError, RecursionError):
            return response({"error": "Проверь фильтры Sales."}, 400)
        reader = sales_plans_data if operation == "plans" else sales_dashboard_data
        result = await reader(request, body, portal_user=user)
    result.headers.update(_HEADERS)
    return result


def register_sales(app, frontend):
    async def page(request):
        if not is_portal_host(request):
            return web.Response(status=404, headers=_HEADERS)
        if not sales_allowed(await get_portal_session_user(request)):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/portal-pilot"})
        return web.Response(body=(frontend / "portal-sales.html").read_bytes(),
                            content_type="text/html", charset="utf-8", headers=_HEADERS)

    async def mobile(request):
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request):
            return web.Response(status=404, headers=_HEADERS)
        user = await get_portal_session_user(request)
        if not sales_allowed(user):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/"})
        headers = {**_HEADERS, "Content-Security-Policy":
                   _HEADERS["Content-Security-Policy"] + "; " + _MOBILE_CSP}
        raw = (frontend / "sales-mobile.html").read_text(encoding="utf-8")
        if network_turnover_allowed(user):
            raw = raw.replace("</head>", '<script defer src="/portal-module-launch.js"></script></head>', 1)
            raw = raw.replace('</div><a class="portal-return"', '</div><a class="portal-return network-turnover-link" '
                              'href="/sales/network-turnover">ТО сети</a><a class="portal-return"', 1)
        return web.Response(text=raw, content_type="text/html", charset="utf-8", headers=headers)

    async def mobile_asset(request):
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request):
            return web.Response(status=404, headers=_HEADERS)
        name, mime = _MOBILE_ASSETS[request.path.removeprefix(MOBILE)]
        return web.Response(body=(frontend / name).read_bytes(), content_type=mime, headers=_HEADERS)

    async def portal_user(request, reader):
        user = await get_portal_session_user(request)
        if not user:
            return response({"error": "Войди через рабочий портал."}, 401)
        if not sales_allowed(user):
            return response({"error": "Sales недоступен."}, 403)
        return await reader(request, user)

    async def android_user(request, reader):
        # Android keeps its existing Sales login and bearer permissions. No portal
        # cookies or implicit session exchange are accepted on these endpoints.
        user = await _sales_user(request)
        if not user:
            return response({"error": "Войди в Sales."}, 401)
        return await reader(request, user)

    async def restaurants(request):
        return await portal_user(request, _mobile_restaurants)

    async def report(request):
        return await portal_user(request, _mobile_report)

    async def network_page(request):
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request) or not request.get("portal_module_launch"):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/"})
        if not network_turnover_allowed(await get_portal_session_user(request)):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/"})
        return web.Response(body=(frontend / "sales-network-turnover.html").read_bytes(),
                            content_type="text/html", charset="utf-8", headers=_HEADERS)

    async def network_asset(request):
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request):
            return web.Response(status=404, headers=_HEADERS)
        suffix = request.path.rsplit(".", 1)[-1]
        mime = {"js": "application/javascript", "css": "text/css"}[suffix]
        return web.Response(body=(frontend / ("sales-network-turnover." + suffix)).read_bytes(),
                            content_type=mime, charset="utf-8", headers=_HEADERS)

    async def portal_network_turnover(request):
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request):
            return response({"error": "not_available"}, 404)
        user = await get_portal_session_user(request)
        if not user:
            return response({"error": "unauthorized"}, 401)
        return await network_turnover(request, user)

    async def android_restaurants(request):
        return await android_user(request, _mobile_restaurants)

    async def android_report(request):
        return await android_user(request, _mobile_report)

    app.router.add_get(PREFIX, page)
    app.router.add_get(MOBILE, mobile)
    app.router.add_get("/sales/network-turnover", network_page, allow_head=False)
    for suffix in ("js", "css"):
        app.router.add_get("/sales/network-turnover." + suffix, network_asset)
    for suffix in _MOBILE_ASSETS:
        app.router.add_get(MOBILE + suffix, mobile_asset)
    app.router.add_get(API + "/network-turnover", portal_network_turnover, allow_head=False)
    app.router.add_get(API + "/restaurants", restaurants)
    app.router.add_post(API + "/{operation:overview|plans|rating}", report)
    app.router.add_get(ANDROID_API + "/restaurants", android_restaurants)
    app.router.add_post(ANDROID_API + "/{operation:overview|plans|rating}", android_report)
