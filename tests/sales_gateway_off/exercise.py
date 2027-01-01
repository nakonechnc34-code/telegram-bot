"""Synthetic only; exact native owner #1009 + original #1007 Sales entry."""
import asyncio
from contextlib import closing
from dataclasses import replace
from datetime import datetime,timezone
import importlib.util
import os
from pathlib import Path
import ssl
import sys
import psycopg2
import asyncpg

# Exact #1009 config requires a nonempty URL even at import. This is
# unreachable and synthetic, never used by native owner or directory.
if os.environ.get("WOKKER_CURRENT_SALES_CI")!="1":raise SystemExit("OFF")
os.environ.update(DATABASE_URL="postgresql://unused@127.0.0.1:1/unreachable",
                  ADMIN_PASSWORD="unused-fixture-only",RUN_MIGRATIONS="false")

spec=importlib.util.spec_from_file_location("prior_current_fixture","/lab/tests/current_sales_private/exercise.py")
prior=importlib.util.module_from_spec(spec);spec.loader.exec_module(prior)
from deploy.current_sales_private import contract as c
from deploy.sales_gateway_off import directory

AUTH=prior.AUTH
LOGIN="wokker_native_pilot_login"
SESSION="wokker_native_pilot_session"
KEY=prior.KEY
PG=prior.PG
need=prior.need


def native_seed():
    prior.fixture_seed()
    source=Path("/lab/native-stage-review.sql").read_text()
    def view(name,end):
        marker="CREATE VIEW central_pilot."+name+" WITH (security_barrier=true) AS"
        need(source.count(marker)==1)
        return source[source.index(marker):source.index(end,source.index(marker))]
    session=view("session_owner","\nGRANT SELECT(user_id,active)")
    auth=view("auth_owner","\nGRANT SELECT(user_id,login,password_hash)")
    with closing(prior.connect("postgres")) as conn,conn:
        with conn.cursor() as q:
            q.execute("CREATE ROLE wokker_native_pilot_auth_owner NOLOGIN NOINHERIT")
            q.execute("CREATE ROLE wokker_native_pilot_session_owner NOLOGIN NOINHERIT")
            q.execute("CREATE ROLE sales_gateway_directory_owner NOLOGIN NOINHERIT")
            q.execute("CREATE ROLE "+LOGIN+" LOGIN NOINHERIT PASSWORD %s",(prior.secret("native-login"),))
            q.execute("CREATE ROLE "+SESSION+" LOGIN NOINHERIT PASSWORD %s",(prior.secret("native-session"),))
            q.execute("CREATE ROLE "+directory.ROLE+" LOGIN NOINHERIT")
            q.execute("ALTER ROLE "+directory.ROLE+" SET default_transaction_read_only TO on")
            q.execute("GRANT CONNECT ON DATABASE "+AUTH+" TO "+LOGIN+","+SESSION+","+directory.ROLE)
            q.execute("ALTER ROLE pilot_auth NOLOGIN")
            q.execute("REVOKE CONNECT ON DATABASE "+AUTH+" FROM pilot_auth")
    with closing(prior.connect(AUTH)) as conn,conn:
        with conn.cursor() as q:
            q.execute("""CREATE TABLE public.users AS SELECT user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,
               permissions,password_hash,NULL::text AS restaurant_key,ARRAY[]::text[] AS additional_restaurant_keys,false AS office_employee
               FROM protected_registry.accounts;
              ALTER TABLE public.users ADD PRIMARY KEY(user_id);
              GRANT USAGE ON SCHEMA public TO wokker_native_pilot_auth_owner,wokker_native_pilot_session_owner;
              GRANT SELECT(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,password_hash),UPDATE(user_id)
                 ON public.users TO wokker_native_pilot_auth_owner;
              GRANT SELECT(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,permissions,restaurant_key,additional_restaurant_keys,office_employee)
                 ON public.users TO wokker_native_pilot_session_owner;
              CREATE SCHEMA central_pilot AUTHORIZATION wokker_native_pilot_session_owner;
              GRANT USAGE,CREATE ON SCHEMA central_pilot TO wokker_native_pilot_auth_owner;
              SET ROLE wokker_native_pilot_session_owner;
              CREATE TABLE central_pilot.owner_binding(user_id bigint PRIMARY KEY,active bool NOT NULL);
              INSERT INTO central_pilot.owner_binding VALUES(99,true);
              CREATE TABLE central_pilot.web_sessions(token text PRIMARY KEY,user_id bigint NOT NULL CHECK(user_id=99),last_used_at timestamptz NOT NULL);""")
            q.execute(session)
            q.execute("""GRANT SELECT(user_id,active) ON central_pilot.owner_binding TO wokker_native_pilot_auth_owner;
              GRANT USAGE ON SCHEMA central_pilot TO wokker_native_pilot_login,wokker_native_pilot_session;
              GRANT SELECT(token),INSERT(token,user_id,last_used_at),DELETE ON central_pilot.web_sessions TO wokker_native_pilot_login;
              GRANT SELECT ON central_pilot.session_owner,central_pilot.web_sessions TO wokker_native_pilot_session;
              GRANT UPDATE(last_used_at),DELETE ON central_pilot.web_sessions TO wokker_native_pilot_session;
              RESET ROLE; SET ROLE wokker_native_pilot_auth_owner;""")
            q.execute(auth)
            q.execute("""GRANT SELECT(user_id,login,password_hash),UPDATE(lock_sentinel) ON central_pilot.auth_owner TO wokker_native_pilot_login;
              RESET ROLE;
              REVOKE CREATE ON SCHEMA central_pilot FROM wokker_native_pilot_auth_owner;
              GRANT USAGE ON SCHEMA protected_registry TO sales_gateway_directory_owner;
              GRANT SELECT(key,name,force_status) ON protected_registry.directory TO sales_gateway_directory_owner;
              CREATE SCHEMA sales_gateway_directory AUTHORIZATION sales_gateway_directory_owner;
              SET ROLE sales_gateway_directory_owner;
              CREATE VIEW sales_gateway_directory.restaurants WITH(security_barrier=true) AS
                SELECT key,name,force_status FROM protected_registry.directory WHERE key='fixture-Ю1' COLLATE "C";
              GRANT USAGE ON SCHEMA sales_gateway_directory TO wokker_sales_gateway_directory_reader;
              GRANT SELECT ON sales_gateway_directory.restaurants TO wokker_sales_gateway_directory_reader;
              RESET ROLE;""")
    b=c.load_portal(*prior.bindings("portal.json"))
    meta=(Path(PG)/".s.PGSQL.5432").lstat()
    oid=prior.sql(AUTH,"SELECT oid::int8 FROM pg_database WHERE datname=current_database()")[0][0]
    v=prior.sql(AUTH,"SELECT pg_get_viewdef('sales_gateway_directory.restaurants'::regclass,true)")[0][0]
    prior.write("directory.json",dict(format=directory.FORMAT,company_binding_sha256=b.company,principal=b.principal,
          restaurant=b.key,portal_binding_sha256=b.sha,directory_evidence_sha256=c.digest(b"independent synthetic current directory fixture"),
          view_sha256=c.digest(v.encode()),expires_at=b.expires.isoformat(),database=AUTH,database_oid=oid,
          socket_dir=PG,port=5432,device=meta.st_dev,inode=meta.st_ino,owner_uid=meta.st_uid))
    rows=prior.sql(prior.DB,"""SELECT n.nspname,t.relname,x.collname FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
      JOIN pg_attribute a ON a.attrelid=t.oid JOIN pg_collation x ON x.oid=a.attcollation
      WHERE n.nspname IN ('wokker_iiko_kernel_lab','wokker_iiko_publish_lab') AND t.relkind='r'
      AND a.attname='restaurant' AND NOT a.attisdropped ORDER BY 1,2""")
    need(len(rows)==8 and all(x[2]=="C" for x in rows))
    need(prior.sql(prior.DB,"SELECT DISTINCT restaurant FROM wokker_iiko_publish_lab.receipt")==[(KEY,)])
    print("EXACT_1009_SPLIT_AUTH_AND_1002_CYRILLIC_PUBLISHER_SCHEMA_OK",flush=True)


def native_conn(role,key):
    return lambda:psycopg2.connect(host=PG,user=role,dbname=AUTH,password=prior.secret(key),connect_timeout=3)


async def server():
    from aiohttp import web
    from routes import portal_session,portal_sales
    from utils.native_owner_pilot import NativeOwnerPilot
    from deploy.central_entry_off import gate
    from deploy.current_sales_private import route
    from deploy.sales_gateway_off import gateway
    import db
    b=c.load_portal(*prior.bindings("portal.json"))
    d=directory.load(*prior.bindings("directory.json"),b)
    native=NativeOwnerPilot(native_conn(LOGIN,"native-login"),native_conn(SESSION,"native-session"))
    need(db.get_pool() is None and native.allowed())
    @web.middleware
    async def boundary(request,handler):
        status=gate.boundary(request)
        return web.Response(status=status,headers=gate.HEADERS) if status else await handler(request)
    app=web.Application(client_max_size=2048,middlewares=[boundary])
    portal_session.register_portal_session_routes(app,owner_pilot=native)
    # OFF call does nothing; actual-source class is intentionally unsupported.
    off=web.Application();gateway.mount(off);need(not list(off.router.routes()))
    try:directory.load(*prior.bindings("directory.json"),replace(b,kind=c.SOURCE_ACTUAL))
    except ValueError:pass
    else:raise ValueError("actual source relabel")
    actual=route.ipc
    async def delay(binding):
        data=await actual(binding)
        if Path("/tmp/race-arm").exists():
            Path("/tmp/race-ready").touch()
            async with asyncio.timeout(5):
                while not Path("/tmp/race-release").exists():await asyncio.sleep(.01)
        return data
    route.ipc=delay
    gateway.mount(app,b,directory.DirectoryScope(d))
    frontend=Path("/lab/frontend");portal_sales.register_sales(app,frontend)
    # The original shell assets are served same-origin; no second login.
    async def asset(request):
        name=request.path[1:]
        mime="text/css" if name.endswith(".css") else "application/javascript"
        return web.Response(body=(frontend/name).read_bytes(),content_type=mime,headers=gate.HEADERS)
    app.router.add_get("/portal-module.css",asset)
    app.router.add_get("/portal-module.js",asset)
    # A legacy #1007 mount without this directory/native link cannot satisfy
    # the explicit gateway verifier, even with its own current-only marker.
    link=app[gateway.LINK];del app[gateway.LINK]
    try:gateway.verify_private_routes(app)
    except ValueError:pass
    else:raise ValueError("unbound gateway accepted")
    app[gateway.LINK]=link
    gateway.verify_private_routes(app)
    need({r.resource.canonical for r in app.router.routes()}=={
        "/api/portal/mobile/login","/api/portal/login","/api/portal/session","/api/portal/logout",route.PATH,
        "/sales/mobile","/sales/mobile/manifest.webmanifest","/sales/mobile/app.js","/sales/mobile/app.css",
        "/sales/mobile/icon-192.png","/sales/mobile/icon-512.png","/portal-module.js","/portal-module.css"})
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain("/keys/tls.crt","/keys/tls.key")
    ctx.sni_callback=lambda sock,name,ctx:None if name==prior.HOST else ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
    runner=web.AppRunner(app,access_log=None)
    await runner.setup()
    try:
        site=web.UnixSite(runner,prior.SOCK,ssl_context=ctx);await site.start()
        print("SALES_NATIVE_GATEWAY_READY_SYNTHETIC",flush=True)
        await asyncio.Event().wait()
    finally:await runner.cleanup()


def page(expected,cookie=None,path="/sales/mobile"):
    ctx=ssl.create_default_context(cafile="/keys/tls.crt")
    conn=prior.Local(prior.HOST,context=ctx,timeout=10)
    try:
        conn.putrequest("GET",path,skip_host=True);conn.putheader("Host",prior.HOST)
        if cookie:conn.putheader("Cookie",prior.COOKIE+"="+cookie)
        conn.endheaders();res=conn.getresponse();data=res.read(262144)
        need(res.status==expected)
        if expected==200 and path=="/sales/mobile":
            need(b'data-sales-current-only="1"' in data and b'120.00' not in data and b'data-period="7d"' in data)
    finally:conn.close()


async def directory_acl():
    b=c.load_portal(*prior.bindings("portal.json"))
    d=directory.load(*prior.bindings("directory.json"),b)
    conn=await directory.open_directory(d)
    try:
        async with conn.transaction(isolation="repeatable_read",readonly=True):
            await directory.attest(conn,d)
        await conn.execute("SET default_transaction_read_only=off")
        for stmt in ("SELECT * FROM protected_registry.directory","SELECT password_hash FROM public.users",
                     "SELECT * FROM central_pilot.session_owner","UPDATE sales_gateway_directory.restaurants SET force_status='closed'",
                     "CREATE TEMP TABLE illegal(i int)","SET ROLE wokker_native_pilot_session"):
            try:await conn.execute(stmt)
            except asyncpg.InsufficientPrivilegeError:pass
            else:raise ValueError("directory ACL HOLD")
    finally:await conn.close()
    for role,key,queries in ((LOGIN,"native-login",("SELECT * FROM central_pilot.session_owner","SELECT * FROM sales_gateway_directory.restaurants")),
          (SESSION,"native-session",("SELECT password_hash FROM central_pilot.auth_owner","SELECT * FROM sales_gateway_directory.restaurants"))):
        with closing(native_conn(role,key)()) as pg:
            pg.autocommit=True
            with pg.cursor() as q:
                for stmt in queries:
                    try:q.execute(stmt)
                    except psycopg2.errors.InsufficientPrivilege:pass
                    else:raise ValueError("native split ACL HOLD")
    print("SALES_SCOPE_PEER_ONLY_NO_AUTH_DATA_NO_GLOBAL_POOL_OK",flush=True)


def client(mode):
    if mode=="warm":
        page(303);prior.call(prior.ENTRY,401)
        prior.client("warm")
        cookie=Path("/tmp/fixture-cookie").read_text()
        page(200,cookie);page(404,cookie,"/api/portal/closed/sales-archive")
        page(404,cookie,"/api/portal/sales/restaurants")
        asyncio.run(directory_acl())
        print("NATIVE_1009_SAME_SESSION_1007_MOBILE_AND_CURRENT_REHEARSAL_OK",flush=True)
    elif mode=="scope-denied":
        prior.client(mode);page(303,Path("/tmp/fixture-cookie").read_text())
    elif mode=="race":
        prior.client(mode);page(303)
    else:prior.client(mode)


def main():
    need(os.environ.get("WOKKER_CURRENT_SALES_CI")=="1")
    os.environ.update(ADMIN_PASSWORD="unused-fixture-only",RUN_MIGRATIONS="false",
         DATABASE_URL="postgresql://unused@127.0.0.1:1/unreachable")
    if sys.argv[1:]==["seed"]:native_seed()
    elif sys.argv[1:]==["portal"]:
        os.environ.update(WOKKER_PORTAL_SESSION_SECRET=prior.secret("session"),WOKKER_PORTAL_PILOT="1",
            WOKKER_PORTAL_PRIMARY="1",WOKKER_NATIVE_OWNER_PILOT="1",WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN="0",
            WOKKER_EMPLOYEE_AUTH_POOL_ENABLED="0",WOKKER_EMPLOYEE_AUTH_DIRECT_ENABLED="0")
        asyncio.run(server())
    elif len(sys.argv)==3 and sys.argv[1]=="client":client(sys.argv[2])
    else:raise SystemExit("OFF")


if __name__=="__main__":main()
