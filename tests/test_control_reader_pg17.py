"""Isolated PG17 projection/reader login proof, stacked on #936.

Test only. No migration, no live grants, no deployable process. A dedicated
view-owning NOLOGIN role reads the minimum columns used by two existing
ordinary report handlers. The reader login gets only these views. Central
portal session validation remains on its original separate DB connection.
Per-actor territory/role checks remain the actual application policy; this
does not claim DB-level per-actor isolation of ordinary reports.
"""
import asyncio
import hashlib
import hmac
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
import pytest


DSN = "postgresql://ci:ci@127.0.0.1:5432/control_reader_ci"
READER = "control_ci_reader"
VIEW_OWNER = "control_ci_view_owner"
SCHEMA = "control_reader_ci"
PROOF = "X-Control-CI-Peer"
REGISTRY = "/api/portal/control/registry"
REPORT = "/api/portal/control/report"
PATHS = {REGISTRY, REPORT}


async def provision(conn, password):
    from utils.sales_restaurant_status import active_sql

    # Only the isolated database. Public privileges cannot be selectively
    # subtracted from one login; remove PUBLIC schema usage in this laboratory,
    # then explicitly grant the minimal base-column reads to the view owner.
    # An actual production ACL impact/dependency inventory is a separate gate.
    assert await conn.fetchval("SELECT current_database()") == "control_reader_ci"
    assert await conn.fetchval("SELECT current_user") == "ci"
    assert 170000 <= int(await conn.fetchval("SHOW server_version_num")) < 180000
    assert len(password) == 64 and all(c in "0123456789abcdef" for c in password)
    await conn.execute("""
        REVOKE USAGE,CREATE ON SCHEMA public FROM PUBLIC;
        REVOKE TEMPORARY,CREATE ON DATABASE control_reader_ci FROM PUBLIC;
        CREATE ROLE control_ci_view_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
        CREATE SCHEMA control_reader_ci AUTHORIZATION control_ci_view_owner;
        REVOKE ALL ON SCHEMA control_reader_ci FROM PUBLIC;
        GRANT USAGE ON SCHEMA public TO control_ci_view_owner;
        GRANT SELECT(key,name,territory_manager_id,force_status) ON public.restaurants TO control_ci_view_owner;
        GRANT SELECT(id,definition) ON public.control_template_versions TO control_ci_view_owner;
        GRANT SELECT(id,report_state,score,due_at,completed_at,restaurant_key,version_id,
                     guest_id,self_started_by,rework_by,answers) ON public.control_checks TO control_ci_view_owner;
        GRANT SELECT(check_id,question_key) ON public.control_check_photos TO control_ci_view_owner;
    """)
    # Random test-only login password; never logged or re-used.
    await conn.execute(f"CREATE ROLE {READER} LOGIN PASSWORD '{password}' NOSUPERUSER NOCREATEDB "
                       "NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT")
    await conn.execute("SET ROLE control_ci_view_owner")
    try:
        # The actual unqualified SQL in portal_control.registry/report resolves
        # only to these security-barrier projections. No user/identity/session,
        # photo bytes or uploaded_by column is exposed to the module login.
        await conn.execute(f"""
            CREATE VIEW control_reader_ci.restaurants WITH (security_barrier=true) AS
                SELECT key,name,territory_manager_id,force_status FROM public.restaurants
                WHERE {active_sql()} AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис';
            CREATE VIEW control_reader_ci.control_template_versions WITH (security_barrier=true) AS
                SELECT id,definition FROM public.control_template_versions
                WHERE definition->>'category' IN ('audit','checklist');
            CREATE VIEW control_reader_ci.control_checks WITH (security_barrier=true) AS
                SELECT c.id,c.report_state,c.score,c.due_at,c.completed_at,c.restaurant_key,c.version_id,
                       c.guest_id,c.self_started_by,c.rework_by,c.answers
                FROM public.control_checks c WHERE c.guest_id IS NULL
                    AND EXISTS (SELECT 1 FROM control_reader_ci.control_template_versions v WHERE v.id=c.version_id)
                    AND EXISTS (SELECT 1 FROM control_reader_ci.restaurants r WHERE r.key=c.restaurant_key);
            CREATE VIEW control_reader_ci.control_check_photos WITH (security_barrier=true) AS
                SELECT p.check_id,p.question_key FROM public.control_check_photos p
                WHERE EXISTS (SELECT 1 FROM control_reader_ci.control_checks c WHERE c.id=p.check_id);
        """)
        await conn.execute("""
            GRANT USAGE ON SCHEMA control_reader_ci TO control_ci_reader;
            GRANT SELECT ON control_reader_ci.restaurants,control_reader_ci.control_template_versions,
                control_reader_ci.control_checks,control_reader_ci.control_check_photos TO control_ci_reader;
        """)
    finally:
        await conn.execute("RESET ROLE")
    await conn.execute("""
        GRANT CONNECT ON DATABASE control_reader_ci TO control_ci_reader;
        ALTER ROLE control_ci_reader IN DATABASE control_reader_ci SET search_path=control_reader_ci,pg_catalog;
        ALTER ROLE control_ci_reader IN DATABASE control_reader_ci SET default_transaction_read_only=on;
    """)


async def verify_acl(reader, guest_ids):
    row = await reader.fetchrow("""SELECT current_user,session_user,rolsuper,rolcreaterole,rolcreatedb,
        rolreplication,rolbypassrls,rolinherit,rolcanlogin FROM pg_roles WHERE rolname=current_user""")
    assert row["current_user"] == row["session_user"] == READER
    assert not any(row[k] for k in ("rolsuper","rolcreaterole","rolcreatedb","rolreplication","rolbypassrls","rolinherit"))
    assert row["rolcanlogin"]
    assert not await reader.fetchval("SELECT pg_has_role(current_user,'control_ci_view_owner','MEMBER')")
    assert not await reader.fetchval("SELECT pg_has_role(current_user,'pg_read_all_data','MEMBER')")
    assert not await reader.fetchval("SELECT has_schema_privilege(current_user,'public','USAGE')")
    assert not await reader.fetchval("SELECT has_database_privilege(current_user,current_database(),'TEMP')")
    assert not await reader.fetchval("SELECT has_database_privilege(current_user,current_database(),'CREATE')")
    assert not await reader.fetchval("SELECT has_schema_privilege(current_user,'control_reader_ci','CREATE')")
    assert await reader.fetchval("SHOW search_path") == "control_reader_ci, pg_catalog"
    assert await reader.fetchval("SHOW default_transaction_read_only") == "on"
    assert await reader.fetchval("SELECT count(*) FROM control_checks WHERE id=ANY($1::bigint[])", guest_ids) == 0
    assert await reader.fetchval("SELECT count(*) FROM control_check_photos WHERE check_id=ANY($1::bigint[])", guest_ids) == 0
    col = await reader.fetch("SELECT column_name FROM information_schema.columns WHERE table_schema=$1 AND table_name='control_check_photos'", SCHEMA)
    assert {r["column_name"] for r in col} == {"check_id","question_key"}
    # Turn off the default transaction mode intentionally: every denial below
    # must come from real ACL/namespace/membership, rather than read-only GUC.
    await reader.execute("SET default_transaction_read_only=off")
    for sql in (
        "SELECT * FROM public.control_checks",
        "SELECT * FROM public.control_check_photos",
        "SELECT * FROM public.control_guest_identity_history",
        "SELECT * FROM public.users",
        "SELECT * FROM public.web_sessions",
        "SELECT * FROM public.control_sessions",
        "SELECT * FROM public.timesheet_records",
        "SELECT * FROM public.procurement_orders",
        "SELECT * FROM public.sales_records",
        "SET ROLE control_ci_view_owner",
        "SET ROLE ci",
        "CREATE TABLE control_reader_ci.forbidden (id int)",
        "CREATE TEMP TABLE forbidden_tmp (id int)",
        "UPDATE control_checks SET score=0",
        "DELETE FROM control_checks",
        "INSERT INTO control_checks(id) VALUES(1)",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await reader.execute(sql)
    # Check all non-system schemas reachable by this login, not just public.
    names = await reader.fetch("""SELECT nspname FROM pg_namespace
        WHERE nspname NOT LIKE 'pg_%' AND nspname <> 'information_schema'
        AND has_schema_privilege(current_user,oid,'USAGE')""")
    assert {r["nspname"] for r in names} == {SCHEMA}
    await reader.execute("SET default_transaction_read_only=on")


def peer_proof(key, nonce, path, cookie, body):
    # Same scoped, one-shot lab peer contract as #936. Not a production protocol.
    message = json.dumps(["POST", path, cookie, nonce, hashlib.sha256(body).hexdigest()],
                         ensure_ascii=True,separators=(",",":")).encode()
    return nonce + "." + hmac.new(key, message, hashlib.sha256).hexdigest()


def test_control_reader_pg17(monkeypatch):
    if not os.getenv("CONTROL_READER_PG17_DSN"):
        pytest.skip("Only disposable PG17 reader CI")
    assert os.getenv("CONTROL_READER_PG17_DSN") == os.getenv("DATABASE_URL") == DSN
    assert os.getenv("CI") == "true"

    import db
    from config import DB_URL
    from routes import portal_control, portal_session

    assert DB_URL == DSN and "app" not in sys.modules
    secret = secrets.token_hex(32)
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", secret)
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")

    async def run():
        admin = await asyncpg.connect(DSN)
        reader_pool = None
        try:
            password = secrets.token_hex(32)
            await provision(admin,password)
            roles = {"owner": (986651,"Администратор",True,True),
                     "hr": (986652,"HR",True,False),
                     "tu": (986653,"Территориальный управляющий",False,False),
                     "us": (986654,"Управляющий сменой",False,False),
                     "guest": (986655,"Тайный гость",False,False)}
            points = ["reader-ci-a","reader-ci-b","reader-ci-closed"]
            cookies = {}
            rows = {}
            async with admin.transaction():
                for role,(uid,position,is_admin,owner) in roles.items():
                    await admin.execute("""INSERT INTO users(user_id,full_name,login,position,is_admin,is_super_admin,
                        permissions) VALUES($1,$2,$3,$4,$5,$6,'{"control_access":true}')""",
                        uid,"CI "+role,"reader-ci-"+role,position,is_admin,owner)
                for key,territory in zip(points,(roles["tu"][0],roles["owner"][0],roles["tu"][0])):
                    await admin.execute("""INSERT INTO restaurants(key,name,territory_manager_id,force_status)
                        VALUES($1,$1,$2,$3)""",key,territory,"closed" if key==points[2] else "open")
                for role,(uid,*_) in roles.items():
                    await admin.execute("UPDATE users SET restaurant_key=$1 WHERE user_id=$2",points[0],uid)
                    cookie = secrets.token_urlsafe(32)
                    cookies[role] = portal_session.PORTAL_COOKIE_NAME + "=" + cookie
                    digest = portal_session._session_db_key(cookie,bytes.fromhex(secret))
                    await admin.execute("INSERT INTO web_sessions(token,user_id,last_used_at) VALUES($1,$2,NOW())",digest,uid)
                for category in ("audit","mystery_guest","unknown"):
                    definition={"title":"reader-ci-"+category,"category":category,"sections":[
                        {"title":"CI section","questions":[{"text":"CI question","type":"yes_no_na",
                            "weight":5,"required":True,"photo_required":True}]}]}
                    tid=await admin.fetchval("INSERT INTO control_templates(title,created_by) VALUES($1,$2) RETURNING id",
                                              definition["title"],roles["owner"][0])
                    vid=await admin.fetchval("""INSERT INTO control_template_versions(template_id,version,definition)
                        VALUES($1,1,$2::jsonb) RETURNING id""",tid,json.dumps(definition))
                    for point in (points if category=="audit" else points[:1]):
                        actor = roles["guest"][0] if category=="mystery_guest" else roles["owner"][0]
                        cid=await admin.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,
                            due_at,completed_at,completed_by,answers,score,guest_id)
                            VALUES($1,$2,$3,NOW(),NOW(),$3,$4::jsonb,100,$5) RETURNING id""",
                            point,vid,actor,json.dumps({"0:0":{"value":"yes","comment":"CI confidential comment"}}),
                            actor if category=="mystery_guest" else None)
                        rows[(category,point)]=cid
                        # Photo presence is used in the real report_sections
                        # calculation. Bytes/actor are deliberately NOT projected.
                        await admin.execute("""INSERT INTO control_check_photos(check_id,question_key,uploaded_by,
                            content_type,content) VALUES($1,'0:0',$2,'image/png',$3)""",cid,actor,b"fixture-only")

            # Real login, not SET ROLE on privileged connection.
            reader_pool = await asyncpg.create_pool(dsn=DSN,user=READER,password=password,min_size=1,max_size=2)
            guest_rows=[rows[("mystery_guest",points[0])],rows[("unknown",points[0])]]
            async with reader_pool.acquire() as reader:
                await verify_acl(reader,guest_rows)

            # Existing auth_helpers._sync_get_session_user / _sync_get_user still
            # read the central fixture DB as before, including last_used_at;
            # only module async data pool switches to the actual reader login.
            monkeypatch.setattr(db,"get_pool",lambda app=None: reader_pool)
            key=secrets.token_bytes(32)
            used=set()

            @web.middleware
            async def private_peer(request,handler):
                if request.method!="POST" or request.path not in PATHS or request.query_string:
                    return web.Response(status=404)
                if request.headers.getall("X-Wokker-Portal",[])!=["control"]:
                    return web.Response(status=403)
                values=request.headers.getall(PROOF,[])
                if len(values)!=1 or len(values[0])!=97 or len(used)>=64:
                    return web.Response(status=403)
                nonce=values[0].split(".",1)[0]
                cookie=request.headers.get("Cookie","")
                if (len(nonce)!=32 or nonce in used or not hmac.compare_digest(values[0],
                        peer_proof(key,nonce,request.path,cookie,await request.read()))):
                    return web.Response(status=403)
                used.add(nonce)
                return await handler(request)

            app=web.Application(middlewares=[private_peer],client_max_size=8192)
            portal_control.register_control(app,Path("frontend"))
            assert "app" not in sys.modules and not app.cleanup_ctx and not app.on_shutdown
            runner=web.AppRunner(app,access_log=None)
            await runner.setup()
            try:
                with tempfile.TemporaryDirectory(prefix="control-reader-ci-") as tmp:
                    socket=Path(tmp)/"reader.sock"
                    site=web.UnixSite(runner,str(socket))
                    await site.start()
                    os.chmod(socket,0o600)
                    assert stat.S_ISSOCK(socket.stat().st_mode) and stat.S_IMODE(socket.stat().st_mode)==0o600
                    assert runner.addresses==[str(socket)]
                    async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=str(socket)),
                            cookie_jar=aiohttp.DummyCookieJar()) as client:
                        async def call(role,path,body,status=200,*,proof=None,missing=False,origin=None):
                            cookie=cookies.get(role,"")
                            payload=json.dumps(body,separators=(",",":")).encode()
                            header=proof or peer_proof(key,secrets.token_hex(16),path,cookie,payload)
                            headers={"Host":portal_session.PORTAL_HOST,"Origin":origin or portal_session.PORTAL_ORIGIN,
                                "Sec-Fetch-Site":"same-origin","Cookie":cookie,"Content-Type":"application/json",
                                "X-Wokker-Portal":"control"}
                            if not missing:
                                headers[PROOF]=header
                            async with client.post("http://unused"+path,data=payload,headers=headers) as res:
                                data=await res.read()
                                assert res.status==status,(role,path,res.status,status)
                                if status==200:
                                    assert res.headers["Cache-Control"]=="no-store"
                                    assert b"CI confidential comment" not in data and b"photo_id" not in data
                                return (json.loads(data) if status==200 else None),header

                        query={"mode":"completed","search":"reader-ci-"}
                        a,b=rows[("audit",points[0])],rows[("audit",points[1])]
                        for role in ("owner","hr","tu"):
                            result,proof=await call(role,REGISTRY,query)
                            assert {r["id"] for r in result["checks"]}==({str(a)} if role=="tu" else {str(a),str(b)})
                            await call(role,REGISTRY,query,403,proof=proof)
                        await call("us",REGISTRY,query,403)
                        await call("guest",REGISTRY,query,401)
                        await call(None,REGISTRY,query,401)
                        await call("owner",REGISTRY,query,403,missing=True)
                        await call("owner",REGISTRY,query,401,origin="https://invalid.example")
                        await call("tu",REPORT,{"id":str(b)},404)
                        for cid in guest_rows:
                            await call("owner",REPORT,{"id":str(cid)},404)
                        result,_=await call("tu",REPORT,{"id":str(a)})
                        assert result["check"]["id"]==str(a)
                        assert result["sections"][0]["passed"]==1 and result["sections"][0]["score"]==100
                        await call("owner","/api/control/checks/report/photo",{},404)
                        await call("owner","/api/control/checks/operational/pdf",{},404)
                        await call("owner","/api/control/checks/complete",{},404)
                        await call("owner","/api/timesheet/matrix",{},404)
                        await call("owner","/api/control/login",{},404)
                        await admin.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key=$2",
                                            roles["owner"][0],points[0])
                        await call("tu",REPORT,{"id":str(a)},404)
                        await admin.execute("DELETE FROM web_sessions WHERE user_id=$1",roles["hr"][0])
                        await call("hr",REGISTRY,query,401)
            finally:
                await runner.cleanup()
            assert "app" not in sys.modules
            assert await admin.fetchval("SELECT count(*) FROM control_checks WHERE id=ANY($1::bigint[])",
                                        list(rows.values()))==len(rows)
            print("PG17 reader exact ACL/views, real portal session and ordinary report endpoints passed")
        finally:
            # Entire DB + cluster are one ephemeral dedicated CI service.
            if reader_pool is not None:
                await reader_pool.close()
            await admin.close()
            db.close_pool()

    asyncio.run(run())
