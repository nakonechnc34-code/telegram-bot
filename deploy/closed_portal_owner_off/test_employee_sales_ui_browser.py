"""Isolated real portal browser click regression. No external net or DB/provider."""
import asyncio
import os
import ssl
import sys
import json
import subprocess
import tempfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
from urllib.parse import urlsplit
from aiohttp import ClientSession,web
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[2]
HOST="wokkeruser.ru";CANONICAL="https://"+HOST
SECRET="0123456789abcdef"*4
DESKTOP_COOKIE="A"*43;MOBILE_COOKIE="m."+"B"*43;TU_COOKIE="T"*43;DENIED_COOKIE="D"*43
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
    import employee_sales_ui_mount as overlay_mount
    sys.modules["employee_sales_mount"]=overlay_mount
    from employee_sales_mount import EmployeeSalesMount
    from sales_private_mount import BoundPreview,MSK
    owner=dict(user_id=1,login="own01",full_name="Fixture Owner",position="Руководитель проекта",is_admin=True,is_super_admin=True,
        is_fired=False,is_blocked=False,permissions={},restaurant_key=None,additional_restaurant_keys=[],office_employee=False)
    territory=dict(owner,user_id=2,login="ter02",full_name="Fixture TU",position="Территориальный управляющий",is_super_admin=False,permissions={"sales_access":True})
    denied_user=dict(territory,user_id=3,login="den03",permissions={})
    keyed={central._session_db_key(cookie,bytes.fromhex(SECRET)):user for cookie,user in ((DESKTOP_COOKIE,owner),(MOBILE_COOKIE,owner),(TU_COOKIE,territory),(DENIED_COOKIE,denied_user))}
    class Backend(NativeEmployeePilot):
        def session_user(self,key):return dict(keyed[key]) if key in keyed else None
    backend=Backend(denied,denied)
    now=datetime.now(timezone.utc);today=now.astimezone(MSK).date()
    doc=dict(observed_at=now.isoformat(),names={"a":"Fixture Point","b":"Other Point"},days=[
        dict(day=(today-timedelta(days=1)).isoformat(),points=[dict(key="a",coverage="UNKNOWN_NO_ROWS",turnover=None),dict(key="b",coverage="UNKNOWN_NO_ROWS",turnover=None)]),
        dict(day=today.isoformat(),points=[dict(key="a",coverage="PRESENT",turnover="20.00"),dict(key="b",coverage="PRESENT",turnover="30.00")])])
    preview=object.__new__(BoundPreview);preview.read=lambda:doc
    async def directory():return [dict(key="a",name="Fixture Point",active=True,territory_manager_id=2),dict(key="b",name="Other Point",active=True,territory_manager_id=3)]
    app=launch.build(backend,sales_mount=EmployeeSalesMount(preview,EmployeeSalesScope(directory)))
    server=TestServer(app);await server.start_server()
    old=(ROOT/"frontend/portal-module-launch.js").read_bytes()
    candidate=(ROOT/"frontend/portal-module-launch-native-sales.js").read_bytes()
    try:
        # A real local TLS connection retains Chromium navigation/redirect
        # semantics. Only the fixture Host header is normalized to the exact
        # real Caddy upstream host; browser Origin is never rewritten.
        with tempfile.TemporaryDirectory() as d:
            cert=Path(d)/"cert.pem";key=Path(d)/"key.pem"
            subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN="+HOST,"-keyout",str(key),"-out",str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
            tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key)
            async with ClientSession(auto_decompress=False) as http,async_playwright() as pw:
                mode={"old":False};events=[];posted=[]
                async def proxy(request):
                    if request.path=="/fixture-other":
                        return web.Response(text='<a href="/schedule">Schedule</a><script src="/portal-module-launch.js"></script>',content_type="text/html")
                    headers={k:v for k,v in request.headers.items() if k.lower() not in ("host","connection","content-length","accept-encoding")}
                    headers["Host"]=HOST
                    body_in=await request.read()
                    if request.path=="/api/portal/launch":posted.append((request.method,body_in.decode("ascii")))
                    async with http.request(request.method,server.make_url(request.rel_url),headers=headers,data=body_in,allow_redirects=False) as response:
                        body=await response.read();status=response.status
                        out={k:v for k,v in response.headers.items() if k.lower() not in ("content-length","transfer-encoding","connection")}
                    if request.path=="/portal-module-launch.js":body=old if mode["old"] else candidate
                    events.append((request.method,request.path,request.headers.get("Origin"),status))
                    return web.Response(status=status,headers=out,body=body)
                front=web.Application();front.router.add_route("*","/{tail:.*}",proxy)
                edge=TestServer(front,scheme="https");await edge.start_server(ssl=tls)
                origin="https://"+HOST+":"+str(edge.port)
                browser=await pw.chromium.launch(headless=True,args=["--no-proxy-server","--host-resolver-rules=MAP "+HOST+" 127.0.0.1, EXCLUDE localhost"])
                async def context(mobile=False,authenticated=True,cookie=None):
                    options=dict(service_workers="block",viewport={"width":390 if mobile else 1440,"height":844},ignore_https_errors=True)
                    if mobile:options["user_agent"]="Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)"
                    ctx=await browser.new_context(**options)
                    async def no_external(route):
                        u=urlsplit(route.request.url)
                        if u.scheme=="https" and u.hostname==HOST and u.port==edge.port:await route.continue_()
                        else:await route.abort()
                    await ctx.route("**/*",no_external)
                    if authenticated:await ctx.add_cookies([dict(name=central.PORTAL_COOKIE_NAME,value=cookie or (MOBILE_COOKIE if mobile else DESKTOP_COOKIE),url=origin+"/",secure=True,httpOnly=True,sameSite="Lax")])
                    return ctx
                async def scenario(use_old,mobile=False,authenticated=True):
                    mode["old"]=use_old;events.clear();posted.clear();ctx=await context(mobile,authenticated);page=await ctx.new_page()
                    try:
                        if not authenticated:
                            response=await page.goto(origin+"/sales/mobile");assert response.status==401
                            return
                        response=await page.goto(origin+("/mobile" if mobile else "/"),wait_until="domcontentloaded")
                        assert await response.header_value("referrer-policy")=="no-referrer"
                        link=page.locator('a[href="/sales/mobile"]' if mobile else 'a[href="/sales"]').first
                        await link.wait_for(state="visible",timeout=20000);await link.click()
                        if use_old:
                            await page.wait_for_url(origin+"/api/portal/launch",timeout=15000)
                            post=[x for x in events if x[0]=="POST" and x[1]=="/api/portal/launch"]
                            assert len(post)==1 and post[0][2] in ("null",None) and post[0][3]==403,post
                            print("OLD_CHROMIUM_FORM_ORIGIN_REJECTED",True,403)
                        else:
                            await page.wait_for_url(origin+"/sales/mobile",timeout=15000)
                            assert any(x[0]=="GET" and x[1]=="/sales/mobile" and x[3]==200 for x in events),[(a,b,d) for a,b,c,d in events]
                            await page.locator("#preview-total").wait_for(state="visible",timeout=10000)
                            assert "50,00" in await page.locator("#preview-total").inner_text()
                            meta=json.loads(await page.locator('meta[name="wokker-sales-preview"]').get_attribute("content"))
                            assert meta["days"][0]["points"][0]["turnover"] is None and meta["days"][0]["points"][0]["coverage"]=="UNKNOWN_NO_ROWS"
                            assert (await page.locator("#report").count()>0)==mobile
                            assert "Fixture Point" in await page.locator("#preview-rows").inner_text()
                            checkpoint=len(events)
                            if mobile:
                                await page.locator('[data-period="yesterday"]').click();assert await page.locator("#preview-total").inner_text()=="Нет данных"
                                await page.locator('[data-period="1d"]').click();await page.locator("#choose-restaurants").click()
                                await page.locator('#restaurant-list input[value=b]').uncheck();await page.locator("#apply-restaurants").click()
                                assert await page.locator("#preview-rows .line").count()==1
                                assert await page.locator('.tabs [data-view=plans]').is_disabled()
                            else:
                                await page.locator('[data-rest-period="yesterday"]').click();assert await page.locator("#preview-total").inner_text()=="Нет данных"
                                await page.locator('[data-rest-period="1d"]').click();await page.locator("#restaurant-select").click()
                                await page.locator('#sales-restaurant-options input[value=b]').uncheck();await page.locator("#exec-rest-apply").click()
                                assert await page.locator("#preview-rows tr").count()==1
                                assert await page.locator("#btn-export").is_disabled()
                            assert "20,00" in await page.locator("#preview-total").inner_text()
                            assert not any("/api/" in x[1] for x in events[checkpoint:])
                            assert not any(x[0]=="POST" and x[1]=="/api/portal/launch" for x in events)
                            print("REAL_NATIVE_BROWSER_SCOPED_ORIGINAL_VISUAL_OK","MOBILE" if mobile else "DESKTOP")
                    finally:await ctx.close()
                try:
                    await scenario(True)
                    await scenario(False)
                    await scenario(False,mobile=True)
                    await scenario(False,authenticated=False)
                    mode["old"]=False
                    ctx=await context(cookie=TU_COOKIE);page=await ctx.new_page();reply=await page.goto(origin+"/sales/mobile");assert reply.status==200
                    await page.locator("#preview-total").wait_for(state="visible");assert "20,00" in await page.locator("#preview-total").inner_text()
                    meta=json.loads(await page.locator('meta[name="wokker-sales-preview"]').get_attribute("content"))
                    assert {p["key"] for d in meta["days"] for p in d["points"]}=={"a"} and "Other Point" not in await page.content()
                    await ctx.close();ctx=await context(cookie=DENIED_COOKIE);page=await ctx.new_page();reply=await page.goto(origin+"/sales/mobile");assert reply.status==403
                    await ctx.close();print("STRICT_TU_SCOPE_ONLY_AND_DENIED_EMPLOYEE_403")
                    posted.clear()
                    ctx=await context(authenticated=False);page=await ctx.new_page()
                    await page.goto(origin+"/fixture-other");await page.get_by_text("Schedule").click()
                    await page.wait_for_url(origin+"/api/portal/launch");assert posted==[("POST","destination=%2Fschedule")]
                    await ctx.close();print("OTHER_MODULE_POST_UNCHANGED_ANON_SALES_401")
                finally:await browser.close();await edge.close()
    finally:await server.close()
if __name__=="__main__":asyncio.run(run())
