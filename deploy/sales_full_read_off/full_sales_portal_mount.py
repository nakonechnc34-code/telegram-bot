"""Combine original full web Sales with exact prior preview and native scope.

No data source/role authority here. Reuse the independently validated
NativeMount and old EmployeeSalesMount route handlers on one actual app.
Android continues receiving its original preview object unchanged.
"""
from aiohttp import web
import sales_original_frontend as f
from native_gateway import NativeMount,ROUTES,strict_json
from employee_sales_mount import EmployeeSalesMount
from sales_private_mount import PAGE,ALIAS,CURRENT,LAUNCH
HOME="/api/portal/sales/home-preview"
PREVIEW_PAGE="/sales/revenue-preview"
READS=frozenset({"/sales","/sales/mobile",PREVIEW_PAGE,CURRENT,"/portal-module.css","/portal-module.js",*f.STATIC_ASSETS,*[p for m,p in ROUTES if m=="GET"]})
POSTS=frozenset({LAUNCH,*[p for m,p in ROUTES if m=="POST"]})
QUERIES={p:{s[2]} for p,s in f.STATIC_ASSETS.items() if s[2]}
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def handlers(app):
    rows=[((r.method,r.resource.canonical),r.handler) for r in app.router.routes()]
    out=dict(rows);need(len(out)==len(rows));return out
class FullSalesPortalMount:
    def __init__(self,native,preview):
        need(type(native)is NativeMount and type(preview)is EmployeeSalesMount)
        self.native=native;self.preview=preview
    async def workspace(self,user,prior,mobile):
        return await self.native.workspace(user,prior,mobile)
    def mount(self,app):
        # The temporary registrar apps never run/start. Handlers receive the
        # actual native request/app, so central live cookie/scope recheck is
        # unchanged; no duplicate public route or shadow authority.
        full=web.Application();old=web.Application()
        self.native.mount(full);self.preview.mount(old)
        h=handlers(full);p=handlers(old)
        need(set(p)=={("GET",PAGE),("GET",ALIAS),("GET",CURRENT),("POST",LAUNCH),("POST",HOME)})
        want=set(ROUTES)|{("GET","/sales"),("GET","/sales/mobile")}|{("GET",x) for x in f.STATIC_ASSETS}
        need(set(h)==want and ("POST",HOME) in h)
        for (method,path),handler in h.items():
            if path!=HOME:app.router.add_route(method,path,handler)
        for key in (("GET",CURRENT),("POST",LAUNCH),("POST",HOME)):
            app.router.add_route(*key,p[key])
        async def partial_preview(request):
            # Exact existing preview handler performs native auth, scoped
            # read and recheck. Alias is not PAGE/ALIAS so returns JSON.
            result=await p[("GET",CURRENT)](request)
            if result.status!=200:return result
            from sales_visual_preview import render,HEADERS
            from routes.portal_pilot import _phone_entry
            return web.Response(text=render(strict_json(result.body),mobile=_phone_entry(request)),content_type="text/html",headers=HEADERS)
        app.router.add_get(PREVIEW_PAGE,partial_preview,allow_head=False)
