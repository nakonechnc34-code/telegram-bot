"""Actual HTTP over Unix + actual local fixture PG17.12 roles; no external source."""
from contextlib import closing
import asyncio
import importlib.util
import os
from pathlib import Path
import tempfile
import sys
import secrets

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("closed_portal_launcher",ROOT/"deploy/closed_portal_owner_off/launcher.py")
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
socket=os.environ["WOKKER_FIXTURE_SOCKET"]
assert socket.startswith("/tmp/wokker-portal-fixture.") and Path(socket).is_dir()
p.prepare(secrets.token_hex(32))
import aiohttp
from aiohttp import web
import psycopg2
from routes import portal_session as central
from utils.security import hash_password

L,S="wokker_native_pilot_login","wokker_native_pilot_session"
def admin():
    return psycopg2.connect(host=socket,port=55432,user="fixture_admin",dbname="postgres",connect_timeout=3)
def sql(statement,params=()):
    with closing(admin()) as c,c,c.cursor() as q:
        q.execute(statement,params)
        return q.fetchone() if q.description else None
assert sql("SELECT current_user,current_setting('server_version_num'),inet_server_addr()") == ("fixture_admin","170012",None)
sql("""
REVOKE TEMP ON DATABASE postgres FROM PUBLIC;
CREATE ROLE fixture_login_view NOLOGIN NOINHERIT;
CREATE ROLE fixture_session_view NOLOGIN NOINHERIT;
CREATE ROLE wokker_native_pilot_login LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE wokker_native_pilot_session LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE TABLE public.users(user_id bigint PRIMARY KEY, login text UNIQUE NOT NULL,position text,
  is_admin bool,is_super_admin bool,is_blocked bool,is_fired bool,permissions jsonb,
  restaurant_key text,additional_restaurant_keys text[],office_employee bool,password_hash text);
CREATE TABLE public.web_sessions(token text);
CREATE TABLE public.business_fixture(id int);
INSERT INTO public.web_sessions VALUES ('legacy-only');
CREATE SCHEMA central_pilot;
GRANT USAGE,CREATE ON SCHEMA central_pilot TO fixture_login_view,fixture_session_view;
GRANT USAGE ON SCHEMA public TO fixture_login_view,fixture_session_view;
GRANT SELECT(user_id,login,position,is_admin,is_super_admin,is_blocked,is_fired,password_hash),UPDATE(user_id)
  ON public.users TO fixture_login_view;
GRANT SELECT(user_id,login,position,is_admin,is_super_admin,is_blocked,is_fired,permissions,
  restaurant_key,additional_restaurant_keys,office_employee) ON public.users TO fixture_session_view;
SET ROLE fixture_login_view;
CREATE VIEW central_pilot.auth_owner WITH (security_barrier=true) AS
 SELECT user_id,login,password_hash,false AS lock_sentinel FROM public.users
 WHERE user_id=99 AND is_super_admin IS TRUE AND is_blocked IS FALSE AND is_fired IS FALSE AND lower(position)<>'тайный гость';
RESET ROLE;
SET ROLE fixture_session_view;
CREATE VIEW central_pilot.session_owner WITH (security_barrier=true) AS
 SELECT user_id,login,position,is_admin,is_super_admin,is_blocked,is_fired,permissions,restaurant_key,
 additional_restaurant_keys,office_employee FROM public.users
 WHERE user_id=99 AND is_super_admin IS TRUE AND is_blocked IS FALSE AND is_fired IS FALSE AND lower(position)<>'тайный гость';
RESET ROLE;
REVOKE CREATE ON SCHEMA central_pilot FROM fixture_login_view,fixture_session_view;
GRANT USAGE ON SCHEMA central_pilot TO wokker_native_pilot_login,wokker_native_pilot_session;
CREATE TABLE central_pilot.web_sessions(token text PRIMARY KEY CHECK(token ~ '^[0-9a-f]{64}$'),
  user_id bigint NOT NULL CHECK(user_id=99),last_used_at timestamptz NOT NULL);
GRANT SELECT(user_id,login,password_hash),UPDATE(lock_sentinel) ON central_pilot.auth_owner TO wokker_native_pilot_login;
GRANT SELECT(token),INSERT(token,user_id,last_used_at),DELETE ON central_pilot.web_sessions TO wokker_native_pilot_login;
GRANT SELECT ON central_pilot.web_sessions,central_pilot.session_owner TO wokker_native_pilot_session;
GRANT UPDATE(last_used_at),DELETE ON central_pilot.web_sessions TO wokker_native_pilot_session;
""")
password="fixture-"+secrets.token_hex(16)
for uid,name,pos,is_super,blocked,fired in [(99,"own99","Owner",True,False,False),(98,"oth98","Owner",True,False,False),
    (97,"emp97","Employee",False,False,False),(96,"blk96","Owner",True,True,False),(95,"fir95","Owner",True,False,True),
    (94,"gst94","тайный гость",True,False,False)]:
    sql("INSERT INTO public.users VALUES(%s,%s,%s,true,%s,%s,%s,'{}','fixture',ARRAY['fixture'],false,%s)",
        (uid,name,pos,is_super,blocked,fired,hash_password(password)))
lconn=p.checked_factory(L,socket,55432,"postgres")
sconn=p.checked_factory(S,socket,55432,"postgres")
runtime_spec=importlib.util.spec_from_file_location("private_runtime_review",ROOT/"deploy/closed_portal_owner_off/private_owner_runtime.py")
runtime=importlib.util.module_from_spec(runtime_spec);runtime_spec.loader.exec_module(runtime)
db_oid=sql("SELECT oid::bigint FROM pg_database WHERE datname=current_database()")[0]
# Exercise the exact production db_oid branch with the actual restricted roles.
# Neither role receives pg_read_all_settings; protected settings must stay denied.
for factory in (lconn,sconn):
    with closing(factory()) as c:
        try:
            with c,c.cursor() as q:q.execute("SELECT current_setting('port'),current_setting('listen_addresses'),current_setting('unix_socket_directories')")
        except psycopg2.errors.InsufficientPrivilege:pass
        else:raise AssertionError("Protected PG configuration unexpectedly readable")
runtime.verify_role_acl(lconn,L,99,db_oid)
runtime.verify_role_acl(sconn,S,99,db_oid)
try:
    runtime.verify_role_acl(lconn,L,99,db_oid+1)
except RuntimeError:pass
else:raise AssertionError("Wrong database OID accepted")
# Actual fixture role grant drift must prevent a launch even if the historical
# owner/session aggregate happens to be valid.
sql("GRANT SELECT ON public.business_fixture TO wokker_native_pilot_session")
try:
    runtime.verify_role_acl(sconn,S,99,db_oid)
except RuntimeError:
    pass
else:
    raise AssertionError("Unexpected broad runtime ACL")
sql("REVOKE SELECT ON public.business_fixture FROM wokker_native_pilot_session")
runtime.verify_role_acl(sconn,S,99,db_oid)
print("PRIVATE_RUNTIME_SPLIT_ROLE_ACL_PREFLIGHT_FIXTURE_OK")
def deny(factory,statement):
    with closing(factory()) as c:
        try:
            with c,c.cursor() as q:q.execute(statement)
        except psycopg2.Error as e:assert e.pgcode=="42501"
        else:raise AssertionError("Unexpected ACL")
for stmt in ("SELECT * FROM public.users","SELECT * FROM public.web_sessions","SELECT * FROM public.business_fixture",
             "SET ROLE fixture_login_view","CREATE TEMP TABLE illegal(i int)","UPDATE central_pilot.auth_owner SET password_hash=NULL"):
    deny(lconn,stmt)
for stmt in ("SELECT * FROM public.users","SELECT * FROM central_pilot.auth_owner","INSERT INTO central_pilot.web_sessions VALUES(repeat('a',64),99,now())",
             "UPDATE central_pilot.web_sessions SET user_id=98","CREATE TABLE central_pilot.illegal(i int)"):
    deny(sconn,stmt)

async def exercise():
    app=p.build_app(p.owner_backend(lconn,sconn,99))
    assert "app" not in sys.modules and not app.cleanup_ctx
    runner=web.AppRunner(app,access_log=None)
    await runner.setup()
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/"http.sock"
        await web.UnixSite(runner,str(path)).start()
        host={"Host":p.HOST,"Origin":p.ORIGIN}
        async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=str(path)),cookie_jar=aiohttp.DummyCookieJar()) as client:
            base="http://"+p.HOST
            async def req(method,path,headers=None,data=None):
                async with client.request(method,base+path,headers={**host,**(headers or {})},
                   json=data,allow_redirects=False) as r:
                    return r.status, await r.read(),r.cookies
            status,html,_=await req("GET","/")
            assert status==200 and b"portal-pilot.js" in html
            assert (await req("GET","/portal-pilot.js?v=13-project-visible-grants"))[0]==200
            assert (await req("GET","/api/portal/workspace"))[0]==401
            for other in ("oth98","emp97","blk96"):
                assert (await req("POST","/api/portal/login",data={"login":other,"password":password}))[0]==401
            status,_,cookies=await req("POST","/api/portal/login",data={"login":"own99","password":password})
            assert status==200
            cookie=cookies[central.PORTAL_COOKIE_NAME]
            assert cookie["secure"] and cookie["httponly"] and cookie["samesite"]=="Lax"
            h={"Cookie":central.PORTAL_COOKIE_NAME+"="+cookie.value}
            assert (await req("GET","/api/portal/session",h))[0]==200
            import json
            status,body,_=await req("GET","/api/portal/workspace",h)
            assert status==200,body
            body=json.loads(body);assert body["connected_modules"]=={} and body["held_modules"]
            for method,path in [("GET","/admin"),("GET","/sales"),("GET","/sw.js"),("POST","/api/portal/mobile/login"),
                 ("POST","/api/portal/orders/submit"),("GET","/api/portal/workdesk/events"),("POST","/api/portal/control/registry"),
                 ("GET","/api/portal/workspace?anything=1"),("HEAD","/api/portal/workspace")]:
                assert (await req(method,path,h))[0]==404,(method,path)
            for extra in ({"X-Wokker-Portal":"admin"},{"Authorization":"Bearer old"},{"X-Forwarded-For":"127.0.0.1"},
                          {"Host":"wrong.invalid"}):
                assert (await req("GET","/api/portal/workspace",{**h,**extra}))[0]==404
            assert (await req("POST","/api/portal/logout",{**h,"Origin":"https://wrong.invalid"}))[0]==403
            assert sql("SELECT count(*) FROM central_pilot.web_sessions")== (1,)
            assert (await req("POST","/api/portal/logout",h))[0]==200
            assert sql("SELECT count(*) FROM central_pilot.web_sessions")== (0,)
            assert (await req("GET","/api/portal/session",h))[0]==401
            status,_,cookies=await req("POST","/api/portal/login",data={"login":"own99","password":password})
            assert status==200
            h={"Cookie":central.PORTAL_COOKIE_NAME+"="+cookies[central.PORTAL_COOKIE_NAME].value}
            sql("UPDATE public.users SET is_super_admin=false WHERE user_id=99")
            assert (await req("GET","/api/portal/session",h))[0]==401
            assert (await req("GET","/api/portal/workspace",h))[0]==401
            assert sql("SELECT count(*) FROM public.web_sessions")== (1,)
    await runner.cleanup()
asyncio.run(exercise())
print("CLOSED_ACTUAL_DESKTOP_PORTAL_NATIVE_SPLIT_ROLE_UNIX_NEGATIVES_OK")

# Synthetic staff only; reset fixture state after the preceding role-revocation
# scenario, then exercise the complete production dispatcher with real auth DB.
sql("UPDATE public.users SET is_super_admin=true WHERE user_id=99")
sql("DELETE FROM central_pilot.web_sessions")
async def exercise_sales():
    from datetime import datetime,timedelta,timezone
    import json
    from sales_private_mount import BoundPreview,OwnerSalesMount
    observed=datetime.now(timezone.utc)-timedelta(seconds=1)
    today=observed.date()
    doc={"observed_at":observed.isoformat(),"names":{"fixture":"Synthetic fixture"},"days":[
        {"day":(today-timedelta(days=1)).isoformat(),"points":[{"key":"fixture","coverage":"UNKNOWN_NO_ROWS","turnover":None}]},
        {"day":today.isoformat(),"points":[{"key":"fixture","coverage":"PRESENT","turnover":"12.34"}]}]}
    preview=object.__new__(BoundPreview);preview.read=lambda:doc
    app=p.build_app(p.owner_backend(lconn,sconn,99),sales_mount=OwnerSalesMount(preview,99))
    for path in ("/sales","/sales/mobile","/api/portal/closed/sales/revenue-preview"):
        matches=[r for r in app.router.routes() if r.method=="GET" and r.resource.canonical==path]
        assert len(matches)==1,(path,len(matches))
    assert not any(r.resource.canonical=="/api/portal/sales/restaurants" for r in app.router.routes())
    runner=web.AppRunner(app,access_log=None);await runner.setup()
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/"http.sock";await web.UnixSite(runner,str(path)).start()
        host={"Host":p.HOST,"Origin":p.ORIGIN}
        async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=str(path)),cookie_jar=aiohttp.DummyCookieJar()) as client:
            base="http://"+p.HOST
            async def req(method,path,h=None,**kwargs):
                async with client.request(method,base+path,headers={**host,**(h or {})},allow_redirects=False,**kwargs) as r:
                    return r.status,await r.read(),r.headers,r.cookies
            for path in ("/api/portal/session","/sales","/sales/mobile","/api/portal/closed/sales/revenue-preview"):
                status,_,headers,_=await req("GET",path)
                assert status==401 and "Set-Cookie" not in headers,(path,status)
            status,_,_,cookies=await req("POST","/api/portal/login",json={"login":"own99","password":password})
            assert status==200
            h={"Cookie":central.PORTAL_COOKIE_NAME+"="+cookies[central.PORTAL_COOKIE_NAME].value}
            status,body,_,_=await req("GET","/api/portal/workspace",h)
            assert status==200 and json.loads(body)["connected_modules"]=={"sales":"/sales"}
            status,_,headers,_=await req("POST","/api/portal/launch",h,data={"destination":"/sales"})
            assert status==303 and headers["Location"]=="/sales/mobile"
            status,_,headers,_=await req("GET","/sales",h)
            assert status==303 and headers["Location"]=="/sales/mobile"
            status,body,_,_=await req("GET","/sales/mobile",h)
            assert status==200 and "Закрытая проверка".encode() in body and "Нет подтверждённых данных".encode() in body
            assert b"sales-mobile.js" not in body
            status,body,_,_=await req("GET","/api/portal/closed/sales/revenue-preview",h)
            assert status==200 and json.loads(body)["days"][0]["points"][0]["turnover"] is None
            assert (await req("POST","/api/portal/closed/sales/history",h,json={}))[0]==503
            assert (await req("GET","/api/portal/sales/restaurants",h))[0]==404
            assert (await req("POST","/api/portal/launch",h,data={"destination":"/admin"}))[0]==404
            assert (await req("POST","/api/portal/logout",h))[0]==200
            assert (await req("GET","/api/portal/session",h))[0]==401
            assert sql("SELECT count(*) FROM central_pilot.web_sessions")== (0,)
    await runner.cleanup()
asyncio.run(exercise_sales())
print("CLOSED_ACTUAL_SALES_EXCLUSIVE_DISPATCH_NATIVE_SESSION_OK")

# Exact public owner-only wrapper with kernel Unix peer and actual native auth.
import socket as _socket
import stat as _stat
from public_owner_runtime import build as public_build,acl as public_acl,ACL_XATTR
import public_proxy_guard_off as public_guard
with tempfile.TemporaryDirectory() as d:
    directory=Path(d);directory.chmod(0o700)
    path=directory/"acl.sock"
    sock=_socket.socket(_socket.AF_UNIX,_socket.SOCK_STREAM)
    try:
        sock.bind(str(path));path.chmod(0o600)
        os.setxattr(directory,ACL_XATTR,public_acl(19001,7,1),follow_symlinks=False)
        os.setxattr(path,ACL_XATTR,public_acl(19001,6,6),follow_symlinks=False)
        assert _stat.S_IMODE(directory.stat().st_mode)==0o710 and _stat.S_IMODE(path.stat().st_mode)==0o660
        assert os.getxattr(directory,ACL_XATTR)==public_acl(19001,7,1)
        assert os.getxattr(path,ACL_XATTR)==public_acl(19001,6,6)
    finally:sock.close()
async def exercise_public_owner():
    import json
    app=public_build(p,p.owner_backend(lconn,sconn,99),public_guard,os.getuid())
    runner=web.AppRunner(app,access_log=None);await runner.setup()
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/"public.sock";await web.UnixSite(runner,str(path)).start()
        host={"Host":p.HOST,"Origin":p.ORIGIN,"X-Wokker-Verified-Client-IP":"203.0.113.8"}
        async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=str(path)),cookie_jar=aiohttp.DummyCookieJar()) as client:
            base="http://"+p.HOST
            async def req(method,path,h=None,**kwargs):
                async with client.request(method,base+path,headers={**host,**(h or {})},allow_redirects=False,**kwargs) as r:
                    return r.status,await r.read(),r.headers,r.cookies
            status,body,headers,_=await req("GET","/")
            assert status==200 and b'form id="login"' in body and "Set-Cookie" not in headers
            assert (await req("GET","/api/portal/session"))[0]==401
            assert (await req("GET","/api/portal/workspace"))[0]==401
            assert (await req("GET","/sales"))[0]==404
            assert (await req("GET","/api/portal/session",{"X-Forwarded-For":"1.2.3.4"}))[0]==400
            status,_,_,cookies=await req("POST","/api/portal/login",json={"login":"own99","password":password})
            assert status==200
            h={"Cookie":central.PORTAL_COOKIE_NAME+"="+cookies[central.PORTAL_COOKIE_NAME].value}
            status,body,_,_=await req("GET","/api/portal/workspace",h)
            assert status==200 and json.loads(body)["connected_modules"]=={}
            assert (await req("GET","/sales",h))[0]==404
            assert (await req("GET","/api/portal/closed/sales/revenue-preview",h))[0]==404
            assert (await req("GET","/admin",h))[0]==404
            assert (await req("POST","/api/portal/logout",h))[0]==200
            assert (await req("GET","/api/portal/session",h))[0]==401
            assert sql("SELECT count(*) FROM central_pilot.web_sessions")== (0,)
    await runner.cleanup()
asyncio.run(exercise_public_owner())
print("PUBLIC_OWNER_UNIX_PROXY_NATIVE_LOGIN_NO_MODULES_ACL_FIXTURE_OK")
