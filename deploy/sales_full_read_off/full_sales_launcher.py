"""Exact native launcher extension for original full Sales web paths only.

Existing employee flags/prepare/native registrar retained from installed
private_employee_launcher. No generic app/db startup, no alternate login.
"""
import os,sys
from aiohttp import web
import private_employee_launcher as base
from full_sales_portal_mount import FullSalesPortalMount,READS,POSTS,QUERIES
def build(backend,sales_mount):
    from routes import portal_pilot as portal
    if not all(os.getenv(k)==v for k,v in base.FLAGS.items()) or not backend.allowed() or type(sales_mount)is not FullSalesPortalMount:raise RuntimeError("HOLD")
    sales_mount.preview.preview.read()
    reads=base.READS|READS;posts=base.POSTS|POSTS;queries=dict(base.QUERIES)
    for path,q in QUERIES.items():
        if path in queries and queries[path]!=q:raise RuntimeError("HOLD sales query overlap")
        queries[path]=q
    @web.middleware
    async def exact(request,handler):
        if (request.headers.getall("Host",[])!=[base.HOST] or any(k.lower() in {"authorization","forwarded","x-real-ip"} or k.lower().startswith(("x-forwarded-","x-wokker-")) for k in request.headers)
            or request.rel_url.raw_path!=request.path or request.path not in (reads if request.method=="GET" else posts if request.method=="POST" else ())
            or (request.query_string and request.query_string not in queries.get(request.path,()))):
            return web.Response(status=404,headers={"Cache-Control":"no-store"})
        if request.method=="POST" and request.headers.getall("Origin",[])!=[base.ORIGIN]:
            return web.Response(status=403,headers={"Cache-Control":"no-store"})
        try:
            r=await handler(request);r.headers["Cache-Control"]="no-store";return r
        except Exception:return web.json_response({"error":"portal_unavailable"},status=503,headers={"Cache-Control":"no-store"})
    app=web.Application(client_max_size=16*1024,middlewares=[exact])
    if not portal.register_portal_pilot(app,frontend=base.FRONTEND,employee_pilot=backend,employee_workspace_filter=sales_mount.workspace,isolated_sales_mount=True):raise RuntimeError("HOLD")
    async def root(request):return portal.primary_portal_page(request)
    async def favicon(request):return web.Response(body=(base.FRONTEND/"wokker-winter-favicon.ico").read_bytes(),content_type="image/x-icon")
    async def icon(request):return web.Response(body=(base.FRONTEND/"portal-icon-192.png").read_bytes(),content_type="image/png")
    async def manifest(request):return web.Response(status=404)
    app.router.add_get("/",root,allow_head=False);app.router.add_get("/favicon.ico",favicon,allow_head=False)
    app.router.add_get("/portal-icon-192.png",icon,allow_head=False);app.router.add_get("/portal-mobile.webmanifest",manifest,allow_head=False)
    sales_mount.mount(app)
    if app.cleanup_ctx or len(app.on_startup)!=1 or "app" in sys.modules:raise RuntimeError("HOLD native registrar startup")
    return app
