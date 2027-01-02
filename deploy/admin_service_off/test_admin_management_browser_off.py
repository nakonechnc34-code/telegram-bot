"""Actual local TLS Chromium mobile and desktop dashboard + original Admin shell."""
import asyncio,ssl,tempfile,subprocess
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from aiohttp import web,ClientSession
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright
from test_admin_identity_off import make_app,fixture,central,management
HOST="wokkeruser.ru";CANONICAL="https://"+HOST
async def run():
    with patch("public_proxy_guard_off.native_peer",return_value=True),patch.object(management,"read",side_effect=lambda:fixture()[0]),patch.object(management,"read_metrics",side_effect=lambda:fixture()[1]):
        app=make_app();up=TestServer(app);await up.start_server()
        try:
            with tempfile.TemporaryDirectory() as d:
                cert=Path(d)/"cert.pem";key=Path(d)/"key.pem"
                subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN="+HOST,"-keyout",str(key),"-out",str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
                tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key)
                async with ClientSession(auto_decompress=False) as http,async_playwright() as pw:
                    async def proxy(request):
                        headers={k:v for k,v in request.headers.items() if k.lower() not in ("host","connection","content-length","accept-encoding")}
                        headers["Host"]=HOST;headers["X-Wokker-Verified-Client-IP"]="127.0.0.1"
                        if request.method=="POST":
                            assert headers.get("Origin")==origin
                            headers["Origin"]=CANONICAL # ephemeral fixture port only
                        async with http.request(request.method,up.make_url(request.rel_url),headers=headers,data=await request.read(),allow_redirects=False) as r:
                            return web.Response(status=r.status,body=await r.read(),headers={k:v for k,v in r.headers.items() if k.lower() not in ("content-length","transfer-encoding","connection")})
                    front=web.Application();front.router.add_route("*","/{tail:.*}",proxy)
                    edge=TestServer(front,scheme="https");await edge.start_server(ssl=tls)
                    origin=CANONICAL+":"+str(edge.port)
                    browser=await pw.chromium.launch(headless=True,args=["--no-proxy-server","--host-resolver-rules=MAP "+HOST+" 127.0.0.1, EXCLUDE localhost"])
                    async def ctx(mobile,cookie):
                        c=await browser.new_context(viewport={"width":390 if mobile else 1440,"height":844 if mobile else 1000},ignore_https_errors=True,service_workers="block",device_scale_factor=2 if mobile else 1)
                        async def no_external(route):
                            u=urlsplit(route.request.url)
                            if u.scheme=="https" and u.hostname==HOST and u.port==edge.port:await route.continue_()
                            else:await route.abort()
                        await c.route("**/*",no_external)
                        await c.add_cookies([dict(name=central.PORTAL_COOKIE_NAME,value=cookie,url=origin+"/",secure=True,httpOnly=True,sameSite="Lax")])
                        return c
                    try:
                        out=Path("admin-preview");out.mkdir(exist_ok=True)
                        for mobile,cookie in ((True,"m."+"M"*43),(False,"A"*43)):
                            c=await ctx(mobile,cookie);page=await c.new_page()
                            await page.goto(origin+"/management",wait_until="domcontentloaded")
                            await page.get_by_text("37,4%",exact=True).wait_for(state="visible",timeout=20000)
                            assert await page.locator("#active-count").text_content()=="3 / 3"
                            assert await page.locator(".module").count()==3
                            assert await page.locator(".module-actions button:disabled").count()==11
                            assert await page.get_by_text("pilot/example",exact=True).count()>=2
                            assert await page.locator(".bottom-nav").is_visible()
                            assert not await page.locator("#module-list").is_visible()
                            assert not await page.locator("#github").is_visible()
                            assert await page.get_by_text("WOKKER_PORTAL_SESSION_SECRET",exact=True).is_visible()
                            assert await page.get_by_text("Настроено · скрыто",exact=True).is_visible()
                            await page.get_by_role("link",name="Модули",exact=True).click()
                            await page.locator(".module-sales summary").click()
                            await page.get_by_text("Интерфейс",exact=True).wait_for(state="visible")
                            assert await page.get_by_text("Данные",exact=True).is_visible()
                            assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                            await page.evaluate("document.querySelector('.eyebrow').textContent='ДЕМО · УСЛОВНЫЕ ДАННЫЕ'; document.querySelector('footer').textContent='WOKKER · Пример дизайна · Не реальные данные'")
                            for tab in ("overview","modules","github","logs","more"):
                                await page.evaluate("(t)=>location.hash=t",tab)
                                await page.wait_for_timeout(100)
                                await page.screenshot(path=str(out/(("mobile-" if mobile else "desktop-")+tab+"-demo.png")),full_page=True,animations="disabled")
                            await c.close()
                        c=await ctx(False,"A"*43);page=await c.new_page()
                        await page.goto(origin+"/admin",wait_until="domcontentloaded")
                        await page.locator("#app").wait_for(state="visible",timeout=20000)
                        await page.get_by_text("Fixture Owner",exact=True).wait_for(state="visible")
                        await page.locator("#nav-owner-management-status").wait_for(state="visible")
                        assert not await page.locator("#login-screen").is_visible()
                        await c.close()
                        print("ORIGINAL_ADMIN_AND_OWNER_MOBILE_DESKTOP_MANAGEMENT_BROWSER_OK",flush=True)
                    finally:await browser.close();await edge.close()
        finally:await up.close()
if __name__=="__main__":asyncio.run(run())
