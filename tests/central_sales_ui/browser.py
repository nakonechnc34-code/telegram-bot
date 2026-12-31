"""Original browser form actions; no route fulfillment, mock auth or DTOs."""
from contextlib import contextmanager
import base64
import hashlib
import os
import re
import select
import socket
import socketserver
import ssl
import subprocess as sp
import sys
import threading
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

HOST = "wokkeruser.ru"
ORIGIN = "https://" + HOST
COOKIE = "__Host-wokker_portal"
MOBILE = "/api/portal/sales/"
PHASE = "BOUNDARY"

def need(ok):
    if not ok:
        raise RuntimeError("fixture assertion")

class Relay(socketserver.BaseRequestHandler):
    """Opaque TLS bytes from private loopback 443 to fixture loopback 8443."""
    def handle(self):
        try:
            with socket.create_connection(("127.0.0.1",8443),timeout=10) as upstream:
                self.request.settimeout(45)
                upstream.settimeout(45)
                peers={self.request:upstream,upstream:self.request}
                while True:
                    readable,_,_=select.select(list(peers),[],[],45)
                    if not readable:
                        return
                    for src in readable:
                        data=src.recv(65536)
                        if not data:
                            return
                        peers[src].sendall(data)
        except OSError:
            return

class Server(socketserver.ThreadingTCPServer):
    daemon_threads=True
    allow_reuse_address=False

def tls_check(cert):
    context=ssl.create_default_context(cafile=cert)
    with socket.create_connection(("127.0.0.1",8443),timeout=10) as sock:
        with context.wrap_socket(sock,server_hostname=HOST) as secured:
            need(secured.version() in ("TLSv1.2","TLSv1.3"))
            need(secured.getpeercert(binary_form=True)==ssl.PEM_cert_to_DER_cert(open(cert).read()))
    pub=sp.check_output(["openssl","x509","-in",cert,"-pubkey","-noout"])
    der=sp.check_output(["openssl","pkey","-pubin","-outform","DER"],input=pub)
    return base64.b64encode(hashlib.sha256(der).digest()).decode()

@contextmanager
def context(browser,mobile):
    config={"locale":"ru-RU","timezone_id":"Europe/Moscow",
            "service_workers":"block","reduced_motion":"reduce"}
    if mobile:
        config.update(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,
                      device_scale_factor=2,user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1")
    else:
        config.update(viewport={"width":1440,"height":900})
    ctx=browser.new_context(**config)
    ctx.set_default_timeout(45000)
    ctx.route("**/*",lambda route:route.continue_()
              if urlsplit(route.request.url).netloc==HOST and route.request.url.startswith(ORIGIN+"/")
              else route.abort())
    try:
        yield ctx
    finally:
        ctx.close()

def path(response,endpoint,body=None):
    if urlsplit(response.url).path!=endpoint or response.request.method!="POST":
        return False
    if body is None:
        return True
    try:
        actual=response.request.post_data_json
        return all(actual.get(k)==v for k,v in body.items())
    except (ValueError,AttributeError):
        return False

def click_response(page,selector,endpoint,body=None):
    with page.expect_response(lambda r:path(r,endpoint,body)) as info:
        page.locator(selector).click()
    response=info.value
    need(response.status==200 and "no-store" in response.headers.get("cache-control",""))
    return response.json()

def status(page,endpoint,body=None,headers=None):
    return page.evaluate("""async ({endpoint,body,headers})=>{
      const r=await fetch(endpoint,{method:body===null?'GET':'POST',cache:'no-store',
        credentials:'same-origin',headers:{...(body===null?{}:{'Content-Type':'application/json'}),...headers},
        ...(body===null?{}:{body:JSON.stringify(body)})});return r.status
    }""",{"endpoint":endpoint,"body":body,"headers":headers or {}})

def login(page,password,n,mobile):
    page.goto(ORIGIN+"/")
    endpoint="/api/portal/"+("mobile/" if mobile else "")+"login"
    expect(page.locator("#username")).to_be_visible(timeout=45000)
    page.locator("#username").fill(f"lab{n:02}")
    page.locator("#password").fill(password)
    with page.expect_response(lambda r:path(r,endpoint)) as info:
        page.locator("#login button[type=submit]").click()
    need(info.value.status==200)
    expect(page.locator("#workspace")).to_be_visible(timeout=45000)
    cookies=[c for c in page.context.cookies() if c["name"]==COOKIE]
    need(len(cookies)==1 and cookies[0]["secure"] and cookies[0]["httpOnly"])
    need(cookies[0]["value"].startswith("m.")==mobile)

def money(page,value):
    need(type(value) in (int,float))
    return page.evaluate("""v=>new Intl.NumberFormat('ru',{style:'currency',currency:'RUB',
       minimumFractionDigits:0,maximumFractionDigits:0}).format(v)""",value)

def mobile(browser,password):
    global PHASE
    PHASE="MOBILE_LOGIN"
    with context(browser,True) as ctx:
        page=ctx.new_page()
        errors,requests=[],[]
        page.on("pageerror",lambda _:errors.append(True))
        page.on("request",lambda r:requests.append((urlsplit(r.url).path,"authorization" in r.headers)))
        login(page,password,1,True)
        PHASE="MOBILE_ORIGINAL_LAUNCH"
        expect(page.locator('#sections a[href="/sales/mobile"]')).to_be_visible(timeout=45000)
        with page.expect_response(lambda r:path(r,MOBILE+"overview",{"period":"1d"})) as first:
            page.locator('#sections a[href="/sales/mobile"]').click()
        need(first.value.status==200)
        page.wait_for_url(ORIGIN+"/sales/mobile")
        expect(page.locator("#live-amount")).to_be_visible(timeout=45000)
        need(not page.locator("input[type=password]").count())
        PHASE="MOBILE_HISTORICAL"
        data=click_response(page,'[data-period="yesterday"]',MOBILE+"overview",{"period":"yesterday"})
        need(data["has_data"] and len(data["restaurants"])==18 and data["turnover"]>0)
        expect(page.locator("#live-amount")).to_have_text(money(page,data["turnover"]),timeout=45000)
        expect(page.locator(".comparison-title")).to_be_visible()
        PHASE="MOBILE_SELECTION"
        page.locator("#choose-restaurants").click()
        expect(page.locator("#restaurant-list input")).to_have_count(18,timeout=45000)
        need(not page.locator('#restaurant-list input[value="office"],#restaurant-list input[value="closed"]').count())
        page.locator("#clear-all").click()
        page.locator('#restaurant-list input[value="f03"]').check()
        chosen=click_response(page,"#apply-restaurants",MOBILE+"overview",
                              {"period":"yesterday","restaurant_keys":["f03"]})
        need([r["key"] for r in chosen["restaurants"]]==["f03"] and chosen["has_data"])
        expect(page.locator("#live-amount")).to_have_text(money(page,chosen["turnover"]),timeout=45000)
        PHASE="MOBILE_PLAN_RATING"
        plans=click_response(page,'[data-view="plans"]',MOBILE+"plans")
        need(not plans["data"]["can_edit"] and len(plans["data"]["restaurants"])==1)
        expect(page.locator(".plan-company")).to_be_visible(timeout=45000)
        rating=click_response(page,'[data-view="rating"]',MOBILE+"rating")
        need(rating["configured"] and len(rating["rows"])==1)
        expect(page.locator(".rating-board")).to_be_visible(timeout=45000)
        need(not any(a or p=="/api/sales/login" for p,a in requests) and not errors)
        print("MOBILE_ORIGINAL_HISTORY_SELECTION_PLAN_RATING_OK",flush=True)
        PHASE="MOBILE_DENY_REVOKE"
        need(status(page,MOBILE+"overview",{"period":"yesterday","mobile_summary":True,"restaurant_keys":["closed"]})==403)
        need(status(page,MOBILE+"overview",{"period":"yesterday","mobile_summary":True},{"Authorization":"Bearer fixture-spoof"})==403)
        need(status(page,"/api/sales/login",{})==404)
        old=[c for c in ctx.cookies() if c["name"]==COOKIE]
        need(status(page,"/api/portal/logout",{})==200)
        ctx.add_cookies(old)
        need(status(page,MOBILE+"overview",{"period":"yesterday","mobile_summary":True})==401)
        page.goto(ORIGIN+"/sales/mobile")
        page.wait_for_url(ORIGIN+"/mobile")
        expect(page.locator("#login")).to_be_visible(timeout=45000)
        print("MOBILE_CENTRAL_REVOKE_AND_NO_SECOND_LOGIN_OK",flush=True)

def desktop(browser,password):
    global PHASE
    PHASE="DESKTOP_LOGIN"
    with context(browser,False) as ctx:
        page=ctx.new_page()
        errors,requests=[],[]
        page.on("pageerror",lambda _:errors.append(True))
        page.on("request",lambda r:requests.append((urlsplit(r.url).path,"authorization" in r.headers)))
        login(page,password,21,False)
        PHASE="DESKTOP_ORIGINAL_LAUNCH"
        expect(page.locator('#sections a[href="/sales"]')).to_be_visible(timeout=45000)
        with page.expect_response(lambda r:path(r,"/api/sales/dashboard")) as first:
            page.locator('#sections a[href="/sales"]').click()
        need(first.value.status==200)
        page.wait_for_url(ORIGIN+"/sales/workspace")
        expect(page.locator("#sales-app-shell")).to_be_visible()
        expect(page.locator("#sales-login-screen")).to_be_hidden()
        expect(page.locator(".v47-overview")).to_be_visible(timeout=45000)
        PHASE="DESKTOP_HISTORICAL_TU"
        data=click_response(page,'[data-rest-period="yesterday"]',"/api/sales/dashboard",{"period":"custom"})
        need(data["success"] and {r["key"] for r in data["data"]["by_restaurant"]}=={"f01","f02","f03"})
        expect(page.locator(".v47-overview:not(.v47-stale-overview)")).to_be_visible(timeout=45000)
        expect(page.locator("#sales-turnover-chart")).to_be_visible()
        need(not any(a or p=="/api/sales/login" for p,a in requests) and not errors)
        need(status(page,"/api/sales/dashboard",{"period":"1d","restaurant_key":"f04"},{"X-Wokker-Portal":"sales"})==403)
        need(status(page,"/api/sales/dashboard",{"period":"1d"})==403)
        need(status(page,"/api/sales/plans",{"action":"save"})==404)
        print("DESKTOP_ORIGINAL_OVERVIEW_TU_3_WRITE_HOLD_OK",flush=True)
        PHASE="DESKTOP_LOGOUT"
        old=[c for c in ctx.cookies() if c["name"]==COOKIE]
        with page.expect_response(lambda r:path(r,"/api/portal/logout")) as logged:
            page.locator("#sales-logout").click()
        need(logged.value.status==200)
        page.wait_for_url(ORIGIN+"/")
        expect(page.locator("#login")).to_be_visible(timeout=45000)
        ctx.add_cookies(old)
        need(status(page,"/api/sales/me",{},{"X-Wokker-Portal":"sales"})==401)
        print("DESKTOP_SINGLE_LOGIN_LOGOUT_REVOKED_OK",flush=True)

def no_grant(browser,password):
    global PHASE
    PHASE="NO_GRANT"
    with context(browser,True) as ctx:
        page=ctx.new_page()
        login(page,password,24,True)
        need(not page.locator('#sections a[href="/sales/mobile"]').count())
        need(status(page,MOBILE+"overview",{"period":"yesterday","mobile_summary":True})==403)
        page.goto(ORIGIN+"/sales/mobile")
        page.wait_for_url(ORIGIN+"/mobile")
        need(not page.locator("#report").count())
        need(status(page,"/api/portal/logout",{})==200)
        print("NO_GRANT_NO_SALES_ENTRY_OK",flush=True)

def main():
    uid,gid,cert=sys.argv[1:]
    need(os.getuid()==0 and int(uid)>0 and int(gid)>0)
    interfaces={l.split(":")[0].strip() for l in open("/proc/net/dev") if ":" in l}
    need(interfaces=={"lo"} and os.stat("/proc/self/ns/net").st_ino!=os.stat("/proc/1/ns/net").st_ino)
    pin=tls_check(cert)
    password=sys.stdin.read().strip()
    need(re.fullmatch(r"[a-f0-9]{64}",password) is not None)
    with Server(("127.0.0.1",443),Relay) as server:
        os.setgroups([])
        os.setgid(int(gid))
        os.setuid(int(uid))
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(headless=True,args=[
                    "--no-proxy-server","--disable-background-networking",
                    "--host-resolver-rules=MAP "+HOST+" 127.0.0.1, MAP * ~NOTFOUND",
                    "--ignore-certificate-errors-spki-list="+pin])
                try:
                    mobile(browser,password)
                    desktop(browser,password)
                    no_grant(browser,password)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join()
    print("BROWSER_ORIGINAL_PORTAL_AND_SALES_READ_OK",flush=True)

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        # Never dump cookies, credentials, response bodies or browser snapshots.
        print("UI_HOLD",PHASE,type(exc).__name__,flush=True)
        raise SystemExit(78) from None
