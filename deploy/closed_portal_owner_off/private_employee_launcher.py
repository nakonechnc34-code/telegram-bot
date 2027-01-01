"""OFF private employee desktop/mobile entry. No module mount or public listener."""
import os
from pathlib import Path
import re
import sys
ROOT=Path(__file__).resolve().parents[2]
FRONTEND=ROOT/"frontend"
HOST="wokkeruser.ru";ORIGIN="https://"+HOST
FLAGS=dict(WOKKER_NATIVE_EMPLOYEE_PILOT="1",WOKKER_NATIVE_OWNER_PILOT="0",
    WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN="0",WOKKER_EMPLOYEE_AUTH_POOL_ENABLED="0",
    WOKKER_EMPLOYEE_AUTH_DIRECT_ENABLED="0",WOKKER_EMPLOYEE_FIRST_LOGIN="0",
    WOKKER_EMPLOYEE_DELEGATED_RESETS="0",WOKKER_EMPLOYEE_BROWSER_CHALLENGE="0",
    WOKKER_PORTAL_PILOT="1",WOKKER_PORTAL_PRIMARY="1",RUN_MIGRATIONS="false",
    WOKKER_DESKTOP_VITRINE_ENABLED="1",WOKKER_DESKTOP_VITRINE_END_UTC="2027-01-14T21:00:00Z",
    WOKKER_MOBILE_VITRINE_ENABLED="1",WOKKER_MOBILE_VITRINE_END_UTC="2027-01-14T21:00:00Z",
    PYTHON_DOTENV_DISABLED="1",ENV="development")
READS=frozenset({"/","/mobile","/portal-pilot","/portal-pilot.css","/portal-pilot.js",
 "/portal-module-launch.js","/favicon.ico","/portal-mobile.webmanifest","/portal-icon-192.png",
 "/portal-mobile.css","/portal-mobile.js","/api/portal/session","/api/portal/workspace",
 "/api/portal/mobile/workspace","/api/portal/desktop/vitrine","/api/portal/mobile/vitrine",
 "/api/portal/mobile/iphone-vitrine","/portal-desktop-holiday-v1.css","/portal-desktop-holiday-v1.js",
 "/portal-desktop-holiday-v1/tree.webp","/portal-vitrine-v1.css","/portal-vitrine-v1.js","/portal-vitrine-v1/tree.webp",
 *(f"/{prefix}/{name}.png" for prefix in ("portal-desktop-holiday-v1","portal-vitrine-v1") for name in ("login-fir","home-fir","login-gifts","home-gifts"))})
POSTS=frozenset({"/api/portal/login","/api/portal/mobile/login","/api/portal/logout"})
QUERIES={"/portal-pilot.css":{"v=8-compact"},"/portal-pilot.js":{"v=13-project-visible-grants"},"/favicon.ico":{"v=wokker-winter-1"},
 "/portal-mobile.css":{"v=workdesk-tiles-2-roster-v7-calendar-title"},"/portal-mobile.js":{"v=workdesk-tiles-2-roster-v7-calendar-notifications-point-map-window-v7-active-gates"},
 "/portal-desktop-holiday-v1.css":{"bundle=1"},"/portal-vitrine-v1.css":{"bundle=1"},"/portal-vitrine-v1.js":{"v=7"},
 "/portal-vitrine-v1/home-fir.png":{"v=dc9765938eb84cd8"}, "/portal-vitrine-v1/home-gifts.png":{"v=0817353d6989bd62"},
 "/portal-vitrine-v1/login-fir.png":{"v=b7605008057be923"}, "/portal-vitrine-v1/login-gifts.png":{"v=7a79c99a3cfcbade"},
 "/portal-vitrine-v1/tree.webp":{"v=6a7b52a35d922cd5"}}
def prepare(secret):
    if not re.fullmatch(r"[a-f0-9]{64}",secret) or len(set(secret))<8:raise RuntimeError("HOLD")
    os.environ.clear()
    os.environ.update(FLAGS,WOKKER_PORTAL_SESSION_SECRET=secret,DATABASE_URL="postgresql://nobody@/no_legacy_db?host=/nonexistent-wokker-legacy",
                      ADMIN_PASSWORD="unused-sentinel-only-not-an-account")
    sys.path.insert(0,str(ROOT))
    import dotenv
    dotenv.load_dotenv=lambda *a,**k:False
    import db
    def denied(*a,**k):raise RuntimeError("HOLD legacy DB access")
    db.get_conn=db.get_pool=db.init_pool=db.init_async_pool=denied
def build(backend, *, sales_mount=None, control_mount=None):
    from aiohttp import web
    from routes import portal_pilot as portal
    if not all(os.getenv(k)==v for k,v in FLAGS.items()) or not backend.allowed():raise RuntimeError("HOLD")
    read_paths,post_paths=READS,POSTS
    scope_filter=control_filter=None
    if sales_mount is not None:
        from employee_sales_mount import EmployeeSalesMount,READS as sales_reads,POSTS as sales_posts
        if type(sales_mount)is not EmployeeSalesMount:raise RuntimeError("HOLD Sales mount")
        sales_mount.preview.read();read_paths,post_paths=READS|sales_reads,POSTS|sales_posts
        scope_filter=sales_mount.workspace
    if control_mount is not None:
        from deploy.closed_portal_owner_off.employee_control_mount import ControlMount,READS as control_reads,POSTS as control_posts
        if type(control_mount)is not ControlMount or read_paths&control_reads or post_paths&control_posts:raise RuntimeError('HOLD Control mount')
        read_paths,post_paths=read_paths|control_reads,post_paths|control_posts
        control_filter=control_mount.workspace_filter
    @web.middleware
    async def exact(request,handler):
        if (request.headers.getall("Host",[])!=[HOST] or any(k.lower() in {"authorization","forwarded","x-real-ip"} or k.lower().startswith(("x-forwarded-","x-wokker-")) for k in request.headers)
            or request.rel_url.raw_path!=request.path
            or request.path not in (read_paths if request.method=="GET" else post_paths if request.method=="POST" else ())
            or (request.query_string and request.query_string not in QUERIES.get(request.path,()))):
            return web.Response(status=404,headers={"Cache-Control":"no-store"})
        if request.method=="POST" and request.headers.getall("Origin",[])!=[ORIGIN]:
            return web.Response(status=403,headers={"Cache-Control":"no-store"})
        try:
            r=await handler(request);r.headers["Cache-Control"]="no-store";return r
        except Exception:return web.json_response({"error":"portal_unavailable"},status=503,headers={"Cache-Control":"no-store"})
    app=web.Application(client_max_size=16*1024,middlewares=[exact])
    # No scope authority yet: native registrar filters both mobile/desktop workspaces
    # to empty module sets. The real Sales mount requires a separate reviewed source.
    if not portal.register_portal_pilot(app,frontend=FRONTEND,employee_pilot=backend,employee_workspace_filter=scope_filter,isolated_sales_mount=sales_mount is not None,employee_control_filter=control_filter,isolated_control_mount=control_mount is not None):raise RuntimeError("HOLD")
    async def root(request):return portal.primary_portal_page(request)
    async def favicon(request):return web.Response(body=(FRONTEND/"wokker-winter-favicon.ico").read_bytes(),content_type="image/x-icon")
    async def icon(request):return web.Response(body=(FRONTEND/"portal-icon-192.png").read_bytes(),content_type="image/png")
    async def manifest(request):return web.Response(status=404)
    app.router.add_get("/",root,allow_head=False);app.router.add_get("/favicon.ico",favicon,allow_head=False)
    app.router.add_get("/portal-icon-192.png",icon,allow_head=False);app.router.add_get("/portal-mobile.webmanifest",manifest,allow_head=False)
    if sales_mount is not None:sales_mount.mount(app)
    if control_mount is not None:control_mount.mount(app)
    if app.cleanup_ctx or len(app.on_startup)!=1 or "app" in sys.modules:raise RuntimeError("HOLD native registrar startup")
    return app
if __name__=="__main__":
    print("HOLD_EMPLOYEE_RUNTIME_ROLE_PEER_AND_PRIVATE_INGRESS")
    raise SystemExit(78)
