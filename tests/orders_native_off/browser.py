#!/usr/bin/env python3
"""Actual old Orders JS/CSS desktop/mobile fixture; no real auth/provider/data."""
import json,sys,threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from playwright.sync_api import sync_playwright,expect
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"deploy/closed_portal_owner_off"))
import orders_original_frontend as f
from orders_read_contract import HEADERS
calls=[];DAY="2027-01-01"
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def send(self,status,data,mime):
        self.send_response(status);self.send_header("Content-Type",mime)
        for k,v in HEADERS.items():self.send_header(k,v)
        self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
    def do_GET(self):
        if self.path in ("/orders","/reference"):
            doc=f.document()
            if self.path=="/reference":doc=doc.replace('<script defer src="/orders/native-readonly-guard.js"></script>','',1)
            return self.send(200,doc.encode(),"text/html; charset=utf-8")
        if self.path=="/favicon.ico":return self.send(404,b"","text/plain")
        r=f.asset(self.path);return self.send(r.status,r.body or b"",r.content_type)
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls.append((self.path,body));action=self.path.rsplit("/",1)[-1]
        mobile="iPhone" in self.headers.get("User-Agent","")
        if action=="setup":data={"configure":False,"can_route":not mobile,"territory":[] if mobile else [{"key":"a","name":"Ресторан А"}],
            "restaurants":[{"key":"a","name":"Ресторан А"}] if mobile else [],"supplier_access":[],
            "suppliers":[{"id":1,"name":"Поставщик А","template_id":None,"template_name":None,"archived":False}],"today":DAY}
        elif action=="territory_queue":data={"orders":[],"metrics":{"review_ready":0,"review_waiting":0,"approved":0},"next_offset":None}
        elif action=="history":data={"orders":[{"batch":"1","restaurant":"a","restaurant_name":"Ресторан А","supplier":1,
            "supplier_name":"Поставщик А","date":DAY,"status":"submitted","positions":1,"created_by_territory":False}],"next_offset":None}
        elif action=="form":data={"catalog":[{"sku":"RICE","name":"Рис","unit":"кг"}],"version":"a"*64,"locked":True,
            "submitted":True,"cancelled":False,"replacement_of":None,"finalized":False,"past":False,"created_by_territory":False,
            "adjusted_by_territory":False,"quantities":{"RICE":"2"}}
        elif action=="supplier_choices":data={"ids":[1],"available":[{"id":1,"name":"Поставщик А"}],"locked":[]}
        else:return self.send(403,b'{"error":"fixture deny"}',"application/json")
        self.send(200,json.dumps({"data":data}).encode(),"application/json")
server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
url=f"http://127.0.0.1:{server.server_port}";out=Path("orders-original-artifacts");out.mkdir(exist_ok=True)
def visit(browser,path,mobile):
    kwargs=dict(viewport={"width":390 if mobile else 1440,"height":844 if mobile else 920},device_scale_factor=1,has_touch=mobile,is_mobile=mobile,reduced_motion="reduce")
    if mobile:kwargs["user_agent"]="Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)"
    page=browser.new_page(**kwargs);errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
    page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(url+"/") else route.abort())
    page.goto(url+path,wait_until="networkidle")
    expect(page.locator("#workspace")).to_be_visible()
    expect(page.locator("#login")).to_be_hidden()
    expect(page.locator(".history-list" if mobile else ".tu-desktop-layout")).to_be_visible()
    snap=page.locator("#workspace").evaluate("(e)=>({text:e.innerText,style:getComputedStyle(e).fontFamily})")
    page.screenshot(path=str(out/(("reference" if path=="/reference" else "native")+("-mobile" if mobile else "-desktop")+".png")),full_page=True,animations="disabled")
    assert not errors,errors
    return page,snap,errors
with sync_playwright() as p:
    for engine,mob in ((p.chromium,False),(p.webkit,True)):
        browser=engine.launch()
        a,old,_=visit(browser,"/reference",mob);a.close()
        b,new,errors=visit(browser,"/orders",mob)
        assert old==new,(old,new)
        before=len(calls)
        for path,body in (("/api/portal/orders/submit",{}),("/api/portal/orders/finalize",{}),("/api/portal/orders/configure",{"action":"grant"}),("/api/auth/login",{})):
            assert b.evaluate("async ([p,v])=>(await fetch(p,{method:'POST',body:JSON.stringify(v)})).status",[path,body])==403
        assert len(calls)==before
        if mob:
            b.locator(".history-open").first.click()
            expect(b.locator("#panel")).to_contain_text("Рис")
        assert not errors,errors
        browser.close()
server.shutdown()
print("ORDERS_ORIGINAL_DESKTOP_MOBILE_NATIVE_READONLY_OK")
