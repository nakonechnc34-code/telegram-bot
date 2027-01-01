#!/usr/bin/env python3
"""Isolated original CONTROL private fixture shadow. No production DB/ingress."""
import argparse,asyncio,base64,hashlib,hmac,json,mimetypes,os,re,secrets,socket,stat,struct,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from aiohttp import web
from deploy.control_full_off import native_authority as a
MAX_BODY=8*1024*1024
MAX_REPLY=32*1024*1024
MANIFEST=json.loads(Path(__file__).with_name("original_contract.json").read_text())["legacy"]
HEADERS={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"}
AUTH_HEADER="X-Control-Private-Envelope";MAC_HEADER="X-Control-Private-Signature"
HOLD=frozenset({"native_session_adapter","guest_authority","write_transaction"})
PAGES={"/control":"desktop","/mobile/control":"mobile","/control/mobile":"mobile","/control/operational":"desktop"}
ASSETS={"/"+p.removeprefix("frontend/"):p for p in MANIFEST["assets"] if not p.endswith(".html")}
def need(ok):
    if not ok:raise RuntimeError("HOLD_CONTROL_PRIVATE_SHADOW")
def strict(raw):
    def pairs(xs):
        d={}
        for k,v in xs:
            if k in d:raise ValueError("duplicate")
            d[k]=v
        return d
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda x:(_ for _ in ()).throw(ValueError()))
def sha(raw):return hashlib.sha256(raw).hexdigest()
def route_class(method,path):
    if method=="GET" and (path in PAGES or path in ASSETS):return "asset"
    for r in MANIFEST["routes"]:
        p=r["path"]
        if method==r["method"] and (path==p or ("{id:" in p and re.fullmatch(re.escape(p.split("{")[0])+r"[1-9][0-9]{0,18}",path))):
            if p=="/api/control/notifications":return "write_refresh"
            if p=="/api/control/checks/draft":return "locked_read"
            return r["authority"]
    return None
def envelope(key,method,path,body,user,client,pin,nonce=None,issued=None):
    need(type(key)is bytes and len(key)==32 and type(body)is bytes)
    payload=dict(kind="WOKKER_CONTROL_PRIVATE_REQUEST_V1",method=method,path=path,body_sha256=sha(body),user_id=user,client=client,scope_pin=pin,nonce=nonce or secrets.token_hex(32),issued=int(time.time()) if issued is None else issued)
    raw=a.canonical(payload)
    return {AUTH_HEADER:base64.urlsafe_b64encode(raw).decode("ascii"),MAC_HEADER:hmac.new(key,raw,hashlib.sha256).hexdigest()}
def socket_peer(req,uid):
    transport=req.transport
    sk=transport.get_extra_info("socket") if transport is not None else None
    need(sk is not None and sk.family==socket.AF_UNIX)
    _,actual,_=struct.unpack("3i",sk.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
    need(actual==uid)
def response(status=503):
    return web.json_response({"error":"control_private_shadow_held"},status=status,headers=HEADERS)
def asset(path):
    p=ROOT/path;raw=p.read_bytes()
    blob=hashlib.sha1(("blob "+str(len(raw))+"\0").encode()+raw).hexdigest()
    need(blob==MANIFEST["assets"][path]);return raw
def desktop_shell():
    raw=asset("frontend/control.html")
    need(raw.count(b"<head>")==1 and raw.count(b'<section id="login" class="login">')==1)
    raw=raw.replace(b"<head>",b'<head><meta name="wokker-portal" content="control">',1)
    raw=raw.replace(b'<section id="login" class="login">',b'<section id="login" class="login" hidden inert>',1)
    return web.Response(body=raw,content_type="text/html",charset="utf-8",headers=HEADERS)
def operational_shell():
    raw=asset("frontend/control-operational.html")
    need(raw.count(b"<head>")==1)
    raw=raw.replace(b"<head>",b'<head><meta name="wokker-portal" content="control">',1)
    return web.Response(body=raw,content_type="text/html",charset="utf-8",headers=HEADERS)
def operational_js(raw):
    # Source exact original report UI; only native identity transport is adapted.
    pairs=[
      (b"let token=stored(key);",b'const controlPortal=!!document.querySelector(\'meta[name="wokker-portal"][content="control"]\');let token=controlPortal?\'portal\':stored(key);'),
      (b"function loginNeeded(message){clear();",b"function loginNeeded(message){if(controlPortal){location.replace('/');return}clear();"),
      (b"if(authenticate)headers.Authorization='Bearer '+session;",b"if(controlPortal){delete headers['X-Control-Session'];headers['X-Wokker-Portal']='control'}else if(authenticate)headers.Authorization='Bearer '+session;"),
      (b"$('login').onsubmit=async e=>{e.preventDefault();",b"$('login').onsubmit=async e=>{e.preventDefault();if(controlPortal)return;"),
      (b"if(mobile){ControlReport.downloadNative",b"if(mobile&&!controlPortal){ControlReport.downloadNative"),
      (b"ControlReport.pdfFile(id,session,current)",b"ControlReport.pdfFile(id,session,current,controlPortal?{'X-Wokker-Portal':'control'}:undefined)"),
      (b"$('logout').onclick=async()=>{const epoch=generation;",b"$('logout').onclick=async()=>{if(controlPortal){const r=await fetch('/api/portal/logout',{method:'POST',credentials:'same-origin'});if(r.ok)location.replace('/');return}const epoch=generation;"),
    ]
    for before,after in pairs:
        need(before in raw);raw=raw.replace(before,after)
    return raw
def mobile_shell(authority):
    # Reuse actual old portal-bound mobile shell, not a new visualization.
    from routes.portal_control_mobile import _render_shell
    from routes.control import portal_audit_only
    for p in ("frontend/control-mobile-v3.html","frontend/control-mobile-v3.js","frontend/control-mobile-v3.css","frontend/control-report-v3.js","frontend/control-report-v3.css"):asset(p)
    kind=authority.user.get("control_portal_execution_kind")
    return _render_shell(ROOT/"frontend","0"*32,audit_only=portal_audit_only(authority.user),shared_reports=kind in ("network","territory"))
def build_fixture_app(pool,resolver,key,portal_uid):
    """The only constructor. Synthetic data, private Unix peer, no live backend."""
    from routes import control,control_email
    need(type(key)is bytes and len(key)==32 and type(portal_uid)is int and portal_uid>=0 and callable(resolver))
    seen={};gate=asyncio.Semaphore(2)
    @web.middleware
    async def transport(req,handler):
        try:
            socket_peer(req,portal_uid)
            need((not req.query_string or req.path in ASSETS and re.fullmatch(r"v=[A-Za-z0-9._-]{1,100}",req.query_string)) and not any(x in req.headers for x in ("Authorization","Cookie","X-Wokker-Portal","X-Wokker-Control-Context","X-Control-Session")))
            need(len(req.headers.getall(AUTH_HEADER,[]))==len(req.headers.getall(MAC_HEADER,[]))==1)
            enc=req.headers[AUTH_HEADER];need(len(enc)<=2048)
            raw=base64.b64decode(enc,altchars=b"-_",validate=True)
            mac=req.headers[MAC_HEADER];need(re.fullmatch(r"[a-f0-9]{64}",mac) and hmac.compare_digest(mac,hmac.new(key,raw,hashlib.sha256).hexdigest()))
            p=strict(raw);need(type(p)is dict and set(p)=={"kind","method","path","body_sha256","user_id","client","scope_pin","nonce","issued"} and p["kind"]=="WOKKER_CONTROL_PRIVATE_REQUEST_V1" and a.canonical(p)==raw)
            need(p["method"]==req.method and p["path"]==req.path and type(p["user_id"])is int and p["user_id"]>0 and p["client"] in ("desktop","mobile") and type(p["issued"])is int and abs(time.time()-p["issued"])<=15 and type(p["nonce"])is str and re.fullmatch(r"[a-f0-9]{64}",p["nonce"]))
            need(req.content_length is not None and 0<=req.content_length<=MAX_BODY or req.method=="GET" and req.content_length is None)
            if req.method=="POST":need(req.content_type in ("application/json","application/x-www-form-urlencoded","multipart/form-data"))
            body=await req.read();need(len(body)<=MAX_BODY and p["body_sha256"]==sha(body))
            now=time.time()
            for n,t in list(seen.items()):
                if now-t>30:del seen[n]
            need(p["nonce"] not in seen and len(seen)<512);seen[p["nonce"]]=now
            cls=route_class(req.method,req.path)
            if cls is None:return response(404)
            if cls in HOLD or cls in ("write_refresh","locked_read"):return response(403)
            user,keys=await resolver(p["user_id"],p["client"])
            if user is None:return response(403)
            authority=a.authorize(user,p["client"],keys)
            need(p["scope_pin"]==authority.pin)
            req[a.AUTH]=authority
            if cls!="asset" and a.private_user(req) is None:return response(403)
            if req.path in PAGES and authority.client!=PAGES[req.path]:return response(403)
            async with gate:
                result=await asyncio.wait_for(handler(req),timeout=15)
                need(type(result) is web.Response and len(result.body or b"")<=MAX_REPLY and not result.cookies and 200<=result.status<=599)
                # Re-resolve native identity/scope after read; fixture-only writes
                # never enter this path. No unapproved bytes released after drift.
                after,akeys=await resolver(p["user_id"],p["client"])
                need(after is not None and a.authorize(after,p["client"],akeys).pin==authority.pin)
                for k,v in HEADERS.items():result.headers[k]=v
                return result
        except (ValueError,TypeError,KeyError,RuntimeError,asyncio.TimeoutError,OverflowError,UnicodeError):return response(403)
        except Exception:return response(503)
    app=web.Application(client_max_size=MAX_BODY,middlewares=[transport]);app[a.PRIVATE]=True;app[a.POOL]=pool
    app.add_routes(control.routes);app.add_routes(control_email.routes)
    async def page(req):
        return operational_shell() if req.path=="/control/operational" else desktop_shell() if PAGES[req.path]=="desktop" else mobile_shell(req[a.AUTH])
    async def static(req):
        path=ASSETS[req.path];raw=asset(path)
        if path=="frontend/control-operational.js":raw=operational_js(raw)
        mime=mimetypes.guess_type(path)[0] or "application/octet-stream"
        return web.Response(body=raw,content_type=mime,headers=HEADERS)
    for p in PAGES:app.router.add_get(p,page,allow_head=False)
    for p in ASSETS:app.router.add_get(p,static,allow_head=False)
    return app
def fixture_environment():
    # The legacy modules import config.db but no global connection is initialized.
    # Reject real credentials; use impossible local fixture placeholders only.
    expected={"DATABASE_URL":"postgresql://fixture@/fixture?host=/nonexistent-control-fixture","ADMIN_PASSWORD":"control-fixture-not-a-credential"}
    for k,v in expected.items():need(os.environ.get(k) in (None,v));os.environ[k]=v
    need(not any(os.environ.get(k) for k in ("BOT_TOKEN","TELEGRAM_BOT_TOKEN","IIKO_API_KEY","IIKO_CLIENT_SECRET","CONTROL_SMTP_PASSWORD","VAPID_PRIVATE_KEY")))
    os.environ["PYTHON_DOTENV_DISABLED"]="1"
class FixtureConn:
    async def fetch(self,sql,*args):
        if "SELECT key,name FROM restaurants" in sql and "force_status" in sql:return [{"key":"fixture-a","name":"Тестовый ресторан А"},{"key":"fixture-b","name":"Тестовый ресторан Б"}]
        if "FROM control_templates" in sql:return [{"id":7,"title":"Тестовый чек-лист","version":1,"definition":{"title":"Тестовый чек-лист","category":"audit","sections":[]}}]
        raise RuntimeError("HOLD_FIXTURE_QUERY")
class FixturePool:
    class Lease:
        async def __aenter__(self):return FixtureConn()
        async def __aexit__(self,*args):return False
    def acquire(self):return self.Lease()
OWNER={"user_id":9223372036854775807,"position":"Супер администратор","full_name":"Тестовый владелец","is_admin":True,"is_super_admin":True,"is_blocked":False,"is_fired":False,"permissions":{"control_access":True}}
async def fixture_resolver(uid,client):
    if uid!=OWNER["user_id"]:return None,None
    return dict(OWNER),None
def protected_key(path):
    p=Path(path);need(p.is_absolute() and p==p.resolve())
    fd=os.open(p,os.O_NOFOLLOW|os.O_RDONLY)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno());need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_mode&0o007==0 and st.st_mode&0o022==0 and st.st_nlink==1 and st.st_size==32)
        return f.read()
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--fixture-shadow",action="store_true",required=True);parser.add_argument("--socket",required=True);parser.add_argument("--key",required=True);parser.add_argument("--portal-uid",type=int,required=True);args=parser.parse_args()
    need(os.geteuid()==10005 and os.getegid()==11005 and args.portal_uid==19002)
    fixture_environment()
    sock=Path(args.socket);need(sock==Path("/ctrl/control.sock") and sock.parent.resolve()==sock.parent and not sock.exists())
    d=sock.parent.lstat();need(stat.S_ISDIR(d.st_mode) and d.st_uid==10005 and d.st_gid==19002 and stat.S_IMODE(d.st_mode)==0o2710)
    key=protected_key(args.key);os.umask(0o117)
    app=build_fixture_app(FixturePool(),fixture_resolver,key,args.portal_uid)
    print("CONTROL_ORIGINAL_PRIVATE_FIXTURE_SHADOW_NO_LIVE_DB",flush=True)
    web.run_app(app,path=str(sock),access_log=None,print=None)
if __name__=="__main__":
    try:main()
    except Exception:print("HOLD_CONTROL_ORIGINAL_PRIVATE_FIXTURE",flush=True);raise SystemExit(78) from None
