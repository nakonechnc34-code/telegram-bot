"""Existing installed Android app compatibility over the new central portal.

No extra app accounts, schema, broad DB grants, APK, provider or module writes.
Only original native JSON endpoints, a distinct HMAC token namespace, the
existing rotating/revocable central session store, and current scoped Sales.
"""
import asyncio
from contextlib import closing
from datetime import date,datetime,timedelta,timezone
from decimal import Decimal
import hashlib
import json
import re
import time
from aiohttp import web
from psycopg2 import Error as DatabaseError,OperationalError
from routes import portal_session as central
from routes.portal_access import role_for
from utils import employee_first_login as first
from utils.security import validate_login_data,verify_password,_check_rate_limit,_reset_rate_limit
from middleware.rate_limit import get_client_ip
from utils import wokker_native_token as native
from sales_private_mount import scoped,decode,MSK

PREFIX="/api/wokker/native/v1"
LOGIN=PREFIX+"/login";WORKSPACE=PREFIX+"/workspace";LOGOUT=PREFIX+"/logout"
RESTAURANTS=PREFIX+"/sales/restaurants";OVERVIEW=PREFIX+"/sales/overview"
HOME_DIRECTORY=PREFIX+"/home/restaurants"
PLANS=PREFIX+"/sales/plans";RATING=PREFIX+"/sales/rating"
READS=frozenset({WORKSPACE,RESTAURANTS,HOME_DIRECTORY})
POSTS=frozenset({LOGIN,LOGOUT,OVERVIEW,PLANS,RATING})
PATHS=READS|POSTS
HEADERS={"Cache-Control":"no-store","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff"}
LOGIN_RE=re.compile(r"[a-z]{3}[0-9]{2}")

def need(v):
    if not v:raise ValueError("HOLD")
def response(payload,status=200):return web.json_response(payload,status=status,headers=HEADERS)

def is_native(request):
    return request.path in PATHS

_TRACE_ROUTES={LOGIN:"LOGIN",WORKSPACE:"WORKSPACE"}
_TRACE_STAGES=frozenset({"boundary","validation","rate_limit","lookup","verify","rotate","response","session_resolve","scope_read","scope_recheck","workspace_response"})
_TRACE_SQLSTATES={"42501":"DB_PERMISSION","55P03":"DB_LOCK_TIMEOUT","57014":"DB_STATEMENT_TIMEOUT","23505":"DB_UNIQUE_CONFLICT","23503":"DB_REFERENCE_CONFLICT","40001":"DB_SERIALIZATION"}
def failure_kind(e):
    # No exception message, traceback, SQL text/params, credential, token,
    # account identity or request content. Only a fixed classification.
    if isinstance(e,DatabaseError):
        code=getattr(e,"pgcode",None)
        if code in _TRACE_SQLSTATES:return _TRACE_SQLSTATES[code]
        if (isinstance(code,str) and code.startswith("08")) or (code is None and isinstance(e,OperationalError)):return "DB_CONNECTION"
        return "DB_OTHER"
    if isinstance(e,TimeoutError):return "TIMEOUT"
    if isinstance(e,ValueError):return "VALIDATION"
    if isinstance(e,RuntimeError):return "RUNTIME_GUARD"
    return "OTHER"
def stage(request,value):
    if request.path in _TRACE_ROUTES and value in _TRACE_STAGES:request["android_auth_diag_stage"]=value
def trace(request,status,kind="NONE"):
    route=_TRACE_ROUTES.get(request.path)
    if not route:return
    phase=request.get("android_auth_diag_stage","boundary")
    if phase not in _TRACE_STAGES:phase="boundary"
    if type(status)is not int or not 100<=status<=599:status=500
    allowed={"NONE","TIMEOUT","VALIDATION","RUNTIME_GUARD","OTHER","DB_CONNECTION","DB_OTHER",*_TRACE_SQLSTATES.values()}
    if kind not in allowed:kind="OTHER"
    print("EXISTING_ANDROID_AUTH_TRACE",route,phase,status,kind,flush=True)

@web.middleware
async def exact_native(request,handler):
    """No browser cookies/exchange, forwarded claims or redirects."""
    if (request.headers.getall("Host",[])!=["wokkeruser.ru"] or request.rel_url.raw_path!=request.path or request.query_string
        or request.path not in (READS if request.method=="GET" else POSTS if request.method=="POST" else ())
        or any(k.lower() in {"cookie","origin","sec-fetch-site","forwarded","x-real-ip"}
               or k.lower().startswith(("x-forwarded-","x-wokker-")) for k in request.headers)):
        trace(request,404);return response({"error":"native_unavailable"},404)
    auth=request.headers.getall("Authorization",[])
    if request.path==LOGIN:
        if auth:trace(request,400);return response({"error":"invalid_credentials"},400)
    elif len(auth)!=1 or not auth[0].startswith("Bearer "):trace(request,401);return response({"error":"unauthorized"},401)
    try:
        result=await handler(request);trace(request,result.status);return result
    except Exception as e:
        trace(request,503,failure_kind(e));return response({"error":"native_unavailable"},503)

class AndroidSession:
    """Same central employee function-only role; no raw bearer persisted."""
    def __init__(self,backend,login_factory,secret):
        need(callable(login_factory) and type(secret)is bytes and len(secret)==32)
        self.backend=backend;self._login_conn=login_factory;self.secret=secret
    def allowed(self):return self.backend.allowed()
    def rotate(self,uid,verifier):
        if not self.allowed():return None
        now=int(time.time());token=native.issue(now);key=native.session_key(token,self.secret,now)
        need(key is not None)
        with closing(self._login_conn()) as c,c,c.cursor() as q:
            q.execute("SELECT central_employee.rotate_session(%s,%s,%s,%s)",(uid,verifier,None,key))
            if q.fetchone()!=(True,):return None
            if not self.allowed():
                c.rollback();return None
        return token
    def key(self,request):return native.from_authorization(request.headers.getall("Authorization",[]),self.secret,int(time.time()))
    async def current(self,request):
        stage(request,"session_resolve")
        key=self.key(request)
        if not key or not self.allowed():return None
        user=await asyncio.to_thread(self.backend.session_user,key)
        if not user or not central._staff_account(user) or user.get("is_fired") is not False or user.get("is_blocked") is not False:return None
        if not LOGIN_RE.fullmatch(str(user.get("login","")).lower()):return None
        return user if self.key(request)==key and self.allowed() else None
    async def login(self,request):
        if not self.allowed():return response({"error":"native_unavailable"},503)
        stage(request,"validation")
        try:
            need(request.content_type=="application/json" and 0<(request.content_length or 0)<=4096)
            body=decode(await request.read());need(type(body)is dict and set(body)=={"login","password"})
            data,error=validate_login_data(body);need(not error and LOGIN_RE.fullmatch(data["login"]))
        except Exception:return response({"error":"invalid_data"},400)
        stage(request,"rate_limit");ip=get_client_ip(request)
        if not _check_rate_limit(ip):return response({"error":"too_many_attempts"},429)
        stage(request,"lookup");user=await asyncio.to_thread(self.backend.login_user,data["login"])
        stage(request,"verify")
        stored=(user or {}).get("password_hash") or ""
        if not user or stored==first.PENDING_PASSWORD or not await asyncio.to_thread(verify_password,data["password"],stored):
            return response({"error":"invalid_credentials"},401)
        stage(request,"rotate");token=await asyncio.to_thread(self.rotate,user["user_id"],stored)
        if token is None:return response({"error":"invalid_credentials"},401)
        _reset_rate_limit(ip);stage(request,"response")
        return response({"access_token":token,"token_type":"Bearer","expires_in":native.TTL_SECONDS})
    async def logout(self,request):
        k=self.key(request)
        if k:await asyncio.to_thread(self.backend.logout,k)
        return response({"ok":True})

def filters(body,today,allowed):
    need(type(body)is dict and not set(body)-{"period","channel","date_from","date_to","mobile_summary","mobile_refresh","restaurant_keys","restaurant_key"})
    period=body.get("period","1d");need(period in ("1d","yesterday","7d","30d","custom"))
    need(body.get("channel","all")=="all" and body.get("mobile_summary",True) is True)
    if "mobile_refresh" in body:need(body["mobile_refresh"] is True and period=="1d")
    need(("restaurant_key" not in body) or ("restaurant_keys" not in body))
    if "restaurant_keys" in body:
        keys=body["restaurant_keys"];need(type(keys)is list and 1<=len(keys)<=100 and all(type(k)is str for k in keys) and len(set(keys))==len(keys))
    elif "restaurant_key" in body:need(type(body["restaurant_key"])is str);keys=[body["restaurant_key"]]
    else:keys=list(allowed)
    if not set(keys)<=set(allowed):raise PermissionError("outside scope")
    if period=="custom":
        need(set(body)&{"date_from","date_to"}=={"date_from","date_to"})
        first_day=date.fromisoformat(body["date_from"]);last=date.fromisoformat(body["date_to"])
        need(first_day.isoformat()==body["date_from"] and last.isoformat()==body["date_to"] and date(1900,1,1)<=first_day<=last<=today and (last-first_day).days<=366)
    else:
        need(not set(body)&{"date_from","date_to"})
        last=today-timedelta(days=int(period=="yesterday"));first_day=last-timedelta(days={"1d":0,"yesterday":0,"7d":6,"30d":29}[period])
    return first_day,last,tuple(sorted(keys)),period,body.get("mobile_refresh") is True

def number(value):
    if value is None:return None
    dec=Decimal(value);f=float(dec)
    # Native JSON reads doubles. Reject precision loss rather than invent cents.
    need(Decimal(str(f))==dec)
    return f

def overview(doc,keys,first_day,last,period,light,now):
    view=scoped(doc,keys,now);by={d["day"]:d for d in view["days"]}
    current=now.astimezone(MSK).date()
    wanted=[(first_day+timedelta(days=i)).isoformat() for i in range((last-first_day).days+1)]
    values=[by.get(d,{}).get("turnover") for d in wanted]
    complete=bool(values) and all(v is not None for v in values)
    # Existing app cannot label a partially covered aggregate. Keep whole
    # network/selection null whenever any point/day is unknown.
    total=number(sum((Decimal(v) for v in values),Decimal(0))) if complete else None
    live={}
    if period=="1d":
        day=current.isoformat();snap=by.get(day)
        amount=number(snap["turnover"]) if snap is not None else None
        observed=datetime.fromisoformat(doc["observed_at"]).astimezone(MSK)
        # Today's daily snapshot is live turnover only; no closed-hour chart,
        # metrics or previous week exist in this authority.
        live={"date":day,"turnover":amount,"loaded_at":observed.strftime("%H:%M") if amount is not None and observed.date()==current else None,
              "closed_revision":hashlib.sha256(json.dumps([doc["projection_sha256"],keys,day],ensure_ascii=False,separators=(",",":")).encode()).hexdigest()}
        if light:return {"live_today":live}
        total=None
    return {"date_from":first_day.isoformat(),"date_to":last.isoformat(),"has_data":total is not None,"turnover":total,
            "previous_turnover":None,"metrics":{"checks":None,"avg_check":None,"discount_share":None},
            "previous_metrics":{},"discount_month":{},"comparisons":[],"channels":[],"live_today":live,
            "cutoff_hour":-1,"coverage_complete":complete,"source_stale":view["stale"],"metrics_qualified":False}

class AndroidMount:
    def __init__(self,sessions,sales_mount,personal_mount=None,module_registry=None):
        self.sessions=sessions;self.sales=sales_mount;self.personal=personal_mount;self.module_registry=module_registry
        if module_registry is not None:
            from employee_mobile_registry import ModuleRegistry
            need(type(module_registry)is ModuleRegistry)
    async def authority(self,request):
        user=await self.sessions.current(request)
        if not user:return None,None,()
        stage(request,"scope_read");doc=self.sales.preview.read()
        keys=await self.sales.scope.current(user,tuple(doc["names"]))
        return user,doc,keys
    async def unchanged(self,request,user,doc,keys):
        again,source,scope=await self.authority(request)
        if not again:return 401
        if again!=user:return 403
        if doc!=source or scope!=keys:return 503
        return 0
    async def workspace(self,request):
        if self.module_registry is not None:
            from routes.portal_pilot import connected_for
            from routes.portal_original import original_links
            user=await self.sessions.current(request)
            if not user:return response({"error":"unauthorized"},401)
            _,prior=connected_for(user,primary=True)
            directory=bool(self.personal is not None and self.personal.directory_ready)
            registered=await self.module_registry.native(user,original_links(user,prior),directory=directory)
            if await self.sessions.current(request)!=user:return response({"error":"scope_changed"},403)
            stage(request,"workspace_response")
            return response({"name":user.get("full_name") or "Сотрудник","role":role_for(user.get("position"),user.get("is_super_admin") is True).value,**registered})
        user,doc,keys=await self.authority(request)
        if not user:return response({"error":"unauthorized"},401)
        # Hide unavailable modules rather than grant their old endpoint paths.
        status=await self.unchanged(request,user,doc,keys);stage(request,"scope_recheck")
        if status:return response({"error":"workspace_unavailable"},status)
        from utils.portal_staff_orders_policy import native_staff_access
        directory=bool(self.personal is not None and self.personal.directory_ready and native_staff_access(user))
        stage(request,"workspace_response");return response({"name":user.get("full_name") or "Сотрудник","role":role_for(user.get("position"),user.get("is_super_admin") is True).value,
                         "modules":["sales"] if keys else [],"home":{"tiles":[],"preview_tiles":[],"directory":directory,"news":False,"position":user.get("position") or ""}})
    async def home_directory(self,request):
        from utils.portal_staff_orders_policy import native_staff_access
        user=await self.sessions.current(request)
        if not user:return response({"error":"unauthorized"},401)
        if not native_staff_access(user):return response({"error":"forbidden"},403)
        if self.personal is None or not self.personal.directory_ready:return response({"error":"module_held"},404)
        try:data=await self.personal.contacts(user,native=True,session_key=self.sessions.key(request) if self.personal.full_reader is not None else None)
        except Exception:return response({"error":"directory_unavailable"},503)
        if await self.sessions.current(request)!=user:return response({"error":"scope_changed"},403)
        return response(data)
    async def restaurants(self,request):
        user,doc,keys=await self.authority(request)
        if not user:return response({"error":"unauthorized"},401)
        if not keys:return response({"error":"forbidden"},403)
        items=sorted((dict(key=k,name=doc["names"][k]) for k in keys),key=lambda x:(x["name"],x["key"]))
        status=await self.unchanged(request,user,doc,keys)
        return response({"error":"scope_changed"},status) if status else response({"restaurants":items})
    async def overview(self,request):
        user,doc,keys=await self.authority(request)
        if not user:return response({"error":"unauthorized"},401)
        if not keys:return response({"error":"forbidden"},403)
        try:
            need(request.content_type=="application/json" and 0<(request.content_length or 0)<=8192)
            body=decode(await request.read());now=datetime.now(timezone.utc)
            first_day,last,selected,period,light=filters(body,now.astimezone(MSK).date(),keys)
        except PermissionError:return response({"error":"forbidden"},403)
        except Exception:return response({"error":"invalid_filters"},400)
        payload=overview(doc,selected,first_day,last,period,light,now)
        status=await self.unchanged(request,user,doc,keys)
        return response({"error":"scope_changed"},status) if status else response(payload)
    async def held(self,request):
        user,doc,keys=await self.authority(request)
        if not user:return response({"error":"unauthorized"},401)
        return response({"error":"module_held"},503 if keys else 403)
    def mount(self,app):
        app.router.add_post(LOGIN,self.sessions.login);app.router.add_post(LOGOUT,self.sessions.logout)
        app.router.add_get(WORKSPACE,self.workspace,allow_head=False);app.router.add_get(RESTAURANTS,self.restaurants,allow_head=False);app.router.add_get(HOME_DIRECTORY,self.home_directory,allow_head=False)
        app.router.add_post(OVERVIEW,self.overview);app.router.add_post(PLANS,self.held);app.router.add_post(RATING,self.held)
        old=app.middlewares[0]
        @web.middleware
        async def route(request,handler):
            if is_native(request):return await exact_native(request,handler)
            return await old(request,handler)
        app.middlewares[0]=route
        return app
