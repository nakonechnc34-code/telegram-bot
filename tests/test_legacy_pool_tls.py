"""Synthetic and disposable PostgreSQL verified-pool TLS tests only."""
import asyncio
import os
from dataclasses import replace
from pathlib import Path
import ssl
import pytest
import psycopg2
from psycopg2.pool import ThreadedConnectionPool
import asyncpg
from utils import legacy_pool_tls as strict

HOST="aws-0-test-1.pooler.supabase.com"
PROJECT="a"*20
RAW=f"postgresql://postgres.{PROJECT}:synthetic-fixture@{HOST}:6543/postgres"

@pytest.fixture
def pins(monkeypatch):
    for k in strict._OVERRIDES:monkeypatch.delenv(k,raising=False)
    monkeypatch.setenv(strict.HOST_ENV,HOST)
    monkeypatch.setenv(strict.PROJECT_ENV,PROJECT)
    monkeypatch.setenv(strict.DB_ENV,"postgres")
    monkeypatch.delenv(strict.MODE,raising=False)
    monkeypatch.setattr(strict.ca,"validated_path",lambda:str(Path(__file__).resolve().parents[1]/"certs/supabase-prod-ca-2021.crt"))

def test_off_and_exact_target_both_driver_modes(pins,monkeypatch):
    assert not strict.enabled()
    target=strict._target(RAW)
    assert target.port==6543 and target.host==HOST
    assert "synthetic-fixture" not in repr(target)
    sync=target.sync_kwargs()
    assert sync["port"]==6543 and sync["sslmode"]=="verify-full" and sync["gssencmode"]=="disable"
    asynchronous=target.async_kwargs()
    assert asynchronous["port"]==6543 and asynchronous["ssl"].check_hostname
    assert asynchronous["ssl"].verify_mode==ssl.CERT_REQUIRED
    assert asynchronous["ssl"].minimum_version==ssl.TLSVersion.TLSv1_2
    assert strict._target(RAW.replace(":6543",":5432")).port==5432
    monkeypatch.setenv(strict.MODE,"1")
    assert strict.enabled()

@pytest.mark.parametrize("raw",[
    RAW.replace(HOST,"other.pooler.supabase.com"),
    RAW.replace(HOST,"db."+PROJECT+".supabase.co"),
    RAW.replace(":6543",":6432"),
    RAW.replace("postgres."+PROJECT,"another."+PROJECT),
    RAW.replace("/postgres","/other"),
    RAW+"?sslmode=disable",RAW+"?hostaddr=127.0.0.1",RAW+"?service=other",
    RAW+"?options=-c%20search_path%3Dpublic",RAW+"?sslrootcert=/tmp/untrusted",
    RAW+"?connect_timeout=60", "malformed-secret-credential"])
def test_target_refuses_substitution_and_unknown_options(pins,raw):
    with pytest.raises(RuntimeError,match="^verified legacy pool unavailable$"):
        strict._target(raw)

def test_environment_override_and_bad_root_fail_closed(pins,monkeypatch):
    monkeypatch.setenv("PGHOSTADDR","127.0.0.1")
    with pytest.raises(RuntimeError):strict._target(RAW)
    monkeypatch.delenv("PGHOSTADDR")
    monkeypatch.setattr(strict.ca,"validated_path",lambda:(_ for _ in ()).throw(ValueError("secret")))
    with pytest.raises(RuntimeError,match="^verified legacy pool unavailable$"):strict._target(RAW)

def test_pool_constructors_preserve_bounds_and_never_fallback(pins):
    def sync(min_size,max_size,**kwargs):
        assert (min_size,max_size)==(2,20) and kwargs["port"]==6543 and kwargs["sslmode"]=="verify-full"
        return "fixture"
    async def asynchronous(**kwargs):
        assert (kwargs["min_size"],kwargs["max_size"],kwargs["statement_cache_size"])==(2,10,0)
        assert kwargs["port"]==6543 and kwargs["ssl"].check_hostname
        return "fixture"
    assert strict.sync_pool(RAW,sync)=="fixture"
    assert asyncio.run(strict.async_pool(RAW,asynchronous))=="fixture"
    calls=[]
    def broken(*args,**kwargs):
        calls.append(True)
        raise ValueError("secret")
    with pytest.raises(RuntimeError,match="^verified legacy pool unavailable$"):strict.sync_pool(RAW,broken)
    assert len(calls)==1

def test_db_default_mode_uses_unchanged_legacy_constructor(pins,monkeypatch):
    import db
    calls=[]
    monkeypatch.setattr(db,"_pool",None)
    monkeypatch.setattr(db,"DB_URL",RAW)
    monkeypatch.setattr(db,"ThreadedConnectionPool",lambda *a,**kw:calls.append((a,kw)) or object())
    db.init_pool()
    assert calls==[((2,20,RAW),{})]
    monkeypatch.setattr(db,"_pool",None)
    monkeypatch.setenv(strict.MODE,"1")
    db.init_pool()
    assert calls[-1][0]==(2,20) and calls[-1][1]["sslmode"]=="verify-full"

@pytest.fixture
def actual():
    if os.getenv("LEGACY_POOL_TLS_TEST_ISOLATED")!="1":
        pytest.skip("isolated TLS fixture not available")
    path=Path(os.environ["LEGACY_POOL_TLS_TEST_CA"])
    assert path.is_absolute() and path.is_file()
    return strict._Target("localhost",5432,"legacy_tls_fixture","legacy_tls_fixture","fixture_only_password",str(path),"legacy_tls_fixture")

def test_actual_verified_tls_both_drivers_and_wrong_hostname(actual):
    assert strict._sync_read(actual,91,"SELECT 1 WHERE %s=91")== (True,"yes")
    assert asyncio.run(strict._async_read(actual,91,"SELECT 1 WHERE %s=91"))==(True,"yes")
    wrong=replace(actual,host="127.0.0.1")
    with pytest.raises(psycopg2.OperationalError):
        strict._sync_read(wrong,91,"SELECT 1 WHERE %s=91")
    with pytest.raises((ssl.SSLError,asyncpg.PostgresError,OSError)):
        asyncio.run(strict._async_read(wrong,91,"SELECT 1 WHERE %s=91"))

def test_actual_preflight_success_and_flags_do_not_change(actual,monkeypatch):
    monkeypatch.setattr(strict,"_target",lambda raw:actual)
    monkeypatch.delenv(strict.MODE,raising=False)
    outcome=asyncio.run(strict.preflight("fixture",91,"SELECT 1 WHERE %s=91"))
    assert outcome==strict._result("verified",qualified=True,sync=True,asynchronous=True,
        sync_backend="yes",async_backend="yes",identity=True)
    assert not strict.enabled()
    monkeypatch.setenv(strict.MODE,"1")
    assert asyncio.run(strict.preflight("fixture",91,"SELECT 1 WHERE %s=91"))==strict._result("mode_active")

def _terminate(target,pid):
    with psycopg2.connect(**target.sync_kwargs()) as conn,conn.cursor() as cur:
        cur.execute("SELECT pg_terminate_backend(%s,5000)",(pid,))
        assert cur.fetchone()[0]
    conn.close()

def test_actual_strict_sync_pool_safe_read_recovery(actual,monkeypatch):
    import db
    pool=ThreadedConnectionPool(1,1,**actual.sync_kwargs())
    monkeypatch.setattr(db,"_pool",pool)
    try:
        with db.get_conn() as conn,conn.cursor() as cur:
            assert conn.info.ssl_in_use
            cur.execute("SELECT pg_backend_pid()")
            pid=cur.fetchone()[0]
        _terminate(actual,pid)
        try:
            with db.get_conn() as conn,conn.cursor() as cur:
                cur.execute("SELECT 1")
                assert cur.fetchone()[0]==1
        except psycopg2.Error:
            pass
        with db.get_conn() as conn,conn.cursor() as cur:
            assert conn.info.ssl_in_use
            cur.execute("SELECT 1")
            assert cur.fetchone()[0]==1
    finally:
        pool.closeall()

def test_actual_strict_async_pool_safe_read_recovery(actual):
    async def run():
        pool=await asyncpg.create_pool(**actual.async_kwargs(),min_size=1,max_size=1,statement_cache_size=0)
        try:
            async with pool.acquire(timeout=3) as conn:
                pid=await conn.fetchval("SELECT pg_backend_pid()")
            _terminate(actual,pid)
            try:
                async with pool.acquire(timeout=3) as conn:
                    assert await conn.fetchval("SELECT 1")==1
            except (asyncpg.PostgresError,asyncpg.InterfaceError,ConnectionError):
                pass
            async with pool.acquire(timeout=3) as conn:
                assert await conn.fetchval("SELECT 1")==1
                assert await conn.fetchval("SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()") is True
        finally:
            await pool.close()
    asyncio.run(run())
