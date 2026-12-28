"""Read-only startup audit: never use production connections or senders."""
import asyncio
from contextlib import contextmanager, closing
import json
import os

import asyncpg
import psycopg2
import pytest

from utils import wokker_notification_pool_audit as audit

DSN="postgresql://ci:ci@127.0.0.1:5432/wokker_push_pool_audit_ci"
ROLE_DSN="postgresql://wk_audit_app:lab-only@127.0.0.1:5432/wokker_push_pool_audit_ci"
EXACT="25dd6d7f-7d50-47d1-82bb-590fa6197e42"


def record(identity="private-role", **changes):
    return {**{k:True for k in audit.BOOL_FIELDS},
            **{k:0 for k in audit.COUNT_FIELDS},
            "role_name":identity,"session_name":identity,"database_name":"private-db",
            **changes}


def test_only_canonical_explicit_run_id():
    assert audit.run_id({}) is None
    assert audit.run_id({audit.ENABLE:"1",audit.RUN_ID:"invalid"}) is None
    assert audit.run_id({audit.ENABLE:"1",audit.RUN_ID:EXACT.upper()}) is None
    assert audit.run_id({audit.ENABLE:"1",audit.RUN_ID:EXACT})==EXACT


def test_summary_redacts_identities_and_config_values():
    env={"DATABASE_URL":"private-dsn","WOKKER_IOS_NEWS_PILOT_LOGIN":"private-pilot",
         "WOKKER_NOTIFICATION_V7_ANDROID_VERSION":"19",
         "WOKKER_NOTIFICATION_UNIFIED":"private-bad-value",
         "WOKKER_WORK_PUSH_STAFF_DELIVERY":"1"}
    s=record()
    result=audit.summarize(s,s,env)
    encoded=json.dumps(result)
    assert "private" not in encoded and "DATABASE_URL" not in encoded
    assert result["identities_equal"] and result["catalogues_equal"] and result["roles_safe"]
    assert result["status"]=="missing_catalogue"
    assert result["flags"]["WOKKER_NOTIFICATION_UNIFIED"]=="invalid"
    assert result["flags"]["WOKKER_WORK_PUSH_STAFF_DELIVERY"]=="on"
    assert result["flags"]["android_v19_selected"] is True
    assert result["flags"]["pilot_restricted_configuration_present"] is True
    assert audit.summarize(s,record("other-role"),{})["status"]=="blocked_pool_identity"
    untrusted=record(not_bypassrls=False)
    assert audit.summarize(untrusted,untrusted,{})["status"]=="blocked_pool_role"
    with pytest.raises(ValueError):
        audit.summarize(record(runtime_schema_usage="private"),s,{})
    complete=record(relations_present=19,roles_present=6,columns_present=8,
                    portal_functions_present=5,portal_functions_executable=5)
    assert audit.summarize(complete,complete,{})["status"]=="catalogue_present_review_required"


def test_disabled_and_repeated_marker_never_open_pool(monkeypatch,caplog):
    monkeypatch.delenv(audit.ENABLE,raising=False)
    asyncio.run(audit.run(None))
    monkeypatch.setenv(audit.ENABLE,"1")
    monkeypatch.setenv(audit.RUN_ID,EXACT)
    monkeypatch.setattr(audit,"mark_once",lambda *_:False)
    def denied():
        raise AssertionError("database opened unexpectedly")
    monkeypatch.setattr(audit,"inspect_sync",denied)
    asyncio.run(audit.run(None))
    assert "unavailable" not in caplog.text


@pytest.mark.skipif(os.getenv("WOKKER_PUSH_POOL_AUDIT_CI_DSN")!=DSN,reason="dedicated throwaway PG17 only")
def test_actual_two_connection_roles_and_catalogue():
    with closing(psycopg2.connect(DSN)) as admin, admin.cursor() as c:
        admin.autocommit=True
        c.execute("SELECT current_database(),session_user,current_setting('server_version_num')::int")
        db,role,version=c.fetchone()
        assert db=="wokker_push_pool_audit_ci" and role=="ci" and 170000<=version<180000
        c.execute("""
            CREATE ROLE wk_audit_app LOGIN PASSWORD 'lab-only' NOSUPERUSER NOBYPASSRLS;
            CREATE ROLE wokker_work_portal NOLOGIN NOSUPERUSER NOBYPASSRLS;
            GRANT wokker_work_portal TO wk_audit_app;
            CREATE TABLE public.wokker_native_push_devices(id integer PRIMARY KEY);
            ALTER TABLE public.wokker_native_push_devices ENABLE ROW LEVEL SECURITY;
            GRANT SELECT ON public.wokker_native_push_devices TO wk_audit_app;
            CREATE SCHEMA wokker_work;
            GRANT USAGE ON SCHEMA wokker_work TO wokker_work_portal;
            CREATE FUNCTION wokker_work.windows() RETURNS integer LANGUAGE sql AS 'SELECT 0';
            REVOKE ALL ON FUNCTION wokker_work.windows() FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION wokker_work.windows() TO wokker_work_portal;
        """)
        try:
            @contextmanager
            def role_connection():
                with closing(psycopg2.connect(ROLE_DSN)) as conn:
                    yield conn
                    # Audit must return connection without a transaction.
                    assert conn.get_transaction_status()==psycopg2.extensions.TRANSACTION_STATUS_IDLE
            s=audit.inspect_sync(role_connection)
            async def check():
                pool=await asyncpg.create_pool(ROLE_DSN,min_size=1,max_size=1,statement_cache_size=0)
                try:
                    return await audit.inspect_async(pool)
                finally:
                    await pool.close()
            a=asyncio.run(check())
            result=audit.summarize(s,a,{})
            assert result["identities_equal"] and result["catalogues_equal"] and result["roles_safe"]
            assert result["status"]=="missing_catalogue"
            assert result["sync"]["relations_present"]==1
            assert result["sync"]["roles_present"]==1
            assert result["sync"]["runtime_rls_active"]==1
            assert result["sync"]["portal_inherited"]
            assert result["sync"]["portal_functions_executable"]==1
            assert "wk_audit_app" not in json.dumps(result)
            c.execute("SELECT count(*) FROM public.wokker_native_push_devices")
            assert c.fetchone()==(0,)
        finally:
            c.execute("""
                DROP SCHEMA wokker_work CASCADE;
                DROP TABLE public.wokker_native_push_devices;
                DROP ROLE wk_audit_app;
                DROP ROLE wokker_work_portal;
            """)
