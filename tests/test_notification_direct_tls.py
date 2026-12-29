"""No production connections: real disposable PostgreSQL16/17 TLS and sender ACL."""
import asyncio
import base64
import hashlib
import os
from pathlib import Path
import ssl

import asyncpg
import pytest

from utils import wokker_notification_direct_tls as direct
from utils import wokker_notification_startup as news
from utils import wokker_notification_schedule_startup as schedule
from utils import wokker_notification_ios_runtime as ios

DB="legacy_tls_fixture"
ADMIN="postgresql://legacy_tls_fixture:fixture_only_password@localhost:5432/"+DB
ROLES=[
 ("wokker_push_news_sender",news._open_pool,"WOKKER_WORK_NOTIFICATION_DB_CA_PEM"),
 ("wokker_push_schedule_sender",schedule._open_pool,"WOKKER_SCHEDULE_NOTIFICATION_DB_CA_PEM"),
 ("wokker_push_ios_sender",ios._open_pool,"WOKKER_IOS_NOTIFICATION_DB_CA_PEM"),
]


def test_modes_fail_closed():
    assert not direct.direct_mode({})
    assert not direct.direct_mode({direct.FLAG:"0"})
    with pytest.raises(ValueError):
        direct.direct_mode({direct.FLAG:"yes"})
    async def case():
        for role,opener,key in ROLES:
            # Existing legacy path remains default and refuses a direct URL.
            with pytest.raises(ValueError):
                await opener("postgresql://"+role+":fixture@localhost:5432/"+DB,DB,{})
            with pytest.raises(ValueError):
                await opener("postgresql://"+role+":fixture@localhost:5432/"+DB,DB,
                  {direct.FLAG:"1",direct.HOST:"localhost"})
    asyncio.run(case())


@pytest.mark.skipif(os.getenv("NOTIFICATION_DIRECT_TLS_TEST_ISOLATED")!="1",
                    reason="explicit isolated TLS fixture only")
def test_real_3_sender_entrypoints_and_acl():
    ca=Path(os.environ["LEGACY_POOL_TLS_TEST_CA"]).read_text()
    wrong_ca=Path(os.environ["NOTIFICATION_DIRECT_WRONG_CA"]).read_text()
    async def case():
        admin=await asyncpg.connect(ADMIN,ssl=False)
        try:
            assert await admin.fetchval("SELECT current_database()")==DB
            await admin.execute("REVOKE CREATE ON DATABASE legacy_tls_fixture FROM PUBLIC")
            await admin.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            await admin.execute("CREATE SCHEMA private_fixture; CREATE TABLE private_fixture.business(id bigint)")
            await admin.execute("CREATE TABLE public.business(id bigint)")
            await admin.execute("CREATE ROLE fixture_definer NOLOGIN NOINHERIT")
            await admin.execute("CREATE SCHEMA wokker_push_runtime; CREATE SCHEMA wokker_push_schedule; CREATE SCHEMA wokker_work")
            for role,opener,key in ROLES:
                await admin.execute("CREATE ROLE "+role+" LOGIN NOINHERIT PASSWORD 'fixture_sender_only'")
            # Synthetic functions only, with the exact existing lane signatures.
            for schema,fn,role in (
                ("wokker_push_runtime","take_news()","wokker_push_news_sender"),
                ("wokker_push_schedule","take_schedule()","wokker_push_schedule_sender"),
                ("wokker_work","ios_finish(uuid,text)","wokker_push_ios_sender")):
                await admin.execute(f"CREATE FUNCTION {schema}.{fn} RETURNS integer LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS 'SELECT 1'")
                await admin.execute(f"ALTER FUNCTION {schema}.{fn} OWNER TO fixture_definer")
                await admin.execute(f"REVOKE ALL ON FUNCTION {schema}.{fn} FROM PUBLIC")
                await admin.execute(f"GRANT USAGE ON SCHEMA {schema} TO {role}; GRANT EXECUTE ON FUNCTION {schema}.{fn} TO {role}")
            for role,opener,key in ROLES:
                dsn=f"postgresql://{role}:fixture_sender_only@localhost:5432/{DB}?sslmode=verify-full"
                env={direct.FLAG:"1",direct.HOST:"localhost",key:ca,
                     direct.CA_SHA256:hashlib.sha256(ca.encode("ascii")).hexdigest()}
                opts=direct.direct_config(dsn,DB,expected_role=role,env=env,ca_pem=ca,ca_b64=None)
                assert opts["ssl"].check_hostname and opts["ssl"].verify_mode==ssl.CERT_REQUIRED
                assert opts["ssl"].cert_store_stats()["x509_ca"]==1
                assert opts["user"]==role
                for bad in (dsn.replace(role,"postgres"),dsn.replace("@localhost","@other.example"),
                            dsn.replace(":5432",":6543"),dsn.replace("verify-full","require"),
                            dsn.replace(role,role+".abcdefghijklmnopqrst")):
                    with pytest.raises(ValueError):
                        await opener(bad,DB,env)
                with pytest.raises(ValueError):
                    direct.direct_config(dsn,DB,expected_role=role,env=env,ca_pem=ca,
                        ca_b64=base64.b64encode(ca.encode()).decode())
                badenv=dict(env); badenv[key]=wrong_ca
                with pytest.raises(ValueError):
                    await opener(dsn,DB,badenv)
                badenv[direct.CA_SHA256]=hashlib.sha256(wrong_ca.encode("ascii")).hexdigest()
                with pytest.raises((ssl.SSLError,RuntimeError,asyncpg.PostgresError)):
                    await opener(dsn,DB,badenv)
                badenv=dict(env); badenv[direct.HOST]="127.0.0.1"
                with pytest.raises((ssl.SSLError,RuntimeError,asyncpg.PostgresError)):
                    await opener(dsn.replace("@localhost","@127.0.0.1"),DB,badenv)
                plain=await asyncpg.connect(dsn.split("?")[0],ssl=False)
                try:
                    with pytest.raises(RuntimeError):
                        await direct.attest(plain,role,DB)
                finally:
                    await plain.close()
                pool=await opener(dsn,DB,env)
                try:
                    async with pool.acquire() as conn:
                        assert await conn.fetchval("SELECT current_user")==role
                        assert await conn.fetchval("SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
                    # An ACL drift after successful startup cannot pass checkout.
                    await admin.execute("GRANT USAGE ON SCHEMA private_fixture TO "+role)
                    await admin.execute("GRANT SELECT ON private_fixture.business TO "+role)
                    with pytest.raises(RuntimeError):
                        async with pool.acquire():
                            pytest.fail("unsafe ACL")
                    await admin.execute("REVOKE SELECT ON private_fixture.business FROM "+role)
                    await admin.execute("REVOKE USAGE ON SCHEMA private_fixture FROM "+role)
                    async with pool.acquire() as conn:
                        assert await conn.fetchval("SELECT current_user")==role
                    # Other sender function access is explicitly forbidden.
                    await admin.execute("CREATE FUNCTION public.unexpected() RETURNS integer LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS 'SELECT 1'")
                    try:
                        with pytest.raises(RuntimeError):
                            async with pool.acquire():
                                pytest.fail("unexpected public definer")
                    finally:
                        await admin.execute("DROP FUNCTION public.unexpected()")
                    await admin.execute("GRANT fixture_definer TO "+role)
                    try:
                        with pytest.raises(RuntimeError):
                            async with pool.acquire():
                                pytest.fail("unsafe role membership")
                    finally:
                        await admin.execute("REVOKE fixture_definer FROM "+role)
                finally:
                    await pool.close()
            # No business rows are created or mutated by the connection checks.
            assert await admin.fetchval("SELECT count(*) FROM public.business")==0
            assert await admin.fetchval("SELECT count(*) FROM private_fixture.business")==0
        finally:
            await admin.close()
    asyncio.run(case())
