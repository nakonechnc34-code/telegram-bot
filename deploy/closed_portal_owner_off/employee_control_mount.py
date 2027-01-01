"""Source-only ordinary CONTROL native employee read mount (default OFF).

No startup, public listener, DB factory, credential or role grant. A future
operator must provide exact approved private peer and independently reviewed
runtime authority. Fixture tests use the same mounted HTTP boundary.
"""
import asyncio
from hashlib import sha256
import hmac
import json
from pathlib import Path
import re
import socket
import stat
import struct

from aiohttp import web
from routes import portal_session as session
from routes.portal_control import control_scope
from utils.portal_policy import Scope
from utils.native_employee_pilot import NativeEmployeePilot

PAGE="/portal-pilot/control"
REGISTRY="/api/portal/control/registry"
REPORT="/api/portal/control/report"
SCOPE="/internal/control/scope"
ASSETS={PAGE+".js":("portal-control.js","application/javascript"),
        PAGE+".css":("portal-control.css","text/css")}
READS=frozenset({PAGE,*ASSETS})
POSTS=frozenset({REGISTRY,REPORT})
PEER_PATHS=frozenset({REGISTRY,REPORT,SCOPE})
FRONTEND=Path(__file__).resolve().parents[2]/"frontend"
LIMIT=256*1024
UID=10005
ACTOR=("user_id","position","is_admin","is_super_admin")
IDENTITY=(*ACTOR,"permissions","is_fired","is_blocked","restaurant_key","additional_restaurant_keys")
HEADERS={"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
         "Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"}
DIGEST=re.compile(r"[0-9a-f]{64}\Z")
SUMMARY={"id","restaurant","title","category","score","state","due_at","completed_at"}
SECTION={"title","earned","possible","score","passed","failed","unanswered"}


def need(ok):
    if not ok:raise ValueError("control_hold")


def encode(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def decode(raw):
    def pairs(items):
        d={}
        for k,v in items:
            need(k not in d);d[k]=v
        return d
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:need(False))


def proof(key,nonce,path,body):
    # Same #968 one-shot protocol; cookie/credentials are never carried to peer.
    message=json.dumps(["POST",path,"",nonce,sha256(body).hexdigest()],
                       ensure_ascii=True,separators=(",",":")).encode()
    return nonce+"."+hmac.new(key,message,sha256).hexdigest()


def scope_for(user):
    if (not isinstance(user,dict) or type(user.get("user_id"))is not int or user["user_id"]<=0
            or user.get("is_fired") or user.get("is_blocked")
            or (user.get("position") or "").strip().casefold()=="тайный гость"
            or user.get("control_portal_audit_only") or user.get("control_portal_bound")):
        return Scope.NONE
    # Deliberately no mobile executor network override or legacy desktop scope.
    return control_scope(user)


def actor(user):
    return {k:user.get(k) for k in ACTOR}


def validate_body(path,body):
    need(type(body)is dict)
    if path==REGISTRY:
        need(set(body)<={"mode","search","offset"}
             and body.get("mode","pending") in ("pending","completed")
             and type(body.get("search",""))is str and len(body.get("search",""))<=160
             and "\x00" not in body.get("search","")
             and type(body.get("offset",0))is int and 0<=body.get("offset",0)<=10000)
    elif path==REPORT:
        value=body.get("id")
        need(set(body)=={"id"} and type(value)is str and 1<=len(value)<=19
             and value.isascii() and value.isdecimal() and 0<int(value)<2**63)
    else:
        need(path==SCOPE and body=={})


def response_shape(path,data):
    if path==REGISTRY:
        return (type(data)is dict and set(data)=={"checks","more"}
                and type(data["more"])is bool and type(data["checks"])is list
                and len(data["checks"])<=50 and all(_summary(x) for x in data["checks"]))
    if path==REPORT:
        return (type(data)is dict and set(data)=={"check","sections"} and _summary(data["check"])
                and type(data["sections"])is list and all(type(x)is dict and set(x)==SECTION
                    and type(x["title"])is str and all(type(x[k]) in (int,float,type(None))
                        for k in SECTION-{"title"}) for x in data["sections"]))
    return path==SCOPE and data=={}


def _summary(row):
    return (type(row)is dict and set(row)==SUMMARY
            and row["category"] in ("audit","checklist")
            and all(type(row[k]) is str for k in ("id","restaurant","title","state"))
            and type(row["score"])in (int,float,type(None))
            and all(type(row[k]) in (str,type(None)) for k in ("due_at","completed_at")))


class SocketClient:
    """Private read-only AF_UNIX client. Not instantiated by the current entry."""
    def __init__(self,key,path=Path("/ctrl/read.sock")):
        need(type(key)is bytes and len(key)==32 and len(set(key))>=8 and path==Path("/ctrl/read.sock"))
        self.key=key;self.path=path
    async def exchange(self,path,who,scope,body):
        validate_body(path,body)
        need(scope in (Scope.NETWORK,Scope.TERRITORY))
        async with asyncio.timeout(5):
            s=self.path.lstat()
            need(self.path.resolve()==self.path and stat.S_ISSOCK(s.st_mode)
                 and s.st_uid==UID and stat.S_IMODE(s.st_mode)==0o660)
            reader,writer=await asyncio.open_unix_connection(str(self.path),limit=LIMIT)
            try:
                sock=writer.get_extra_info("socket")
                need(struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]==UID)
                nonce=(await reader.readexactly(32)).decode("ascii");need(re.fullmatch(r"[a-f0-9]{32}",nonce))
                payload=encode([who,scope.value,body]);need(len(payload)<8192+2048)
                writer.write(encode([path,proof(self.key,nonce,path,payload)])+b"\n"+payload+b"\n")
                await writer.drain()
                raw=await reader.readline();need(raw.endswith(b"\n") and len(raw)<=LIMIT)
                status,stamp,data=decode(raw)
                need(type(status)is int)
                if status==200:need(type(stamp)is str and DIGEST.fullmatch(stamp) and response_shape(path,data))
                else:need(status in (400,403,404,503) and data=={} and stamp is None)
                return status,stamp,data
            finally:
                writer.close()
                await writer.wait_closed()


def response(status,data=None):
    if data is None:data={"error":"control_unavailable" if status==503 else "control_denied"}
    return web.json_response(data,status=status,headers=HEADERS)


class ControlMount:
    def __init__(self,transport,*,fixture_only=False):
        # No production activation switch; future exact operator needs separate
        # reviewed authority for actual read ACL, peer and ingress.
        need(fixture_only is True and callable(transport.exchange))
        self.transport=transport
    async def workspace_filter(self,user,prior,mobile):
        return PAGE if prior==PAGE and scope_for(user) in (Scope.TERRITORY,Scope.NETWORK) else None
    def mount(self,app):
        async def route(request):
            try:
                if (request.headers.getall("Host",[])!=[session.PORTAL_HOST]
                        or request.rel_url.raw_path!=request.path or request.query_string
                        or len(request.headers.getall("Cookie",[]))>1
                        or any(k.lower() in {"authorization","forwarded","x-real-ip"} or k.lower().startswith(("x-forwarded-","x-wokker-")) for k in request.headers)
                        or request.method!=("GET" if request.path in READS else "POST")):
                    return response(404)
                if request.path in POSTS and not session.is_portal_same_origin(request):return response(403)
                # Must be the actual native employee session resolver, never
                # legacy fallback or the owner-only pilot.
                if type(session._native_pilot(request))is not NativeEmployeePilot:return response(503)
                user=await session.get_portal_session_user(request)
                if user is None:return response(401)
                scope=scope_for(user)
                if scope not in (Scope.TERRITORY,Scope.NETWORK):return response(403)
                if request.path in READS:
                    name,mime=ASSETS.get(request.path,("portal-control.html","text/html"))
                    return web.Response(body=(FRONTEND/name).read_bytes(),content_type=mime,headers=HEADERS)
                if request.content_type!="application/json" or not 0<(request.content_length or 0)<=8192:
                    return response(400)
                try:
                    body=decode(await request.read());validate_body(request.path,body)
                except (ValueError,TypeError,RecursionError):return response(400)
                # One private snapshot and later live scope digest check, no
                # direct local DB fallback and no session cookie sent to peer.
                status,stamp,data=await self.transport.exchange(request.path,actor(user),scope,body)
                if status==503:return response(503)
                if status!=200:return response(status if status in (400,403,404) else 503)
                if not response_shape(request.path,data) or type(stamp)is not str or not DIGEST.fullmatch(stamp):
                    return response(503)
                latest=await session.get_portal_session_user(request)
                if latest is None:return response(401)
                if scope_for(latest)!=scope or any(latest.get(k)!=user.get(k) for k in IDENTITY):
                    return response(403)
                s2,stamp2,empty=await self.transport.exchange(SCOPE,actor(latest),scope,{})
                if s2!=200 or empty!={}:return response(503)
                if not hmac.compare_digest(stamp,stamp2):return response(403)
                # Re-read native principal after second IPC, too.
                final=await session.get_portal_session_user(request)
                if final is None:return response(401)
                if scope_for(final)!=scope or any(final.get(k)!=user.get(k) for k in IDENTITY):
                    return response(403)
                return response(200,data)
            except Exception:
                return response(503)
        for path in sorted(READS):app.router.add_get(path,route,allow_head=False)
        for path in sorted(POSTS):app.router.add_post(path,route)


@web.middleware
async def anonymous_control_shadow_only(request,handler):
    """Dedicated shadow test: no credentials or non-read POSTs."""
    if (request.headers.getall("Cookie",[]) or request.headers.getall("Authorization",[])
            or request.method not in ("GET","POST")):
        return response(404)
    if request.method=="POST":
        if (request.path not in POSTS or not session.is_portal_same_origin(request)
                or request.content_type!="application/json" or request.content_length!=2
                or await request.read()!=b"{}"):
            return response(404)
    return await handler(request)


if __name__=="__main__":
    print("HOLD_CONTROL_EMPLOYEE_PRIVATE_RUNTIME")
    raise SystemExit(78)
