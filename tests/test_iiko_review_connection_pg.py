"""Dedicated factory tests. No real credentials/provider calls; optional local PG."""
import os
from urllib.parse import urlsplit
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

import psycopg2
from psycopg2 import sql
from psycopg2.extras import RealDictCursor
import pytest

from utils import iiko_review_connection as d

DSN=os.getenv("WOKKER_REVIEW_CONNECTION_TEST_DSN")


def env(role="synthetic_review"):
    return {d.URL_KEY:"postgresql://"+role+":fixture%40token@db.abcdefghijklmnopqrst.supabase.co:5432/wokker_review_connection_test?sslmode=verify-full",
            d.MODE_KEY:"direct",d.CA_KEY:"/fixture/provider-ca.crt",d.ROLE_KEY:role}


@pytest.mark.parametrize("changes",[
    {d.URL_KEY:"postgresql://synthetic_review:secret@db.abcdefghijklmnopqrst.supabase.co:6543/wokker_review_connection_test"},
    {d.URL_KEY:"postgresql://synthetic_review:secret@db.abcdefghijklmnopqrst.supabase.co:5432/wokker_review_connection_test?sslmode=require"},
    {d.URL_KEY:"postgresql://synthetic_review:secret@db.abcdefghijklmnopqrst.supabase.co:5432/wokker_review_connection_test?host=other"},
    {d.URL_KEY:"postgresql://synthetic_review:secret@db.abcdefghijklmnopqrst.supabase.co,evil.example.org:5432/wokker_review_connection_test"},
    {d.URL_KEY:"postgresql://synthetic_review:secret@db.abcdefghijklmnopqrst.supabase.co:5432/wokker_review_connection_test?sslmode=verify-full&sslmode=require"},
    {d.URL_KEY:"postgresql://other:secret@db.abcdefghijklmnopqrst.supabase.co:5432/wokker_review_connection_test"},
    {d.URL_KEY:"postgresql://synthetic_review:%ZZ@db.abcdefghijklmnopqrst.supabase.co:5432/wokker_review_connection_test"},
    {d.URL_KEY:"postgresql://synthetic_review:secret@db.example.org:5432/wokker_review_connection_test"},
    {d.MODE_KEY:"session",d.URL_KEY:"postgresql://synthetic_review.abcdefghijklmnopqrst:secret@aws-0-eu-central-1.pooler.supabase.com.evil.example.org:5432/wokker_review_connection_test"},
    {d.MODE_KEY:"session",d.URL_KEY:"postgresql://synthetic_review.abcdefghijklmnopqrst:secret@wrong.pooler.supabase.com:5432/wokker_review_connection_test"},
    {d.MODE_KEY:"session",d.URL_KEY:"postgresql://synthetic_review.invalid:secret@aws-0-eu-central-1.pooler.supabase.com:5432/wokker_review_connection_test"},
    {d.URL_KEY:""}, {d.CA_KEY:"relative.crt"}, {d.MODE_KEY:"transaction"},
])
def test_config_refuses_ambiguous(changes):
    with pytest.raises(d.InvalidConfiguration) as error:
        d.configuration(dict(env(),**changes))
    assert str(error.value)=="dedicated connection unavailable"


def test_config_no_secret_repr_or_fallback():
    config=d.configuration(env())
    assert config.password=="fixture@token" and config.role=="synthetic_review"
    session=d.configuration(dict(env(),**{d.MODE_KEY:"session",d.URL_KEY:"postgresql://synthetic_review.abcdefghijklmnopqrst:fixture%40token@aws-0-eu-central-1.pooler.supabase.com:5432/wokker_review_connection_test?sslmode=verify-full"}))
    assert session.username=="synthetic_review.abcdefghijklmnopqrst" and session.mode=="session"
    assert all(x not in repr(config) for x in ("fixture","db.abcdefghijklmnopqrst.supabase.co","synthetic_review"))
    assert d.configuration({}) is None and d.preflight(None,environ={})=="not_configured"
    assert d.preflight(None,environ={d.ROLE_KEY:"test"})=="operator_review"
    with pytest.raises(d.DedicatedUnavailable):
        with d.transaction(read_only=True,serializable=False,primary_cur=None,environ=env(),
                           opener=lambda **kw:pytest.fail("must not connect")):pass


def test_transport_technical_cooldown_not_business_failure(monkeypatch):
    cfg=d.configuration(env())
    monkeypatch.setattr(d,"_failed_until",0.)
    monkeypatch.setattr(d,"monotonic",lambda:10.)
    count=[]
    def broken(**kw):
        count.append(1)
        raise psycopg2.OperationalError("SECRET synthetic DSN")
    for _ in range(2):
        with pytest.raises(d.DedicatedUnavailable) as err:
            with d._open(cfg,read_only=True,serializable=False,opener=broken):pass
        assert "SECRET" not in str(err.value)
    assert count==[1]
    monkeypatch.setattr(d,"monotonic",lambda:41.)
    assert d._failed_until==40.
    with pytest.raises(d.DedicatedUnavailable):
        with d._open(cfg,read_only=True,serializable=False,opener=broken):pass
    assert count==[1,1]
    # Business/data integrity failure must not trigger global transport pause.
    monkeypatch.setattr(d,"_failed_until",0.)
    d._note_technical_failure(psycopg2.IntegrityError("synthetic"))
    assert d._failed_until==0.


def test_process_semaphore_failfast(monkeypatch):
    monkeypatch.setattr(d,"_failed_until",0.)
    assert d._slots.acquire(False) and d._slots.acquire(False)
    try:
        with pytest.raises(d.DedicatedUnavailable):
            with d._open(d.configuration(env()),read_only=True,serializable=False,
                         opener=lambda **kw:pytest.fail("no connection when full")):pass
    finally:
        d._slots.release();d._slots.release()


@pytest.mark.skipif(not DSN,reason="dedicated connection PostgreSQL fixture required")
def test_independent_connection_and_actual_role(monkeypatch):
    parsed=urlsplit(DSN)
    assert parsed.scheme=="postgresql" and parsed.hostname=="127.0.0.1" and parsed.path=="/wokker_review_connection_test"
    assert not parsed.query and not parsed.fragment
    role="synthetic_review_"+uuid4().hex[:12];owner="synthetic_owner_"+uuid4().hex[:12]
    settings=env(role)
    admin=psycopg2.connect(DSN);admin.autocommit=True
    with admin.cursor() as c:
        c.execute("""SELECT NOT EXISTS(SELECT 1 FROM pg_namespace
                    WHERE nspname IN ('wokker_review_private','wokker_review_acl','wokker_third_fixture'))
                    AND to_regclass('public.users') IS NULL
                    AND (SELECT rolsuper FROM pg_roles WHERE rolname=current_user)""")
        assert c.fetchone()[0] is True
    opened=[]
    def open_as_runtime(**kw):
        assert kw==dict(host="db.abcdefghijklmnopqrst.supabase.co",port=5432,dbname="wokker_review_connection_test",
                        user=role,password="fixture@token",sslmode="verify-full",
                        sslrootcert="/fixture/provider-ca.crt",connect_timeout=3,
                        application_name="wokker-iiko-review",options="")
        low=psycopg2.connect(DSN);low.autocommit=True
        with low.cursor() as cur:cur.execute(sql.SQL("SET SESSION AUTHORIZATION {}").format(sql.Identifier(role)))
        opened.append(low)
        return low
    def primary(readonly):
        high=psycopg2.connect(DSN)
        high.set_session(readonly=readonly,autocommit=False)
        return high
    def prepare(high):
        cur=high.cursor(cursor_factory=RealDictCursor)
        cur.execute("SET LOCAL statement_timeout='2s'")
        return cur
    monkeypatch.setattr(d,"_failed_until",0.)
    try:
        with admin.cursor() as c:
            c.execute(sql.SQL("CREATE ROLE {} LOGIN; CREATE ROLE {} NOLOGIN").format(sql.Identifier(role),sql.Identifier(owner)))
            c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        with primary(True) as high:
            with prepare(high) as cur:
                assert d.preflight(cur,opener=open_as_runtime,environ=settings)=="dedicated_candidate"
        high.close()
        assert opened and all(conn.closed for conn in opened)
        # The same database NAME without a held independent witness is not proof.
        class FakePrimary:
            def execute(self,*a):pass
            def fetchone(self):return {"safe":True,"held":True,"database":"wokker_review_connection_test"}
        assert d.preflight(FakePrimary(),opener=open_as_runtime,environ=settings)=="operator_review"
        with admin.cursor() as c:
            c.execute(sql.SQL("CREATE SCHEMA wokker_review_private AUTHORIZATION {}; CREATE SCHEMA wokker_review_acl AUTHORIZATION {}").format(sql.Identifier(owner),sql.Identifier(owner)))
            c.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(owner)))
            try:
                c.execute("""CREATE TABLE wokker_review_private.roster_link_review(id int);
                    ALTER TABLE wokker_review_private.roster_link_review ENABLE ROW LEVEL SECURITY;
                    ALTER TABLE wokker_review_private.roster_link_review FORCE ROW LEVEL SECURITY;
                    CREATE FUNCTION wokker_review_acl.guard_approval(bigint,text,text,bigint) RETURNS boolean
                        LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS 'SELECT true';
                    REVOKE ALL ON FUNCTION wokker_review_acl.guard_approval(bigint,text,text,bigint) FROM PUBLIC;
                    REVOKE ALL ON SCHEMA wokker_review_private,wokker_review_acl FROM PUBLIC;
                    REVOKE ALL ON TABLE wokker_review_private.roster_link_review FROM PUBLIC;""")
                c.execute(sql.SQL("""GRANT USAGE ON SCHEMA wokker_review_private,wokker_review_acl TO {r};
                    GRANT SELECT,INSERT ON wokker_review_private.roster_link_review TO {r};
                    GRANT EXECUTE ON FUNCTION wokker_review_acl.guard_approval(bigint,text,text,bigint) TO {r};
                    CREATE POLICY roster_link_read ON wokker_review_private.roster_link_review FOR SELECT TO {r} USING(true);
                    CREATE POLICY roster_link_insert ON wokker_review_private.roster_link_review FOR INSERT TO {r} WITH CHECK(true)
                    """).format(r=sql.Identifier(role)))
            finally:c.execute("RESET ROLE")
        # No manual preflight in this worker is necessary; witness is fresh on
        # each real dedicated connection, even from a bounded RW high cursor.
        with primary(False) as high:
            with prepare(high) as cur:
                with d.transaction(read_only=False,serializable=True,primary_cur=cur,
                                   opener=open_as_runtime,environ=settings) as low:
                    low.execute("INSERT INTO wokker_review_private.roster_link_review VALUES(1)")
        high.close()
        with primary(True) as high:
            with prepare(high) as cur:
                assert d.preflight(cur,opener=open_as_runtime,environ=settings)=="dedicated_ready"
                with d.transaction(read_only=True,serializable=False,primary_cur=cur,
                                   opener=open_as_runtime,environ=settings) as low:
                    low.execute("SELECT count(*) AS n FROM wokker_review_private.roster_link_review")
                    assert low.fetchone()["n"]==1
                    low.execute("SELECT current_setting('search_path') AS path")
                    assert low.fetchone()["path"]=="pg_catalog"
        high.close()
        assert all(conn.closed for conn in opened)
        # API roles may be absent from a plain PG service: test PUBLIC itself.
        with admin.cursor() as c:
            c.execute("GRANT EXECUTE ON FUNCTION wokker_review_acl.guard_approval(bigint,text,text,bigint) TO PUBLIC")
        with primary(True) as high:
            with prepare(high) as cur:
                assert d.preflight(cur,opener=open_as_runtime,environ=settings)=="operator_review"
        high.close()
        with admin.cursor() as c:
            c.execute("REVOKE EXECUTE ON FUNCTION wokker_review_acl.guard_approval(bigint,text,text,bigint) FROM PUBLIC")
            c.execute("ALTER POLICY roster_link_read ON wokker_review_private.roster_link_review USING(false)")
        with primary(True) as high:
            with prepare(high) as cur:
                assert d.preflight(cur,opener=open_as_runtime,environ=settings)=="operator_review"
        high.close()
        with admin.cursor() as c:
            c.execute("ALTER POLICY roster_link_read ON wokker_review_private.roster_link_review USING(true)")
            c.execute("""CREATE SCHEMA wokker_third_fixture;
                CREATE TABLE wokker_third_fixture.unrelated(id int);
                CREATE SEQUENCE wokker_third_fixture.unrelated_seq;
                CREATE FUNCTION wokker_third_fixture.unrelated_fn() RETURNS boolean
                  LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS 'SELECT true';
                REVOKE ALL ON FUNCTION wokker_third_fixture.unrelated_fn() FROM PUBLIC;
                CREATE TABLE wokker_review_private.unrelated(id int);
                CREATE TABLE wokker_review_acl.unrelated(id int);""")
            c.execute(sql.SQL("GRANT USAGE ON SCHEMA wokker_third_fixture TO {}").format(sql.Identifier(role)))
        # Every extra privilege independently blocks a usable connection; revoking
        # only this disposable grant recovers the prior dedicated-ready contract.
        for grant,revoke in (
            ("GRANT SELECT(id) ON wokker_third_fixture.unrelated TO {r}",
             "REVOKE SELECT(id) ON wokker_third_fixture.unrelated FROM {r}"),
            ("GRANT USAGE ON SEQUENCE wokker_third_fixture.unrelated_seq TO {r}",
             "REVOKE USAGE ON SEQUENCE wokker_third_fixture.unrelated_seq FROM {r}"),
            ("GRANT EXECUTE ON FUNCTION wokker_third_fixture.unrelated_fn() TO {r}",
             "REVOKE EXECUTE ON FUNCTION wokker_third_fixture.unrelated_fn() FROM {r}"),
            ("GRANT CREATE ON SCHEMA wokker_third_fixture TO {r}",
             "REVOKE CREATE ON SCHEMA wokker_third_fixture FROM {r}"),
            ("GRANT SELECT ON wokker_review_private.unrelated TO {r}",
             "REVOKE SELECT ON wokker_review_private.unrelated FROM {r}"),
            ("GRANT SELECT ON wokker_review_acl.unrelated TO {r}",
             "REVOKE SELECT ON wokker_review_acl.unrelated FROM {r}"),
        ):
            with admin.cursor() as c:
                c.execute(sql.SQL(grant).format(r=sql.Identifier(role)))
            with primary(True) as high:
                with prepare(high) as cur:
                    assert d.preflight(cur,opener=open_as_runtime,environ=settings)=="operator_review"
                    with pytest.raises(d.DedicatedUnavailable):
                        with d.transaction(read_only=True,serializable=False,primary_cur=cur,
                                           opener=open_as_runtime,environ=settings):pass
            high.close()
            with admin.cursor() as c:
                c.execute(sql.SQL(revoke).format(r=sql.Identifier(role)))
            with primary(True) as high:
                with prepare(high) as cur:
                    assert d.preflight(cur,opener=open_as_runtime,environ=settings)=="dedicated_ready"
            high.close()
        with admin.cursor() as c:
            c.execute("CREATE TABLE public.users(id int)")
            c.execute(sql.SQL("GRANT SELECT ON public.users TO {}").format(sql.Identifier(role)))
        with primary(True) as high:
            with prepare(high) as cur:
                assert d.preflight(cur,opener=open_as_runtime,environ=settings)=="operator_review"
                with pytest.raises(d.DedicatedUnavailable):
                    with d.transaction(read_only=True,serializable=False,primary_cur=cur,
                                       opener=open_as_runtime,environ=settings):pass
        high.close()
    finally:
        for connection in opened:
            if not connection.closed:connection.close()
        with admin.cursor() as c:
            c.execute("RESET ROLE")
            c.execute("DROP SCHEMA IF EXISTS wokker_review_private CASCADE; DROP SCHEMA IF EXISTS wokker_review_acl CASCADE; DROP SCHEMA IF EXISTS wokker_third_fixture CASCADE; DROP TABLE IF EXISTS public.users")
            c.execute(sql.SQL("DROP ROLE IF EXISTS {},{}").format(sql.Identifier(role),sql.Identifier(owner)))
        admin.close()
