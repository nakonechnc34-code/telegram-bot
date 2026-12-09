"""Portal deep-link guard, staged (not installed on legacy module routes yet)."""
from aiohttp import web

from utils.portal_policy import ENTRY_ACTION, Scope, action_scope


DOCUMENTS = {
    "/employee":"staff", "/academy":"academy", "/orders":"orders", "/sales":"sales",
    "/timesheet":"time", "/schedule":"schedule", "/control":"control",
    "/control/mobile":"control", "/control/operational":"control", "/admin":"admin",
}
NO_CACHE = {"Cache-Control":"no-store", "Referrer-Policy":"no-referrer"}


def document_module(path):
    if not isinstance(path,str) or not path.startswith("/") or path.startswith("//"):
        return None
    return DOCUMENTS.get(path.removesuffix("/"))


def may_open(identity,module):
    if identity is None or module not in ENTRY_ACTION:
        return False
    return action_scope(identity["role"],ENTRY_ACTION[module],
                        identity.get("role_grants"),identity.get("person_grants")) != Scope.NONE


def document_guard(load_identity):
    """Install only after customers can enter every protected UI via their new session.

    Working API checks are independently required. Do not mount this guard
    while legacy forms are still the only login mechanism for any listed page.
    """
    @web.middleware
    async def guard(request,handler):
        module=document_module(request.path)
        if request.method not in {"GET","HEAD"} or module is None:
            return await handler(request)
        identity=await load_identity(request)
        if not may_open(identity,module):
            return web.Response(status=303,headers={**NO_CACHE,"Location":"/"})
        response=await handler(request)
        response.headers.update(NO_CACHE)
        return response
    return guard
