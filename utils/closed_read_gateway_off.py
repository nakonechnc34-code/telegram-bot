"""Explicit closed *fixture* read mount. Not a production startup or real transport grant.

Actual existing handlers keep their auth, role checks and request parsing. Only
the final read operation may enter this app-scoped gateway. Without the mount
normal behavior is unchanged; with the mount a failed/down peer never falls back
to the monolith. Actual service bindings/PG/source receipts remain HOLD.
"""
from dataclasses import dataclass
import asyncio
import hashlib
import hmac
import json
import os
import re
import sys
from aiohttp import web

EXACT={
 ("POST","/api/portal/control/registry"):"control",
 ("POST","/api/portal/control/report"):"control",
 ("POST","/api/portal/timesheet/restaurants"):"tabell",
 ("GET","/api/timesheet/workspace"):"tabell",
 **{("POST","/api/portal/orders/"+a):"orders" for a in ("setup","history","form","territory_queue","summary")},
}
SESSION={("GET","/api/portal/session"),("POST","/api/portal/logout")}
PEERS={"control":("/ctrl/read.sock",10005,256*1024),"tabell":("/tabell/read.sock",10006,64*1024),"orders":("/orders/read.sock",10007,256*1024)}
CONTROL_ACTOR=("user_id","position","is_admin","is_super_admin")
TABELL_ACTOR=("user_id","position","is_admin","is_super_admin","permissions","is_fired","restaurant_key")
PRINCIPAL=TABELL_ACTOR+("login","is_blocked")
FIXTURE_DSN="postgresql://fixture:fixture@127.0.0.1:1/unreachable"
HEADERS={"Cache-Control":"no-store"}
KEY=web.AppKey("closed_read_gateway_fixture",object)

def need(x):
    if not x:raise ValueError("HOLD")
def wire(v):
    return json.dumps(v,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()
def canonical_principal(v):
    need(type(v.get("user_id")) is int and v["user_id"]>0)
    return json.dumps({k:v.get(k) for k in PRINCIPAL},sort_keys=True,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()
def deny(status=503):
    return web.json_response({"error":"Закрытый модуль недоступен."},status=status,headers=HEADERS)

@dataclass(frozen=True)
class PeerCall:
    method:str
    path:str
    role:str
    endpoint:str
    peer_uid:int
    payload:bytes
    limit:int

def call_for(request,user,scope="",body=None):
    k=(request.method,request.path);need(k in EXACT);role=EXACT[k];endpoint,uid,limit=PEERS[role]
    need(type(user.get("user_id")) is int and user["user_id"]>0)
    if role=="control":
        need(scope in ("territory","network") and type(body)is dict)
        payload=wire([{k:user.get(k) for k in CONTROL_ACTOR},scope,body])
    elif role=="tabell":
        need(scope=="" and body is None)
        payload=wire({k:user.get(k) for k in TABELL_ACTOR})
    else:
        need(scope=="" and type(body)is dict)
        payload=wire([user["user_id"],body])
    need(0<len(payload)<limit)
    return PeerCall(request.method,request.path,role,endpoint,uid,payload,limit)

def fixture_frame(call,nonce,key):
    # #971's exact one-shot synthetic challenge envelope; intentionally no
    # Authorization, browser cookie, headers, role proof or bearer crosses IPC.
    need((call.method,call.path) in EXACT and EXACT[call.method,call.path]==call.role
         and (call.endpoint,call.peer_uid,call.limit)==PEERS[call.role] and type(nonce)is str and re.fullmatch("[a-f0-9]{32}",nonce)
         and type(key)is bytes and len(key)==32 and 0<len(call.payload)<call.limit)
    # #971 uses the POST label even for its one authorized internal GET.
    material=wire(["POST",call.path,"",nonce,hashlib.sha256(call.payload).hexdigest()])
    proof=nonce+"."+hmac.new(key,material,hashlib.sha256).hexdigest()
    return wire([call.path,proof])+b"\n"+call.payload+b"\n"

@dataclass(frozen=True)
class FixtureBinding:
    # Separate explicit test adapters. No real IPC, key source or DB initializer
    # is constructed here, and a production binding cannot use this type.
    transport:object
    current_scope_digest:object

def fixture_environment():
    need(os.getenv("WOKKER_CLOSED_READ_GATEWAY_FIXTURE")=="1" and os.getenv("ENV")=="development"
         and os.getenv("DATABASE_URL")==FIXTURE_DSN and not any(k.startswith(("IIKO_","TELEGRAM_","VAPID_","VENDOR_","YANDEX_")) for k in os.environ)
         and "app" not in sys.modules)

async def digest_scope(binding,user,call):
    d=await binding.current_scope_digest(user,call)
    need(type(d)is str and re.fullmatch("[a-f0-9]{64}",d))
    return d

async def dispatch_if_bound(request,user,scope="",body=None):
    if KEY not in request.app:return None
    binding=request.app[KEY]
    try:
        fixture_environment();need(type(binding)is FixtureBinding)
        call=call_for(request,user,scope,body)
        before=canonical_principal(user)
        stamp=await digest_scope(binding,user,call)
        async with asyncio.timeout(6):
            answer=await binding.transport(call)
        # Re-read the same central session after peer response, and re-check
        # exact server-owned scope receipt. Never return bytes after revoke/move.
        from routes.portal_session import get_portal_session_user
        latest=await get_portal_session_user(request)
        if latest is None:return deny(401)
        if canonical_principal(latest)!=before:return deny(403)
        if await digest_scope(binding,latest,call)!=stamp:return deny(403)
        need(type(answer)is tuple and len(answer)==2)
        status,data=answer
        need(type(status)is int)
        if status in (400,401,403,404,409,503):return deny(status)
        need(status==200 and len(wire(data))<call.limit)
        if call.path=="/api/portal/timesheet/restaurants":
            need(type(data)is list and all(type(x)is dict and type(x.get("key"))is str and type(x.get("name"))is str for x in data))
            data={"restaurants":[{"key":x["key"],"name":x["name"]} for x in data]}
        elif call.role=="orders":
            need(type(data)is dict and set(data)=={"data"})
        else:
            need(type(data)is dict)
        return web.json_response(data,headers=HEADERS)
    except (ValueError,TypeError,KeyError,AttributeError,OSError,TimeoutError,RecursionError,RuntimeError):
        return deny()

@web.middleware
async def boundary(request,handler):
    from routes.portal_session import PORTAL_HOST, get_portal_session_user
    try:fixture_environment()
    except ValueError:return deny()
    if (request.app.get(KEY) is None or (request.method,request.path) not in set(EXACT)|SESSION
            or not request.secure or request.headers.getall("Host",[])!=[PORTAL_HOST]
            or request.raw_path!=request.path or request.query_string
            or len(request.headers.getall("Cookie",[]))>1
            or any(k.lower() in ("authorization","forwarded") or k.lower().startswith(("x-forwarded-","x-wokker-")) for k in request.headers)):
        return deny(404)
    if request.path=="/api/timesheet/workspace":
        if await get_portal_session_user(request) is None:return deny(401)
        # The old actual handler accepts this marker only from this trusted
        # server wrapper. No incoming client marker reaches it.
        from multidict import CIMultiDict
        headers=CIMultiDict(request.headers);headers["X-Wokker-Portal"]="timesheet"
        request=request.clone(headers=headers)
    return await handler(request)

def mount_fixture(app,binding):
    fixture_environment();need(type(binding)is FixtureBinding and callable(binding.transport)
         and callable(binding.current_scope_digest) and not app.frozen and KEY not in app and not app.cleanup_ctx)
    registered={(r.method,r.resource.canonical) for r in app.router.routes()}
    need({("POST","/api/portal/control/{operation}"),("POST","/api/portal/timesheet/{operation}"),
          ("GET","/api/timesheet/workspace"),("POST","/api/portal/orders/{action}")}|SESSION<=registered)
    app[KEY]=binding;app.middlewares.insert(0,boundary)
