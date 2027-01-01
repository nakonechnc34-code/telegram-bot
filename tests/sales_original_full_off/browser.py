#!/usr/bin/env python3
"""Compare original legacy DOM/styles against native guarded exact source, using
the same synthetic old-contract API responses. No production data or network.
"""
import json,sys,threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"deploy/closed_portal_owner_off"))
import sales_original_frontend as f
DIRECTORY=[{"key":"a","name":"Ресторан А","territory_manager_id":1,"territory_manager_name":"Территория А"},{"key":"b","name":"Ресторан Б","territory_manager_id":1,"territory_manager_name":"Территория А"}]
def desktop(body):
    rows=DIRECTORY if not body.get("restaurant_keys") else [r for r in DIRECTORY if r["key"] in body["restaurant_keys"]]
    amount=1000*len(rows)
    metrics={"sales":1000,"checks":10,"avg_check":100,"discount":50,"discount_share":.05}
    return {"success":True,"data":{"overview":{"has_data":True,"has_iiko_revenue":True,"total_sales":amount,
       "checks":10*len(rows),"total_transactions":10*len(rows),"avg_check":100,"discounts":50*len(rows),"discount_share":.05,
       "previous_metrics":{"total_sales":800*len(rows),"checks":8*len(rows),"avg_check":100,"discounts":40*len(rows),"discount_share":.04}},
       "daily_trend":[],"by_restaurant":[{**r,"total_sales":1000,"profit":None} for r in rows],
       "executive_restaurants":[{**r,"current":metrics,"previous":{**metrics,"sales":800}} for r in rows],
       "by_order_type":[{"type":"Зал","sales":amount,"checks":10*len(rows),"previous_sales":800*len(rows)}],
       "previous_total_sales":800*len(rows),"turnover_chart":{"points":[{"label":str(h)+":00","total":amount/2,"hall":amount/2,"delivery":0,"app":0,"kiosk":0,"checks":5*len(rows),"discounts":25*len(rows),"has_data":True,"previous_has_data":True,"previous":{"total":400*len(rows),"hall":400*len(rows),"delivery":0,"app":0,"kiosk":0,"checks":4*len(rows),"discounts":20*len(rows)}} for h in (9,10)],"granularity":"hour","cutoff_hour":11,"previous_has_data":True},
       "hourly_by_order_type":[],"hourly_revenue":[],"restaurant_channels":[],"by_payment":[],"imports":[],"daily_summaries":[]}}
def mobile(body):
    rows=DIRECTORY if not body.get("restaurant_keys") else [r for r in DIRECTORY if r["key"] in body["restaurant_keys"]]
    amount=1000*len(rows)
    return {"has_data":True,"turnover":amount,"previous_turnover":800*len(rows),"restaurants":rows,"comparisons":[],
       "metrics":{"checks":10*len(rows),"avg_check":100,"discount_share":.05},"previous_metrics":{"checks":8*len(rows),"avg_check":100,"discount_share":.04},
       "timeline":[{"label":str(h).zfill(2)+":00","actual":amount/2,"previous":400*len(rows)} for h in (9,10)],"cutoff_hour":11,"channels":[{"key":"hall","turnover":amount,"previous":800*len(rows),"checks":10*len(rows),"previous_checks":8*len(rows)}]}
calls=[]
strict_native=False
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def send(self,status,data,mime,headers=f.HEADERS):
        self.send_response(status);self.send_header("Content-Type",mime)
        for k,v in headers.items():self.send_header(k,v)
        self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
    def do_GET(self):
        u=urlsplit(self.path)
        if u.path in ("/sales","/sales/mobile","/reference-desktop","/reference-mobile"):
            mob=u.path.endswith("mobile")
            if u.path.startswith("/reference"):
                raw=f.original("sales-mobile.html" if mob else "sales.html").decode()
                if not mob:raw=raw.replace("<head>",'<head><meta name="wokker-portal" content="sales">\n',1)
            else:raw=f.document(mob)
            return self.send(200,raw.encode(),"text/html; charset=utf-8")
        if u.path in ("/portal-module.css","/portal-module.js"):
            return self.send(200,f.original(u.path[1:]),"text/css" if u.path.endswith("css") else "application/javascript")
        if u.path=="/api/portal/sales/restaurants":
            calls.append((u.path,{}));return self.send(200,json.dumps({"restaurants":DIRECTORY}).encode(),"application/json")
        if u.path=="/favicon.ico":return self.send(404,b"","text/plain")
        r=f.asset(u.path,u.query);self.send(r.status,r.body or b"",r.content_type)
    def do_POST(self):
        if strict_native and (self.headers.get("Origin")!=url or self.headers.get("X-Wokker-Portal") is not None or self.headers.get("Authorization") is not None):
            print("NATIVE_HEADER_DENIAL",self.headers.get("Origin")==url,self.headers.get("X-Wokker-Portal") is None,self.headers.get("Authorization") is None,flush=True)
            return self.send(403,b'{"error":"native boundary"}',"application/json")
        path=urlsplit(self.path).path;body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls.append((path,body))
        if path=="/api/sales/me":data={"full_name":"Fixture","layout_scope":"1","can_check_iiko":False,"can_enter_sales_turnover":False,"can_preview_iiko":False}
        elif path=="/api/sales/restaurants":data={"success":True,"data":DIRECTORY}
        elif path=="/api/sales/dashboard":data=desktop(body)
        elif path=="/api/portal/sales/overview":data=mobile(body)
        elif path=="/api/sales/plans":data={"success":True,"data":{"restaurants":[],"days":1,"can_edit":False}}
        else:return self.send(403,b'{"error":"fixture deny"}',"application/json")
        self.send(200,json.dumps(data).encode(),"application/json")
server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
url=f"http://127.0.0.1:{server.server_port}"
out=Path("sales-original-full-artifacts");out.mkdir(exist_ok=True)
def visit(browser,path,mob):
    global strict_native
    strict_native=not path.startswith("/reference")
    page=browser.new_page(viewport={"width":390 if mob else 1440,"height":844 if mob else 920},
        device_scale_factor=1,has_touch=mob,is_mobile=mob if mob else False,reduced_motion="reduce")
    errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
    # Exact legacy fonts fallback used equally for both; no external request sent.
    page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(url+"/") else route.abort())
    page.goto(url+path,wait_until="networkidle")
    page.locator(".frame .hero" if mob else ".v47-overview").wait_for()
    assert page.locator(".metrics" if mob else ".sales-compact-kpis").is_visible()
    assert not errors,errors
    page.screenshot(path=str(out/((("reference" if path.startswith("/reference") else "native")+"-"+("mobile" if mob else "desktop")+".png"))),full_page=True,animations="disabled")
    selector="#report" if mob else "#sales-page-content"
    # Exact text and computed design density; separate contexts avoid saved layout differences.
    snapshot=page.locator(selector).evaluate("(e)=>({text:e.innerText,style:getComputedStyle(e).fontFamily,layout:[...e.querySelectorAll(\".v47-widget,.sales-compact-kpis,.hero,.metrics,.sales-mix\")].map(n=>{const r=n.getBoundingClientRect();return [n.className,Math.round(r.x),Math.round(r.y),Math.round(r.width),Math.round(r.height)]})})")
    return page,snapshot,errors
with sync_playwright() as p:
    browser=p.chromium.launch()
    a,old,e=visit(browser,"/reference-desktop",False);a.close()
    b,new,errors=visit(browser,"/sales",False)
    assert old["text"]==new["text"],(old["text"],new["text"])
    assert old["style"]==new["style"]
    assert old["layout"]==new["layout"],(old["layout"],new["layout"])
    assert b.locator("#sales-login-screen").is_hidden()
    b.locator('[data-rest-period="yesterday"]').click()
    b.locator(".v47-overview").wait_for()
    b.locator("#restaurant-select").click()
    b.locator("#sales-restaurant-options input[value=b]").uncheck()
    b.locator("#exec-rest-apply").click()
    expect(b.locator(".v47-ranking-table tbody")).to_contain_text("Ресторан А")
    expect(b.locator(".v47-ranking-table tbody")).not_to_contain_text("Ресторан Б")
    before=len(calls)
    for path,body in [("/api/sales/iiko/emergency-sync",{}),("/api/sales/plans",{"action":"save"}),("/api/sales/login",{}),("/api/sales/order-type-settings",{"action":"save"})]:
        assert b.evaluate("async ([path,body])=>(await fetch(path,{method:'POST',body:JSON.stringify(body)})).status",[path,body])==403
    assert len(calls)==before
    assert not errors,errors;browser.close()
    browser=p.webkit.launch()
    a,old,e=visit(browser,"/reference-mobile",True);a.close()
    b,new,errors=visit(browser,"/sales/mobile",True)
    assert old["text"]==new["text"],(old["text"],new["text"])
    assert old["style"]==new["style"]
    assert old["layout"]==new["layout"],(old["layout"],new["layout"])
    b.locator("#choose-restaurants").click()
    b.locator("#restaurant-list input[value=b]").uncheck()
    b.locator("#apply-restaurants").click()
    expect(b.locator("#live-amount")).to_contain_text("1")
    assert not errors,errors;browser.close()
server.shutdown()
print("EXACT_OLD_SALES_DESKTOP_MOBILE_NATIVE_READONLY_BROWSER_OK")
