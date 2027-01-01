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
async def exercise():
    sys.path.insert(0,str(ROOT/"deploy"/"closed_portal_owner_off"))
    import private_employee_launcher as launch
    import public_employee_durable_runtime as public_runtime
    import public_proxy_guard_off as guard
    public_runtime.verify_role(lambda:conn(L),public_runtime.LOGIN,sql("SELECT oid::bigint FROM pg_database WHERE datname=current_database()")[0])
    public_runtime.verify_role(lambda:conn(S),public_runtime.SESSION,sql("SELECT oid::bigint FROM pg_database WHERE datname=current_database()")[0])
    app=public_runtime.build(launch,backend,guard,os.getuid())
    runner=web.AppRunner(app,access_log=None)
    await runner.setup()
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/"employee.sock"
        await web.UnixSite(runner,str(path)).start()
        host={"Host":central.PORTAL_HOST,"Origin":central.PORTAL_ORIGIN,guard.HEADER:"127.0.0.1"}
        async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=str(path)),cookie_jar=aiohttp.DummyCookieJar()) as client:
            base="http://"+central.PORTAL_HOST
            async def req(method,path,h=None,data=None):
                async with client.request(method,base+path,headers={**host,**(h or {})},json=data,allow_redirects=False) as r:
                    return r.status,await r.read(),r.cookies
            async def login(name,pwd=password,mobile=False):
                return await req("POST","/api/portal/mobile/login" if mobile else "/api/portal/login",data={"login":name,"password":pwd})
            def token(result):
                assert result[0]==200
                cookie=result[2][central.PORTAL_COOKIE_NAME]
                assert cookie["secure"] and cookie["httponly"]
                return cookie.value
            def hdr(cookie):return {"Cookie":central.PORTAL_COOKIE_NAME+"="+cookie}
            assert (await req("GET","/api/portal/session"))[0]==401
            assert (await req("GET","/api/portal/workspace"))[0]==401
            assert (await req("GET","/api/portal/mobile/workspace"))[0]==401
            assert (await req("GET","/sales"))[0]==404
            assert (await req("GET","/",{"X-Forwarded-For":"127.0.0.1"}))[0]==400
            assert (await req("GET","/",{"User-Agent":"iPhone"}))[0]==303
            assert (await req("GET","/mobile",{"User-Agent":"iPhone"}))[0]==200
            for name,version in (("login-fir.png","b7605008057be923"),("home-fir.png","dc9765938eb84cd8"),("login-gifts.png","7a79c99a3cfcbade"),("home-gifts.png","0817353d6989bd62"),("tree.webp","6a7b52a35d922cd5")):
                assert (await req("GET","/portal-vitrine-v1/"+name+"?v="+version))[0]==200
                assert (await req("GET","/portal-vitrine-v1/"+name+"?v=wrong"))[0]==404
            for bad in ("blk96","fir95","gst94"):
                assert (await login(bad))[0]==401
            tu=token(await login("mgr98"))
            assert (await req("GET","/api/portal/session",hdr(tu)))[0]==200
            code,raw,_=await req("GET","/api/portal/workspace",hdr(tu))
            assert code==200 and json.loads(raw)["connected_modules"]=={} and json.loads(raw)["preview_modules"]==[]
            assert "sales" in json.loads(raw)["held_modules"] and all("/" not in name for name in json.loads(raw)["held_modules"])
            assert (await req("GET","/sales",hdr(tu)))[0]==404
            assert (await req("GET","/api/portal/desktop/personal-week/current",hdr(tu)))[0]==404
            projection=backend.session_user(central._session_db_key(tu,central._portal_secret()))
            assert projection["user_id"]==98 and projection["position"]=="Территориальный управляющий"
            assert projection["permissions"]=={"sales_access":True} and projection["restaurant_key"]=="point-a"
            assert projection["additional_restaurant_keys"]==["point-b"] and "password_hash" not in projection
            for bad in ("unk93","pen92"):
                assert (await login(bad))[0]==401
            assert (await login("emp97","wrong"))[0]==401
            employee=token(await login("emp97",mobile=True));assert employee.startswith("m.")
            assert (await req("GET","/api/portal/session",hdr(employee)))[0]==200
            code,raw,_=await req("GET","/api/portal/mobile/workspace",hdr(employee))
            assert code==200 and json.loads(raw)["connected_modules"]=={} and "sales" not in json.loads(raw)["held_modules"]
            code,raw,_=await req("GET","/mobile",hdr(employee))
            assert code==200
            boot=re.search(r'<meta name="wokker-mobile-boot" content="([^"]*)"',raw.decode()).group(1)
            assert json.loads(unescape(boot))["connected_modules"]=={} and "sales" not in json.loads(unescape(boot))["held_modules"]
            assert json.loads(unescape(boot))["kitchen_schedule_preview"] is False
            assert (await req("POST","/api/portal/logout",{**hdr(employee),"Origin":"https://wrong.invalid"}))[0]==403
            assert (await req("POST","/api/portal/logout",hdr(employee)))[0]==200
            assert (await req("GET","/api/portal/session",hdr(employee)))[0]==401
            sql("UPDATE public.users SET permissions='{}' WHERE user_id=98")
            assert (await req("GET","/api/portal/session",hdr(tu)))[0]==401
            tu=token(await login("mgr98"))
            projection=backend.session_user(central._session_db_key(tu,central._portal_secret()))
            assert projection["permissions"]=={}
            sql("INSERT INTO public.users VALUES(91,'MGR98','Fixture','Employee',false,false,true,true,'{}',NULL,ARRAY[]::text[],false,%s,'unused-fixture')",(verifier,))
            assert (await req("GET","/api/portal/session",hdr(tu)))[0]==401
            assert (await login("mgr98"))[0]==401
            sql("DELETE FROM public.users WHERE user_id=91")
            owner=token(await login("own99"))
            os.environ["WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN"]="1"
            assert (await req("GET","/api/portal/session",hdr(owner)))[0]==401
            assert (await login("own99"))[0]==503
            assert (await req("POST","/api/portal/logout",hdr(owner)))[0]==200
            assert sql("SELECT count(*) FROM central_employee.web_sessions")== (0,)
            assert sql("SELECT count(*) FROM public.web_sessions")== (1,)
            assert sql("SELECT password_hash=%s FROM public.users WHERE user_id=99",(verifier,))==(True,)
            os.environ["WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN"]="0"
    await runner.cleanup()
asyncio.run(exercise())
print("NATIVE_EXISTING_EMPLOYEE_FUNCTION_ONLY_ROLES_HTTP_REVOCATION_NEGATIVES_OK")
