"""Native employee Orders read mount; source-only, no production activation."""
import asyncio,hmac,re,socket,stat,struct
from pathlib import Path
from aiohttp import web
from routes import portal_session as session
from utils.native_employee_pilot import NativeEmployeePilot
from utils.portal_staff_orders_policy import role_for
from utils.portal_policy import ENTRY_ACTION,Scope,Role,action_scope
from orders_read_contract import (PATHS,PEER_PATHS,SCOPE,LIMIT,BODY_LIMIT,UID,DIGEST,HEADERS,
    encode,decode,proof,validate,response_shape,need)
from orders_original_frontend import PAGE,ASSETS,page,asset

READS=frozenset({PAGE,*ASSETS})
POSTS=PATHS
PEER_SOCKET=Path("/orders/read.sock")
IDENTITY=("user_id","position","is_admin","is_super_admin","permissions","is_fired","is_blocked","restaurant_key","additional_restaurant_keys")
def allowed(user):
    if (type(user)is not dict or type(user.get("user_id"))is not int or user["user_id"]<=0
        or user.get("is_fired") or user.get("is_blocked")
        or (user.get("position") or "").strip().casefold()=="тайный гость"):return False
    role=role_for(user.get("position"),user.get("is_super_admin") is True)
    return role in (Role.OWNER,Role.MANAGER,Role.TERRITORY) and action_scope(role,ENTRY_ACTION["orders"])!=Scope.NONE
def response(status,data=None):
    if data is None:data={"error":"Заказы временно недоступны." if status==503 else "Доступ запрещён."}
    return web.json_response(data,status=status,headers=HEADERS)

class SocketReader:
    def __init__(self,key,path=PEER_SOCKET):
        need(type(key)is bytes and len(key)==32 and len(set(key))>=8 and path==PEER_SOCKET)
        self.key=key;self.path=path
    async def exchange(self,path,uid,body):
        validate(path,body);need(type(uid)is int and 0<uid<2**63)
        async with asyncio.timeout(5):
            s=self.path.lstat();need(self.path.resolve()==self.path and stat.S_ISSOCK(s.st_mode)
                and s.st_uid==UID and stat.S_IMODE(s.st_mode)==0o660)
            reader,writer=await asyncio.open_unix_connection(str(self.path),limit=LIMIT)
            try:
                sock=writer.get_extra_info("socket")
                need(struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]==UID)
                nonce=(await reader.readexactly(32)).decode("ascii");need(re.fullmatch(r"[a-f0-9]{32}",nonce))
                payload=encode([uid,body]);need(len(payload)<BODY_LIMIT+128)
                writer.write(encode([path,proof(self.key,nonce,path,payload)])+b"\n"+payload+b"\n");await writer.drain()
                raw=await reader.readline();need(raw.endswith(b"\n") and len(raw)<=LIMIT)
                status,stamp,data=decode(raw)
                need(type(status)is int)
                if status==200:need(type(stamp)is str and DIGEST.fullmatch(stamp) and response_shape(path,data))
                else:need(status in (400,403,404,409,503) and stamp is None and type(data)is dict and set(data)=={"error"})
                return status,stamp,data
            finally:
                writer.close()
                await writer.wait_closed()

class OrdersMount:
    def __init__(self,transport,*,fixture_only=False):
        need(fixture_only is True and callable(transport.exchange));self.transport=transport
    async def workspace_filter(self,user,prior,mobile):
        return PAGE if prior in (PAGE,"/portal-pilot/orders") and allowed(user) else None
    def mount(self,app):
        # Caller must skip the old register_orders, not allow two matching routes.
        for registered in app.router.routes():
            if registered.resource.canonical in READS|POSTS or registered.resource.canonical=="/api/portal/orders/{action}":
                raise ValueError("HOLD_ORDERS_ROUTE_COLLISION")
        async def route(request):
            try:
                if (request.headers.getall("Host",[])!=[session.PORTAL_HOST]
                    or request.rel_url.raw_path!=request.path or request.query_string
                    or len(request.headers.getall("Cookie",[]))>1
                    or any(k.lower() in {"authorization","forwarded","x-real-ip"} or k.lower().startswith(("x-forwarded-","x-wokker-")) for k in request.headers)
                    or request.method!=("GET" if request.path in READS else "POST")):return response(404)
                if request.path in POSTS and not session.is_portal_same_origin(request):return response(403)
                if type(session._native_pilot(request))is not NativeEmployeePilot:return response(503)
                user=await session.get_portal_session_user(request)
                if user is None:return response(401)
                if not allowed(user):return response(403)
                if request.path in READS:return page() if request.path==PAGE else asset(request.path)
                if request.content_type!="application/json" or not 0<(request.content_length or 0)<=BODY_LIMIT:return response(400)
                try:body=decode(await request.read());validate(request.path,body)
                except (ValueError,TypeError,RecursionError):return response(400)
                status,stamp,data=await self.transport.exchange(request.path,user["user_id"],body)
                if status!=200:return response(status if status in (400,403,404,409) else 503)
                need(type(stamp)is str and DIGEST.fullmatch(stamp) and response_shape(request.path,data))
                latest=await session.get_portal_session_user(request)
                if latest is None:return response(401)
                if not allowed(latest) or any(latest.get(k)!=user.get(k) for k in IDENTITY):return response(403)
                status2,stamp2,empty=await self.transport.exchange(SCOPE,latest["user_id"],{})
                if status2!=200 or empty!={}:return response(503)
                if not isinstance(stamp2,str) or not hmac.compare_digest(stamp,stamp2):return response(403)
                # Re-read native session once more after independent live scope check.
                final=await session.get_portal_session_user(request)
                if final is None:return response(401)
                if not allowed(final) or any(final.get(k)!=user.get(k) for k in IDENTITY):return response(403)
                return response(200,data)
            except Exception:return response(503)
        for path in READS:app.router.add_get(path,route,allow_head=False)
        for path in POSTS:app.router.add_post(path,route)
