"""Exact original Orders page and assets, no route/auth or provider binding."""
from pathlib import Path
from hashlib import sha1,sha256
from aiohttp import web
from orders_read_contract import HEADERS
FRONTEND=Path(__file__).resolve().parents[2]/"frontend"
GUARD=Path(__file__).with_name("orders_original_readonly_guard.js")
GUARD_PATH="/orders/native-readonly-guard.js"
GUARD_SHA="8abbbfebb12a20add21734cfd2397fc0b3ba486569a66e3844f47f5d4cc0c01e"
BLOBS={"procurement.html":"fb7ac2318a13bc06faeda2003876a9095032db0e",
       "procurement.css":"d765d1f298a7837392083f7bc662b373b5b62e42",
       "procurement.js":"d4534a13fc4f4a7ca94910d85d51b74407144b6f"}
ASSETS={"/orders.css":("procurement.css","text/css"),"/orders.js":("procurement.js","application/javascript"),GUARD_PATH:(None,"application/javascript")}
PAGE="/orders"
def original(name):
    raw=(FRONTEND/name).read_bytes()
    if sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest()!=BLOBS[name]:raise RuntimeError("HOLD_ORDERS_ORIGINAL_PIN")
    return raw
def guard():
    raw=GUARD.read_bytes()
    if sha256(raw).hexdigest()!=GUARD_SHA:raise RuntimeError("HOLD_ORDERS_GUARD_PIN")
    return raw
def validate_assets():
    for name in BLOBS:original(name)
    guard()
def document():
    raw=original("procurement.html").decode()
    for before,after in (("<head>",'<head><meta name="wokker-portal" content="orders">\n'),
        ('<section id="login" class="card entry">','<section id="login" class="card entry" hidden>'),
        ('<script defer src="/orders.js"></script>','<script defer src="'+GUARD_PATH+'"></script><script defer src="/orders.js"></script>')):
        if raw.count(before)!=1:raise RuntimeError("HOLD_ORDERS_TEMPLATE")
        raw=raw.replace(before,after,1)
    return raw
def page():return web.Response(text=document(),content_type="text/html",headers=HEADERS)
def asset(path):
    if path not in ASSETS:return web.Response(status=404,headers=HEADERS)
    name,mime=ASSETS[path]
    return web.Response(body=original(name) if name else guard(),content_type=mime,headers=HEADERS)
