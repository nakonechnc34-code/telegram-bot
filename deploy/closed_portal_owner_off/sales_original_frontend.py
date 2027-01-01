"""Exact legacy Sales V47 documents/assets for native authenticated read-only mount.

This module has no auth, route registration, DB or provider authority. The
caller MUST perform its existing native cookie/current scope checks before
serving pages and register only the independently reviewed read endpoints.
No old app.py startup, old session bearer or direct provider path.
"""
from pathlib import Path
from hashlib import sha1,sha256
from base64 import b64encode
from aiohttp import web

FRONTEND=Path(__file__).resolve().parents[2]/"frontend"
GUARD=Path(__file__).with_name("sales_original_readonly_guard.js")
GUARD_PATH="/sales/native-readonly-guard.js"
GUARD_SHA256="d11776479c44179738a5c4879f138dbc56617d56c3c2f91ce3210b6f4ffabc5d"
BLOBS={
    "sales.html": "52877364e6ab92dbd4d19747e66c0100e4a5186b",
    "sales.css": "302ac2e5b5790eb8e686eb18f85d37164a2acec0",
    "sales-v47.css": "9a9ed615ce0c5ffa53bc33f637f31cadd4a1dfda",
    "sales.js": "5817bf74084fb73cfb4100177c9289811214d759",
    "sales-mobile.html": "c9fbcbd666b126f983cf42de17fa1bf15a8d2020",
    "sales-mobile.css": "1b8888521300d35405142cc8ab563fb1655a2635",
    "sales-mobile.js": "5ec13aa55f10349667360ecc4c888716782453b9",
    "sales-mobile.webmanifest": "4ce02748c80c56bee46d3921196d855b85f136c1",
    "sales-mobile-192.png": "64c365e0cd437fbb38efb46fe71f4232f2205034",
    "sales-mobile-512.png": "74fd4d5bb40a4e50a21a507b756423de1461a4b8",
    "portal-module.js": "0bd487ff7c91ba41bc5a155450998122c9b22556",
    "portal-module.css": "36ead6f860282417c39ebad6dda206a0217187f8"
}
# Existing common portal-module.js/css and favicon are already owned by the
# native portal registrar; never register a duplicate route for these.
STATIC_ASSETS={
    "/sales.css":("sales.css","text/css",""),
    "/sales-v47.css":("sales-v47.css","text/css","v=sales-manual-turnover-1"),
    "/sales.js":("sales.js","application/javascript","v=password-campaign-1"),
    "/sales/mobile/app.css":("sales-mobile.css","text/css","v=16"),
    "/sales/mobile/app.js":("sales-mobile.js","application/javascript","v=19-history-receipts"),
    "/sales/mobile/manifest.webmanifest":("sales-mobile.webmanifest","application/manifest+json",""),
    "/sales/mobile/icon-192.png":("sales-mobile-192.png","image/png",""),
    "/sales/mobile/icon-512.png":("sales-mobile-512.png","image/png",""),
    GUARD_PATH:(None,"application/javascript",""),
}
def original(name):
    raw=(FRONTEND/name).read_bytes()
    if sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest()!=BLOBS[name]:
        raise RuntimeError("HOLD_ORIGINAL_SALES_ASSET_PIN")
    return raw
def guard():
    raw=GUARD.read_bytes()
    if sha256(raw).hexdigest()!=GUARD_SHA256:raise RuntimeError("HOLD_SALES_GUARD_PIN")
    return raw
def validate_assets():
    for name in BLOBS:original(name)
    guard()

# The three fixed historical event attributes are the only inline JS allowed.
# Exact script bytes are same-origin; no general unsafe-inline/eval.
HANDLERS=("document.getElementById('detail-modal').classList.remove('active')",
          "window._salesPrevPage()","window._salesNextPage()")
HASHES=" ".join("'sha256-"+b64encode(sha256(x.encode()).digest()).decode()+"'" for x in HANDLERS)
HEADERS={
    "Cache-Control":"no-store, private","Referrer-Policy":"no-referrer",
    "X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY",
    "Content-Security-Policy":
       "default-src 'none'; script-src 'self' 'unsafe-hashes' "+HASHES+
       "; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; "
       "img-src 'self' data:; connect-src 'self'; manifest-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
}
def document(mobile=False):
    raw=original("sales-mobile.html" if mobile else "sales.html").decode("utf-8")
    if mobile:
        # The old mobile document already has portal-module.css/js and no
        # separate login. Run the fixed read-only guard BEFORE original JS.
        needle='<script defer src="/sales/mobile/app.js?v=19-history-receipts"></script>'
        if raw.count(needle)!=1:raise RuntimeError("HOLD_MOBILE_SALES_TEMPLATE")
        raw=raw.replace(needle,'<script defer src="'+GUARD_PATH+'"></script>\n  '+needle,1)
    else:
        # Exact old routes/portal_original.py native cookie meta injection.
        needle="<head>"
        if raw.count(needle)!=1:raise RuntimeError("HOLD_DESKTOP_SALES_TEMPLATE")
        raw=raw.replace(needle,needle+'<meta name="wokker-portal" content="sales">\n',1)
        needle='<script src="/sales.js?v=password-campaign-1"></script>'
        if raw.count(needle)!=1:raise RuntimeError("HOLD_DESKTOP_SALES_SCRIPT")
        raw=raw.replace(needle,'<script src="'+GUARD_PATH+'"></script>\n    '+needle,1)
    return raw
def page(mobile=False,history_authority="EXACT_SAVED_PARITY",current_source_enabled=False):
    raw=document(mobile)
    if history_authority=="LOCAL_RESTORED_PRIOR_REPORT_ONLY":
        needle='<section id="filters" aria-label="Фильтры отчёта">' if mobile else '<div class="executive-section-toolbar" id="sales-topbar-filters"'
        if raw.count(needle)!=1:raise RuntimeError("HOLD_SALES_HISTORY_BANNER")
        notice="Свежие метрики из ядра доступны только для полностью подтверждённых выбранных точек и дат." if current_source_enabled else "Выберите исторические даты; свежие метрики пока не подключены."
        banner='<p role="status" id="sales-history-source-notice" style="font-size:12px;line-height:1.4;margin:8px 0;color:#7a4918">Восстановленная история по 29.12.2026. Сверка переноса ранее пройдена, исходные квитанции недоступны. '+notice+' <a href="/sales/revenue-preview">Предпросмотр оперативной выручки</a></p>'
        raw=raw.replace(needle,banner+needle,1)
    elif history_authority!="EXACT_SAVED_PARITY":raise RuntimeError("HOLD_SALES_HISTORY_AUTHORITY")
    return web.Response(text=raw,content_type="text/html",headers=HEADERS)
def asset(path,query):
    spec=STATIC_ASSETS.get(path)
    if not spec or query!=spec[2]:return web.Response(status=404,headers=HEADERS)
    name,mime,_=spec
    try:raw=original(name) if name else guard()
    except (OSError,RuntimeError):return web.Response(status=503,headers=HEADERS)
    return web.Response(body=raw,content_type=mime,headers=HEADERS)
def asset_response(request):
    return asset(request.path,request.query_string)
