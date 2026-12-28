"""Browser regression: real owner shell/preview response, synthetic data only."""
import asyncio
from datetime import datetime, date, timedelta
from io import BytesIO
import os

import pytest

pytestmark=pytest.mark.skipif(os.getenv("WOKKER_YANDEX_PREVIEW_BROWSER_CI")!="1",
                              reason="requires isolated Chromium fixture")


def test_exact_owner_png_object_url_csp(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from playwright.async_api import async_playwright
    from PIL import Image
    from app import security_headers_middleware
    from routes import yandex_ratings as r
    from utils import yandex_rating_image as g, yandex_review_digest as d

    now=datetime(2026,12,28,14,46,tzinfo=r.MOSCOW)
    names=[f"Тестовая точка {n}" for n in range(1,7)]
    ratings=g.card(now,[{"name":name,"vendor":47,"maps":None,
                         "number_of_five_star_reviews":5,"next_user_rating":48}
                        for name in names],include_maps=False)
    days=tuple(date(2026,12,25)+timedelta(days=i) for i in range(3))
    overview=d.render_png({"days":days,"rows":[(name,((0,3),(1,4),(0,5))) for name in names],
                           "totals":((0,18,6,6),(6,24,6,6),(0,30,6,6)),
                           "service":d.ALL_SERVICES})
    pictures={"ratings":ratings,"overview":overview}
    expected={}
    for kind,png in pictures.items():
        with Image.open(BytesIO(png)) as image:
            image.load()
            assert image.format=="PNG"
            expected[kind]=image.size

    sid="11111111-1111-4111-8111-111111111111"
    state={"points":[{"key":str(i),"name":n} for i,n in enumerate(names)],
           "mapping":{},"mapping_revision":None,"territories":[{"id":"test","name":"Тест"}],
           "sources":{"vendor":None,"maps":None},"preview":"synthetic",
           "scheduler_enabled":True,"overview_available":True,"test_available":False,
           "schedules":[{"schedule_id":sid,"revision":sid,"territory_id":"test",
                         "topic_link":"synthetic","daily_time":"15:30","weekdays":[0,2,4],
                         "include_overview":True,"include_maps":False,
                         "scope_count":6,"mapping_ready":True,"enabled":True,"test_state":"sent",
                         "vendor_readiness":{"scope_ready":True,"service_ready":True,
                                             "period":[x.isoformat() for x in (days[0],days[-1])],
                                             "aggregate_ready":True,"ratings":6,"forecasts":6,
                                             "territory_points":6,"rating_snapshot_complete":True}}]}
    calls=[]
    def action(key,uid,op,body):
        assert (key,uid)==("synthetic-session",1)
        if op=="read":
            assert body=={}
            return state
        assert op=="preview" and set(body)=={"schedule_id","kind"} and body["schedule_id"]==sid
        calls.append(body["kind"])
        return pictures[body["kind"]]
    async def direct(fn,*args):
        return fn(*args)
    monkeypatch.setattr(r,"owner",lambda:1)
    monkeypatch.setattr(r,"request_identity",lambda req:("synthetic-session",1))
    monkeypatch.setattr(r,"verify_identity",lambda key,uid:None)
    monkeypatch.setattr(r,"is_portal_same_origin",
                        lambda req:req.headers.get("Origin")=="http://"+req.host)
    monkeypatch.setattr(r,"action",action)
    monkeypatch.setattr(r,"_run",direct)

    async def run():
        app=web.Application(middlewares=[security_headers_middleware])
        app.add_routes(r.routes)
        # Exact same actual HTML/JS under a synthetic neighbouring path.
        # This reproduces the previous CSP without modifying global policy.
        app.router.add_get("/admin/yandex-ratings-extra",r.page)
        async with TestServer(app) as server:
            origin=str(server.make_url("/")).rstrip("/")
            async with async_playwright() as pw:
                browser=await pw.chromium.launch()
                try:
                    policies={}
                    for path,allowed in (("/admin/yandex-ratings-extra",False),
                                         ("/admin/yandex-ratings",True)):
                        page=await browser.new_page()
                        async def local_only(route):
                            if route.request.url.startswith(origin+"/"):
                                await route.continue_()
                            else:
                                await route.abort()
                        await page.route("**/*",local_only)
                        await page.add_init_script("""window.violations=[];document.addEventListener(
                          'securitypolicyviolation',e=>violations.push([e.effectiveDirective,e.blockedURI]));""")
                        response=await page.goto(origin+path)
                        assert response.status==200
                        policies[allowed]=response.headers["content-security-policy"]
                        await page.get_by_role("button",name="Настроить").click()
                        for kind,button in (("ratings","#show-image"),("overview","#show-overview")):
                            async with page.expect_response(lambda res:res.url==origin+r.PREFIX+"/preview") as pending:
                                await page.locator(button).click()
                            received=await pending.value
                            assert received.status==200 and received.headers["content-type"].startswith("image/png")
                            assert await received.body()==pictures[kind]
                            await page.wait_for_function("""() => {const e=document.querySelector('#image');
                                return !e.hidden && e.src.startsWith('blob:') && e.complete;}""")
                            if not allowed:
                                await page.wait_for_function("""() => violations.some(v=>v[0]==='img-src'
                                    && v[1].startsWith('blob'))""")
                            dimensions=await page.locator("#image").evaluate("(e)=>[e.naturalWidth,e.naturalHeight]")
                            assert dimensions==list(expected[kind] if allowed else (0,0))
                        if allowed:
                            assert not await page.evaluate("violations.some(v=>v[1].startsWith('blob'))")
                        await page.close()
                    # Exact scope: only img-src differs, never script-src,
                    # connect-src, child-src, frame policy or neighbouring paths.
                    assert policies[True]==policies[False].replace("img-src 'self' data:","img-src 'self' data: blob:")
                    assert "blob:" not in policies[False]
                    assert calls==["ratings","overview","ratings","overview"]
                finally:
                    await browser.close()
    asyncio.run(run())
