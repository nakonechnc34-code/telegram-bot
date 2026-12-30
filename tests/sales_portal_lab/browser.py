"""Render only synthetic documents and JSON previously captured by probe.py."""
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


screens = json.loads(Path(sys.argv[1]).read_text())
assets = {"/sales/mobile/app.js": "sales-mobile.js", "/sales/mobile/app.css": "sales-mobile.css",
          "/sales.css": "sales.css", "/sales-v47.css": "sales-v47.css", "/sales.js": "sales.js"}


def serve(route):
    url = urlsplit(route.request.url)
    path = url.path
    if url.hostname == "sales.invalid":
        if path in screens:
            if path.startswith("/api/"):
                return route.fulfill(json=screens[path])
            return route.fulfill(body=screens[path], content_type="text/html; charset=utf-8")
        if path in assets:
            return route.fulfill(path=Path("frontend", assets[path]))
    route.abort()


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=shutil.which("chromium") or shutil.which("google-chrome"))
    for path, width, selector in (("/sales", 1440, "#sales-turnover-chart"), ("/sales/mobile", 390, "#report .card")):
        page = browser.new_page(viewport={"width": width, "height": 900}, is_mobile=width == 390,
                                has_touch=width == 390, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", serve)
        page.goto("https://sales.invalid" + path)
        page.locator(selector).first.wait_for(timeout=15000)
        assert not errors and not page.locator("#sales-login-screen").is_visible()
        assert page.url == "https://sales.invalid" + path
        print("Chromium", width, path, "OK")
        page.close()
    browser.close()
