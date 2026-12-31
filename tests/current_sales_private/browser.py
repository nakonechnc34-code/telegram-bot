"""Actual mobile browser of current-only original Sales route, no DTO mocks."""
from pathlib import Path
import os
import re
import sys
import threading
import time
from urllib.parse import urlsplit

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from tests.central_sales_ui.browser import (HOST,ORIGIN,COOKIE,Relay,Server,tls_check,context,status,need)
from playwright.sync_api import sync_playwright,expect

ENTRY="/api/portal/closed/sales-current"
PHASE="START"


def signal(progress,name):
    (progress/name).touch()


def wait(progress,name):
    for _ in range(600):
        if (progress/name).exists():return
        time.sleep(.1)
    raise RuntimeError("fixture coordination timeout")


def current_response(r):
    return urlsplit(r.url).path==ENTRY and r.request.method=="POST"


def mobile(browser,password,progress):
    global PHASE
    with context(browser,True) as ctx:
        page=ctx.new_page()
        errors=[];requests=[]
        page.on("pageerror",lambda _:errors.append(True))
        page.on("request",lambda req:requests.append((urlsplit(req.url).path,"authorization" in req.headers)))
        PHASE="NATIVE_SESSION"
        # Use the actual same-origin native login endpoint; no cookie minting,
        # no mock route or separate Sales login. Original portal form/launch
        # already exercised by #975; this scoped test deliberately does not
        # claim its unavailable full workspace or other modules.
        page.goto(ORIGIN+"/sales/mobile")
        need(not page.locator("#report").count())
        result=page.evaluate("""async password=>{const r=await fetch('/api/portal/mobile/login',{
          method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({login:'lab99',password})});return r.status}""",password)
        need(result==200)
        cookies=[c for c in ctx.cookies() if c["name"]==COOKIE]
        need(len(cookies)==1 and cookies[0]["secure"] and cookies[0]["httpOnly"] and cookies[0]["value"].startswith("m."))
        PHASE="ORIGINAL_CURRENT_ONLY_ROUTE"
        with page.expect_response(current_response) as first:page.goto(ORIGIN+"/sales/mobile")
        need(first.value.status==200 and first.value.request.post_data_json=={})
        page.wait_for_url(ORIGIN+"/sales/mobile")
        expect(page.locator("body")).to_have_attribute("data-sales-current-only","1")
        expect(page.locator(".sales-brand")).to_be_visible()
        need(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        page.set_viewport_size({"width":360,"height":800})
        need(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        expect(page.locator("body")).to_have_attribute("data-current-state","rehearsal")
        expect(page.locator("#status")).to_contain_text("Тестовый контур")
        expect(page.locator("#report")).to_contain_text("Тестовые показатели не отображаются как продажи")
        need(not page.locator("#report .amount").count() and "₽" not in page.locator("#report").inner_text())
        for selector in ('[data-period="7d"]','[data-period="30d"]','#choose-restaurants','#choose-dates',
                         '[data-view="plans"]','[data-view="rating"]','[data-view="more"]'):
            expect(page.locator(selector)).to_be_disabled()
        n=sum(p==ENTRY for p,_ in requests)
        page.locator('[data-period="yesterday"]').click()
        expect(page.locator('[data-period="yesterday"]')).to_have_attribute("aria-pressed","true")
        expect(page.locator("body")).to_have_attribute("data-current-state","rehearsal")
        page.locator('[data-period="1d"]').click()
        need(sum(p==ENTRY for p,_ in requests)==n)
        need(not page.locator("input[type=password]:visible").count())
        need(not any(a or p.startswith(("/api/sales","/api/portal/sales")) for p,a in requests))
        for path in ("/api/portal/sales/overview","/api/portal/sales/plans","/api/portal/sales/rating","/api/sales/login"):
            need(status(page,path,{})==404)
        # Exclude our own negative probes from the autonomous request assertion.
        baseline=len(requests)
        PHASE="READER_DOWN"
        signal(progress,"browser-ready");wait(progress,"reader-down")
        with page.expect_response(current_response) as response:page.locator("#retry").click()
        need(response.value.status==503)
        expect(page.locator("body")).to_have_attribute("data-current-state","unavailable")
        expect(page.locator("#status")).to_contain_text("Данные временно недоступны")
        need(not page.locator("#report .amount").count())
        signal(progress,"browser-down-ok");wait(progress,"reader-up")
        PHASE="READER_UP"
        with page.expect_response(current_response) as response:page.locator("#retry").click()
        need(response.value.status==200)
        expect(page.locator("body")).to_have_attribute("data-current-state","rehearsal")
        signal(progress,"browser-up-ok");wait(progress,"reader-stale")
        PHASE="STALE_REHEARSAL"
        with page.expect_response(current_response) as response:page.locator("#retry").click()
        need(response.value.status==200)
        expect(page.locator("#status")).to_contain_text("источник неактуален")
        need(not page.locator("#report .amount").count() and "₽" not in page.locator("#report").inner_text())
        signal(progress,"browser-stale-ok");wait(progress,"reader-restored")
        PHASE="CENTRAL_LOGOUT"
        need(status(page,"/api/portal/logout",{})==200)
        with page.expect_response(current_response) as response:page.locator("#retry").click()
        need(response.value.status==401)
        expect(page.locator("#status")).to_contain_text("Доступ закрыт")
        need(not page.locator("#report .amount").count())
        need(not errors)
        need(not any(a or p.startswith(("/api/sales","/api/portal/sales")) for p,a in requests[baseline:]))
        page.goto(ORIGIN+"/sales/mobile")
        need(not page.locator("#report").count())
        print("ACTUAL_MOBILE_CURRENT_ONLY_BROWSER_REHEARSAL_UNAVAILABLE_STALE_LOGOUT_OK",flush=True)


def main():
    uid,gid,cert,progress=sys.argv[1:]
    need(os.getuid()==0 and int(uid)>0 and int(gid)>0)
    interfaces={l.split(":")[0].strip() for l in open("/proc/net/dev") if ":" in l}
    need(interfaces=={"lo"} and os.stat("/proc/self/ns/net").st_ino!=os.stat("/proc/1/ns/net").st_ino)
    pin=tls_check(cert);password=sys.stdin.read().strip()
    need(re.fullmatch(r"[a-f0-9]{64}",password) is not None)
    with Server(("127.0.0.1",443),Relay) as server:
        os.setgroups([]);os.setgid(int(gid));os.setuid(int(uid))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(headless=True,args=["--no-proxy-server","--disable-background-networking",
                    "--host-resolver-rules=MAP "+HOST+" 127.0.0.1, MAP * ~NOTFOUND",
                    "--ignore-certificate-errors-spki-list="+pin])
                try:mobile(browser,password,Path(progress))
                finally:browser.close()
        finally:server.shutdown();thread.join()


if __name__=="__main__":
    try:main()
    except Exception as exc:
        print("CURRENT_MOBILE_UI_HOLD",PHASE,type(exc).__name__,flush=True)
        raise SystemExit(78) from None
