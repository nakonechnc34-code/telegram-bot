"""Direct legacy pool tests: synthetic values and disposable PostgreSQL only."""
import asyncio
from hashlib import sha256
import os
from pathlib import Path
import ssl

import asyncpg
import psycopg2
from psycopg2.pool import ThreadedConnectionPool
import pytest

from utils import direct_database_tls as direct
from utils import legacy_pool_tls as supabase

HOST = "pg-fixture.wokker.test"
DB = "legacy_tls_fixture"
RAW = f"postgresql://{direct.ROLE}:fixture_runtime_only@{HOST}:5432/{DB}?sslmode=verify-full"
ROOT = "postgresql://legacy_tls_fixture:fixture_only_password@localhost:5432/legacy_tls_fixture"


@pytest.fixture
def config(monkeypatch, tmp_path):
    for k in supabase._OVERRIDES:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.delenv(supabase.MODE, raising=False)
    monkeypatch.delenv(direct.MODE, raising=False)
    monkeypatch.setenv("RUN_MIGRATIONS", "false")
    for k, v in (("HOST", HOST), ("PORT", "5432"), ("DB", DB), ("MAJOR", "17")):
        monkeypatch.setenv(direct.PREFIX+k, v)
    p = tmp_path / "ca.pem"
    p.write_bytes(b"synthetic-format-only")
    monkeypatch.setenv(direct.PREFIX+"CA_FILE", str(p))
    monkeypatch.setenv(direct.PREFIX+"CA_SHA256", sha256(p.read_bytes()).hexdigest())
    return p


def test_default_off_and_mutually_exclusive(config, monkeypatch):
    assert not direct.enabled()
    target = direct._target(RAW)
    assert target.host == HOST and target.port == 5432
    assert target.major == 17 and target.user == direct.ROLE
    assert "fixture_runtime_only" not in repr(target)
    assert target.sync_kwargs()["sslmode"] == "verify-full"
    monkeypatch.setenv(direct.MODE, "1")
    assert direct.enabled()
    monkeypatch.delenv("RUN_MIGRATIONS")
    with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
        direct.enabled()
    monkeypatch.setenv("RUN_MIGRATIONS", "true")
    with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
        direct.enabled()
    monkeypatch.setenv("RUN_MIGRATIONS", "false")
    monkeypatch.setenv(supabase.MODE, "1")
    with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
        direct.enabled()
    monkeypatch.setenv(direct.MODE, "invalid")
    with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
        direct.enabled()


def test_no_pool_or_fallback_when_migrations_not_separate(config, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_URL", RAW)
    monkeypatch.setattr(db, "_pool", None)
    monkeypatch.setattr(db, "_async_pool", None)
    monkeypatch.setenv(direct.MODE, "1")
    monkeypatch.delenv("RUN_MIGRATIONS")
    calls = []
    def never(*args, **kwargs):
        calls.append("called")
        raise AssertionError("constructor was called")
    monkeypatch.setattr(db, "ThreadedConnectionPool", never)
    monkeypatch.setattr(asyncpg, "create_pool", never)
    monkeypatch.setattr(supabase, "sync_pool", never)
    monkeypatch.setattr(supabase, "async_pool", never)
    with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
        db.init_pool()
    async def reject():
        with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
            await db.init_async_pool()
    asyncio.run(reject())
    assert calls == [] and db._pool is None and db._async_pool is None


@pytest.mark.parametrize("raw", [
    RAW.replace(HOST, "other.wokker.test"), RAW.replace(HOST, "127.0.0.1"),
    RAW.replace(HOST, "x.pooler.supabase.com"), RAW.replace(HOST, "db.x.supabase.co"),
    RAW.replace(":5432", ":6543"), RAW.replace(":5432", ""),
    RAW.replace("/"+DB, "/other"), RAW.replace(direct.ROLE, "postgres"),
    RAW.replace("verify-full", "require"), RAW.replace("?sslmode=verify-full", ""),
    RAW+"&hostaddr=127.0.0.1", RAW+"&options=-c%20search_path%3Dpublic",
    RAW+"&sslrootcert=/tmp/untrusted", "malformed-secret-credential",
])
def test_exact_target_no_fallback(config, raw):
    with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
        direct._target(raw)


def test_wrong_ca_and_pg_environment_fail_closed(config, monkeypatch):
    monkeypatch.setenv("PGHOSTADDR", "127.0.0.1")
    with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
        direct._target(RAW)
    monkeypatch.delenv("PGHOSTADDR")
    config.write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
        direct._target(RAW)


@pytest.fixture
def postgres(config, monkeypatch):
    if os.getenv("LEGACY_POOL_TLS_TEST_ISOLATED") != "1":
        pytest.skip("disposable PostgreSQL only")
    if os.getenv("DATABASE_URL") != ROOT:
        pytest.fail("unexpected isolated PostgreSQL target")
    ca = Path(os.environ["LEGACY_POOL_TLS_TEST_CA"])
    monkeypatch.setenv(direct.PREFIX+"CA_FILE", str(ca))
    monkeypatch.setenv(direct.PREFIX+"CA_SHA256", sha256(ca.read_bytes()).hexdigest())
    monkeypatch.setenv(direct.MODE, "1")
    admin = psycopg2.connect(ROOT)
    admin.autocommit = True
    try:
        with admin.cursor() as cur:
            cur.execute("SHOW server_version_num")
            major = str(int(cur.fetchone()[0]) // 10000)
            assert major in ("16", "17")
            monkeypatch.setenv(direct.PREFIX+"MAJOR", major)
            cur.execute("CREATE ROLE wokker_legacy_runtime LOGIN PASSWORD 'fixture_runtime_only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT")
            cur.execute("CREATE ROLE wokker_fixture_parent NOLOGIN")
            cur.execute("GRANT CONNECT ON DATABASE legacy_tls_fixture TO wokker_legacy_runtime")
            cur.execute("CREATE TABLE public.direct_pool_fixture (id integer PRIMARY KEY)")
            cur.execute("CREATE TABLE public.direct_pool_private_fixture (id integer PRIMARY KEY)")
            cur.execute("GRANT SELECT,INSERT ON public.direct_pool_fixture TO wokker_legacy_runtime")
        yield admin
    finally:
        with admin.cursor() as cur:
            cur.execute("ALTER DATABASE legacy_tls_fixture OWNER TO legacy_tls_fixture")
            cur.execute("REVOKE wokker_fixture_parent FROM wokker_legacy_runtime")
            cur.execute("REVOKE wokker_legacy_runtime FROM wokker_fixture_parent")
            cur.execute("REVOKE CREATE ON DATABASE legacy_tls_fixture FROM wokker_legacy_runtime")
            cur.execute("DROP TABLE IF EXISTS public.direct_pool_fixture, public.direct_pool_private_fixture")
            cur.execute("REVOKE CONNECT ON DATABASE legacy_tls_fixture FROM wokker_legacy_runtime")
            cur.execute("DROP ROLE IF EXISTS wokker_legacy_runtime")
            cur.execute("DROP ROLE IF EXISTS wokker_fixture_parent")
        admin.close()


def _sync():
    pool = direct.sync_pool(RAW, ThreadedConnectionPool)
    try:
        # Force a newly created third physical connection, not just the two
        # initially verified. Never repeat an application mutation.
        conns = [pool.getconn() for _ in range(3)]
        try:
            for conn in conns:
                with conn, conn.cursor() as cur:
                    cur.execute("SELECT current_user::text,ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
                    assert cur.fetchone() == (direct.ROLE, True)
        finally:
            for conn in conns:
                pool.putconn(conn)
    finally:
        pool.closeall()


async def _async():
    pool = await direct.async_pool(RAW, asyncpg.create_pool)
    try:
        async with pool.acquire() as a, pool.acquire() as b, pool.acquire() as c:
            for conn in (a, b, c):
                row = await conn.fetchrow("SELECT current_user::text,ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
                assert tuple(row) == (direct.ROLE, True)
    finally:
        await pool.close()


def test_actual_pools_and_startup_entrypoint(postgres, monkeypatch):
    target = direct._target(RAW)
    sslctx = target.async_kwargs()["ssl"]
    assert sslctx.verify_mode == ssl.CERT_REQUIRED and sslctx.check_hostname
    assert sslctx.minimum_version == ssl.TLSVersion.TLSv1_2
    _sync()
    asyncio.run(_async())
    import db
    monkeypatch.setattr(db, "DB_URL", RAW)
    assert db._pool is None and db._async_pool is None
    try:
        with db.get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT current_user::text")
            assert cur.fetchone() == (direct.ROLE,)
            cur.execute("INSERT INTO public.direct_pool_fixture VALUES (1)")
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            with db.get_conn() as conn, conn.cursor() as cur:
                cur.execute("SELECT id FROM public.direct_pool_private_fixture")
        async def run():
            try:
                await db.init_async_pool()
                async with db.get_pool().acquire() as conn:
                    assert await conn.fetchval("SELECT current_user::text") == direct.ROLE
                    assert await conn.fetchval("SELECT id FROM public.direct_pool_fixture") == 1
                    await conn.execute("INSERT INTO public.direct_pool_fixture VALUES (2)")
                    with pytest.raises(asyncpg.InsufficientPrivilegeError):
                        await conn.fetchval("SELECT id FROM public.direct_pool_private_fixture")
            finally:
                await db.close_async_pool()
        asyncio.run(run())
    finally:
        db.close_pool()


@pytest.mark.parametrize("failure", ["wrong_ca", "wrong_hostname", "wrong_major", "elevated", "membership", "inbound_membership", "database_create", "owner"])
def test_actual_reject_both_drivers(postgres, monkeypatch, failure):
    raw = RAW
    if failure == "wrong_ca":
        p = Path(os.environ["DIRECT_POOL_TLS_WRONG_CA"])
        monkeypatch.setenv(direct.PREFIX+"CA_FILE", str(p))
        monkeypatch.setenv(direct.PREFIX+"CA_SHA256", sha256(p.read_bytes()).hexdigest())
    elif failure == "wrong_hostname":
        wrong = "other-fixture.wokker.test"
        monkeypatch.setenv(direct.PREFIX+"HOST", wrong)
        raw = RAW.replace(HOST, wrong)
    elif failure == "wrong_major":
        monkeypatch.setenv(direct.PREFIX+"MAJOR", "16" if os.environ[direct.PREFIX+"MAJOR"] == "17" else "17")
    else:
        sql = {"elevated": "ALTER ROLE wokker_legacy_runtime CREATEDB",
               "membership": "GRANT wokker_fixture_parent TO wokker_legacy_runtime",
               "inbound_membership": "GRANT wokker_legacy_runtime TO wokker_fixture_parent",
               "database_create": "GRANT CREATE ON DATABASE legacy_tls_fixture TO wokker_legacy_runtime",
               "owner": "ALTER DATABASE legacy_tls_fixture OWNER TO wokker_legacy_runtime"}
        with postgres.cursor() as cur:
            cur.execute(sql[failure])
    with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
        direct.sync_pool(raw, ThreadedConnectionPool)
    async def reject():
        with pytest.raises(RuntimeError, match="^verified direct pool unavailable$"):
            await direct.async_pool(raw, asyncpg.create_pool)
    asyncio.run(reject())
