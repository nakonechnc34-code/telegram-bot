"""Independent original WOKKER Admin private identity shell (OFF).

No app.py import, migrations, workers, provider, legacy login, generic DB pool,
or public listener. Only original identity/policy handlers are admitted initially.
"""
import ast,hashlib,json,re,sys
from pathlib import Path
from aiohttp import web
from multidict import CIMultiDict
ROOT=Path(__file__).resolve().parents[2]
MANIFEST=Path(__file__).with_name("original_admin_manifest.json")
HOST="wokkeruser.ru";ORIGIN="https://"+HOST
ASSETS={
 "/admin.css":("frontend/admin.css","text/css",{"v=admin-work-week-1-territory-2"}),
 "/admin.js":("frontend/admin.js","application/javascript",{"v=admin-retired-attendance-20261229"}),
 "/admin-soft-depth.css":("frontend/admin-soft-depth.css","text/css",{"v=admin-stoplists-storage-20261229"}),
 "/admin-stoplists-draft.js":("frontend/admin-stoplists-draft.js","application/javascript",{"v=4"}),
 "/admin-dashboard-soft-depth.js":("frontend/admin-dashboard-soft-depth.js","application/javascript",{"v=admin-desktop-20261215"}),
 "/admin-vendor-reviews.js":("frontend/admin-vendor-reviews.js","application/javascript",set()),
 "/admin-yandex-ratings.js":("frontend/admin-yandex-ratings.js","application/javascript",set()),
 "/manifest.json":("frontend/manifest.json","application/manifest+json",set()),
 "/static/icon-192.svg":("frontend/icon-192.svg","image/svg+xml",set()),
}
IDENTITY={"/api/admin/me":("routes.auth","handle_admin_me"),
          "/api/admin/permissions-list":("routes.core","handle_permissions_list"),
          "/api/admin/user/first-login-mode":("routes.users","handle_first_login_mode")}
HEADERS={"Cache-Control":"no-store","Referrer-Policy":"same-origin","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY"}
READS=frozenset({"/admin","/admin/"}|set(ASSETS))
POSTS=frozenset(IDENTITY)
# Existing original admin uses inline handlers/styles and the old Google font.
# Preserve the original shell in private shadow; no third-party JS/connect.
CSP="default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; object-src 'none'; base-uri 'none'"
def need(v):
    if not v:raise RuntimeError("HOLD original Admin")
def sha(b):return hashlib.sha256(b).hexdigest()
def pairs(values):
    d=dict(values);need(len(d)==len(values));return d
def literal(node,prefix):
    if isinstance(node,ast.Constant) and type(node.value)is str:return node.value
    if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Add) and isinstance(node.left,ast.Name) and node.left.id=="PREFIX" and isinstance(node.right,ast.Constant) and isinstance(node.right.value,str):
        return prefix+node.right.value
    return None
def inventory(root,order):
    found=[]
    for module in order:
        src=(root/(module.replace(".","/")+".py")).read_text()
        tree=ast.parse(src);prefix=""
        for n in tree.body:
            if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="PREFIX" for t in n.targets):
                if isinstance(n.value,ast.Constant) and isinstance(n.value.value,str):prefix=n.value.value
        for n in tree.body:
            if not isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):continue
            for d in n.decorator_list:
                if not (isinstance(d,ast.Call) and isinstance(d.func,ast.Attribute) and isinstance(d.func.value,ast.Name) and d.func.value.id=="routes" and d.func.attr in {"get","post","put","delete","patch"} and d.args):continue
                raw=literal(d.args[0],prefix)
                if raw is None or not raw.startswith(("/api/admin/","/admin/","/admin-")):continue
                match=re.fullmatch(r"(.*)\{[a-z_]+:([a-z0-9_|-]+)\}(.*)",raw)
                paths=[match[1]+v+match[3] for v in match[2].split("|")] if match else [raw]
                need(all("{" not in path and "}" not in path for path in paths))
                for path in paths:found.append(dict(method=d.func.attr.upper(),path=path,pattern=raw,module=module,handler=n.name))
    return found
def verify_manifest(root=ROOT,manifest_path=MANIFEST):
    document=json.loads(manifest_path.read_bytes(),object_pairs_hook=pairs)
    need(document["format"]=="WOKKER_ADMIN_ORIGINAL_OFF_MANIFEST_V1" and document["identity_only"] is True
      and document["business_writes"] is document["provider_calls"] is document["legacy_login"] is document["public_ingress"] is False)
    for path,pin in document["source_sha256"].items():
        target=root/path;need(target.resolve()==target and target.is_file() and sha(target.read_bytes())==pin)
    rows=document["routes"];actual=inventory(root,document["route_order"])
    need(len(rows)==126 and [{k:v for k,v in row.items() if k!="kind"} for row in rows]==actual)
    identity={r["path"]:(r["module"],r["handler"]) for r in rows if r["kind"]=="IDENTITY_ONLY"}
    need(identity==IDENTITY)
    by={}
    for row in rows:by.setdefault((row["method"],row["path"]),[]).append(row)
    need(len(by)==125 and [(key,rs[0]["module"],rs[1]["module"]) for key,rs in by.items() if len(rs)>1]==
      [(("POST","/api/admin/reports"),"routes.users","routes.core")])
    need(all(name in document["source_sha256"] for name,_,_ in ASSETS.values()))
    return document
def build_private(backend,proxy_uid,root=ROOT,manifest_path=MANIFEST,management_mount=None):
    """Use current central employee auth only. No login API is registered."""
    from routes import portal_session as central
    from routes.portal_original import original_document
    from utils.auth_helpers import get_admin_user,denied
    from utils.native_employee_pilot import NativeEmployeePilot
    import public_proxy_guard_off as proxy
    need(isinstance(backend,NativeEmployeePilot) and backend.allowed() and type(proxy_uid)is int and proxy_uid>0)
    document=verify_manifest(root,manifest_path)
    held={(r["method"],r["path"]):r["kind"] for r in document["routes"] if r["kind"]!="IDENTITY_ONLY"}
    management_reads=frozenset();management_asset=frozenset()
    if management_mount is not None:
        from admin_management_status import AdminManagementMount
        need(type(management_mount)is AdminManagementMount and management_mount.READS==frozenset({"/api/portal/owner/management/status","/api/portal/owner/management/metrics","/management","/management.css","/management.js"}))
        management_reads=management_mount.READS;management_asset=frozenset({"/admin-owner-management.js"})
    @web.middleware
    async def exact(request,handler):
        if not proxy.native_peer(request,proxy_uid):return web.Response(status=403,headers=HEADERS)
        if request.headers.getall("Host",[])!=[HOST] or request.rel_url.raw_path!=request.path or any(
            key.lower() in {"forwarded","authorization","x-token","x-real-ip"} or key.lower().startswith("x-forwarded-")
            or (key.lower().startswith("x-wokker-") and key.lower() not in {proxy.HEADER.lower(),"x-wokker-portal"})
            for key in request.headers):return web.Response(status=400,headers=HEADERS)
        ip=proxy.client_ip(request)
        if ip is None:return web.Response(status=400,headers=HEADERS)
        headers=CIMultiDict(request.headers);headers.popall(proxy.HEADER)
        request=request.clone(headers=headers,remote=ip)
        path=request.path
        if request.method=="GET":
            if path not in READS|management_reads|management_asset:return web.Response(status=404,headers=HEADERS)
            if request.headers.getall("X-Wokker-Portal",[]):return web.Response(status=400,headers=HEADERS)
            if request.query_string and request.query_string not in ASSETS.get(path,("", "",set()))[2]:return web.Response(status=404,headers=HEADERS)
            if path in {"/admin","/admin/"} and central.is_mobile_portal_session(request):return web.Response(status=303,headers={**HEADERS,"Location":"/mobile"})
        elif request.method=="POST":
            if path not in POSTS and ("POST",path) not in held:return web.Response(status=404,headers=HEADERS)
            if held.get(("POST",path))=="LEGACY_LOGIN_FORBIDDEN":return web.Response(status=404,headers=HEADERS)
            if request.query_string or request.headers.getall("X-Wokker-Portal",[])!=["admin"] or not central.is_portal_same_origin(request) or central.is_mobile_portal_session(request):
                return web.Response(status=403,headers=HEADERS)
            if path not in POSTS:
                # The exact original central role/territorial route gate is
                # checked, but no original business handler runs in this phase.
                actor,error=await get_admin_user(request)
                if error:
                    response=denied(error)
                    for k,v in HEADERS.items():response.headers[k]=v
                    return response
                return web.json_response({"error":"admin_module_held"},status=503,headers=HEADERS)
            if request.content_type!="application/json" or not 0<(request.content_length or 0)<=128 or request.headers.getall("Content-Encoding",[]) not in ([],["identity"]):
                return web.Response(status=400,headers=HEADERS)
            try:
                if await request.json()!={}:return web.Response(status=400,headers=HEADERS)
            except (ValueError,TypeError):return web.Response(status=400,headers=HEADERS)
        else:return web.Response(status=404,headers=HEADERS)
        try:
            result=await handler(request)
            for k,v in HEADERS.items():result.headers[k]=v
            return result
        except Exception:return web.json_response({"error":"admin_module_held"},status=503,headers=HEADERS)
    app=web.Application(client_max_size=16*1024,middlewares=[exact])
    # Register only existing central session resolver AppKey; deliberately do
    # not register central or legacy login/logout endpoints in this service.
    app[central._EMPLOYEE_PILOT]=backend
    async def admin_page(request):
        result=await original_document(request,"admin")
        if result is None:return web.Response(status=303,headers={**HEADERS,"Location":"/"})
        if management_mount is not None and result.status==200:
            raw=result.body;need(isinstance(raw,bytes) and raw.count(b'</body>')==1)
            result.body=raw.replace(b'</body>',b'<script defer src="/admin-owner-management.js"></script></body>',1)
        result.headers["Content-Security-Policy"]=CSP
        return result
    async def asset(request):
        if request.path in management_asset:
            return web.Response(body=(root/"deploy/admin_service_off/admin-owner-management.js").read_bytes(),content_type="application/javascript",charset="utf-8",headers=HEADERS)
        file,mime,_=ASSETS[request.path]
        return web.Response(body=(root/file).read_bytes(),content_type=mime,charset="utf-8",headers=HEADERS)
    app.router.add_get("/admin",admin_page,allow_head=False);app.router.add_get("/admin/",admin_page,allow_head=False)
    for route in ASSETS:app.router.add_get(route,asset,allow_head=False)
    import importlib
    for route,(module,name) in IDENTITY.items():
        handler=getattr(importlib.import_module(module),name)
        app.router.add_post(route,handler)
    if management_mount is not None:
        management_mount.mount(app);app.router.add_get("/admin-owner-management.js",asset,allow_head=False)
    expected={( "GET",p) for p in READS|management_reads|management_asset}|{("POST",p) for p in POSTS}
    need({(r.method,r.resource.canonical) for r in app.router.routes()}==expected)
    need(len(list(app.router.routes()))==len(expected) and not app.cleanup_ctx and len(app.on_startup)==1 and "app" not in sys.modules)
    return app
