"""Exact 65f2def read-side calculations, source-only isolated Sales module.

No legacy decorators, bearer, auth DB, provider imports, scheduler, file writes
or global portal pool. Explicit bounded scope + certified historical source.
The real source and peer authority remain separately reviewed/OFF.
"""
from __future__ import annotations
import ast,asyncio,builtins,dis,hashlib,json,logging,math,re,types,traceback
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime,date,timedelta
from calendar import monthrange
from decimal import Decimal,InvalidOperation
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo
from aiohttp import web
from current_source import CurrentStore,roster_digest,enc,sha as current_sha
from asyncpg.exceptions import UndefinedTableError,LockNotAvailableError,DeadlockDetectedError,QueryCanceledError,PostgresError
REVISION="65f2deff806eac5ce31913ce66597437baf08af8"
PINS={"routes/sales.py":"d29060a774063cb0bf527de81c485b2f58ceb233","routes/sales_rating_board.py":"21c9a928c0617a1fbb49bfe74964e83c57f08446","utils/sales_directory.py":"01113ef532c1aeac37f167ca8fd23f9d9deb54e5","utils/sales_check_values.py":"8b77e67de3e1742484b6c03f986487cc696c05ef","utils/sales_executive_compact.py":"c7288d80cb1b059a90aade99cf2a3b433767d146","utils/sales_hourly_plan.py":"0e4fa298e4380d461df0c5d61f44b376a89fa6de","utils/sales_restaurant_status.py":"52a2d7112f28cfcf36e423a3676f825ee8b6c28d","utils/iiko_rating_worker.py":"d101a11b50e1ce92ee366024c6d2b6c4b62932f3","utils/iiko_sales_worker.py":"9fafa8af809d14f0ad05edcd2a05696b3df97922","utils/sales_product_rating.py":"4cb1f66db16c94b592081715789182aceffd6ed4","utils/sales_monthly_plan.py":"95428c9e471db64b83cf5743fff60f25def714b1"}
SCHEMA="sales_full_read"
ROLE="wokker_sales_full_reader"
MSK=ZoneInfo("Europe/Moscow")
VIEW_NAMES={"restaurants","users","sales_records","sales_imports","sales_iiko_snapshots","sales_daily_summary","sales_order_type_settings","sales_daily_plans","sales_hall_daily_plans","control_guest_identity_history","restaurant_integrations","sales_rating_daily_facts","sales_rating_product_settings","sales_rating_goal_versions"}
KEY=re.compile(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}")
CHANNELS={"all","hall","delivery","app","kiosk","other"}
PERIODS={"1d","yesterday","7d","30d","90d","365d","custom"}
OPS={"me","restaurants","dashboard","restaurant-turnover","order-type-report","hourly-average","hourly-comparison","plans","rating","products","records","order-type-settings","mobile-restaurants","mobile-overview","mobile-plans","mobile-rating","home-preview"}
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def pin(x):return type(x)is str and re.fullmatch(r"[a-f0-9]{64}",x) is not None and x!="0"*64
def gitblob(data):return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
def denied(*a,**kw):raise RuntimeError("HOLD legacy write/provider/auth is disabled")
def response(data,status=200):return web.json_response(data,status=status,headers={"Cache-Control":"no-store"})
def strict_json(data):
    def pairs(xs):
        q=dict(xs)
        if len(q)!=len(xs):raise ValueError("duplicate key")
        return q
    def invalid(_):raise ValueError("nonfinite")
    return json.loads(data,object_pairs_hook=pairs,parse_constant=invalid)
@dataclass(frozen=True)
class Scope:
    # Construct only from current native session + separately verified
    # server-owned directory. This is not a request-header authority.
    principal:dict
    active:tuple
    historical:tuple
    roster_pin:str|None=None
    def __post_init__(self):
        u=self.principal
        need(type(u)is dict and type(u.get("user_id"))is int and u["user_id"]>0 and type(u.get("is_super_admin"))is bool
          and u.get("is_blocked") is False and u.get("is_fired") is False and type(u.get("position"))is str and u["position"].strip().casefold()!="тайный гость")
        perms=u.get("permissions")
        if type(perms)is str:perms=strict_json(perms)
        need(u["is_super_admin"] is True or type(perms)is dict and perms.get("sales_access") is True)
        for keys in (self.active,self.historical):
            need(type(keys)is tuple and len(keys)<=100 and all(type(k)is str and KEY.fullmatch(k) and k.casefold()!="office" for k in keys) and len(keys)==len(set(keys)))
        need(bool(self.historical) and (self.roster_pin is None or pin(self.roster_pin)))
        need(set(self.active)<=set(self.historical))
def native_scope(user,rows):
    """Native gateway only: same existing role policy, explicit grant, live directory.
    Closed eligible points remain historical only; office excluded everywhere.
    """
    from utils.portal_staff_orders_policy import role_for
    from utils.portal_policy import Role,Scope as PolicyScope,action_scope
    need(type(user)is dict and type(rows)is list and 0<len(rows)<=100)
    role=role_for(user.get("position"),user.get("is_super_admin") is True)
    policy=action_scope(role,"sales.read")
    need(policy in (PolicyScope.NETWORK,PolicyScope.TERRITORY))
    if policy==PolicyScope.TERRITORY:need(role==Role.TERRITORY)
    if role==Role.OWNER:need(user.get("is_super_admin") is True)
    active=[];all_keys=[];seen=set();roster={}
    for r in rows:
        need(type(r)is dict and set(r)=={"key","name","active","territory_manager_id"} and type(r["key"])is str and KEY.fullmatch(r["key"])
          and r["key"] not in seen and type(r["name"])is str and type(r["active"])is bool and (r["territory_manager_id"] is None or type(r["territory_manager_id"])is int and r["territory_manager_id"]>0))
        seen.add(r["key"])
        if r["key"].strip().casefold()=="office" or r["name"].strip().casefold()=="офис":continue
        if r["active"]:roster[r["key"]]=r["name"]
        if policy==PolicyScope.TERRITORY and r["territory_manager_id"]!=user.get("user_id"):continue
        all_keys.append(r["key"])
        if r["active"]:active.append(r["key"])
    return Scope(dict(user),tuple(sorted(active)),tuple(sorted(all_keys)),roster_digest(roster))
@dataclass(frozen=True)
class Boundary:
    # Only independently certified restored historical rows, never today's
    # data merely because a saved row exists. A later source contract must
    # qualify current metrics before extending this boundary.
    certified_through:date
    proof_sha256:str
    assurance:str="EXACT_SAVED_PARITY"
    def __post_init__(self):need(type(self.certified_through)is date and self.certified_through<=datetime.now(MSK).date() and pin(self.proof_sha256) and self.assurance in ("EXACT_SAVED_PARITY","LOCAL_RESTORED_PRIOR_REPORT_ONLY"))
    def meta(self):
        if self.assurance=="LOCAL_RESTORED_PRIOR_REPORT_ONLY":return {"kind":"RESTORED_LOCAL_HISTORY_PRIOR_PARITY_REPORTED_RAW_RECEIPTS_MISSING","historical_through":self.certified_through.isoformat(),"source_proof_sha256":self.proof_sha256,"fresh_current_qualified":False,"source_target_machine_verified":False,"proves_every_day_complete":False}
        return {"kind":"RESTORED_CERTIFIED_THROUGH","certified_through":self.certified_through.isoformat(),"source_proof_sha256":self.proof_sha256,"fresh_current_qualified":False}
class InputError(Exception):
    def __init__(self,status,reason):self.status=status;self.reason=reason
def bad(ok,reason="INVALID_READ_FILTER",status=400):
    if not ok:raise InputError(status,reason)
def dates(a,b):
    try:
        x,y=date.fromisoformat(a),date.fromisoformat(b)
        bad(x.isoformat()==a and y.isoformat()==b and 0<=(y-x).days<=366)
        return x,y
    except (ValueError,TypeError):raise InputError(400,"INVALID_READ_PERIOD") from None
def period_range(body,now):
    period=body.get("period","1d")
    bad(type(period)is str and period in PERIODS)
    if period=="custom":return dates(body.get("date_from"),body.get("date_to"))
    if period=="yesterday":
        d=now-timedelta(days=1);return d,d
    return now-timedelta(days=int(period[:-1])-1),now
def selected(body,scope):
    k=body.get("restaurant_key");ks=body.get("restaurant_keys")
    bad(k is None or type(k)is str and KEY.fullmatch(k) is not None)
    if ks is not None:
        bad(type(ks)is list and len(ks)<=100 and all(type(x)is str and KEY.fullmatch(x) for x in ks) and len(ks)==len(set(ks)))
    bad(k is None or ks is None)
    if k is not None:bad(k in scope.historical,"RESTAURANT_SCOPE_DENIED",403)
    if ks is not None:bad(set(ks)<=set(scope.historical),"RESTAURANT_SCOPE_DENIED",403)
CURRENT_OPS={"dashboard","mobile-overview","plans","mobile-plans","restaurant-turnover","order-type-report","hourly-comparison"}
def current_keys(body,scope):
    k=body.get("restaurant_key");ks=body.get("restaurant_keys")
    return (k,) if k is not None else tuple(sorted(ks)) if ks is not None else scope.active
def validate(op,body,scope,boundary,current=None):
    bad(op in OPS,"READ_ROUTE_NOT_RELEASED",404)
    bad(type(body)is dict)
    clock=datetime.now(MSK);now=clock.date();period=None;current_used=False;current_dates=set()
    def only(keys):bad(set(body)<=set(keys.split()))
    def certified(pair):
        nonlocal current_used
        if pair[1]<=boundary.certified_through:return
        bad(op in CURRENT_OPS and current is not None,"CURRENT_OR_UNCERTIFIED_METRICS_HELD",503)
        keys=current_keys(body,scope);bad(bool(keys) and set(keys)<=set(scope.active),"RESTAURANT_SCOPE_DENIED",403)
        try:current.require(keys,pair,boundary.certified_through,scope.roster_pin,clock)
        except (RuntimeError,ValueError,TypeError,KeyError):raise InputError(503,"CURRENT_OR_UNCERTIFIED_METRICS_HELD") from None
        d=max(pair[0],boundary.certified_through+timedelta(days=1))
        while d<=pair[1]:current_dates.add(d.isoformat());d+=timedelta(days=1)
        current_used=True
    selected(body,scope)
    if op=="me" or op=="mobile-restaurants" or op=="home-preview":
        only("")
        if op=="home-preview":raise InputError(503,"CURRENT_OR_UNCERTIFIED_METRICS_HELD")
    elif op=="restaurants":
        only("directory_only date_from date_to")
        bad(body.get("directory_only") is True)
        if "date_from" in body or "date_to" in body:period=dates(body.get("date_from"),body.get("date_to"))
    elif op in ("dashboard","mobile-overview"):
        only("period channel date_from date_to restaurant_key restaurant_keys live_turnover mobile_summary mobile_refresh comparison_date comparison_hour")
        bad(type(body.get("channel","all"))is str and body.get("channel","all") in CHANNELS)
        period=period_range(body,now);certified(period)
        if current_used:
            days=(period[1]-period[0]).days+1;prev=period[0]-timedelta(days=7 if days==1 else days)
            certified((prev,prev+timedelta(days=days-1)))
            if op=="mobile-overview":
                month=now.replace(day=1);prior=(month-timedelta(days=1)).replace(day=1);matched=min(now.day-1,(month-timedelta(days=1)).day)
                if matched:certified((month,month+timedelta(days=matched-1)));certified((prior,prior+timedelta(days=matched-1)))
        bad(body.get("live_turnover") is None or body.get("live_turnover") in ("only","include") and body.get("period","1d")=="1d")
        if "mobile_refresh" in body:bad(body["mobile_refresh"] is True and body.get("mobile_summary") is True and body.get("period")=="1d")
        if "mobile_summary" in body:bad(body["mobile_summary"] is True)
        if op=="mobile-overview":
            bad(body.get("live_turnover") is None)
            body=dict(body,mobile_summary=True)
        else:
            bad("mobile_summary" not in body and "mobile_refresh" not in body)
            if body.get("period")=="yesterday":body=dict(body,period="custom",date_from=period[0].isoformat(),date_to=period[1].isoformat())
            if body.get("comparison_date") is not None:
                d,_=dates(body["comparison_date"],body["comparison_date"]);certified((d,d))
            else:body=dict(body,comparison_date=period[1].isoformat())
            if "comparison_hour" in body:bad(type(body["comparison_hour"])is int and 0<=body["comparison_hour"]<=24)
    elif op in ("plans","mobile-plans","restaurant-turnover","order-type-report"):
        only("action channel date_from date_to restaurant_key restaurant_keys" if op in ("plans","mobile-plans") else "date_from date_to")
        period=dates(body.get("date_from"),body.get("date_to"))
        if op in ("plans","mobile-plans"):
            bad(body.get("action","get")=="get","READ_ONLY",403);bad(body.get("channel","all") in ("all","hall"))
            if period[0]<=now:certified(period)
        else:certified(period)
    elif op in ("rating","mobile-rating"):
        only("category date_from date_to restaurant_keys")
        period=dates(body.get("date_from"),body.get("date_to"));certified(period)
        bad(type(body.get("restaurant_keys"))is list)
    elif op=="hourly-comparison":
        only("current previous cutoff")
        period=dates(body.get("current"),body.get("current"));prior=dates(body.get("previous"),body.get("previous"))
        certified(period);certified(prior);bad(type(body.get("cutoff"))is int and 0<=body["cutoff"]<=24 and period!=prior)
    elif op=="hourly-average":
        only("restaurant_key")
        # Old average explicitly excludes unavailable reference days, but
        # this historical source does not claim last-day live completeness.
    elif op=="products":
        only("restaurant_key period")
        bad(body.get("period","30d") in ("7d","30d","90d"))
        certified((now,now))
    elif op=="records":
        only("restaurant_key date_from date_to category product_name page limit")
        if body.get("date_from") is None and body.get("date_to") is None:
            body=dict(body,date_from=(boundary.certified_through-timedelta(days=366)).isoformat(),date_to=boundary.certified_through.isoformat())
        period=dates(body.get("date_from"),body.get("date_to"));certified(period)
        bad(type(body.get("page",1))is int and 1<=body.get("page",1)<=10000 and type(body.get("limit",50))is int and 1<=body.get("limit",50)<=100)
        for k in ("category","product_name"):bad(body.get(k) is None or type(body[k])is str and len(body[k])<=150 and body[k].isprintable())
    elif op=="order-type-settings":
        only("action date_from date_to");bad(body.get("action","get")=="get","READ_ONLY",403)
        if "date_from" in body or "date_to" in body:period=dates(body.get("date_from"),body.get("date_to"));certified(period)
    return body,period,current_used,tuple(sorted(current_dates))
CURRENT_CTE="""sales_records AS MATERIALIZED (
 SELECT id::bigint,restaurant_key,sale_date,category,subcategory,product_name,sku,quantity::numeric,unit_price::numeric,total_amount::numeric,cost_amount::numeric,profit_amount::numeric,profit_margin::numeric,payment_method,shift_number::text,discount_amount::numeric,employee_name,extra_data::jsonb,import_id::bigint FROM sales_full_read.sales_records
 UNION ALL
 SELECT NULL::bigint,j.restaurant_key,j.sale_date,NULL::text,NULL::text,NULL::text,NULL::text,NULL::numeric,NULL::numeric,j.total_amount,NULL::numeric,NULL::numeric,NULL::numeric,j.payment_method,NULL::text,NULL::numeric,NULL::text,j.extra_data,NULL::bigint
 FROM jsonb_to_recordset(COALESCE(NULLIF(current_setting('wokker_sales_read.core_rows',true),''),'[]')::jsonb) AS j(restaurant_key text,sale_date date,payment_method text,total_amount numeric,extra_data jsonb)
)"""
def with_current(sql):
    if re.search(r"\bsales_records\b",sql,re.I) is None:return sql
    m=re.match(r"^\s*WITH(?:\s+RECURSIVE)?\b",sql,re.I)
    return sql[:m.end()]+" "+CURRENT_CTE+", "+sql[m.end():] if m else "WITH "+CURRENT_CTE+" "+sql
class SafeConnection:
    """Only SELECT/WITH reads through a read-only PostgreSQL transaction."""
    __slots__=("_conn","_current")
    def __init__(self,conn,current=False):self._conn=conn;self._current=current
    @staticmethod
    def _check(sql):
        need(type(sql)is str and len(sql)<=50000 and re.match(r"^\s*(?:SELECT|WITH)\b",sql,re.I) is not None and ";" not in sql)
        # Exact source SQL; still reject known mutating statements even
        # before the role/transaction independently blocks them.
        stripped=re.sub(r"'(?:''|[^'])*'|--[^\n]*|/\*.*?\*/","",sql,flags=re.S)
        need(re.search(r"\b(?:INSERT|UPDATE|DELETE|TRUNCATE|ALTER|DROP|CREATE|GRANT|REVOKE|COPY|CALL|DO|MERGE)\b",stripped,re.I) is None)
    def query(self,sql):
        self._check(sql);q=with_current(sql) if self._current else sql;self._check(q);return q
    async def fetch(self,sql,*params):return await self._conn.fetch(self.query(sql),*params)
    async def fetchrow(self,sql,*params):return await self._conn.fetchrow(self.query(sql),*params)
    async def fetchval(self,sql,*params):return await self._conn.fetchval(self.query(sql),*params)
    execute=executemany=copy_from_table=copy_to_table=denied
    @asynccontextmanager
    async def transaction(self,*,isolation=None,readonly=False,**kw):
        need(isolation=="repeatable_read" and readonly is True and not kw);yield
class LocalPool:
    def __init__(self,conn):self.conn=conn
    @asynccontextmanager
    async def acquire(self):yield self.conn
class Facade:
    @staticmethod
    def get_pool(app):
        need(type(app)is LocalPool);return app
class Content:
    def __init__(self,body):self.body=body
    async def iter_chunked(self,n):
        data=json.dumps(self.body,ensure_ascii=False,separators=(",",":")).encode()
        for i in range(0,len(data),n):yield data[i:i+n]
class Request:
    def __init__(self,body,scope,period,conn):
        self.body=body;self.scope=scope;self.period=period;self.app=LocalPool(conn)
        self.content=Content(body);self.content_type="application/json";self.headers={}
        self.content_length=len(json.dumps(body).encode())
    async def json(self):return self.body
    def __getitem__(self,key):
        if key in ("admin","user"):return self.scope.principal
        raise KeyError(key)
def read_source(root,name):
    root=Path(root);p=root/name
    need(root.is_absolute() and root.resolve()==root and p.resolve()==p and p.is_file())
    b=p.read_bytes();need(len(b)<500000 and gitblob(b)==PINS[name]);return b
def select(root,name,names,ns):
    tree=ast.parse(read_source(root,name),filename=name)
    out=[];seen=set()
    for node in tree.body:
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):key=node.name
        elif isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name):key=node.targets[0].id
        else:continue
        if key in names:
            need(key not in seen);seen.add(key)
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):node.decorator_list=[]
            out.append(node)
    need(seen==set(names))
    exec(compile(ast.Module(body=out,type_ignores=[]),name,"exec"),ns)
def globals_missing(fn,ns):
    missing=set()
    def visit(code):
        for i in dis.get_instructions(code):
            if i.opname in ("LOAD_GLOBAL","LOAD_NAME") and i.argval not in ns and not hasattr(builtins,i.argval):missing.add(i.argval)
        for c in code.co_consts:
            if isinstance(c,types.CodeType):visit(c)
    visit(fn.__code__);return missing
class ExactLegacy:
    def __init__(self,root):
        self.root=Path(root)
        ns=dict(__name__="legacy_sales_exact",web=web,json=json,hashlib=hashlib,math=math,re=re,logging=logging,logger=logging.getLogger("sales_full_read"),datetime=datetime,date=date,timedelta=timedelta,ZoneInfo=ZoneInfo,
          Decimal=Decimal,InvalidOperation=InvalidOperation,Fraction=Fraction,monthrange=monthrange,UndefinedTableError=UndefinedTableError,LockNotAvailableError=LockNotAvailableError,DeadlockDetectedError=DeadlockDetectedError,QueryCanceledError=QueryCanceledError,db=Facade(),
          _parse_sales_plan_amount=denied,_sales_month_plan=denied)
        select(root,"utils/sales_restaurant_status.py",["CLOSED","active_sql"],ns)
        select(root,"utils/sales_check_values.py",["MAX_CHECK_COUNT","_validated_count","PAYMENT_CHECKS","IIKO_PAYMENT_CHECKS","IIKO_HOUR_CHECKS","ALL_CHECKS","_valid_count","reconcile_stored_channel_groups"],ns)
        select(root,"utils/sales_executive_compact.py",["executive_compact_sql","executive_compact_rows"],ns)
        select(root,"utils/sales_hourly_plan.py",["reference_dates","hourly_goals","goal_through"],ns)
        select(root,"utils/sales_directory.py",["is_sales_office","scope_query","filter_scope","parse_directory","directory_response"],ns)
        select(root,"utils/iiko_sales_worker.py",["ACTIVE_CARD_RESTAURANTS","CLOCK"],ns)
        select(root,"utils/sales_product_rating.py",["CATEGORIES"],ns)
        facts=dict(ns);select(root,"utils/iiko_rating_worker.py",["LOOKBACK","KEYS","object_value","configuration","fingerprint"],facts)
        board=dict(ns,facts=types.SimpleNamespace(**facts));select(root,"routes/sales_rating_board.py",["_reply","parse","summarize","board"],board)
        ns["sales_rating_board"]=types.SimpleNamespace(board=board["board"])
        # Exact old source except this column is already redacted in the
        # minimized security-barrier projection; no guest names/login view.
        ns["_SALES_EMPLOYEE_NAME"]="sr.employee_name AS employee_name"
        async def scoped(request,conn=None,*,active_only=False,period=None,user=None,portal_read=False):
            # Never the legacy network-TU override. Every operation receives
            # explicit keys from current native authority; closed points only
            # on a proven historical range with actual rows.
            span=period or request.period
            historical=span is not None and span[1]<datetime.now(MSK).date()
            allowed=request.scope.historical if historical else request.scope.active
            query,args=ns["scope_query"](active_only=not historical,period=span if historical else None,today=datetime.now(MSK).date())
            if conn is None:
                async with request.app.acquire() as c:rows=await c.fetch(query,*args)
            else:rows=await conn.fetch(query,*args)
            return ns["filter_scope"](rows,allowed)
        ns["_sales_restaurant_scope"]=scoped
        funcs=["DEFAULT_ORDER_TYPES","_SALES_ACTUAL_RECORD","_SALES_CHANNEL_TYPES","_SALES_ORDER_TYPES","_SALES_CHANNEL_KEYS","_to_date","_where","_order_type_mapping","_plan_hall_methods","_incomplete_iiko_points","_channel_receipt_coverage","_executive_restaurant_metrics","_sales_hourly_pace","_sales_period_metrics","_sales_completed_hour_condition","_portal_home_sales_totals","sales_dashboard_data","sales_plans_data","sales_hourly_comparison","sales_hourly_average","sales_restaurant_turnover","sales_order_type_report","sales_products","sales_records","_rec_to_json","sales_restaurants","sales_order_type_settings","sales_rating"]
        select(root,"routes/sales.py",funcs,ns)
        errors={n:sorted(globals_missing(ns[n],ns)) for n in funcs if isinstance(ns[n],types.FunctionType) and globals_missing(ns[n],ns)}
        errors.update({"rating."+n:sorted(globals_missing(board[n],board)) for n in ("parse","summarize","board") if globals_missing(board[n],board)})
        if errors:raise RuntimeError("HOLD unresolved exact reader globals: "+str(errors))
        # PostgreSQL numeric quantity is Decimal; preserve exact old field
        # semantics while serializing numeric JSON (legacy accepted float/int).
        exact_record=ns["_rec_to_json"]
        def record_json(row):
            result=exact_record(row);q=result["quantity"]
            if isinstance(q,Decimal):
                need(q.is_finite());result["quantity"]=int(q) if q==int(q) else float(q)
                need(not isinstance(result["quantity"],float) or math.isfinite(result["quantity"]))
            return result
        ns["_rec_to_json"]=record_json
        self.ns=ns
    async def invoke(self,op,request):
        n=self.ns;body=request.body;u=request.scope.principal
        if op=="me":return response({"success":True,"full_name":u.get("full_name") or "","layout_scope":str(u["user_id"]),"can_check_iiko":False,"can_preview_iiko":False,"iiko_restaurant_keys":[],"can_enter_sales_turnover":False})
        if op=="dashboard":return await n["sales_dashboard_data"](request,body)
        if op=="mobile-overview":return await n["sales_dashboard_data"](request,body,portal_user=u)
        if op in ("plans","mobile-plans"):return await n["sales_plans_data"](request,body,portal_user=u)
        if op=="mobile-restaurants":
            keys=await n["_sales_restaurant_scope"](request,active_only=True)
            async with request.app.acquire() as c:rows=await c.fetch("SELECT key,name FROM restaurants WHERE key=ANY($1::text[]) ORDER BY name,key",keys)
            return response({"restaurants":[dict(r) for r in rows]})
        table={"restaurants":"sales_restaurants","restaurant-turnover":"sales_restaurant_turnover","order-type-report":"sales_order_type_report","hourly-average":"sales_hourly_average","hourly-comparison":"sales_hourly_comparison","products":"sales_products","records":"sales_records","order-type-settings":"sales_order_type_settings","rating":"sales_rating","mobile-rating":"sales_rating"}
        return await n[table[op]](request)
VERIFY="""SELECT current_user,session_user,current_database(),current_setting('transaction_read_only'),inet_server_addr() IS NULL,
 NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit),
 NOT EXISTS(SELECT FROM pg_auth_members WHERE member=r.oid),
 NOT has_database_privilege(current_database(),'CREATE,TEMP'),
 NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND has_schema_privilege(n.oid,'CREATE')),
 current_setting('server_version_num'),current_setting('port'),(SELECT oid::bigint FROM pg_database WHERE datname=current_database()),rolcanlogin AND rolconnlimit=2,
 NOT EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND f.prosecdef AND has_schema_privilege(n.oid,'USAGE') AND has_function_privilege(f.oid,'EXECUTE')),
 NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(c.oid,'USAGE,SELECT,UPDATE') ELSE false END)
 FROM pg_roles r WHERE rolname=current_user"""
ACL="""SELECT n.nspname,c.relname,has_table_privilege(c.oid,'SELECT'),has_any_column_privilege(c.oid,'SELECT'),
 has_table_privilege(c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(c.oid,'INSERT,UPDATE,REFERENCES')
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND c.relkind IN ('r','p','v','m','f')"""
def decorate_current(data,rows,source,main_current):
    d=data.get("data") if isinstance(data.get("data"),dict) else data
    overview=d.get("overview")
    if type(overview)is dict and main_current:
        for k in ("total_cost","total_profit","total_items_sold","avg_margin"):overview[k]=None
        for row in d.get("daily_trend",[]):
            if row.get("date") in source.dates:
                for k in ("cost","profit","items"):row[k]=None
        for row in d.get("by_restaurant",[]):row["profit"]=None
    live=d.get("live_today") or (overview.get("live_today") if type(overview)is dict else None)
    if type(live)is dict:
        live["loaded_at"]=source.completed.astimezone(MSK).strftime("%H:%M")
        live["source_completion_receipt_time"]=source.completed.isoformat()
        cutoff=datetime.now(MSK).hour
        closed=[r for r in rows if r["sale_date"]==live.get("date") and r["extra_data"]["opening_hour"]<cutoff]
        if "closed_revision" in live:live["closed_revision"]=current_sha(enc([live["closed_revision"],closed]))
class Reader:
    def __init__(self,source_root,factory,boundary,db_oid=5,view_digest=None,current_store=None):
        need(callable(factory) and isinstance(boundary,Boundary) and type(db_oid)is int and db_oid>0 and (view_digest is None or pin(view_digest)) and (current_store is None or type(current_store)is CurrentStore))
        self.legacy=ExactLegacy(source_root);self.factory=factory;self.boundary=boundary;self.db_oid=db_oid;self.view_digest=view_digest;self.current_store=current_store;self.limit=asyncio.Semaphore(2)
    async def verify(self,raw_conn):
        await raw_conn.execute("SET LOCAL search_path=pg_catalog,sales_full_read")
        await raw_conn.execute("SET LOCAL statement_timeout='5s'")
        await raw_conn.execute("SET LOCAL lock_timeout='1500ms'")
        r=await raw_conn.fetchrow(VERIFY)
        need(tuple(r)==(ROLE,ROLE,"postgres","on",True,True,True,True,True,"170012","55432",self.db_oid,True,True,True))
        visible=set()
        for schema,name,table,col,writes in await raw_conn.fetch(ACL):
            need(not writes)
            if table or col:
                need(schema==SCHEMA and name in VIEW_NAMES and table);visible.add(name)
        need(visible==VIEW_NAMES)
        if self.view_digest is not None:
            await raw_conn.execute("SET LOCAL search_path=pg_catalog,public")
            actual=await raw_conn.fetchval("""SELECT encode(sha256(convert_to(jsonb_agg(jsonb_build_array(c.relname,pg_get_viewdef(c.oid,false),c.reloptions) ORDER BY c.relname)::text,'UTF8')),'hex') FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sales_full_read' AND c.relkind='v'""")
            need(actual==self.view_digest)
            await raw_conn.execute("SET LOCAL search_path=pg_catalog,sales_full_read")
    async def verify_startup(self):
        async with self.factory() as raw_conn:
            async with raw_conn.transaction(isolation="repeatable_read",readonly=True):
                await self.verify(raw_conn)
    async def read(self,op,body,scope):
        need(isinstance(scope,Scope))
        snap=None;current=None
        if self.current_store is not None:
            try:snap,current=self.current_store.load()
            except Exception:pass
        try:body,period,current_used,current_dates=validate(op,body,scope,self.boundary,current)
        except InputError as e:return response({"error":e.reason,"source":self.boundary.meta()},e.status)
        if op=="me":return await self.legacy.invoke(op,Request(body,scope,period,None))
        try:await asyncio.wait_for(self.limit.acquire(),timeout=2)
        except asyncio.TimeoutError:return response({"error":"SALES_READER_BUSY"},503)
        try:
            async with self.factory() as raw_conn:
                async with raw_conn.transaction(isolation="repeatable_read",readonly=True):
                    await self.verify(raw_conn)
                    await raw_conn.fetchval("SELECT set_config('wokker_sales_read.keys',$1,true)",json.dumps(scope.historical,ensure_ascii=False))
                    await raw_conn.fetchval("SELECT set_config('wokker_sales_read.cutoff',$1,true)",self.boundary.certified_through.isoformat())
                    rows=[];mapping=None
                    if current_used:
                        rows=current.rows(current_keys(body,scope),self.boundary.certified_through,current_dates)
                        # Canonical point keys are independently authorized by native live roster.
                        # Provider identities remain pinned by core policy; never infer display labels.
                        integration_rows=await raw_conn.fetch("SELECT restaurant_key,iiko_name FROM restaurant_integrations WHERE restaurant_key=ANY($1::text[])",list(current_keys(body,scope)))
                        expected_names={k:current.names[k] for k in current_keys(body,scope)}
                        if len(integration_rows)!=len(expected_names) or {x["restaurant_key"]:x["iiko_name"] for x in integration_rows}!=expected_names:
                            return response({"error":"CURRENT_POINT_INTEGRATION_MAPPING_HELD","source":self.boundary.meta()},503)
                        mapping=await self.legacy.ns["_order_type_mapping"](SafeConnection(raw_conn))
                        labels={x["payment_method"] for x in rows}
                        if not (type(mapping)is dict and all(k in mapping and mapping[k] in self.legacy.ns["_SALES_ORDER_TYPES"] for k in labels)):
                            return response({"error":"CURRENT_CHANNEL_MAPPING_HELD","source":self.boundary.meta()},503)
                        await raw_conn.fetchval("SELECT set_config('wokker_sales_read.core_rows',$1,true)",enc(rows).decode())
                    req=Request(body,scope,period,SafeConnection(raw_conn,current_used))
                    result=await self.legacy.invoke(op,req)
            if result.status!=200:return result
            data=strict_json(result.body)
            # Never advertise writes; legacy source computed these before
            # the separately isolated read-only release.
            if op=="dashboard":
                for i in data.get("data",{}).get("imports",[]):i["can_delete"]=False
            if op=="order-type-settings":data["data"]["can_edit"]=False
            data["source"]=self.boundary.meta()
            if current_used:
                if not self.current_store.same(snap):return response({"error":"CURRENT_CORE_GENERATION_CHANGED"},503)
                try:validate(op,body,scope,self.boundary,current)
                except InputError:return response({"error":"CURRENT_OR_UNCERTIFIED_METRICS_HELD"},503)
                data["current_source"]=current.meta(current_keys(body,scope),current_dates);data["current_source"]["channel_mapping_qualified_for_selected_scope"]=True
                data["current_source"]["channel_mapping_sha256"]=current_sha(enc(mapping))
                decorate_current(data,rows,current,period is not None and period[1]>self.boundary.certified_through)
            return response(data)
        except (RuntimeError,ValueError,TypeError,KeyError,PostgresError,asyncio.TimeoutError) as e:
            logging.getLogger("sales_full_read").warning("SALES_READ_HOLD %s %s",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)))
            return response({"error":"SALES_READ_HOLD","source":self.boundary.meta()},503)
        finally:self.limit.release()
