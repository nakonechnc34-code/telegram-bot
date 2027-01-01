"""Actual pinned Sales scripts through aiohttp native gateway, Chromium.
Fixture principal and peer response only; no real user, DB, provider or deploy.
"""
import asyncio,sys,types
from pathlib import Path
from unittest.mock import patch
from aiohttp import web
from playwright.async_api import async_playwright
from psycopg2.extras import RealDictRow
from native_gateway_public_assets import Client,NativeMount
from sales_original_frontend import STATIC_ASSETS
ROW=[dict(key="fixture",name="Fixture",active=True,territory_manager_id=1)]
async def directory():return ROW
async def main():
    import routes
    central=types.ModuleType("routes.portal_session")
    sales=types.ModuleType("routes.portal_sales")
    principal=RealDictRow([("user_id",1),("is_super_admin",True),("is_blocked",False),("is_fired",False),("position","ТУ"),("permissions",{})])
    auth_paths=[]
    async def current(req):
        auth_paths.append(req.path)
        if req.path in STATIC_ASSETS:return None # reproduce actual asset auth failure
        return principal if req.cookies.get("test_session")=="fixture" else None
    central.get_portal_session_user=current;central._staff_account=lambda u:True
    sales.sales_allowed=lambda u:True
    calls=[]
    async def peer(self,op,b,scope):
        calls.append(op)
        if op=="me":return 200,dict(success=True,full_name="Fixture",layout_scope="1",can_check_iiko=False,can_preview_iiko=False,iiko_restaurant_keys=[],can_enter_sales_turnover=False)
        if op=="restaurants":return 200,dict(success=True,data=[])
        return 503,dict(error="CURRENT_OR_UNCERTIFIED_METRICS_HELD")
    m=NativeMount(Client(Path("/fixture.sock"),b"x"*32,10008),directory,history_authority="LOCAL_RESTORED_PRIOR_REPORT_ONLY",current_source_enabled=True)
    origin=""
    @web.middleware
    async def exact_post(req,handler):
        if req.method=="POST" and req.headers.getall("Origin",[])!=[origin]:return web.Response(status=403)
        return await handler(req)
    app=web.Application(middlewares=[exact_post])
    with patch.dict(sys.modules,{"routes.portal_session":central,"routes.portal_sales":sales}),patch.object(routes,"portal_session",central,create=True),patch.object(routes,"portal_sales",sales,create=True),patch.object(Client,"call",peer):
        m.mount(app)
        runner=web.AppRunner(app);await runner.setup();site=web.TCPSite(runner,"127.0.0.1",0);await site.start()
        origin="http://127.0.0.1:"+str(site._server.sockets[0].getsockname()[1])
        try:
            async with async_playwright() as pw:
                browser=await pw.chromium.launch()
                anon=await browser.new_context()
                for path,(_,mime,q) in STATIC_ASSETS.items():
                    url=origin+path+("?" + q if q else "")
                    res=await anon.request.get(url);assert res.status==200,(path,res.status);assert res.headers["content-type"].split(";")[0]==mime
                    bad=await anon.request.get(origin+path+"?wrong=1");assert bad.status==404
                assert (await anon.request.get(origin+"/sales")).status==401
                assert (await anon.request.get(origin+"/sales/mobile")).status==401
                assert (await anon.request.get(origin+"/api/portal/sales/restaurants")).status==401
                assert (await anon.request.post(origin+"/api/sales/me",headers={"Origin":origin},data={})).status==401
                await anon.close()
                ctx=await browser.new_context();await ctx.add_cookies([dict(name="test_session",value="fixture",url=origin)])
                page=await ctx.new_page();responses={};errors=[]
                page.on("response", lambda r:responses.update({r.url.split(origin)[-1]:r.status}))
                page.on("pageerror",lambda e:errors.append(str(e)))
                await page.route("https://**/*",lambda route:route.abort())
                await page.goto(origin+"/sales",wait_until="domcontentloaded")
                await page.locator("#sales-app-shell").wait_for(state="visible",timeout=10000)
                assert responses.get("/sales/native-readonly-guard.js")==200,responses
                assert responses.get("/sales.js?v=password-campaign-1")==200,responses
                assert responses.get("/api/sales/me")==200,responses
                assert not errors,errors
                assert "me" in calls and not set(auth_paths)&set(STATIC_ASSETS)
                await browser.close()
        finally:await runner.cleanup()
    print("SALES_ORIGINAL_CHROMIUM_AUTHORIZED_SHELL_AND_PUBLIC_PINNED_ASSETS_OK")
if __name__=="__main__":asyncio.run(main())
