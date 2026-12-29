"""Fresh, disposable PostgreSQL17 application bootstrap and scoped runtime.

Never run this harness against a real deployment. It does not import app until
inside separate synthetic operator/runtime processes with fixed local DSNs.
"""
import asyncio
import os
from pathlib import Path
import socket
import subprocess
import sys

import psycopg2
import pytest

MARKER = "WOKKER_DIRECT_MIGRATION_REHEARSAL"
ROOT = Path(__file__).resolve().parents[1]
DB = "wokker_migration_fixture"
ADMIN = "postgresql://wokker_rehearsal_admin:fixture_admin_only@127.0.0.1:5432/" + DB
OPERATOR = "postgresql://wokker_migration_fixture:fixture_operator_only@127.0.0.1:5432/" + DB
RUNTIME = "postgresql://wokker_legacy_runtime:fixture_runtime_only@127.0.0.1:5432/" + DB
LOGIN = {"login": "adm01", "password": "synthetic_app_fixture_only"}


def _guard_child(mode):
    expected = OPERATOR if mode == "operator" else RUNTIME
    if (os.getenv(MARKER) != "1" or os.getenv("DATABASE_URL") != expected
            or os.getenv("RUN_MIGRATIONS") != ("true" if mode == "operator" else "false")
            or os.getenv("ADMIN_PASSWORD") != LOGIN["password"]
            or os.getenv("ADMIN_LOGIN") != LOGIN["login"]
            or (ROOT / ".env").exists()):
        raise RuntimeError("isolated migration fixture required")
    # Python transport isolation for actual application imports/HTTP. Native
    # libpq receives only the fixed local fixture DSN above. Never start the
    # top-level provider/background-worker loop.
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


def _child(mode):
    _guard_child(mode)
    import app
    import db
    role = "wokker_migration_fixture" if mode == "operator" else "wokker_legacy_runtime"
    try:
        # Confirm actual primary pool login before any application operation.
        with db.get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT current_user::text,session_user::text,current_database()")
            assert cur.fetchone() == (role, role, DB)
        if mode == "operator":
            app.run_migrations()
            app.run_migrations()
            print("OPERATOR_BOOTSTRAP_TWICE_OK")
        else:
            asyncio.run(_runtime_routes(app, db))
    finally:
        db.close_pool()


async def _runtime_routes(app, db):
    from aiohttp.test_utils import TestClient, TestServer
    await db.init_async_pool()
    client = TestClient(TestServer(app.app, host="127.0.0.1"))
    await client.start_server()
    try:
        async with db.get_pool().acquire() as conn:
            row = await conn.fetchrow("SELECT current_user::text,session_user::text,current_database()")
            assert tuple(row) == ("wokker_legacy_runtime", "wokker_legacy_runtime", DB)
        # Actual aiohttp application startup/cleanup contexts + public readiness.
        # This is not app.main(), which launches independent provider workers.
        ready = await client.get("/readyz")
        assert ready.status == 200 and (await ready.json()) == {"status": "ready"}

        async def post(path, body=None, token=None, status=200):
            headers = {"Authorization": "Bearer " + token} if token else {}
            response = await client.post(path, json=body or {}, headers=headers)
            assert response.status == status, "unexpected route status: " + path + " " + str(response.status)
            return await response.json()

        # Actual synchronous legacy auth, session issuance, a protected write
        # and a read. No synthetic bypass or monkeypatch of authorization.
        admin = await post("/api/admin/login", LOGIN)
        assert admin["ok"] and admin["is_admin"]
        token = admin["token"]
        assert (await post("/api/admin/me", token=token))["profile"]["is_super_admin"] is True
        point = {"key": "fixture_point", "name": "Synthetic point"}
        assert (await post("/api/admin/restaurant/add", point, token))["ok"]
        await post("/api/admin/restaurant/add", point, token, status=409)
        points = await post("/api/admin/restaurants", token=token)
        assert any(p["key"] == point["key"] for p in points["restaurants"])

        # Actual Control async route with session issuance + versioned write.
        control = await post("/api/control/login", LOGIN)
        ct = control["token"]
        assert any(p["key"] == point["key"] for p in (await post("/api/control/restaurants", token=ct))["restaurants"])
        template = {"title": "Synthetic audit", "category": "audit", "sections": [
            {"title": "Fixture", "questions": [{"text": "Check", "type": "yes_no_na", "weight": 1}]}
        ]}
        created = await post("/api/control/templates/save", template, ct)
        updated = await post("/api/control/templates/save", {**template, "id": created["id"], "version": created["version"]}, ct)
        assert updated["version"] == 2
        items = (await post("/api/control/templates", token=ct))["templates"]
        assert any(p["id"] == created["id"] and p["version"] == 2 for p in items)
        await post("/api/control/logout", token=ct)
        await post("/api/control/templates", token=ct, status=403)

        # Sales uses a distinct session table. No iiko calls or jobs.
        sales = await post("/api/sales/login", LOGIN)
        st = sales["token"]
        assert (await post("/api/sales/me", token=st))["success"]
        await post("/api/sales/logout", token=st)
        await post("/api/sales/me", token=st, status=403)
        await post("/api/auth/logout", token=token)
        await post("/api/admin/me", token=token, status=401)
        print("RUNTIME_HTTP_ROUTES_OK")
    finally:
        await client.close()
        await db.close_async_pool()


def _run_child(mode, tmp_path):
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "PYTHONPATH": str(ROOT),
           "PYTHONDONTWRITEBYTECODE": "1", "ENV": "production", MARKER: "1",
           "DATABASE_URL": OPERATOR if mode == "operator" else RUNTIME,
           "RUN_MIGRATIONS": "true" if mode == "operator" else "false",
           "ADMIN_PASSWORD": LOGIN["password"], "ADMIN_LOGIN": LOGIN["login"]}
    subprocess.run([sys.executable, str(Path(__file__).resolve()), mode],
                   cwd=ROOT, env=env, check=True, timeout=100)


def test_disposable_full_operator_bootstrap_and_representative_runtime(tmp_path):
    if os.getenv(MARKER) != "1":
        pytest.skip("isolated PostgreSQL17 only")
    if os.getenv("DATABASE_URL") != RUNTIME:
        pytest.fail("unexpected database target")
    # Native PostgreSQL client only, known loopback fixture; no real server
    # credential, data, dump, profile, or connection configuration is used.
    with psycopg2.connect(ADMIN) as admin:
        with admin.cursor() as cur:
            cur.execute("SELECT current_database(),current_user::text,current_setting('server_version_num')::integer/10000")
            assert cur.fetchone() == (DB, "wokker_rehearsal_admin", 17)
            cur.execute("CREATE ROLE wokker_migration_fixture LOGIN PASSWORD 'fixture_operator_only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT")
            cur.execute("CREATE ROLE wokker_legacy_runtime LOGIN PASSWORD 'fixture_runtime_only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT")
            cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            cur.execute("GRANT CONNECT ON DATABASE wokker_migration_fixture TO wokker_migration_fixture,wokker_legacy_runtime")
            cur.execute("GRANT USAGE,CREATE ON SCHEMA public TO wokker_migration_fixture")
            cur.execute("GRANT USAGE ON SCHEMA public TO wokker_legacy_runtime")
            cur.execute("CREATE SCHEMA wokker_rehearsal_private")
            cur.execute("CREATE TABLE wokker_rehearsal_private.sentinel (id integer)")
    _run_child("operator", tmp_path)

    with psycopg2.connect(OPERATOR) as op:
        with op.cursor() as cur:
            cur.execute("""SELECT count(*) FILTER (WHERE c.relkind IN ('r','p')),
                          count(*) FILTER (WHERE c.relkind='S'),
                          bool_and(c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user))
                          FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                          WHERE n.nspname='public' AND c.relkind IN ('r','p','S','v','m','i')""")
            tables, sequences, owned = cur.fetchone()
            assert tables > 70 and sequences > 20 and owned is True
            cur.execute("""SELECT count(*),bool_and(p.proowner=(SELECT oid FROM pg_roles WHERE rolname=current_user))
                           FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public'""")
            functions, owned = cur.fetchone()
            assert functions > 0 and owned is True
            cur.execute("SELECT extname FROM pg_extension ORDER BY extname")
            assert cur.fetchall() == [("plpgsql",)]
            cur.execute("SELECT count(*) FROM users")
            assert cur.fetchone() == (1,)
            print(f"STARTUP_SCHEMA: tables={tables} sequences={sequences} functions={functions} extensions=plpgsql")
            # Deliberately only tested route privileges; not an installation
            # or comprehensive production grant manifest.
            cur.execute("REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC")
            cur.execute("""GRANT SELECT ON users,restaurants,control_guest_identity_history,
                            web_sessions,control_sessions,sales_sessions,control_templates,control_template_versions
                            TO wokker_legacy_runtime""")
            cur.execute("GRANT SELECT(restaurant_key,window_text) ON procurement_receiving TO wokker_legacy_runtime")
            cur.execute("GRANT UPDATE(last_seen_at) ON users TO wokker_legacy_runtime")
            cur.execute("GRANT UPDATE(last_used_at) ON web_sessions TO wokker_legacy_runtime")
            cur.execute("GRANT UPDATE(title) ON control_templates TO wokker_legacy_runtime")
            cur.execute("""GRANT INSERT ON restaurants,admin_audit,web_sessions,control_sessions,sales_sessions,
                            control_templates,control_template_versions TO wokker_legacy_runtime""")
            cur.execute("GRANT DELETE ON web_sessions,control_sessions,sales_sessions TO wokker_legacy_runtime")
            cur.execute("GRANT USAGE ON SEQUENCE admin_audit_id_seq,control_templates_id_seq,control_template_versions_id_seq TO wokker_legacy_runtime")
    # No operator credential is in the runtime child's environment. Both
    # independently constructed actual application pools use only RUNTIME.
    _run_child("runtime", tmp_path)
    with psycopg2.connect(RUNTIME) as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT NOT r.rolsuper AND NOT r.rolcreaterole AND NOT r.rolcreatedb
                           AND NOT r.rolreplication AND NOT r.rolbypassrls
                           AND d.datdba<>r.oid AND NOT has_database_privilege(r.oid,d.oid,'CREATE')
                           AND NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid)
                           AND NOT has_schema_privilege(r.oid,'public','CREATE')
                           FROM pg_roles r JOIN pg_database d ON d.datname=current_database()
                           WHERE r.rolname=current_user""")
            assert cur.fetchone() == (True,)
            cur.execute("SELECT count(*) FROM restaurants WHERE key='fixture_point'")
            assert cur.fetchone() == (1,)
            cur.execute("SELECT count(*) FROM control_template_versions")
            assert cur.fetchone() == (2,)
            cur.execute("SELECT (SELECT count(*) FROM web_sessions)+(SELECT count(*) FROM sales_sessions)+(SELECT count(*) FROM control_sessions)")
            assert cur.fetchone() == (0,)
        for sql in ("CREATE TABLE public.runtime_forbidden(id integer)",
                    "ALTER TABLE restaurants ADD COLUMN runtime_forbidden integer",
                    "SELECT * FROM medbook_doctors",
                    "SELECT * FROM wokker_rehearsal_private.sentinel",
                    "SET ROLE wokker_migration_fixture"):
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                with conn.cursor() as cur:
                    cur.execute(sql)
            conn.rollback()


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("operator", "runtime"):
        raise RuntimeError("isolated migration fixture required")
    _child(sys.argv[1])
