"""Schedule pilot bridge; old browser tokens cannot authorize these routes."""
from aiohttp import web

from routes.portal_access import role_for
from routes.portal_session import get_portal_session_user, is_portal_host
from routes.schedule import handle_schedule, respond
from utils.auth_helpers import operations_admin
from utils.portal_policy import Role, Scope, action_scope


PREFIX = "/portal-pilot/schedule"
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_ACTIONS = {
    "overview": ("overview", "schedule.open"),
    "restaurants": ("restaurants", "schedule.open"),
    "week": ("week", "schedule.open"),
    "day/save": ("save", "schedule.write"),
    "settings": ("settings_read", "schedule.configure"),
    "settings/company/save": ("settings_company", "schedule.configure"),
    "settings/restaurant/save": ("settings_restaurant", "schedule.configure"),
}


def schedule_allowed(user, action="schedule.open"):
    role = role_for(user.get("position"), user.get("is_super_admin") is True)
    if action_scope(role, action) == Scope.NONE:
        return False
    # Keep both the existing schedule grants and portal roles. Territory
    # ownership and current owner status are rechecked by schedule storage.
    return role == Role.TERRITORY or operations_admin(user)


def register_schedule(app, frontend):
    async def page(request):
        if not is_portal_host(request):
            return web.Response(status=404, headers=_HEADERS)
        user = await get_portal_session_user(request)
        if not user or not schedule_allowed(user):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/portal-pilot"})
        return web.Response(body=(frontend / "schedule.html").read_bytes(),
                            content_type="text/html", charset="utf-8", headers=_HEADERS)

    async def action(request):
        user = await get_portal_session_user(request)
        if not user:
            return respond({"error": "Войди через рабочий портал."}, 401)
        dispatch, permission = _ACTIONS[request.match_info["operation"]]
        if not schedule_allowed(user, permission):
            return respond({"error": "Доступ запрещён."}, 403)
        return await handle_schedule(request, dispatch, user)

    app.router.add_get(PREFIX, page)
    operations = "|".join(_ACTIONS)
    app.router.add_post("/api/portal/schedule/{operation:" + operations + "}", action)
