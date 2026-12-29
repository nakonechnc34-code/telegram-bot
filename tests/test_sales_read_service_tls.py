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

MARKER = "WOKKER_SALES_READ_TLS_FIXTURE"
ROOT = Path(__file__).resolve().parents[1]
BASE = "127.0.0.1:5432/wokker_modular_fixture"
ADMIN = "postgresql://wokker_fixture_admin:fixture_admin_only@" + BASE
OPERATOR = "postgresql://wokker_fixture_operator:fixture_operator_only@" + BASE
CORE = "postgresql://wokker_fixture_core:fixture_core_only@" + BASE
SALES = "postgresql://wokker_sales_read_runtime:fixture_sales_only@pg-fixture.wokker.test:5432/wokker_modular_fixture?sslmode=verify-full"
DSNS = {"operator": OPERATOR, "core": CORE, "sales": SALES}
LOGIN = {"login": "adm01", "password": "synthetic_app_fixture_only"}
PORTS = {"core": 18097, "sales": 18098}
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


async def serve(mode):
    from aiohttp import web
    import db
    await db.init_async_pool()
    assert mode=="core"
    import app
    instance=app.app
    runner = web.AppRunner(instance, access_log=None)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "127.0.0.1", PORTS[mode])
        await site.start()
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await db.close_async_pool()
        db.close_pool()


def child(mode):
    guard(mode)
    if mode == "operator":
        import app
        import db
        app.run_migrations()
        db.close_pool()
    else:
        asyncio.run(serve(mode))


def process(mode, tmp_path, overrides=None):
    if mode=="sales":
        p=Path(os.environ["SALES_TLS_CA"])
        env={"PATH":os.environ["PATH"],"HOME":str(tmp_path),"PYTHONPATH":str(ROOT),
             "PYTHONDONTWRITEBYTECODE":"1","RUN_MIGRATIONS":"false",
             "WOKKER_SALES_READ_SERVICE_ENABLED":"1","WOKKER_SALES_READ_SERVICE_DATABASE_URL":SALES,
             "WOKKER_SALES_READ_SERVICE_HOST":"pg-fixture.wokker.test",
             "WOKKER_SALES_READ_SERVICE_DB":"wokker_modular_fixture",
             "WOKKER_SALES_READ_SERVICE_MAJOR":os.environ["SALES_TLS_MAJOR"],
             "WOKKER_SALES_READ_SERVICE_CA_FILE":str(p),
             "WOKKER_SALES_READ_SERVICE_CA_SHA256":hashlib.sha256(p.read_bytes()).hexdigest()}
        env.update(overrides or {})
        return subprocess.Popen([sys.executable,"-m","scripts.sales_read_service"],env=env,cwd=ROOT)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "PYTHONPATH": str(ROOT),
           "PYTHONDONTWRITEBYTECODE": "1", "ENV": "production", MARKER: "1",
           "DATABASE_URL": DSNS[mode], "RUN_MIGRATIONS": "true" if mode == "operator" else "false",
           "ADMIN_PASSWORD": LOGIN["password"], "ADMIN_LOGIN": LOGIN["login"],
           "WOKKER_VENDOR_WORKER_MODE": "off"}
    return subprocess.Popen([sys.executable, str(Path(__file__).resolve()), mode], env=env, cwd=ROOT)


def request(mode, path, body=None, token=None, status=200, headers=None):
    info = ({"Host":"wokkeruser.ru"} if mode=="sales" else {})
    info.update(headers or {})
    if token: info["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        info["Content-Type"] = "application/json"
    req = Request(f"http://127.0.0.1:{PORTS[mode]}{path}", data=data, headers=info)
    try:
        reply = urlopen(req, timeout=3)
    except HTTPError as reply:
        assert reply.code == status, (mode, path, reply.code)
        return json.load(reply)
    with reply:
        assert reply.status == status
        return json.load(reply)


def wait_ready(mode, proc):
    for _ in range(100):
        assert proc.poll() is None, (mode, "process exited")
        try:
            return request(mode, "/readyz")
        except (URLError, TimeoutError):
            time.sleep(.2)
    raise AssertionError("fixture readiness timeout")


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_separate_sales_http_restart_and_shared_revocation(tmp_path):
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
    op = process("operator", tmp_path)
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
                       VALUES('test_tu','Synthetic TU','Территориальный управляющий',true,'{"sales_access":true}')
                       RETURNING user_id""")
        tu = cur.fetchone()[0]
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
    core = process("core", tmp_path)
    sales = None
    try:
        assert wait_ready("core", core) == {"status": "ready"}
        owner = request("core", "/api/admin/login", LOGIN)["token"]
        assert request("core", "/api/admin/restaurant/add", {"key":"fixture_point","name":"Synthetic point"}, owner)["ok"]
        token = request("core", "/api/sales/login", LOGIN)["token"]
        original = request("core", PATH, {"directory_only":True}, token)
        assert any(p["key"]=="fixture_point" for p in original["data"])
        sales = process("sales", tmp_path)
        assert wait_ready("sales", sales)=={"status":"ready"}
        first_pid=sales.pid
        assert request("sales", PATH, {"directory_only":True}, token) == original
        # Real scope and role checks against synthetic assigned / closed / office points.
        tu_original = request("core", PATH, {"directory_only":True}, "t"*43)
        assert [p["key"] for p in tu_original["data"]] == ["fixture_tu"]
        assert request("sales", PATH, {"directory_only":True}, "t"*43) == tu_original
        request("sales", PATH, {}, "g"*43, status=403)
        request("sales", PATH, {}, "a"*43, status=403)
        request("sales", PATH, {}, token, status=403, headers={"X-Wokker-Portal":"sales"})
        request("sales", PATH, {}, token, status=403, headers={"Cookie":"x=y"})
        request("sales", PATH, {}, token, status=403, headers={"Origin":"https://unrelated.invalid"})
        request("sales", PATH, {}, token, status=403, headers={"Host":"wrong.invalid"})
        request("sales", PATH, token=token, status=403)
        assert request("sales", PATH, {}, token)==request("core", PATH, {}, token)
        request("sales", "/api/sales/logout", {}, token, status=403)
        request("sales", "/api/sales/upload", {}, token, status=403)
        # A broader grant after startup must stop the read lane before reading user data.
        with psycopg2.connect(OPERATOR) as opdb, opdb.cursor() as cur:
            cur.execute("GRANT SELECT(password_hash) ON users TO wokker_sales_read_runtime")
        request("sales", PATH, {}, token, status=503)
        with psycopg2.connect(OPERATOR) as opdb, opdb.cursor() as cur:
            cur.execute("REVOKE SELECT(password_hash) ON users FROM wokker_sales_read_runtime")
        assert request("sales", PATH, {"directory_only":True}, token)==original
        stop(sales)
        wrong=Path(os.environ["SALES_TLS_WRONG_CA"])
        refused=process("sales",tmp_path,{"WOKKER_SALES_READ_SERVICE_CA_FILE":str(wrong),
                                          "WOKKER_SALES_READ_SERVICE_CA_SHA256":hashlib.sha256(wrong.read_bytes()).hexdigest()})
        assert refused.wait(timeout=30)==1
        refused=process("sales",tmp_path,{"WOKKER_SALES_READ_SERVICE_HOST":"other-fixture.wokker.test",
                                         "WOKKER_SALES_READ_SERVICE_DATABASE_URL":SALES.replace("pg-fixture","other-fixture")})
        assert refused.wait(timeout=30)==1
        refused=process("sales",tmp_path,{"WOKKER_SALES_READ_SERVICE_ENABLED":"0"})
        assert refused.wait(timeout=10)==0
        assert core.poll() is None
        assert request("core", "/api/admin/me", {}, owner)["profile"]["is_super_admin"] is True
        assert request("core", PATH, {"directory_only":True}, token) == original
        sales = process("sales", tmp_path)
        assert wait_ready("sales", sales)=={"status":"ready"}
        assert first_pid!=sales.pid and core.poll() is None
        assert request("sales", PATH, {"directory_only":True}, token) == original
        request("core", "/api/sales/logout", {}, token)
        request("sales", PATH, {}, token, status=403)
        request("core", PATH, {}, token, status=403)
        print("EXACT_SALES_ROUTE_BEARER_ROLE_READONLY_RESTART_CORE_UNINTERRUPTED_REVOCATION_OK")
    finally:
        if sales is not None: stop(sales)
        stop(core)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in DSNS:
        raise RuntimeError("isolated modular fixture required")
    child(sys.argv[1])
