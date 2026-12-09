"""Read-only Sales overview using the common portal cookie, not a Sales bearer."""
from aiohttp import web

from routes.portal_access import role_for
from routes.portal_session import get_portal_session_user, is_portal_host
from routes.sales import _is_tu, _sales_allowed, sales_dashboard_data
from utils.auth_helpers import _explicit_permission
from utils.portal_policy import Role, Scope, action_scope

PREFIX = "/portal-pilot/sales"
API = "/api/portal/sales/overview"
_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    ),
}
_CHANNELS = frozenset({"all", "hall", "delivery", "app", "kiosk", "other"})
_PERIODS = frozenset({"1d", "7d", "30d", "custom"})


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


def register_sales(app, frontend):
    async def page(request):
        if not is_portal_host(request):
            return web.Response(status=404, headers=_HEADERS)
        if not sales_allowed(await get_portal_session_user(request)):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/portal-pilot"})
        return web.Response(body=(frontend / "portal-sales.html").read_bytes(),
                            content_type="text/html", charset="utf-8", headers=_HEADERS)

    async def overview(request):
        user = await get_portal_session_user(request)
        if not user:
            return response({"error": "Войди через рабочий портал."}, 401)
        if not sales_allowed(user):
            return response({"error": "Sales недоступен."}, 403)
        if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 8192:
            return response({"error": "Некорректный запрос."}, 400)
        try:
            body = await request.json()
            if not isinstance(body, dict) or set(body) - {"period", "channel", "date_from", "date_to", "restaurant_key"}:
                raise ValueError()
            period, channel = body.get("period", "1d"), body.get("channel", "all")
            if period not in _PERIODS or channel not in _CHANNELS:
                raise ValueError()
            dates = {"date_from", "date_to"} & body.keys()
            if dates != ({"date_from", "date_to"} if period == "custom" else set()):
                raise ValueError()
            if "restaurant_key" in body:
                key = body["restaurant_key"]
                if not isinstance(key, str) or not 1 <= len(key) <= 200 or "\x00" in key:
                    raise ValueError()
        except (ValueError, TypeError):
            return response({"error": "Проверь фильтры Sales."}, 400)
        report = await sales_dashboard_data(request, body, portal_user=user)
        report.headers.update(_HEADERS)
        return report

    app.router.add_get(PREFIX, page)
    app.router.add_post(API, overview)
