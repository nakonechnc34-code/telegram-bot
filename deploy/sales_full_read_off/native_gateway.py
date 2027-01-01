"""OFF native portal <-> separate exact legacy read-only Sales worker.

The peer is Unix-only, authenticates kernel UID and a separately bound
root-managed HMAC key. Never accept role or scope from browser headers.
No actual listener/service/deployment is created by import.
"""
import asyncio,hashlib,hmac,json,os,secrets,socket,struct,time
from pathlib import Path
from aiohttp import web
from legacy_reader import Scope,native_scope,strict_json,need,OPS
MAX_REQ=65536
MAX_RES=4*1024*1024
DESKTOP={n:n for n in ("me","restaurants","dashboard","restaurant-turnover","order-type-report","hourly-average","hourly-comparison","plans","rating","products","records","order-type-settings")}
ROUTES={("POST","/api/sales/"+path):op for path,op in DESKTOP.items()}
ROUTES.update({("GET","/api/portal/sales/restaurants"):"mobile-restaurants",("POST","/api/portal/sales/overview"):"mobile-overview",("POST","/api/portal/sales/plans"):"mobile-plans",("POST","/api/portal/sales/rating"):"mobile-rating",("POST","/api/portal/sales/home-preview"):"home-preview"})
HEADERS={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"}
PRINCIPAL={"user_id","login","full_name","position","is_admin","is_super_admin","is_blocked","is_fired","permissions","restaurant_key","additional_restaurant_keys","office_employee"}
def canon(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def sign(key,x):return hmac.new(key,canon(x),hashlib.sha256).hexdigest()
def unpack(data,key,kind):
    x=strict_json(data);need(type(x)is dict and set(x)=={"payload","mac"} and type(x["mac"])is str)
    p=x["payload"];need(type(p)is dict and p.get("kind")==kind and hmac.compare_digest(x["mac"],sign(key,p)))
    return p
def pack(key,p):return canon({"payload":p,"mac":sign(key,p)})
def peer(writer,expected):
    sk=writer.get_extra_info("socket");need(sk is not None and type(expected)is int and expected>0)
    _,uid,_=struct.unpack("3i",sk.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
    need(uid==expected)
async def read_frame(r,max_size,timeout=5):
    n=struct.unpack("!I",await asyncio.wait_for(r.readexactly(4),timeout))[0];need(0<n<=max_size)
    return await asyncio.wait_for(r.readexactly(n),timeout)
async def write_frame(w,data,max_size):
    need(0<len(data)<=max_size);w.write(struct.pack("!I",len(data))+data);await asyncio.wait_for(w.drain(),5)
def signed_scope(s):
    u={k:s.principal[k] for k in PRINCIPAL if k in s.principal}
    return dict(principal=u,active=list(s.active),historical=list(s.historical),roster_pin=s.roster_pin)
class Worker:
    def __init__(self,reader,key,portal_uid):
        need(type(key)is bytes and len(key)==32 and type(portal_uid)is int and portal_uid>0)
        self.reader=reader;self.key=key;self.portal_uid=portal_uid;self.limit=asyncio.Semaphore(2);self.seen={}
    async def handle(self,r,w):
        try:
            peer(w,self.portal_uid)
            p=unpack(await read_frame(r,MAX_REQ),self.key,"SALES_FULL_READ_V1")
            need(set(p)=={"kind","nonce","issued","op","body","scope"} and type(p["nonce"])is str and len(p["nonce"])==64 and type(p["issued"])is int and abs(time.time()-p["issued"])<=15 and p["op"] in OPS and type(p["body"])is dict)
            now=time.time();self.seen={n:t for n,t in self.seen.items() if now-t<30}
            need(p["nonce"] not in self.seen and len(self.seen)<256);self.seen[p["nonce"]]=now
            sc=p["scope"];need(type(sc)is dict and set(sc)=={"principal","active","historical","roster_pin"} and type(sc["principal"])is dict and set(sc["principal"])<=PRINCIPAL and type(sc["active"])is list and type(sc["historical"])is list)
            scope=Scope(sc["principal"],tuple(sc["active"]),tuple(sc["historical"]),sc["roster_pin"])
            await asyncio.wait_for(self.limit.acquire(),2)
            try:
                res=await asyncio.wait_for(self.reader.read(p["op"],p["body"],scope),12)
                out={"kind":"SALES_FULL_RESPONSE_V1","nonce":p["nonce"],"request_sha256":hashlib.sha256(canon(p)).hexdigest(),"status":res.status,"body":strict_json(res.body)}
                await write_frame(w,pack(self.key,out),MAX_RES)
            finally:self.limit.release()
        except Exception:pass
        finally:
            w.close()
            try:await w.wait_closed()
            except Exception:pass
class Client:
    def __init__(self,path,key,worker_uid):
        path=Path(path);need(path.is_absolute() and type(key)is bytes and len(key)==32 and type(worker_uid)is int and worker_uid>0)
        self.path=path;self.key=key;self.uid=worker_uid;self.limit=asyncio.Semaphore(2)
    async def call(self,op,b,scope):
        await asyncio.wait_for(self.limit.acquire(),2)
        w=None
        try:
            r,w=await asyncio.wait_for(asyncio.open_unix_connection(str(self.path)),2);peer(w,self.uid)
            p={"kind":"SALES_FULL_READ_V1","nonce":secrets.token_hex(32),"issued":int(time.time()),"op":op,"body":b,"scope":signed_scope(scope)}
            await write_frame(w,pack(self.key,p),MAX_REQ)
            q=unpack(await read_frame(r,MAX_RES,15),self.key,"SALES_FULL_RESPONSE_V1")
            need(set(q)=={"kind","nonce","request_sha256","status","body"} and q["nonce"]==p["nonce"] and q["request_sha256"]==hashlib.sha256(canon(p)).hexdigest() and q["status"] in (200,400,403,404,503) and type(q["body"])is dict)
            return q["status"],q["body"]
        finally:
            if w is not None:
                w.close()
                try:await w.wait_closed()
                except Exception:pass
            self.limit.release()
def native_principal(user):
    """Only trusted server session projections. psycopg2 RealDictCursor
    yields RealDictRow; normalize that exact type before strict Scope.
    Never accept arbitrary mappings, headers, or client-supplied principals.
    """
    from psycopg2.extras import RealDictRow
    need(type(user) in (dict,RealDictRow))
    return dict(user)

class NativeMount:
    def __init__(self,client,directory,history_authority="EXACT_SAVED_PARITY",current_source_enabled=False):
        need(type(client)is Client and callable(directory) and history_authority in ("EXACT_SAVED_PARITY","LOCAL_RESTORED_PRIOR_REPORT_ONLY") and type(current_source_enabled)is bool);self.client=client;self.directory=directory;self.history_authority=history_authority;self.current_source_enabled=current_source_enabled
    async def authorize(self,request):
        from routes import portal_session as central,portal_sales
        u=await central.get_portal_session_user(request)
        if u is None:return 401,None
        if not central._staff_account(u) or not portal_sales.sales_allowed(u):return 403,None
        try:return 0,native_scope(native_principal(u),await self.directory())
        except RuntimeError:return 403,None
    async def workspace(self,user,prior,mobile):
        from routes import portal_session as central,portal_sales
        if prior!="/sales" or not central._staff_account(user) or not portal_sales.sales_allowed(user):return None
        try:native_scope(native_principal(user),await self.directory());return "/sales"
        except Exception:return None
    def mount(self,app):
        import sales_original_frontend as f
        need(not any(r.resource.canonical.startswith(("/sales","/api/sales","/api/portal/sales")) for r in app.router.routes()))
        f.validate_assets()
        async def route(req):
            try:
                status,sc=await self.authorize(req)
                if status:return web.Response(status=status,headers=HEADERS)
                if req.query_string:return web.Response(status=400,headers=HEADERS)
                if req.method=="POST":
                    if req.content_type!="application/json" or type(req.content_length)is not int or not 1<=req.content_length<=MAX_REQ:return web.Response(status=400,headers=HEADERS)
                    try:b=strict_json(await req.read());need(type(b)is dict)
                    except (ValueError,TypeError,RuntimeError):return web.Response(status=400,headers=HEADERS)
                else:b={}
                status,data=await self.client.call(ROUTES[(req.method,req.path)],b,sc)
                denial,after=await self.authorize(req)
                if denial:return web.Response(status=denial,headers=HEADERS)
                if after!=sc:return web.Response(status=403,headers=HEADERS)
                return web.json_response(data,status=status,headers=HEADERS)
            except Exception:return web.Response(status=503,headers=HEADERS)
        async def page(req):
            try:
                status,sc=await self.authorize(req)
                if status:return web.Response(status=status,headers=HEADERS)
                if req.query_string:return web.Response(status=400,headers=HEADERS)
                return f.page(mobile=req.path=="/sales/mobile",history_authority=self.history_authority,current_source_enabled=self.current_source_enabled)
            except Exception:return web.Response(status=503,headers=HEADERS)
        async def asset(req):
            # These are exact public release bytes, never data, session or role
            # projections. Re-authenticating each parallel script/CSS request
            # can exhaust the native function-only session connection limit.
            # Page and API still authorize and recheck independently.
            try:return f.asset_response(req)
            except Exception:return web.Response(status=503,headers=HEADERS)
        for (method,path) in ROUTES:app.router.add_route(method,path,route)
        for path in ("/sales","/sales/mobile"):app.router.add_get(path,page,allow_head=False)
        for path in f.STATIC_ASSETS:app.router.add_get(path,asset,allow_head=False)
