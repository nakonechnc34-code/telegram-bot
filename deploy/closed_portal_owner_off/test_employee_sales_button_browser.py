"""Isolated real portal browser click regression. No external net or DB/provider."""
import asyncio
import os
from datetime import datetime,timedelta,timezone
from pathlib import Path
from urllib.parse import urlsplit
from aiohttp import ClientSession
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[2]
HOST="wokkeruser.ru";ORIGIN="https://"+HOST
SECRET="0123456789abcdef"*4
DESKTOP_COOKIE="A"*43;MOBILE_COOKIE="m."+"B"*43
async def run():
    import private_employee_launcher as launch
    os.environ.update(launch.FLAGS,DATABASE_URL="postgresql://nobody@/no_legacy_db?host=/nonexistent-wokker-legacy",
        ADMIN_PASSWORD="unused-sentinel-only-not-an-account",WOKKER_PORTAL_SESSION_SECRET=SECRET)
    import db
    def denied(*a,**kw):raise AssertionError("legacy DB/provider unavailable in browser fixture")
    db.get_conn=db.get_pool=db.init_pool=db.init_async_pool=denied
    from routes import portal_session as central
    from utils.native_employee_pilot import NativeEmployeePilot
    from employee_sales_scope import EmployeeSalesScope
    from employee_sales_mount import EmployeeSalesMount
    from sales_private_mount import BoundPreview,MSK
    from aiohttp import web
    owner=dict(user_id=1,login="own01",full_name="Fixture Owner",position="Руководитель проекта",is_admin=True,is_super_admin=True,
        is_fired=False,is_blocked=False,permissions={},restaurant_key=None,additional_restaurant_keys=[],office_employee=False)
    keyed={central._session_db_key(v,bytes.fromhex(SECRET)) for v in (DESKTOP_COOKIE,MOBILE_COOKIE)}
    class Backend(NativeEmployeePilot):
        def session_user(self,key):return dict(owner) if key in keyed else None
    backend=Backend(denied,denied)
    now=datetime.now(timezone.utc);today=now.astimezone(MSK).date()
    doc=dict(observed_at=now.isoformat(),names={"a":"Fixture Point"},days=[
        dict(day=(today-timedelta(days=1)).isoformat(),points=[dict(key="a",coverage="UNKNOWN_NO_ROWS",turnover=None)]),
        dict(day=today.isoformat(),points=[dict(key="a",coverage="PRESENT",turnover="20.00")])])
    preview=object.__new__(BoundPreview);preview.read=lambda:doc
    async def directory():return [dict(key="a",name="Fixture Point",active=True,territory_manager_id=1)]
    app=launch.build(backend,sales_mount=EmployeeSalesMount(preview,EmployeeSalesScope(directory)))
    server=TestServer(app);await server.start_server()
    old=(ROOT/"frontend/portal-module-launch.js").read_bytes()
    candidate=(ROOT/"frontend/portal-module-launch-native-sales.js").read_bytes()
    try:
        async with ClientSession(auto_decompress=False) as http,async_playwright() as pw:
            browser=await pw.chromium.launch(headless=True)
            async def scenario(use_old,mobile=False,authenticated=True):
                events=[];ctx=await browser.new_context(service_workers="block",viewport={"width":390 if mobile else 1440,"height":844},
                    user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)" if mobile else None)
                if authenticated:await ctx.add_cookies([dict(name=central.PORTAL_COOKIE_NAME,value=MOBILE_COOKIE if mobile else DESKTOP_COOKIE,url=ORIGIN+"/",secure=True,httpOnly=True,sameSite="Lax")])
                async def proxy(route):
                    req=route.request;u=urlsplit(req.url)
                    if u.scheme!="https" or u.hostname!=HOST or u.port is not None:return await route.abort()
                    incoming=await req.all_headers()
                    headers={k:v for k,v in incoming.items() if k.lower() not in ("host","connection","content-length","accept-encoding")}
                    headers["Host"]=HOST
                    target=u.path+("?" + u.query if u.query else "")
                    async with http.request(req.method,server.make_url(target),headers=headers,data=req.post_data_buffer,allow_redirects=False) as response:
                        body=await response.read();status=response.status
                        out={k:v for k,v in response.headers.items() if k.lower() not in ("content-length","transfer-encoding","connection")}
                    # The prior exact browser script, with actual app response headers.
                    if u.path=="/portal-module-launch.js":body=old if use_old else candidate
                    events.append((req.method,u.path,incoming.get("origin"),status))
                    await route.fulfill(status=status,headers=out,body=body)
                await ctx.route("**/*",proxy)
                page=await ctx.new_page()
                try:
                    if not authenticated:
                        response=await page.goto(ORIGIN+"/sales/mobile");assert response.status==401
                        return events
                    response=await page.goto(ORIGIN+("/mobile" if mobile else "/"),wait_until="domcontentloaded")
                    assert await response.header_value("referrer-policy")=="no-referrer"
                    link=page.locator('a[href="/sales/mobile"]' if mobile else 'a[href="/sales"]').first
                    await link.wait_for(state="visible",timeout=20000)
                    await link.click()
                    if use_old:
                        await page.wait_for_url(ORIGIN+"/api/portal/launch",timeout=15000)
                        post=[x for x in events if x[0]=="POST" and x[1]=="/api/portal/launch"]
                        assert len(post)==1 and post[0][2]!=ORIGIN and post[0][3]==403,post
                        print("OLD_CHROMIUM_FORM_ORIGIN_REJECTED",post[0][2] in ("null",None),post[0][3])
                    else:
                        await page.wait_for_url(ORIGIN+"/sales/mobile",timeout=15000)
                        await page.get_by_role("heading",name="WOKKER Sales").wait_for()
                        assert await page.get_by_text("Fixture Point",exact=True).first.is_visible()
                        assert not any(x[0]=="POST" and x[1]=="/api/portal/launch" for x in events)
                        assert any(x[0]=="GET" and x[1]=="/sales/mobile" and x[3]==200 for x in events)
                        print("REAL_NATIVE_BROWSER_SALES_GET_OK", "MOBILE" if mobile else "DESKTOP")
                    return events
                finally:await ctx.close()
            try:
                await scenario(True)
                await scenario(False)
                await scenario(False,mobile=True)
                await scenario(False,authenticated=False)
                # Preserve other module interception, even though its release is held.
                ctx=await browser.new_context(service_workers="block")
                page=await ctx.new_page();posted=[]
                async def stub(route):
                    req=route.request;u=urlsplit(req.url)
                    if u.path=="/":await route.fulfill(status=200,content_type="text/html",body='<a href="/schedule">Schedule</a><script src="/portal-module-launch.js"></script>')
                    elif u.path=="/portal-module-launch.js":await route.fulfill(status=200,content_type="application/javascript",body=candidate)
                    elif u.path=="/api/portal/launch":posted.append((req.method,req.post_data));await route.fulfill(status=403,body="")
                    else:await route.abort()
                await ctx.route("**/*",stub);await page.goto(ORIGIN+"/");await page.get_by_text("Schedule").click()
                await page.wait_for_url(ORIGIN+"/api/portal/launch");assert posted==[("POST","destination=%2Fschedule")]
                await ctx.close();print("OTHER_MODULE_POST_UNCHANGED_ANON_SALES_401")
            finally:await browser.close()
    finally:await server.close()
if __name__=="__main__":asyncio.run(run())
