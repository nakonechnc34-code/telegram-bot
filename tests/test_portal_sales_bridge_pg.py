"""Test-only separate real Sales HTTP route against disposable shared PostgreSQL17."""
import asyncio
import json
import hashlib
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

import psycopg2
import pytest

MARKER = "WOKKER_PORTAL_SALES_BRIDGE_FIXTURE"
ROOT = Path(__file__).resolve().parents[1]
BASE = "127.0.0.1:5432/wokker_modular_fixture"
ADMIN = "postgresql://wokker_fixture_admin:fixture_admin_only@" + BASE
OPERATOR = "postgresql://wokker_fixture_operator:fixture_operator_only@" + BASE
CORE = "postgresql://wokker_fixture_core:fixture_core_only@" + BASE
SALES = "postgresql://wokker_sales_read_runtime:fixture_sales_only@pg-fixture.wokker.test:5432/wokker_modular_fixture?sslmode=verify-full"
DSNS = {"operator": OPERATOR, "core": CORE, "sales": SALES}
LOGIN = {"login": "adm01", "password": "synthetic_app_fixture_only"}
PORTS = {"core": 18097, "bridge":18096, "sales": 18098}
from tests.test_portal_sales_bridge_protocol import Challenges, assertion, encode, decode
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, PublicFormat, NoEncryption
from http.cookies import SimpleCookie
PATH = "/api/sales/restaurants"


def guard(mode):
    if (os.getenv(MARKER) != "1" or os.getenv("DATABASE_URL") != DSNS[mode]
            or os.getenv("RUN_MIGRATIONS") != ("true" if mode == "operator" else "false")
            or os.getenv("ADMIN_PASSWORD") != LOGIN["password"]
            or os.getenv("ADMIN_LOGIN") != LOGIN["login"]
            or (ROOT / ".env").exists()):
        raise RuntimeError("isolated modular fixture required")
    for name in ("connect", "connect_ex"):
        original = getattr(socket.socket, name)
        def local_only(sock, address, _fn=original):
            if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1"):
                raise RuntimeError("external transport disabled")
            return _fn(sock, address)
        setattr(socket.socket, name, local_only)
    original_lookup = socket.getaddrinfo
    def local_lookup(host, *args, **kwargs):
        if host not in (None, "127.0.0.1", "::1", "localhost"):
            raise RuntimeError("external DNS disabled")
        return original_lookup(host, *args, **kwargs)
    socket.getaddrinfo = local_lookup


async def serve_core():
    from aiohttp import web, ClientSession, ClientTimeout
    import app
    import db
    from routes.portal_pilot import primary_enabled
    from routes.portal_session import get_portal_session_user
    from routes.portal_sales import sales_allowed
    from routes.sales import is_ordinary_standards_specialist, _sales_restaurant_scope, _is_tu
    from utils.sales_directory import parse_directory
    await db.init_async_pool()
    signer=Ed25519PrivateKey.from_private_bytes(decode(os.environ["FIXTURE_CORE_SIGNER"]))
    assert not os.getenv("FIXTURE_READER_PUBLIC")
    headers={"Cache-Control":"no-store"}
    async def bridge(request):
        if request.raw_path!=PATH or request.headers.getall("X-Wokker-Portal",[])!=["sales"] or not primary_enabled(request):
            return web.json_response({"error":"forbidden"},status=403,headers=headers)
        if "X-Fixture-Assertion" in request.headers or "Authorization" in request.headers:
            return web.json_response({"error":"forbidden"},status=403,headers=headers)
        # Exact existing same-origin cookie authorization, including last_used_at touch.
        user=await get_portal_session_user(request)
        if not user:
            return web.json_response({"error":"unauthorized"},status=401,headers=headers)
        if is_ordinary_standards_specialist(user) or not sales_allowed(user):
            return web.json_response({"error":"forbidden"},status=403,headers=headers)
        if request.content_type!="application/json":
            return web.json_response({"error":"invalid_json"},status=400,headers=headers)
        raw=await request.read()
        try:
            parsed=parse_directory(json.loads(raw))
        except (ValueError,TypeError):
            return web.json_response({"error":"invalid_json"},status=400,headers=headers)
        if isinstance(parsed,web.Response):
            return parsed
        _,start,end=parsed
        async with db.get_pool().acquire() as conn:
            scope=await _sales_restaurant_scope(request,conn,user=user,active_only=start is None,
                                               period=(start,end) if start is not None else None)
        role="owner" if user.get("is_super_admin") is True else ("territory" if _is_tu(user) else "network")
        # No client cookies, tokens, arbitrary headers or user row passed.
        try:
            async with ClientSession(timeout=ClientTimeout(total=3)) as client:
                async with client.post("http://127.0.0.1:18098/challenge") as rr:
                    if rr.status!=200:raise ValueError()
                    challenge=await rr.json()
                proof=assertion(signer,challenge,user["user_id"],role,scope,raw)
                async with client.post("http://127.0.0.1:18098"+PATH,data=raw,
                        headers={"X-Fixture-Assertion":proof,"Content-Type":"application/json"}) as rr:
                    return web.json_response(await rr.json(),status=rr.status,headers=headers)
        except Exception:
            return web.json_response({"error":"reader_unavailable"},status=503,headers=headers)
    bridge_app=web.Application(client_max_size=16*1024)
    bridge_app.router.add_post(PATH,bridge)
    async def ready(request):return web.json_response({"status":"ready"})
    bridge_app.router.add_get("/readyz",ready)
    runners=[web.AppRunner(app.app,access_log=None),web.AppRunner(bridge_app,access_log=None)]
    try:
        for runner,port in zip(runners,(18097,18096)):
            await runner.setup()
            await web.TCPSite(runner,"127.0.0.1",port).start()
        await asyncio.Event().wait()
    finally:
        for runner in runners: await runner.cleanup()
        await db.close_async_pool()
        db.close_pool()


async def serve_reader():
    from aiohttp import web
    from utils import sales_read_service_db as database
    from utils.sales_directory import parse_directory,directory_response
    assert "app" not in sys.modules and "db" not in sys.modules
    cfg=database.target()
    pool=await database.open_pool(cfg)
    assert not os.getenv("FIXTURE_CORE_SIGNER")
    challenges=Challenges(Ed25519PublicKey.from_public_bytes(decode(os.environ["FIXTURE_READER_PUBLIC"])))
    async def ready(request):return web.json_response({"status":"ready"})
    async def challenge(request):
        try:return web.json_response(challenges.issue())
        except Exception:return web.json_response({"error":"busy"},status=503)
    async def directory(request):
        if (request.raw_path!=PATH or "Cookie" in request.headers or "Authorization" in request.headers
            or "X-Wokker-Portal" in request.headers or len(request.headers.getall("X-Fixture-Assertion",[]))!=1
            or request.content_type!="application/json"):
            return web.json_response({"error":"forbidden"},status=403)
        raw=await request.read()
        try:
            scope=challenges.consume(request.headers["X-Fixture-Assertion"],raw,request.method,request.raw_path)
            parsed=parse_directory(json.loads(raw))
            if isinstance(parsed,web.Response):return parsed
            directory_only,_,_=parsed
        except Exception:
            return web.json_response({"error":"forbidden"},status=403)
        async with pool.acquire(timeout=2) as conn:
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                await database.attest(conn,cfg)
                return await directory_response(conn,scope,directory_only)
    instance=web.Application(client_max_size=16*1024)
    instance.router.add_get("/readyz",ready)
    instance.router.add_post("/challenge",challenge)
    instance.router.add_post(PATH,directory)
    runner=web.AppRunner(instance,access_log=None)
    try:
        await runner.setup()
        await web.TCPSite(runner,"127.0.0.1",18098).start()
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await pool.close()


def child(mode):
    if mode=="sales":
        if (os.getenv(MARKER)!="1" or os.getenv("WOKKER_SALES_READ_SERVICE_DATABASE_URL")!=SALES
            or (ROOT/".env").exists()):
            raise RuntimeError("fixture required")
        asyncio.run(serve_reader())
    else:
        guard(mode)
        if mode=="operator":
            import app
            import db
            app.run_migrations()
            db.close_pool()
        else:
            asyncio.run(serve_core())


def process(mode,tmp_path,signer):
    env={"PATH":os.environ["PATH"],"HOME":str(tmp_path),"PYTHONPATH":str(ROOT),"PYTHONDONTWRITEBYTECODE":"1",
         MARKER:"1","ENV":"production","RUN_MIGRATIONS":"false"}
    if mode=="sales":
        p=Path(os.environ["SALES_TLS_CA"])
        env.update({"WOKKER_SALES_READ_SERVICE_ENABLED":"1","WOKKER_SALES_READ_SERVICE_DATABASE_URL":SALES,
                    "WOKKER_SALES_READ_SERVICE_HOST":"pg-fixture.wokker.test",
                    "WOKKER_SALES_READ_SERVICE_DB":"wokker_modular_fixture",
                    "WOKKER_SALES_READ_SERVICE_MAJOR":os.environ["SALES_TLS_MAJOR"],
                    "WOKKER_SALES_READ_SERVICE_CA_FILE":str(p),
                    "WOKKER_SALES_READ_SERVICE_CA_SHA256":hashlib.sha256(p.read_bytes()).hexdigest(),
                    "FIXTURE_READER_PUBLIC":encode(signer.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw))})
    else:
        env.update({"DATABASE_URL":DSNS[mode],"RUN_MIGRATIONS":"true" if mode=="operator" else "false",
                    "ADMIN_PASSWORD":LOGIN["password"],"ADMIN_LOGIN":LOGIN["login"],
                    "WOKKER_VENDOR_WORKER_MODE":"off"})
        if mode=="core":
            env.update({"WOKKER_PORTAL_PILOT":"1","WOKKER_PORTAL_PRIMARY":"1",
                        "WOKKER_PORTAL_SESSION_SECRET":"a4"*32,
                        "FIXTURE_CORE_SIGNER":encode(signer.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()))})
    return subprocess.Popen([sys.executable,str(Path(__file__).resolve()),mode],env=env,cwd=ROOT)


def request(mode,path,body=None,status=200,headers=None,raw=None,return_headers=False):
    info=dict(headers or {})
    data=None
    if body is not None or raw is not None:
        data=raw if raw is not None else json.dumps(body).encode()
        info["Content-Type"]="application/json"
    req=Request(f"http://127.0.0.1:{PORTS[mode]}{path}",data=data,headers=info)
    try:reply=urlopen(req,timeout=4)
    except HTTPError as reply:
        assert reply.code==status,(mode,path,reply.code)
        return json.load(reply)
    with reply:
        assert reply.status==status
        value=json.load(reply)
        return (value,reply.headers) if return_headers else value


def wait_ready(mode,proc):
    for _ in range(100):
        assert proc.poll() is None,(mode,"process exited")
        try:return request(mode,"/readyz")
        except (URLError,TimeoutError):time.sleep(.2)
    raise AssertionError("fixture readiness timeout")


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)


def portal_login(login):
    headers={"Host":"wokkeruser.ru","Origin":"https://wokkeruser.ru","Sec-Fetch-Site":"same-origin"}
    body, result=request("core","/api/portal/login",{"login":login,"password":LOGIN["password"]},
                         headers=headers,return_headers=True)
    assert body["ok"]
    cookie=SimpleCookie()
    cookie.load(result["Set-Cookie"])
    headers.update({"Cookie":"__Host-wokker_portal="+cookie["__Host-wokker_portal"].value,
                    "X-Wokker-Portal":"sales"})
    return headers


def test_portal_core_reader_exact_session_scope_and_replay(tmp_path):
    if os.getenv(MARKER) != "1":
        pytest.skip("isolated PostgreSQL17 only")
    if os.getenv("DATABASE_URL") != CORE:
        pytest.fail("unexpected database target")
    with psycopg2.connect(ADMIN) as admin, admin.cursor() as cur:
        cur.execute("SELECT current_database(),current_user::text,current_setting('server_version_num')::integer/10000")
        assert cur.fetchone() == ("wokker_modular_fixture", "wokker_fixture_admin", int(os.environ["SALES_TLS_MAJOR"]))
        for role, password in (("operator","fixture_operator_only"), ("core","fixture_core_only"), ("sales","fixture_sales_only")):
            cur.execute("CREATE ROLE "+("wokker_sales_read_runtime" if role=="sales" else "wokker_fixture_"+role)+" LOGIN PASSWORD %s NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT", (password,))
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        cur.execute("GRANT USAGE,CREATE ON SCHEMA public TO wokker_fixture_operator")
        cur.execute("GRANT USAGE ON SCHEMA public TO wokker_fixture_core,wokker_sales_read_runtime")
        cur.execute("ALTER ROLE wokker_sales_read_runtime SET default_transaction_read_only=on")
        cur.execute("REVOKE TEMP ON DATABASE wokker_modular_fixture FROM PUBLIC")
    op = process("operator", tmp_path, None)
    assert op.wait(timeout=100) == 0
    with psycopg2.connect(OPERATOR) as opdb, opdb.cursor() as cur:
        cur.execute("REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC")
        cur.execute("GRANT SELECT ON users,restaurants,control_guest_identity_history,web_sessions,sales_sessions,sales_records TO wokker_fixture_core")
        cur.execute("GRANT SELECT(restaurant_key,window_text) ON procurement_receiving TO wokker_fixture_core")
        cur.execute("GRANT UPDATE(last_seen_at) ON users TO wokker_fixture_core")
        cur.execute("GRANT UPDATE(last_used_at) ON web_sessions TO wokker_fixture_core")
        cur.execute("GRANT INSERT ON restaurants,admin_audit,web_sessions,sales_sessions TO wokker_fixture_core")
        cur.execute("GRANT DELETE ON web_sessions,sales_sessions TO wokker_fixture_core")
        cur.execute("GRANT USAGE ON SEQUENCE admin_audit_id_seq TO wokker_fixture_core")
        cur.execute("""GRANT SELECT(user_id,is_admin,is_super_admin,is_fired,position,permissions,full_name) ON users TO wokker_sales_read_runtime;
                       GRANT SELECT(token_hash,user_id,expires_at) ON sales_sessions TO wokker_sales_read_runtime;
                       GRANT SELECT(key,name,address,territory_manager_id,force_status,sort) ON restaurants TO wokker_sales_read_runtime;
                       GRANT SELECT(restaurant_key,sale_date,total_amount) ON sales_records TO wokker_sales_read_runtime""")
        cur.execute("""INSERT INTO users(login,full_name,position,is_admin,permissions)
                       VALUES('tuu01','Synthetic TU','Территориальный управляющий',true,'{"sales_access":true}')
                       RETURNING user_id""")
        tu = cur.fetchone()[0]
        cur.execute("UPDATE users SET password_hash=(SELECT password_hash FROM users WHERE login='adm01') WHERE user_id=%s",(tu,))
        cur.execute("INSERT INTO users(login,full_name,position) VALUES('test_guest','Synthetic Guest','Тайный гость') RETURNING user_id")
        guest = cur.fetchone()[0]
        cur.execute("INSERT INTO sales_sessions(token_hash,user_id) VALUES(%s,%s),(%s,%s)",
                    (hashlib.sha256(b't'*43).hexdigest(),tu,hashlib.sha256(b'g'*43).hexdigest(),guest))
        cur.execute("""INSERT INTO restaurants(key,name,territory_manager_id,force_status)
                       VALUES('fixture_tu','TU point',%s,'open'),('fixture_closed','Closed point',%s,'closed'),
                             ('office','Офис',%s,'open')""",(tu,tu,tu))
    with psycopg2.connect(SALES,sslrootcert=os.environ["SALES_TLS_CA"]) as conn, conn.cursor() as cur:
        cur.execute("SELECT current_setting('default_transaction_read_only'),has_table_privilege('restaurants','INSERT,UPDATE,DELETE'),has_table_privilege('sales_sessions','INSERT,UPDATE,DELETE'),has_table_privilege('medbook_doctors','SELECT'),has_schema_privilege('public','CREATE'),has_column_privilege('users','password_hash','SELECT'),has_column_privilege('users','medbook','SELECT')")
        assert cur.fetchone() == ("on", False, False, False, False, False, False)
    signer=Ed25519PrivateKey.generate()
    core=process("core",tmp_path,signer)
    reader=None
    try:
        assert wait_ready("core",core)=={"status":"ready"}
        assert wait_ready("bridge",core)=={"status":"ready"}
        reader=process("sales",tmp_path,signer)
        assert wait_ready("sales",reader)=={"status":"ready"}
        owner=portal_login("adm01")
        territory=portal_login("tuu01")
        body={"directory_only":True}
        original=request("core",PATH,body,headers=owner)
        assert request("bridge",PATH,body,headers=owner)==original
        original_tu=request("core",PATH,body,headers=territory)
        assert [x["key"] for x in original_tu["data"]]==["fixture_tu"]
        assert request("bridge",PATH,body,headers=territory)==original_tu
        with psycopg2.connect(OPERATOR) as opdb,opdb.cursor() as cur:
            cur.execute("UPDATE web_sessions SET last_used_at=NOW()-INTERVAL '1 minute' WHERE user_id=%s",(tu,))
            cur.execute("SELECT max(last_used_at) FROM web_sessions WHERE user_id=%s",(tu,))
            old=cur.fetchone()[0]
        assert request("bridge",PATH,body,headers=territory)==original_tu
        with psycopg2.connect(OPERATOR) as opdb,opdb.cursor() as cur:
            cur.execute("SELECT max(last_used_at) FROM web_sessions WHERE user_id=%s",(tu,))
            assert cur.fetchone()[0]>old
        for changes in ({"Origin":"https://invalid.test"},{"Sec-Fetch-Site":"cross-site"}):
            request("bridge",PATH,body,headers={**territory,**changes},status=401)
        request("bridge",PATH,body,headers={**territory,"X-Fixture-Assertion":"fake"},status=403)
        request("bridge",PATH,body,headers={**territory,"Authorization":"Bearer "+"x"*43},status=403)
        request("sales",PATH,body,headers=territory,status=403)
        request("sales",PATH,body,status=403)
        raw=b'{"directory_only":true}'
        challenge=request("sales","/challenge",{})
        proof=assertion(signer,challenge,tu,"territory",["fixture_tu"],raw)
        request("sales",PATH,raw=b'{"directory_only": true}',headers={"X-Fixture-Assertion":proof},status=403)
        assert request("sales",PATH,raw=raw,headers={"X-Fixture-Assertion":proof})==original_tu
        request("sales",PATH,raw=raw,headers={"X-Fixture-Assertion":proof},status=403)
        invalid=assertion(Ed25519PrivateKey.generate(),request("sales","/challenge",{}),tu,"territory",["fixture_tu"],raw)
        request("sales",PATH,raw=raw,headers={"X-Fixture-Assertion":invalid},status=403)
        # A reader restart must invalidate a still-unused old epoch challenge.
        old_proof=assertion(signer,request("sales","/challenge",{}),tu,"territory",["fixture_tu"],raw)
        stop(reader)
        assert request("core",PATH,body,headers=owner)==original
        request("bridge",PATH,body,headers=owner,status=503)
        reader=process("sales",tmp_path,signer)
        assert wait_ready("sales",reader)=={"status":"ready"}
        request("sales",PATH,raw=raw,headers={"X-Fixture-Assertion":old_proof},status=403)
        assert request("bridge",PATH,body,headers=territory)==original_tu
        request("core","/api/portal/logout",{},headers=territory)
        request("bridge",PATH,body,headers=territory,status=401)
        request("core",PATH,body,headers=territory,status=401)
        territory=portal_login("tuu01")
        with psycopg2.connect(OPERATOR) as opdb,opdb.cursor() as cur:
            cur.execute("UPDATE users SET permissions='{}' WHERE user_id=%s",(tu,))
        request("bridge",PATH,body,headers=territory,status=403)
        request("core",PATH,body,headers=territory,status=403)
        with psycopg2.connect(OPERATOR) as opdb,opdb.cursor() as cur:
            cur.execute("UPDATE users SET permissions='{\"sales_access\":true}' WHERE user_id=%s",(tu,))
            cur.execute("UPDATE web_sessions SET last_used_at=NOW()-INTERVAL '31 days' WHERE user_id=%s",(tu,))
        request("bridge",PATH,body,headers=territory,status=401)
        request("core",PATH,body,headers=territory,status=401)
        territory=portal_login("tuu01")
        with psycopg2.connect(OPERATOR) as opdb,opdb.cursor() as cur:
            cur.execute("UPDATE users SET is_fired=true WHERE user_id=%s",(tu,))
        request("bridge",PATH,body,headers=territory,status=401)
        request("core",PATH,body,headers=territory,status=401)
        print("ACTUAL_PORTAL_TOUCH_SCOPE_REVOCATION_AND_EPOCH_BOUND_READER_OK")
    finally:
        if reader is not None:stop(reader)
        stop(core)


if __name__=="__main__":
    if len(sys.argv)!=2 or sys.argv[1] not in DSNS:raise RuntimeError("fixture required")
    child(sys.argv[1])
