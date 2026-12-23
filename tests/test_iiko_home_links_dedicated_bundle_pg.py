"""Exact operator bundle + production restricted factory against disposable PG only."""
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg2
from psycopg2 import sql
from psycopg2.extras import RealDictCursor
import pytest

DSN=os.getenv("WOKKER_REVIEW_CONNECTION_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN,reason="dedicated connection fixture required")
ROOT=Path(__file__).resolve().parents[1]


def test_exact_provision_guard_factory(monkeypatch):
    from utils import iiko_review_connection as connection
    endpoint=urlsplit(DSN)
    assert endpoint.scheme=="postgresql" and endpoint.hostname=="127.0.0.1"
    assert endpoint.path=="/wokker_review_connection_test" and not endpoint.query and not endpoint.fragment
    dbname=endpoint.path[1:]
    suffix=uuid4().hex[:12]
    runtime="bundle_runtime_"+suffix
    owner="bundle_owner_"+suffix
    verifier="bundle_guard_"+suffix
    outsider="bundle_out_"+suffix
    fixture_password=uuid4().hex+uuid4().hex  # ephemeral, localhost service only
    test_env={connection.URL_KEY:f"postgresql://{runtime}:{fixture_password}@db.abcdefghijklmnopqrst.supabase.co:5432/{dbname}",
              connection.MODE_KEY:"direct",connection.CA_KEY:"/synthetic/fixture-ca.pem",connection.ROLE_KEY:runtime}
    primary=psycopg2.connect(DSN)
    installer=psycopg2.connect(DSN)
    installer.autocommit=True
    calls=[]
    explicit_session="a"*64
    def open_as(role,**kwargs):
        # No network outside disposable loopback. Only transport is fixture DI;
        # production configuration, identity, witness, ACL and tx logic are real.
        calls.append(kwargs)
        assert kwargs["user"]==runtime and kwargs["sslmode"]=="verify-full"
        assert kwargs["password"]==fixture_password
        # Actually authenticate as the restricted LOGIN. Do not impersonate
        # it with SET ROLE or SET SESSION AUTHORIZATION in this acceptance test.
        return psycopg2.connect(DSN,user=role,password=kwargs["password"])
    opener=lambda **kw:open_as(runtime,**kw)
    def inspect(environ=test_env,openfn=opener):
        with primary,primary.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("SET TRANSACTION READ ONLY")
            c.execute("SET LOCAL statement_timeout='2s'")
            return connection.preflight(c,opener=openfn,environ=environ)
    def clause(cmd,*args):
        with installer.cursor() as c:c.execute(cmd,*args)
    assert inspect({})=="not_configured" and not calls
    with installer.cursor() as c:
        c.execute("SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace")
        assert c.fetchall()==[]
        c.execute("SELECT nspname FROM pg_namespace WHERE nspname IN ('wokker_review_private','wokker_review_acl')")
        assert c.fetchall()==[]
    try:
        # Exact production #547 operator requirements; no test-only policies/grants.
        for role,kind in ((runtime,"LOGIN"),(owner,"NOLOGIN"),(verifier,"NOLOGIN"),(outsider,"LOGIN")):
            if kind=="LOGIN":
                clause(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(role)),(fixture_password,))
            else:
                clause(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
        clause(sql.SQL("GRANT CREATE ON DATABASE {} TO {}").format(sql.Identifier(dbname),sql.Identifier(owner)))
        clause("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,position text,restaurant_key text,
                    is_fired boolean NOT NULL DEFAULT false,is_super_admin boolean NOT NULL DEFAULT false,
                    office_employee boolean DEFAULT false,full_name text,personnel_number text);
                  CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text);
                  CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                  CREATE TABLE public.control_guest_identity_history(user_id bigint PRIMARY KEY);
                  INSERT INTO public.users VALUES (1,'Сотрудник','alpha',false,true,false,'Synthetic actor',NULL),
                   (2,'Сотрудник','alpha',false,false,false,'Synthetic worker','007'),
                   (3,'Сотрудник','beta',false,false,false,'Synthetic other','003');
                  INSERT INTO public.restaurants VALUES ('alpha','A','open'),('beta','B','open')""")
        clause("INSERT INTO public.web_sessions VALUES (%s,1,NOW())",(explicit_session,))
        assert inspect()=="dedicated_candidate"
        # Current user superficially switched but session principal wrong is rejected.
        assert inspect(openfn=lambda **kw:open_as(outsider,**kw))=="operator_review"
        provision=(ROOT/"ops/iiko_home_links/provision.sql").read_text().replace("REPLACE_WITH_VERIFIED_RUNTIME_ROLE",runtime)
        guards=(ROOT/"ops/iiko_home_links/dedicated_guards.sql").read_text().replace(
            "REPLACE_WITH_VERIFIED_RUNTIME_ROLE",runtime).replace("REPLACE_WITH_APPROVED_NOLOGIN_VERIFIER",verifier)
        clause(sql.SQL("SET ROLE {}").format(sql.Identifier(owner)))
        clause(provision)
        clause("RESET ROLE")
        # Partial provisioning cannot become an operational candidate or ready.
        assert inspect()=="operator_review"
        with primary,primary.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("SET LOCAL statement_timeout='2s'")
            with pytest.raises(connection.DedicatedUnavailable):
                with connection.transaction(read_only=True,serializable=False,primary_cur=c,opener=opener,environ=test_env):
                    raise AssertionError("partial migration exposed operational cursor")
        clause(guards)
        assert inspect()=="dedicated_ready"
        # Both operator scripts are repeatable without weakening existing grants.
        clause(guards)
        clause(sql.SQL("SET ROLE {}").format(sql.Identifier(owner)))
        clause(provision)
        clause("RESET ROLE")
        assert inspect()=="dedicated_ready"
        # The exact definer does not accept a superuser temporarily SET ROLE;
        # session_user remains the test operator. No selected code may leave.
        with primary,primary.cursor() as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
            c.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(runtime)))
            c.execute("SELECT * FROM wokker_review_acl.guard_approval(%s,%s,%s,%s)",(1,explicit_session,"alpha",2))
            assert c.fetchall()==[]
        with primary,primary.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("SET LOCAL statement_timeout='2s'")
            with connection.transaction(read_only=False,serializable=True,primary_cur=c,opener=opener,environ=test_env) as low:
                low.execute("SELECT * FROM wokker_review_acl.guard_approval(%s,%s,%s,%s)",(1,"b"*64,"alpha",2))
                assert low.fetchall()==[]
                low.execute("SELECT * FROM wokker_review_acl.guard_approval(%s,%s,%s,%s)",(1,explicit_session,"beta",2))
                assert low.fetchone()=={"eligible":False,"exact_code":None}
                low.execute("SELECT * FROM wokker_review_acl.guard_approval(%s,%s,%s,%s)",(1,explicit_session,"alpha",2))
                assert low.fetchone()=={"eligible":True,"exact_code":"007"}
                low.execute("""INSERT INTO wokker_review_private.roster_link_review
                  (approval_id,actor_uid,base_digest,point_key,organization_id,staff_id,remote_id,code_digest,
                   source_checked_at,effective_from,expires_on)
                  VALUES ('00000000-0000-4000-8000-000000000001',1,repeat('a',64),'alpha',
                    '00000000-0000-4000-8000-000000000002',2,'00000000-0000-4000-8000-000000000003',
                    repeat('b',64),clock_timestamp(),(clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date,
                    (clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date)""")
        with primary,primary.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("SET LOCAL statement_timeout='2s'")
            with connection.transaction(read_only=True,serializable=False,primary_cur=c,opener=opener,environ=test_env) as low:
                low.execute("SELECT count(*) AS n FROM wokker_review_private.roster_link_review")
                assert low.fetchone()["n"]==1
        # Drift: PUBLIC EXECUTE or direct raw public-table SELECT fails inspection.
        clause("GRANT EXECUTE ON FUNCTION wokker_review_acl.guard_approval(bigint,text,text,bigint) TO PUBLIC")
        assert inspect()=="operator_review"
        clause("REVOKE EXECUTE ON FUNCTION wokker_review_acl.guard_approval(bigint,text,text,bigint) FROM PUBLIC")
        clause(sql.SQL("GRANT SELECT(user_id) ON public.users TO {}").format(sql.Identifier(runtime)))
        assert inspect()=="operator_review"
        clause(sql.SQL("REVOKE SELECT(user_id) ON public.users FROM {}").format(sql.Identifier(runtime)))
        assert inspect()=="dedicated_ready"
        # A broken/missing dedicated credential never gets a primary/public fallback.
        before=len(calls)
        with primary,primary.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("SET LOCAL statement_timeout='2s'")
            with pytest.raises(connection.DedicatedUnavailable):
                with connection.transaction(read_only=True,serializable=False,primary_cur=c,opener=opener,environ={}):
                    raise AssertionError("unexpected fallback")
        assert len(calls)==before
    finally:
        primary.close()
        try:
            clause("RESET ROLE")
            clause("DROP SCHEMA IF EXISTS wokker_review_acl CASCADE; DROP SCHEMA IF EXISTS wokker_review_private CASCADE")
            clause("DROP TABLE IF EXISTS public.web_sessions,public.control_guest_identity_history,public.restaurants,public.users CASCADE")
            for role in (runtime,verifier,owner,outsider):
                with installer.cursor() as c:
                    c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s",(role,))
                    if c.fetchone():
                        c.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
                        c.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        finally:
            installer.close()
