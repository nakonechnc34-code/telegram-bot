#!/usr/bin/env python3
"""Real Chromium/WebKit visual controls and zero external/API requests."""
import sys,threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_sales_visual_preview import fixture
import sales_visual_preview as v
DATA=fixture()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_GET(self):
        if self.path not in ("/desktop","/mobile"):
            self.send_response(404);self.end_headers();return
        body=v.render(DATA,self.path=="/mobile").encode()
        self.send_response(200);self.send_header("Content-Type","text/html; charset=utf-8")
        for k,val in v.HEADERS.items():self.send_header(k,val)
        self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
url=f"http://127.0.0.1:{server.server_port}"
out=Path("sales-visual-artifacts");out.mkdir(exist_ok=True)
def browser_errors(page):
    errors=[];requests=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("request",lambda r:requests.append(r.url))
    return errors,requests
def check_no_network(errors,requests):
    assert not errors,errors
    assert all(r.startswith(url+"/") and "/api/" not in r for r in requests),requests
with sync_playwright() as p:
    browser=p.chromium.launch()
    page=browser.new_page(viewport={"width":1440,"height":920},device_scale_factor=1)
    errors,requests=browser_errors(page);page.goto(url+"/desktop",wait_until="networkidle")
    assert page.locator("#sales-app-shell").is_visible()
    assert page.locator(".v47-overview .sales-compact-kpis").is_visible()
    assert page.locator(".v47-structure .v47-donut").is_visible()
    assert page.locator("#preview-total").inner_text()=="Нет полного итога"
    assert "Подтверждено 100,00 ₽" in page.locator("#preview-coverage").inner_text()
    assert page.locator("#preview-rows tr").count()==2
    assert page.locator("img[src=x]").count()==0
    assert page.locator("#btn-export").is_disabled()
    assert page.locator("[data-view=plans]").is_disabled()
    page.screenshot(path=str(out/"desktop-original-light.png"),full_page=True)
    page.locator('[data-rest-period="yesterday"]').click()
    assert page.locator("#preview-total").inner_text()=="90,00 ₽"
    page.locator('[data-rest-period="1d"]').click()
    page.locator("#restaurant-select").click()
    page.locator('#sales-restaurant-options input[value=b]').uncheck()
    page.locator("#exec-rest-apply").click()
    assert page.locator("#preview-total").inner_text()=="100,00 ₽"
    assert page.locator("#preview-rows tr").count()==1
    cells=page.locator("#preview-rows tr td").all_text_contents()
    assert cells[-1].strip()=="10,00 ₽",cells
    check_no_network(errors,requests);browser.close()
    browser=p.webkit.launch()
    page=browser.new_page(viewport={"width":390,"height":844},device_scale_factor=1,is_mobile=True,has_touch=True,user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)")
    errors,requests=browser_errors(page);page.goto(url+"/mobile",wait_until="networkidle")
    assert page.locator(".frame .hero").is_visible()
    assert page.locator(".tabs").is_visible()
    assert page.locator(".metrics").is_visible()
    assert page.locator("#preview-total").inner_text()=="Нет полного итога"
    assert page.locator("#preview-rows .line").count()==2
    assert page.locator(".tabs [data-view=plans]").is_disabled()
    page.screenshot(path=str(out/"mobile-original-light.png"),full_page=True)
    page.locator('[data-period="yesterday"]').click()
    assert page.locator("#preview-total").inner_text()=="90,00 ₽"
    page.locator('[data-period="1d"]').click()
    page.locator("#choose-restaurants").click()
    assert page.locator("#restaurants").is_visible()
    page.locator('#restaurant-list input[value=b]').uncheck()
    page.locator("#apply-restaurants").click()
    assert page.locator("#preview-total").inner_text()=="100,00 ₽"
    assert page.locator("#preview-rows .line").count()==1
    check_no_network(errors,requests);browser.close()
server.shutdown()
print("ORIGINAL_SALES_VISUAL_DESKTOP_MOBILE_SCOPE_EXACT_NO_LEGACY_NETWORK_OK")
