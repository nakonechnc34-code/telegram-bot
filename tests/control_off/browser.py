"""Offline Chromium UI drill over a stdio bridge to the authenticated portal."""
import json
import shutil
import subprocess as sp
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def exercise(command):
    with sp.Popen(command, stdin=sp.PIPE, stdout=sp.PIPE, text=True) as bridge, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("google-chrome") or shutil.which("chromium"))
        try:
            for mobile, width, height in ((False, 1366, 850), (True, 390, 844)):
                context = browser.new_context(offline=True, service_workers="block", is_mobile=mobile,
                                              viewport={"width": width, "height": height})
                page = context.new_page()
                page.set_default_timeout(12000)
                errors = []
                page.on("pageerror", lambda error: errors.append(type(error).__name__))

                def relay(route):
                    req = route.request
                    url = urlsplit(req.url)
                    if url.netloc != "control.invalid" or req.resource_type not in (
                            "document", "script", "stylesheet", "fetch"):
                        return route.abort()
                    mime = {"document": "text/html", "script": "application/javascript",
                            "stylesheet": "text/css", "fetch": "application/json"}[req.resource_type]
                    print(json.dumps([mobile, url.path, req.post_data_json]), file=bridge.stdin, flush=True)
                    route.fulfill(content_type=mime + "; charset=utf-8", body=json.loads(bridge.stdout.readline()))

                context.route("**/*", relay)
                page.goto("https://control.invalid" + ("/mobile/control" if mobile else "/control"))
                if mobile:
                    page.locator('[data-page="reports"]').click()
                rows = page.locator("button.audit-history-row" if mobile else ".check-registry-table tbody tr")
                rows.first.wait_for()
                assert rows.count() == 2
                assert "Hidden" not in page.locator("body").inner_text()
                assert page.locator("body").evaluate("e => e.scrollWidth <= innerWidth+1")
                page.locator("button.audit-history-row" if mobile else ".check-registry-table tbody button").first.click()
                page.get_by_text("Room", exact=False).first.wait_for()
                assert not errors and not page.locator(".audit-history-pdf").count()
                print("UI_OK", width, height, "registry -> summary", flush=True)
                context.close()
        finally:
            browser.close()
            bridge.stdin.close()
    assert bridge.returncode == 0
