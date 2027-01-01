"""Actual PostgreSQL split-function roles + real registered native HTTP auth."""
import asyncio
import json
from html import unescape
import re
from contextlib import closing
import os
from pathlib import Path
import tempfile
import secrets
import sys
ROOT=Path(__file__).resolve().parents[2]
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted"
socket=os.environ["WOKKER_FIXTURE_SOCKET"]
assert socket.startswith("/tmp/wokker-employee-fixture.") and Path(socket).is_dir()
# No production config/credentials, no legacy DB route.
os.environ.update(DATABASE_URL="postgresql://nobody@/fixture-no-legacy?host=/nonexistent-socket",
 ADMIN_PASSWORD="fixture-sentinel-unused",PYTHON_DOTENV_DISABLED="1",ENV="development",
 RUN_MIGRATIONS="false",WOKKER_PORTAL_SESSION_SECRET=secrets.token_hex(32),WOKKER_PORTAL_PILOT="1",WOKKER_PORTAL_PRIMARY="1",
 WOKKER_NATIVE_EMPLOYEE_PILOT="1",WOKKER_NATIVE_OWNER_PILOT="0",
 WOKKER_DESKTOP_VITRINE_ENABLED="1",WOKKER_DESKTOP_VITRINE_END_UTC="2027-01-14T21:00:00Z",
 WOKKER_MOBILE_VITRINE_ENABLED="1",WOKKER_MOBILE_VITRINE_END_UTC="2027-01-14T21:00:00Z",
 WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN="0",WOKKER_EMPLOYEE_AUTH_POOL_ENABLED="0",WOKKER_EMPLOYEE_AUTH_DIRECT_ENABLED="0",
 WOKKER_EMPLOYEE_FIRST_LOGIN="0",WOKKER_EMPLOYEE_DELEGATED_RESETS="0",WOKKER_EMPLOYEE_BROWSER_CHALLENGE="0")
sys.path.insert(0,str(ROOT))
import dotenv
dotenv.load_dotenv=lambda *a,**k:False
import db
def no_legacy(*a,**k):raise AssertionError("Unexpected legacy DB")
db.get_conn=db.get_pool=db.init_pool=db.init_async_pool=no_legacy
from utils.security import hash_password
from utils import employee_first_login
from utils.native_employee_pilot import NativeEmployeePilot
from routes import portal_session as central
import psycopg2
import aiohttp
from aiohttp import web

A,L,S="fixture_admin","fixture_employee_login","fixture_employee_session"
def conn(role):
    return psycopg2.connect(host=socket,port=55432,user=role,dbname="postgres",connect_timeout=3,
                           options="-c search_path=pg_catalog -c statement_timeout=5000")
def sql(statement,params=()):
    with closing(conn(A)) as c,c,c.cursor() as q:
        q.execute(statement,params)
        return q.fetchone() if q.description else None
assert sql("SELECT current_user,current_setting('server_version_num'),inet_server_addr()")==(A,"170012",None)
password="fixture-"+secrets.token_hex(16)
verifier=hash_password(password)
for uid,name,pos,is_super,is_admin,fired,blocked,perms,point,additional,office in [
 (99,"own99","Owner",True,True,False,False,'{}',"office",[],True),
 (98,"mgr98","Территориальный управляющий",False,True,False,False,'{"sales_access":true}',"point-a",["point-b"],False),
 (97,"emp97","Сотрудник",False,False,False,False,'{}',"point-c",[],False),
 (96,"blk96","Employee",False,False,False,True,'{}',"point-a",[],False),
 (95,"fir95","Employee",False,False,True,False,'{}',"point-a",[],False),
 (94,"gst94","тайный гость",False,False,False,False,'{}',"point-a",[],False),
 (93,"unk93","Employee",False,False,None,False,'{}',"point-a",[],False),
 (92,"pen92","Employee",False,False,False,False,'{}',"point-a",[],False)]:
    sql("INSERT INTO public.users VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,'unused-fixture')",
        (uid,name,"Fixture",pos,is_admin,is_super,fired,blocked,perms,point,additional,office,
         employee_first_login.PENDING_PASSWORD if uid==92 else verifier))
def deny(role,statement):
    with closing(conn(role)) as c:
        try:
            with c,c.cursor() as q:q.execute(statement)
        except psycopg2.Error as e:assert e.pgcode=="42501"
        else:raise AssertionError("Unexpected role ACL")
for role in (L,S):
    for query in ("SELECT * FROM public.users","SELECT * FROM public.web_sessions","SELECT * FROM public.business_fixture",
                  "SELECT * FROM central_employee.web_sessions","CREATE TEMP TABLE illegal(i int)",
                  "CREATE TABLE central_employee.illegal(i int)","SELECT central_employee.revoke_changed_staff()"):
        # Trigger functions cannot be called directly; lack of EXECUTE should deny.
        deny(role,query)
deny(L,"SELECT * FROM central_employee.resolve_session(repeat('a',64))")
deny(S,"SELECT * FROM central_employee.login_lookup('own99')")
deny(S,"SELECT central_employee.rotate_session(99,'fake',NULL,repeat('a',64))")
deny(L,"SELECT central_employee.logout_session(repeat('a',64))")
backend=NativeEmployeePilot(lambda:conn(L),lambda:conn(S))
assert backend.allowed()
assert backend.login_user("mgr98")["user_id"]==98
assert backend.login_user("blk96") is None
from datetime import datetime,timedelta,timezone
import time
from copy import deepcopy
from types import SimpleNamespace
sys.path.insert(0,str(ROOT/"deploy"/"closed_portal_owner_off"))
import private_employee_launcher as launch
import public_employee_android_guard as guard
from android_existing_native_mount import AndroidSession,AndroidMount,LOGIN,WORKSPACE,LOGOUT,OVERVIEW,RESTAURANTS,PLANS,RATING
from employee_sales_scope import EmployeeSalesScope
from sales_private_mount import MSK
from utils import wokker_native_token as native
from utils.security import _reset_rate_limit
from android_existing_native_mount import stage,trace,failure_kind
from contextlib import redirect_stdout
from io import StringIO
class SyntheticRequest(dict):path=LOGIN
q=SyntheticRequest();out=StringIO()
with redirect_stdout(out):
    stage(q,"rotate");trace(q,503,failure_kind(RuntimeError("PRIVATE_SENTINEL_NOT_LOGGED")))
assert out.getvalue()=="EXISTING_ANDROID_AUTH_TRACE LOGIN rotate 503 RUNTIME_GUARD\n"
secret=bytes.fromhex(os.environ["WOKKER_PORTAL_SESSION_SECRET"])
now=datetime.now(timezone.utc);today=now.astimezone(MSK).date();yesterday=today-timedelta(days=1)
names={"point-a":"Fixture A","point-b":"Fixture B","point-c":"Fixture C"}
doc={"names":names,"observed_at":now.isoformat(),"projection_sha256":"a"*64,"days":[
     {"day":str(day),"points":[dict(key=k,coverage="UNKNOWN_NO_ROWS" if k=="point-c" and day==today else "PRESENT",
       turnover=None if k=="point-c" and day==today else "123.45") for k in names]} for day in (yesterday,today)]}
rows=[dict(key=k,name=n,active=True,territory_manager_id=98 if k=="point-a" else 101) for k,n in names.items()]
async def directory():return deepcopy(rows)
sales=SimpleNamespace(preview=SimpleNamespace(read=lambda:deepcopy(doc)),scope=EmployeeSalesScope(directory))
async def exercise_android():
    app=launch.build(backend)
    AndroidMount(AndroidSession(backend,lambda:conn(L),secret),sales).mount(app)
    app.middlewares.insert(0,guard.middleware(os.getuid(),global_max=20))
    runner=web.AppRunner(app,access_log=None)
    await runner.setup()
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/"employee.sock";await web.UnixSite(runner,str(path)).start()
        host={"Host":central.PORTAL_HOST,guard.HEADER:"127.0.0.1"}
        async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=str(path)),cookie_jar=aiohttp.DummyCookieJar()) as client:
            base="http://"+central.PORTAL_HOST
            async def req(method,path,h=None,data=None):
                async with client.request(method,base+path,headers={**host,**(h or {})},json=data,allow_redirects=False) as r:
                    raw=await r.read()
                    try:body=json.loads(raw)
                    except Exception:body=None
                    return r.status,body,r.cookies
            async def login(name,pwd=password):
                return await req("POST",LOGIN,data={"login":name,"password":pwd})
            def token(result):
                assert result[0]==200 and result[1]["token_type"]=="Bearer" and result[1]["expires_in"]==43200 and not result[2]
                return result[1]["access_token"]
            def hdr(b):return {"Authorization":"Bearer "+b}
            assert (await req("GET",WORKSPACE))[0]==401
            for bad in ("blk96","fir95","gst94"):
                assert (await login(bad))[0]==401
            a=token(await login("own99"));h=hdr(a)
            assert native.session_key(a,secret,int(time.time())) is not None
            assert central._session_db_key(a,secret) is None
            assert sql("SELECT count(*) FROM central_employee.web_sessions WHERE token=%s",(a,))[0]==0
            assert sql("SELECT count(*) FROM central_employee.web_sessions WHERE token=%s",(native.session_key(a,secret,int(time.time())),))[0]==1
            r=await req("GET",WORKSPACE,h);assert r[0]==200 and r[1]["modules"]==["sales"]
            assert r[1]["home"]["directory"] is r[1]["home"]["news"] is False
            r=await req("GET",RESTAURANTS,h);assert r[0]==200 and {x["key"] for x in r[1]["restaurants"]}==set(names)
            data={"period":"1d","channel":"all","mobile_summary":True}
            r=await req("POST",OVERVIEW,h,data);assert r[0]==200 and r[1]["live_today"]["turnover"] is None and r[1]["turnover"] is None
            r=await req("POST",OVERVIEW,h,dict(data,restaurant_keys=["point-a"]));assert r[0]==200 and r[1]["live_today"]["turnover"]==123.45 and r[1]["metrics"]["checks"] is None
            r=await req("POST",OVERVIEW,h,dict(data,restaurant_keys=["point-a"],mobile_refresh=True));assert r[0]==200 and set(r[1])=={"live_today"}
            r=await req("POST",OVERVIEW,h,dict(data,period="yesterday"));assert r[0]==200 and r[1]["turnover"]==370.35
            r=await req("POST",OVERVIEW,h,dict(data,period="7d"));assert r[0]==200 and r[1]["turnover"] is None and r[1]["has_data"] is False
            assert (await req("POST",PLANS,h,{}))[0]==503 and (await req("POST",RATING,h,{}))[0]==503
            assert (await req("GET","/api/portal/session",h))[0]==400
            assert (await req("GET",WORKSPACE,{**h,"Cookie":"x=y"}))[0]==404
            assert (await req("GET",WORKSPACE,{**h,"Origin":central.PORTAL_ORIGIN}))[0]==404
            assert (await req("GET",WORKSPACE,{**h,"X-Wokker-Role":"admin"}))[0]==400
            assert (await req("GET",WORKSPACE+"?x=1",h))[0]==404
            assert (await req("GET",PREFIX_BAD(),h))[0]==400
            assert (await req("POST",LOGIN,h,{"login":"own99","password":password}))[0]==400
            web_login=await req("POST","/api/portal/mobile/login",{"Origin":central.PORTAL_ORIGIN},{"login":"own99","password":password})
            assert web_login[0]==200 and central.PORTAL_COOKIE_NAME in web_login[2]
            cookie=web_login[2][central.PORTAL_COOKIE_NAME].value
            assert (await req("GET","/api/portal/session",{"Cookie":central.PORTAL_COOKIE_NAME+"="+cookie}))[0]==200
            assert (await req("GET",WORKSPACE,{"Authorization":"Bearer "+cookie}))[0]==401
            b=token(await login("mgr98"));bh=hdr(b)
            r=await req("GET",RESTAURANTS,bh);assert r[0]==200 and [x["key"] for x in r[1]["restaurants"]]==["point-a"]
            assert (await req("POST",OVERVIEW,bh,dict(data,restaurant_keys=["point-b"])))[0]==403
            assert (await req("POST",OVERVIEW,bh,dict(data,restaurant_keys=["point-a"])))[0]==200
            sql("UPDATE public.users SET is_blocked=true WHERE user_id=98")
            assert (await req("GET",WORKSPACE,bh))[0]==401
            e=token(await login("emp97"));eh=hdr(e)
            r=await req("GET",WORKSPACE,eh);assert r[0]==200 and r[1]["modules"]==[]
            assert (await req("GET",RESTAURANTS,eh))[0]==403
            assert (await req("POST",LOGOUT,h,{}))[0]==200
            assert (await req("GET",WORKSPACE,h))[0]==401
            # Browser cookie remains independent after native logout.
            assert (await req("GET","/api/portal/session",{"Cookie":central.PORTAL_COOKIE_NAME+"="+cookie}))[0]==200
            assert native.session_key(a,secret,int(time.time())+43200) is None
            assert (await req("GET",WORKSPACE,{"Authorization":"Bearer invalid"}))[0]==401
            # Loopback-only test shim emulates Caddy's exact trusted transport
            # header handling. Real old v16 Java client uses actual native route
            # handler + disposable PG17 role, no provider or live credential.
            async def local_proxy(request):
                headers={**host}
                auth=request.headers.getall("Authorization",[])
                if auth:headers["Authorization"]=auth[0]
                body=await request.read()
                if body:headers["Content-Type"]="application/json"
                async with client.request(request.method,base+request.path,headers=headers,data=body or None,allow_redirects=False) as res:
                    return web.Response(status=res.status,body=await res.read(),headers={"Content-Type":res.headers["Content-Type"]})
            java_app=web.Application()
            java_app.router.add_post(LOGIN,local_proxy);java_app.router.add_get(WORKSPACE,local_proxy);java_app.router.add_post(LOGOUT,local_proxy)
            java_runner=web.AppRunner(java_app,access_log=None);await java_runner.setup()
            site=web.TCPSite(java_runner,"127.0.0.1",0);await site.start()
            port=site._server.sockets[0].getsockname()[1]
            try:
                classes=os.environ["WOKKER_V16_CLASSES"];assert classes.startswith("/tmp/wokker-android-v16.")
                proc=await asyncio.create_subprocess_exec("java","-cp",classes,"ru.wokker.nativepilot.ExistingNativeLoginFixture",str(port),
                    stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                out,err=await asyncio.wait_for(proc.communicate((password+"\n").encode()),30)
                assert proc.returncode==0 and out.strip()==b"OLD_V16_NATIVE_HTTP_TICKET_REAL_PG_UNIX_AUTH_OK"
                print(out.decode().strip())
            finally:await java_runner.cleanup()
        await runner.cleanup()
    print("EXISTING_ANDROID_NATIVE_PG17_HTTP_BEARER_COOKIE_SCOPE_MATRIX_OK",flush=True)
def PREFIX_BAD():return "/api/wokker/native/v1/control/registry"
asyncio.run(exercise_android())
