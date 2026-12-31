"""One synthetic central login; no data route is installed by these probes."""
import asyncio
from aiohttp import web
from deploy.central_entry_off.gate import boundary, HEADERS, peer
from routes import portal_session as central
from routes.portal_control import control_scope
from routes.timesheet import portal_timesheet_allowed
from routes.portal_orders import orders_role_allowed
from routes.portal_access import role_for
from utils.portal_policy import Scope, action_scope

# Separate private peer and fixed protocol per module; no actual API exposed.
UIDS = {"control": 10005, "tabell": 10006, "orders": 10007}
PREFIX = "/api/portal/closed/module-entry/"

def permitted(module, user):
    # Additional owner fixture restriction, NOT replacement for live module RBAC.
    if not user or user.get("user_id") != 99 or user.get("is_super_admin") is not True:
        return False
    if module == "control":
        return control_scope(user) is Scope.NETWORK
    if module == "tabell":
        return portal_timesheet_allowed(user)
    if module == "orders":
        role = role_for(user.get("position"), user.get("is_super_admin") is True)
        return orders_role_allowed(role) and action_scope(role, "orders.open") is not Scope.NONE
    return False

async def ready(module):
    async with asyncio.timeout(6):
        reader, writer = await asyncio.open_unix_connection("/peers/" + module + "/entry.sock", limit=64)
        try:
            if peer(writer.get_extra_info("socket")) != UIDS[module]:
                return False
            writer.write((module + "/ENTRY/1\n").encode())
            await writer.drain()
            return await reader.readline() == (module + "/OFF/1\n").encode()
        finally:
            writer.close()
            await writer.wait_closed()

def mount(app):
    async def authorize(request, module):
        user = await central.get_portal_session_user(request)
        return 401 if user is None else 0 if permitted(module, user) else 403

    def handler(module):
        async def check(request):
            status = boundary(request)
            if not status and (request.content_type != "application/json" or request.content_length != 2
                               or await request.read() != b"{}"):
                status = 400
            try:
                if not status:
                    status = await authorize(request, module)
                if not status:
                    status = (await authorize(request, module) or 204) if await ready(module) else 503
            except Exception:
                status = 503
            return web.Response(status=status, headers=HEADERS)
        return check
    for module in UIDS:
        app.router.add_post(PREFIX + module, handler(module))
