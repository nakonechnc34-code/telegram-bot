"""Test-only PG17 Табель directory/workspace boundary, no payroll runtime.

The original and portal restaurant routes both use _sync_timesheet_restaurants.
The selected subset currently excludes office/closed points and requires the
existing portal's HR/project/TU/owner predicates; it does not cover the office
payroll/approval surfaces. No attempt to grant matrix/approval access via
SELECT * users or row lock privileges. All SQL is on a dedicated CI database.
"""
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import tempfile

import aiohttp
from aiohttp import web
import asyncpg
import psycopg2
from psycopg2 import errors
import pytest


DSN="postgresql://ci:ci@127.0.0.1:5432/tabell_reader_ci"
READER="tabell_ci_reader"
SCHEMA="tabell_reader_ci"
DIRECTORY="/api/timesheet/restaurants"
PORTAL_DIRECTORY="/api/portal/timesheet/restaurants"
WORKSPACE="/api/timesheet/workspace"
EXACT={("POST",DIRECTORY),("POST",PORTAL_DIRECTORY),("GET",WORKSPACE)}


async def provision(admin,password):
    assert await admin.fetchval("SELECT current_database()")=="tabell_reader_ci"
    assert await admin.fetchval("SELECT current_user")=="ci"
    assert 170000<=int(await admin.fetchval("SHOW server_version_num"))<180000
    assert len(password)==64 and all(c in "0123456789abcdef" for c in password)
    # Isolated ACL experiment only: public schema/temporary privilege removal
    # affects the disposable CI database. No production migration is supplied.
    await admin.execute("""
        REVOKE USAGE,CREATE ON SCHEMA public FROM PUBLIC;
        REVOKE TEMPORARY,CREATE ON DATABASE tabell_reader_ci FROM PUBLIC;
        CREATE ROLE tabell_ci_view_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
        CREATE SCHEMA tabell_reader_ci AUTHORIZATION tabell_ci_view_owner;
        REVOKE ALL ON SCHEMA tabell_reader_ci FROM PUBLIC;
        GRANT USAGE ON SCHEMA public TO tabell_ci_view_owner;
        GRANT SELECT(key,name,territory_manager_id,force_status) ON public.restaurants TO tabell_ci_view_owner;
        GRANT SELECT(singleton,name,default_month,suggestions,revision) ON public.timesheet_workspace_settings TO tabell_ci_view_owner;
    """)
    await admin.execute(f"CREATE ROLE {READER} LOGIN PASSWORD '{password}' NOSUPERUSER NOCREATEDB "
                        "NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT")
    await admin.execute("SET ROLE tabell_ci_view_owner")
    try:
        # Exact present-day predicate of the selected existing routes, not a
        # new rule for office payroll, historical periods or closed restaurants.
        await admin.execute("""
            CREATE VIEW tabell_reader_ci.restaurants WITH (security_barrier=true) AS
                SELECT key,name,territory_manager_id,force_status FROM public.restaurants
                WHERE COALESCE(force_status,'open') <> 'closed'
                  AND lower(btrim(key)) NOT IN ('office','офис') AND lower(btrim(name)) <> 'офис';
            CREATE VIEW tabell_reader_ci.timesheet_workspace_settings WITH (security_barrier=true) AS
                SELECT singleton,name,default_month,suggestions,revision
                FROM public.timesheet_workspace_settings WHERE singleton=TRUE;
            GRANT USAGE ON SCHEMA tabell_reader_ci TO tabell_ci_reader;
            GRANT SELECT ON tabell_reader_ci.restaurants,tabell_reader_ci.timesheet_workspace_settings
                TO tabell_ci_reader;
        """)
    finally:
        await admin.execute("RESET ROLE")
    await admin.execute("""
        GRANT CONNECT ON DATABASE tabell_reader_ci TO tabell_ci_reader;
        ALTER ROLE tabell_ci_reader IN DATABASE tabell_reader_ci SET search_path=tabell_reader_ci,pg_catalog;
        ALTER ROLE tabell_ci_reader IN DATABASE tabell_reader_ci SET default_transaction_read_only=on;
    """)


def verify_acl(password):
    conn=psycopg2.connect(DSN,user=READER,password=password)
    try:
        conn.autocommit=True
        with conn.cursor() as cur:
            cur.execute("""SELECT current_user,session_user,rolsuper,rolcreaterole,rolcreatedb,rolreplication,
                rolbypassrls,rolinherit,rolcanlogin FROM pg_roles WHERE rolname=current_user""")
            assert cur.fetchone()==(READER,READER,False,False,False,False,False,False,True)
            cur.execute("""SELECT pg_has_role(current_user,'tabell_ci_view_owner','MEMBER'),
                pg_has_role(current_user,'pg_read_all_data','MEMBER'),
                has_schema_privilege(current_user,'public','USAGE'),
                has_schema_privilege(current_user,'tabell_reader_ci','CREATE'),
                has_database_privilege(current_user,current_database(),'TEMP')""")
            assert cur.fetchone()==(False,False,False,False,False)
            cur.execute("SHOW default_transaction_read_only")
            assert cur.fetchone()==("on",)
            cur.execute("SHOW search_path")
            assert cur.fetchone()==("tabell_reader_ci, pg_catalog",)
            cur.execute("SET default_transaction_read_only=off")
            for sql in (
                "SELECT * FROM public.users","SELECT * FROM public.web_sessions",
                "SELECT * FROM public.timesheet_records","SELECT * FROM public.timesheet_approvals",
                "SELECT * FROM public.timesheet_accrual_snapshots","SELECT * FROM public.timesheet_payment_registers",
                "SELECT * FROM public.control_checks","SELECT * FROM public.control_guest_identity_history",
                "SELECT * FROM public.procurement_orders","SELECT * FROM public.sales_records",
                "SELECT * FROM public.restaurants","SET ROLE tabell_ci_view_owner","SET ROLE ci",
                "UPDATE timesheet_workspace_settings SET suggestions=false","DELETE FROM restaurants",
                "INSERT INTO restaurants(key,name) VALUES('forbidden','Forbidden')",
                "CREATE TABLE tabell_reader_ci.forbidden (id int)","CREATE TEMP TABLE forbidden_tmp (id int)",
            ):
                with pytest.raises(errors.InsufficientPrivilege):
                    cur.execute(sql)
            cur.execute("""SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg_%'
                AND nspname <> 'information_schema' AND has_schema_privilege(current_user,oid,'USAGE')""")
            assert {r[0] for r in cur.fetchall()}=={SCHEMA}
    finally:
        conn.close()


def test_tabell_directory_reader_pg17(monkeypatch):
    if not os.getenv("TABELL_READER_PG17_DSN"):
        pytest.skip("Only disposable PG17 Табель reader CI")
    assert os.getenv("TABELL_READER_PG17_DSN")==os.getenv("DATABASE_URL")==DSN
    assert os.getenv("CI")=="true"

    import db
    from config import DB_URL
    from routes import portal_session, portal_timesheet, timesheet

    assert DB_URL==DSN and "app" not in sys.modules
    secret=secrets.token_hex(32)
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET",secret)
    monkeypatch.setenv("WOKKER_PORTAL_PILOT","1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY","1")

    async def run():
        admin=await asyncpg.connect(DSN)
        try:
            password=secrets.token_hex(32)
            await provision(admin,password)
            await asyncio.to_thread(verify_acl,password)
            roles={
                "owner":(986951,"Администратор",True,True),
                "hr":(986952,"HR",True,False),
                "rp":(986953,"Руководитель проекта",True,False),
                "tu":(986954,"Территориальный управляющий",False,False),
                "us":(986955,"Управляющий сменой",True,False),
                "guest":(986956,"Тайный гость",False,False),
                "employee":(986957,"Сотрудник",False,False),
            }
            points=["tabell-ci-a","tabell-ci-b","tabell-ci-closed","tabell-ci-office-name"]
            cookies={}
            async with admin.transaction():
                for role,(uid,position,flag,owner) in roles.items():
                    await admin.execute("""INSERT INTO users(user_id,full_name,login,position,is_admin,is_super_admin,
                        permissions) VALUES($1,$2,$3,$4,$5,$6,$7::jsonb)""",
                        uid,"CI "+role,"tabell-ci-"+role,position,flag,owner,json.dumps({"timesheet_access":True}))
                for key,territory in zip(points,(roles["tu"][0],roles["owner"][0],roles["tu"][0],roles["tu"][0])):
                    await admin.execute("""INSERT INTO restaurants(key,name,territory_manager_id,force_status)
                        VALUES($1,$2,$3,$4)""",key,"Офис" if key==points[3] else key,
                        territory,"closed" if key==points[2] else "open")
                await admin.execute("""INSERT INTO restaurants(key,name,territory_manager_id,force_status)
                    VALUES('office','Офис',$1,'open') ON CONFLICT(key) DO NOTHING""",roles["tu"][0])
                for role,(uid,*_) in roles.items():
                    await admin.execute("UPDATE users SET restaurant_key=$1 WHERE user_id=$2",points[0],uid)
                    cookie=secrets.token_urlsafe(32)
                    cookies[role]=portal_session.PORTAL_COOKIE_NAME+"="+cookie
                    digest=portal_session._session_db_key(cookie,bytes.fromhex(secret))
                    await admin.execute("INSERT INTO web_sessions(token,user_id,last_used_at) VALUES($1,$2,NOW())",digest,uid)
            # Baseline actual functions on the same synthetic snapshot. Preserve
            # full result, rather than inventing the role/field expectations.
            actors={role:dict(await admin.fetchrow("SELECT * FROM users WHERE user_id=$1",uid))
                    for role,(uid,*_) in roles.items()}
            allowed=("owner","hr","rp","tu")
            baseline={}
            for role in allowed:
                baseline[role]=(await asyncio.to_thread(timesheet._sync_timesheet_restaurants,actors[role]),
                                await asyncio.to_thread(timesheet._sync_workspace_settings,actors[role]))
                selected={r["key"] for r in baseline[role][0]}
                assert points[0] in selected and (points[1] in selected)==(role!="tu")
                assert not selected.intersection({points[2],points[3],"office","офис"})
            # The module functions now get an actual restricted login. Central
            # get_portal_session_user still uses original auth_helpers/db pool.
            calls=[]
            @contextmanager
            def readonly_conn():
                conn=psycopg2.connect(DSN,user=READER,password=password)
                try:
                    with conn:
                        with conn.cursor() as cur:
                            cur.execute("SELECT current_user,session_user")
                            assert cur.fetchone()==(READER,READER)
                        calls.append(True)
                        yield conn
                finally:
                    conn.close()

            monkeypatch.setattr(timesheet,"get_conn",readonly_conn)
            # Concrete extraction blocker, not mounted: existing matrix starts
            # with SELECT * users FOR SHARE. Restricted reader must fail; no
            # password/payroll/UPDATE grants added to make row locking work.
            from functools import partial
            with pytest.raises((errors.UndefinedTable,errors.InsufficientPrivilege)):
                await asyncio.to_thread(partial(timesheet._sync_timesheet_matrix,
                    roles["hr"][0],"2026-01-01","2026-01-31",True,portal_restaurant=points[0]))
            # Private Unix transport is local laboratory scaffolding only.
            # An ephemeral peer token and exact route/method deny accidental
            # standalone login/write/other module paths; actual cookie controls
            # permissions. No new production gateway/session protocol.
            peer=secrets.token_hex(32)
            @web.middleware
            async def private_peer(request,handler):
                if (request.method,request.path) not in EXACT or request.query_string:
                    return web.Response(status=404)
                values=request.headers.getall("X-Tabell-CI-Peer",[])
                if (len(values)!=1 or not secrets.compare_digest(values[0],peer)
                        or request.headers.getall("X-Wokker-Portal",[])!=["timesheet"]):
                    return web.Response(status=403)
                return await handler(request)

            app=web.Application(middlewares=[private_peer],client_max_size=8192)
            app.router.add_post(DIRECTORY,timesheet.handle_timesheet_restaurants)
            app.router.add_get(WORKSPACE,timesheet.handle_workspace_settings,allow_head=False)
            portal_timesheet.register_timesheet(app,Path("frontend"))
            assert "app" not in sys.modules and not app.cleanup_ctx and not app.on_shutdown
            runner=web.AppRunner(app,access_log=None)
            await runner.setup()
            try:
                with tempfile.TemporaryDirectory(prefix="tabell-reader-ci-") as tmp:
                    socket=Path(tmp)/"reader.sock"
                    site=web.UnixSite(runner,str(socket))
                    await site.start()
                    os.chmod(socket,0o600)
                    assert stat.S_ISSOCK(socket.stat().st_mode) and stat.S_IMODE(socket.stat().st_mode)==0o600
                    assert runner.addresses==[str(socket)]
                    async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=str(socket)),
                            cookie_jar=aiohttp.DummyCookieJar()) as client:
                        async def call(role,path,expected=200,*,method="POST",no_peer=False,origin=None,marker="timesheet"):
                            headers={"Host":portal_session.PORTAL_HOST,"Origin":origin or portal_session.PORTAL_ORIGIN,
                                "Sec-Fetch-Site":"same-origin","Cookie":cookies.get(role,""),"X-Wokker-Portal":marker}
                            if not no_peer:headers["X-Tabell-CI-Peer"]=peer
                            async with client.request(method,"http://unused"+path,headers=headers,
                                    json={} if method=="POST" else None,allow_redirects=False) as response:
                                data=await response.read()
                                assert response.status==expected,(role,path,response.status,expected)
                                if expected==200:
                                    assert response.headers["Cache-Control"]=="no-store"
                                    return json.loads(data)
                        await call("owner",DIRECTORY,403,no_peer=True)
                        await call("owner",DIRECTORY,403,marker="legacy")
                        await call(None,DIRECTORY,401)
                        await call("owner",DIRECTORY,401,origin="https://invalid.example")
                        for role in allowed:
                            rows,workspace=baseline[role]
                            assert await call(role,DIRECTORY)=={"restaurants":rows}
                            assert await call(role,PORTAL_DIRECTORY)=={"restaurants":[
                                {"key":r["key"],"name":r["name"]} for r in rows]}
                            assert await call(role,WORKSPACE,method="GET")==workspace
                        for path in (DIRECTORY,PORTAL_DIRECTORY):
                            await call("us",path,403)
                            await call("employee",path,403)
                            await call("guest",path,401)
                        await call("us",WORKSPACE,403,method="GET")
                        await call("owner",WORKSPACE,404)  # POST is settings mutation
                        for path in ("/api/timesheet/login","/api/timesheet/matrix",
                                     "/api/portal/timesheet/matrix","/api/portal/timesheet/approval",
                                     "/api/portal/timesheet/transition","/api/timesheet/payment-registers",
                                     "/api/control/checks/report","/api/orders/setup"):
                            await call("owner",path,404)
                        await admin.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key=$2",
                                            roles["owner"][0],points[0])
                        result=await call("tu",DIRECTORY)
                        assert points[0] not in {r["key"] for r in result["restaurants"]}
                        await admin.execute("DELETE FROM web_sessions WHERE user_id=$1",roles["rp"][0])
                        await call("rp",DIRECTORY,401)
            finally:
                await runner.cleanup()
            assert "app" not in sys.modules and len(calls)>=13
            assert await admin.fetchval("SELECT count(*) FROM restaurants WHERE key='office'")==1
            assert await admin.fetchval("SELECT count(*) FROM timesheet_sessions WHERE user_id=ANY($1::bigint[])",
                                        [v[0] for v in roles.values()])==0
            print("PG17 Tabell reader directory/workspace parity, actual role/cookie ACL, matrix blocker verified")
        finally:
            # Entire cluster is disposable CI; no historical payroll changes or
            # fixture cleanup touching existing production/legacy records.
            await admin.close()
            db.close_pool()
    asyncio.run(run())
