"""OFF scoped Sales mount for exact native owner gateway, no startup.

The portal's existing native login/session issuer is already registered
by the authorized central operator; this module never creates credentials
or an application, opens a listener, or initializes the generic DB pool.
"""
from aiohttp import web
import db
from routes import portal_session as central,portal_sales
from utils.native_owner_pilot import NativeOwnerPilot
from utils.sales_directory import is_sales_office
from deploy.central_entry_off import gate
from deploy.current_sales_private import contract as c,route,mobile
from deploy.sales_gateway_off.directory import DirectoryScope

LINK=web.AppKey("sales_native_gateway_link_off",tuple)


def mount(app,binding=None,directory=None):
    if binding is None and directory is None:return
    c.need(type(binding) is c.PortalBinding and binding.kind==c.SOURCE_SYNTHETIC
           and type(directory) is DirectoryScope and not is_sales_office("",binding.key)
           and portal_sales.CURRENT_ONLY_MOBILE not in app and LINK not in app
           and db.get_pool(app) is None)
    pilot=app.get(central._OWNER_PILOT)
    c.need(type(pilot) is NativeOwnerPilot and pilot.allowed())
    c.need(not any(r.resource.canonical.startswith(("/sales","/api/sales","/api/portal/sales","/portal-pilot/sales","/api/portal/closed/sales"))
                   for r in app.router.routes()))
    binding.current();directory.binding.current(binding)

    async def authorized(request):
        binding.current()
        c.need(request.app is app and app.get(central._OWNER_PILOT) is pilot and pilot.allowed()
               and db.get_pool(app) is None)
        user=await central.get_portal_session_user(request)
        if user is None:return 401
        if (not central._staff_account(user) or not portal_sales.sales_allowed(user)
                or user.get("is_super_admin") is not True or user.get("is_blocked") is not False
                or user["user_id"]!=binding.principal):return 403
        return 0 if await directory.permits(request,user,binding) else 403

    async def current(request):
        denial=gate.boundary(request)
        if denial:return web.Response(status=denial,headers=gate.HEADERS)
        if request.content_type!="application/json" or request.content_length!=2 or await request.read()!=b"{}":
            return web.Response(status=400,headers=gate.HEADERS)
        try:
            status=await authorized(request)
            if status:return web.Response(status=status,headers=gate.HEADERS)
            result=await route.ipc(binding)
            status=await authorized(request)
            if status:return web.Response(status=status,headers=gate.HEADERS)
            return web.json_response(result,headers=gate.HEADERS)
        except Exception:return web.Response(status=503,headers=gate.HEADERS)

    # Reuse the exact original native current-mobile route registration
    # from #1007, not a second mobile page or independent login.
    app.router.add_post(route.PATH,current)
    profile=portal_sales.CurrentOnlyMobile(authorize=authorized,boundary=gate.boundary,current=binding.current)
    app[portal_sales.CURRENT_ONLY_MOBILE]=profile
    app[LINK]=(binding,directory,pilot,profile)


def verify_private_routes(app):
    mobile.verify_private_routes(app)
    link=app.get(LINK)
    c.need(type(link) is tuple and len(link)==4 and type(link[0]) is c.PortalBinding
           and type(link[1]) is DirectoryScope and app.get(central._OWNER_PILOT) is link[2]
           and app.get(portal_sales.CURRENT_ONLY_MOBILE) is link[3] and db.get_pool(app) is None)
    link[0].current();link[1].binding.current(link[0])
    # #1011 has no bounded peer IPC server or UI, never a current fallback.
    paths={r.resource.canonical for r in app.router.routes()}
    c.need(not any(p.startswith(("/api/portal/closed/sales-archive","/api/portal/closed/sales-history"))
                   for p in paths))
