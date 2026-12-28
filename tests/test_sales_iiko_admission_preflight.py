"""Read-only admission audit tests on a disposable PG17 database only."""
import os
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg2
from psycopg2 import sql
from psycopg2.extras import RealDictCursor
import pytest

from utils import sales_iiko_admission_preflight as audit

DSN = os.getenv("WOKKER_SALES_ADMISSION_TEST_DSN")
ROLE = "synthetic_sales_probe"
DB = "wokker_sales_admission_preflight_test"
POINT = "synthetic_point"
SCOPE = str(uuid4())
MAP = "a"*64
POLICY = "b"*64
PARAMS = dict(expected_role=ROLE,expected_database=DB,point=POINT,
              day=date(2026,12,25),mapping_sha=MAP,scope=SCOPE,pace_policy_sha=POLICY)
ROOT = Path(__file__).resolve().parents[1]


def assert_no_admission(result):
    assert result["allowed"] is result["live_source_verified"] is result["exclusive_owner_verified"] is False
    assert all(value is not None for value in result.values())
    text = repr(result)
    assert all(value not in text for value in (ROLE,DB,POINT,SCOPE,MAP,POLICY,"synthetic-private-code"))


@pytest.mark.parametrize("changes",[
    dict(scope="arbitrary"),dict(mapping_sha="unsafe"),dict(point="invalid point"),
    dict(day="2026-12-25"),dict(expected_database="../db"),dict(pace_policy_sha="c"*63),
])
def test_bad_input_never_queries(changes):
    class NoQuery:
        def execute(self,*args):raise AssertionError("query attempted")
    result=audit.inspect(NoQuery(),**dict(PARAMS,**changes))
    assert result["status"]=="invalid_scope"
    assert_no_admission(result)


def test_errors_are_coarse():
    class Failure:
        def execute(self,*args):raise RuntimeError("private credential")
    result=audit.inspect(Failure(),**PARAMS)
    assert result["status"]=="unavailable" and "credential" not in repr(result)
    assert_no_admission(result)


@pytest.fixture
def db():
    if not DSN:
        pytest.skip("isolated PG17 fixture only")
    parsed=urlsplit(DSN)
    assert parsed.scheme=="postgresql" and parsed.hostname=="127.0.0.1" and parsed.path=="/"+DB
    assert not parsed.query and not parsed.fragment
    admin=psycopg2.connect(DSN);admin.autocommit=True
    with admin.cursor() as c:
        c.execute("""SELECT current_database(), current_setting('server_version_num')::int,
                     rolsuper, to_regclass('public.restaurants') IS NULL
                     FROM pg_roles WHERE rolname=current_user""")
        dbname,version,superuser,empty=c.fetchone()
        assert dbname==DB and 170000<=version<180000 and superuser is True and empty is True
        c.execute("CREATE ROLE "+ROLE+" LOGIN")  # fixed, isolated fixture identifier
        c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        c.execute("CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text)")
        c.execute("CREATE TABLE public.sales_imports(id integer PRIMARY KEY)")
        c.execute((ROOT/"database/036_sales_iiko_pilot.sql").read_text())
        c.execute((ROOT/"database/037_restaurant_integrations.sql").read_text())
        c.execute((ROOT/"database/039_sales_iiko_card_profiles.sql").read_text())
        c.execute("CREATE TABLE public.wokker_iiko_account_hold(scope uuid PRIMARY KEY, not_before timestamptz NOT NULL DEFAULT '-infinity')")
        c.execute("INSERT INTO public.restaurants VALUES(%s,'Synthetic name','open')",(POINT,))
        c.execute("INSERT INTO public.restaurant_integrations(restaurant_key,iiko_name,iiko_code) VALUES(%s,'Synthetic name','synthetic-private-code')",(POINT,))
        c.execute("INSERT INTO public.sales_iiko_verified(restaurant_key,mapping_sha256,reference_day) VALUES(%s,%s,%s)",(POINT,MAP,PARAMS["day"]))
        c.execute("INSERT INTO public.sales_iiko_snapshots(restaurant_key,sale_date,fingerprint,observed_at) VALUES(%s,%s,%s,now())",(POINT,PARAMS["day"],"c"*64))
        c.execute("INSERT INTO public.wokker_iiko_account_hold(scope) VALUES(%s)",(SCOPE,))
        c.execute("GRANT USAGE ON SCHEMA public TO "+ROLE)
        for table,cols in audit._BASE.items():
            c.execute(sql.SQL("GRANT SELECT ({}) ON public.{} TO {}").format(
                sql.SQL(",").join(map(sql.Identifier,cols)),sql.Identifier(table),sql.Identifier(ROLE)))
    runtime=psycopg2.connect(DSN);runtime.autocommit=True
    with runtime.cursor() as c:
        c.execute(sql.SQL("SET SESSION AUTHORIZATION {}").format(sql.Identifier(ROLE)))
        c.execute("SET search_path TO public")
    runtime.set_session(readonly=True,isolation_level="REPEATABLE READ",autocommit=False)
    try:
        yield admin,runtime
    finally:
        runtime.close()
        with admin.cursor() as c:
            c.execute("DROP TABLE IF EXISTS public.wokker_sales_iiko_read_permit,public.wokker_sales_iiko_read_scope,"
                      "public.wokker_iiko_account_hold,public.sales_iiko_schedule,public.sales_iiko_verified,"
                      "public.sales_iiko_snapshots,public.restaurant_integrations,public.sales_imports,public.restaurants")
            c.execute("REVOKE USAGE ON SCHEMA public FROM "+ROLE)
            c.execute("DROP ROLE "+ROLE)
        admin.close()


def run(runtime, *, timeout="2s", **changes):
    try:
        with runtime.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("SET LOCAL statement_timeout=%s",(timeout,))
            c.execute("SET LOCAL lock_timeout='1s'")
            result=audit.inspect(c,**dict(PARAMS,**changes))
            assert_no_admission(result)
            return result
    finally:
        runtime.rollback()


def execute(admin, cmd, params=()):
    with admin.cursor() as c:c.execute(cmd,params)


def test_actual_readonly_role_and_stored_reference(db):
    admin,runtime=db
    result=run(runtime)
    assert result["status"]=="missing_guard_schema"
    assert result["relations_present"]==6 and result["relations_expected"]==8
    assert result["active_mapped_point"] and result["stored_mapping_matches"] and result["requested_day_reference_exists"]
    assert result["stored_snapshot_observed"] and not result["running_visible"]
    assert run(runtime,timeout="0")["status"]=="unsafe_transaction"
    assert run(runtime,expected_role="wrong_role")["status"]=="blocked_role_or_path"
    assert run(runtime,day=date(2099,1,1))["status"]=="not_closed_day"
    assert run(runtime,mapping_sha="d"*64)["status"]=="stored_mapping_unverified"
    historical=run(runtime,day=date(2026,12,24))
    assert historical["stored_mapping_matches"] and not historical["requested_day_reference_exists"]
    assert not historical["stored_snapshot_observed"]
    execute(admin,"UPDATE public.restaurants SET force_status='closed'")
    assert run(runtime)["status"]=="stored_mapping_unverified"


def test_scope_and_expired_running_still_block(db):
    admin,runtime=db
    assert run(runtime,scope=str(uuid4()))["status"]=="scope_unprovisioned"
    execute(admin,"UPDATE public.wokker_iiko_account_hold SET not_before='infinity'")
    assert run(runtime)["status"]=="legacy_busy_or_paused"
    execute(admin,"UPDATE public.wokker_iiko_account_hold SET not_before='-infinity'")
    execute(admin,"INSERT INTO public.sales_iiko_schedule VALUES(%s,now()-interval '2 hours',%s,'running',NULL,now())",(POINT,str(uuid4())))
    result=run(runtime)
    assert result["status"]=="legacy_busy_or_paused" and result["running_visible"] is True


def test_catalogue_privilege_and_source_visibility_block(db):
    admin,runtime=db
    execute(admin,"GRANT SELECT (reference_day) ON public.sales_iiko_verified TO "+ROLE+" WITH GRANT OPTION")
    assert run(runtime)["status"]=="blocked_catalogue"
    execute(admin,"REVOKE GRANT OPTION FOR SELECT (reference_day) ON public.sales_iiko_verified FROM "+ROLE)
    execute(admin,"GRANT UPDATE (reference_day) ON public.sales_iiko_verified TO "+ROLE)
    assert run(runtime)["status"]=="blocked_catalogue"
    execute(admin,"REVOKE UPDATE (reference_day) ON public.sales_iiko_verified FROM "+ROLE)
    execute(admin,"ALTER TABLE public.sales_iiko_verified ENABLE ROW LEVEL SECURITY")
    result=run(runtime)
    assert result["status"]=="dependency_visibility_unverified" and "stored_mapping_matches" not in result


def test_guard_rls_hidden_active_never_claims_idle(db):
    admin,runtime=db
    # Deliberately minimal catalog-shaped fixture, NOT production provisioning
    # or the entire #767 guard schema. RLS hides one permit from this login.
    execute(admin,"CREATE TABLE public.wokker_sales_iiko_read_scope(scope uuid,pace_policy_sha text,pace_next_start_after timestamptz)")
    execute(admin,"CREATE TABLE public.wokker_sales_iiko_read_permit(scope uuid,state text,kind text,pace_policy_sha text)")
    execute(admin,"ALTER TABLE public.wokker_sales_iiko_read_scope ENABLE ROW LEVEL SECURITY")
    execute(admin,"ALTER TABLE public.wokker_sales_iiko_read_permit ENABLE ROW LEVEL SECURITY")
    execute(admin,"INSERT INTO public.wokker_sales_iiko_read_scope VALUES(%s,%s,'-infinity')",(SCOPE,POLICY))
    execute(admin,"INSERT INTO public.wokker_sales_iiko_read_permit VALUES(%s,'active','preview',%s)",(SCOPE,POLICY))
    for table,cols in audit._GUARD.items():
        with admin.cursor() as c:
            c.execute(sql.SQL("GRANT SELECT ({}) ON public.{} TO {}").format(
                sql.SQL(",").join(map(sql.Identifier,cols)),sql.Identifier(table),sql.Identifier(ROLE)))
    execute(admin,"CREATE POLICY visible_scope ON public.wokker_sales_iiko_read_scope FOR SELECT TO "+ROLE+" USING (true)")
    result=run(runtime)
    assert result["status"]=="guard_visibility_unverified"
    assert result["visible_scope_matches"] and not result["visible_active"] and result["guard_rls_active"]
    assert result["guard_write_grants_candidate"] is False
    for table in (*audit._GUARD,"wokker_iiko_account_hold"):
        execute(admin,"GRANT UPDATE ON public."+table+" TO "+ROLE)
    execute(admin,"GRANT INSERT ON public.wokker_sales_iiko_read_permit TO "+ROLE)
    candidate=run(runtime)
    assert candidate["guard_write_grants_candidate"] and candidate["status"]=="guard_visibility_unverified"
    execute(admin,"CREATE POLICY visible_permit ON public.wokker_sales_iiko_read_permit FOR SELECT TO "+ROLE+" USING (true)")
    result=run(runtime)
    assert result["status"]=="guard_busy_or_paused" and result["visible_active"]
    execute(admin,"UPDATE public.wokker_sales_iiko_read_permit SET state='uncertain'")
    assert run(runtime)["visible_uncertain"] is True
    execute(admin,"ALTER TABLE public.wokker_sales_iiko_read_permit DISABLE ROW LEVEL SECURITY")
    assert run(runtime)["status"]=="blocked_catalogue"


def test_actual_runtime_privileged_role_blocked(db):
    admin,runtime=db
    execute(admin,"ALTER ROLE "+ROLE+" BYPASSRLS")
    assert run(runtime)["status"]=="blocked_role_or_path"


def test_writable_unbounded_or_shadowed_transaction_is_rejected(db):
    admin,runtime=db
    runtime.set_session(readonly=False,isolation_level="REPEATABLE READ")
    assert run(runtime)["status"]=="unsafe_transaction"
    runtime.set_session(readonly=True,isolation_level="READ COMMITTED")
    assert run(runtime)["status"]=="unsafe_transaction"
    runtime.set_session(readonly=True,isolation_level="REPEATABLE READ")
    with runtime.cursor() as c:
        c.execute("SET LOCAL search_path TO public,pg_catalog")
    assert run(runtime)["status"]=="blocked_role_or_path"


def test_dedicated_probe_actual_login_and_negative_raw_access(db):
    """The role plan itself, with a distinct real authenticated login on PG17."""
    import secrets
    from psycopg2 import extensions
    admin, _old_runtime = db
    role="wokker_sales_preview_probe"
    install=ROOT/"docs/sql/wokker-sales-preview-probe.sql"
    reverse=ROOT/"docs/sql/wokker-sales-preview-probe-reversal.sql"
    password=secrets.token_urlsafe(32)
    # Execute SQL file verbatim: its PostgreSQL format('%I', ...) must not
    # be parsed as a psycopg2 client-side placeholder for an empty tuple.
    with admin.cursor() as c:
        c.execute(install.read_text())
    actual=None
    try:
        # Installation cannot accidentally enable a production login.
        with admin.cursor() as c:
            c.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname=%s",(role,))
            assert c.fetchone()==(False,)
            c.execute("""SELECT rolsuper,rolinherit,rolcreaterole,rolcreatedb,
                         rolreplication,rolbypassrls FROM pg_roles WHERE rolname=%s""",(role,))
            assert c.fetchone()==(False,False,False,False,False,False)
            c.execute("SELECT pg_has_role(%s,%s,'MEMBER')",(role,ROLE))
            assert c.fetchone()==(False,)
            c.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(role)),(password,))
        opts=extensions.parse_dsn(DSN)
        opts.update(user=role,password=password)
        actual=psycopg2.connect(**opts)
        result=run(actual,expected_role=role)
        assert result["status"]=="missing_guard_schema" and result["stored_snapshot_observed"]
        assert role not in repr(result)
        # Defaults are conveniences, not security: test denial in a WRITE transaction.
        actual.set_session(readonly=False,isolation_level="READ COMMITTED",autocommit=False)
        with actual.cursor() as c:
            c.execute("SELECT current_user=session_user, current_user, current_schemas(true)")
            assert c.fetchone()==(True,role,["pg_catalog","public"])
        actual.rollback()
        # Verify exact column grants, not only representative negative fields.
        with actual.cursor() as c:
            for table, columns in audit._BASE.items():
                c.execute("""SELECT pg_catalog.has_table_privilege(%s,'SELECT'),
                         pg_catalog.has_table_privilege(%s,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN'),
                         pg_catalog.has_any_column_privilege(%s,'INSERT,UPDATE,REFERENCES')""",
                         ("public."+table,"public."+table,"public."+table))
                assert c.fetchone()==(False,False,False)
                c.execute("""SELECT a.attname FROM pg_catalog.pg_attribute a
                    WHERE a.attrelid=pg_catalog.to_regclass(%s) AND a.attnum>0 AND NOT a.attisdropped
                      AND pg_catalog.has_column_privilege(a.attrelid,a.attnum,'SELECT')
                    ORDER BY a.attname""",("public."+table,))
                assert {x[0] for x in c.fetchall()}==set(columns)
        actual.rollback()
        for query in (
            "SELECT restaurant_email FROM public.restaurant_integrations",
            "SELECT card_mapping FROM public.sales_iiko_verified",
            "SELECT import_id FROM public.sales_iiko_snapshots",
            "SELECT attempt_id FROM public.sales_iiko_schedule",
            "SELECT * FROM public.sales_imports",
            "UPDATE public.sales_iiko_verified SET reference_day=current_date",
            "INSERT INTO public.sales_iiko_verified(restaurant_key,mapping_sha256,reference_day) VALUES ('x','x',current_date)",
            "DELETE FROM public.sales_iiko_schedule",
            "TRUNCATE public.wokker_iiko_account_hold",
            "CREATE TABLE public.probe_forbidden (id int)",
        ):
            with actual.cursor() as c:
                with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                    c.execute(query)
            actual.rollback()
        # Existing public grants must not be added/removed by this plan; if they
        # expose another relation, verification fails rather than imply approval.
        with actual.cursor() as c:
            c.execute("""SELECT count(*) FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
                AND c.relname NOT IN %s
                AND (pg_catalog.has_table_privilege(c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
                  OR pg_catalog.has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))""",
                (tuple(audit._BASE),))
            assert c.fetchone()==(0,)
        actual.rollback()
        # Read-only candidate is never admission, even if a future runtime
        # guard grants writes; this plan intentionally grants none.
        actual.set_session(readonly=True,isolation_level="REPEATABLE READ",autocommit=False)
        assert_no_admission(run(actual,expected_role=role))
    finally:
        if actual is not None:
            actual.close()
        execute(admin,"ALTER ROLE "+role+" NOLOGIN")
        with admin.cursor() as c:
            c.execute(reverse.read_text())
    with admin.cursor() as c:
        c.execute("SELECT count(*) FROM pg_roles WHERE rolname=%s",(role,))
        assert c.fetchone()==(0,)

def test_stored_snapshot_grammar_matches_canonical_worker(db):
    admin,runtime=db
    a,b,c="a"*64,"b"*64,"c"*64
    for fingerprint,observed in (
        (a,True),(a+":"+b,True),(a+":"+b+":"+c,True),
        ("confirmed-empty:"+a+":"+b,True),
        ("confirmed-empty:"+a,False),("confirmed-empty:"+a+":"+b+":"+c,False),
        (a+":"+b+":"+c+":"+a,False),(a.upper(),False),
        (a+":"+b[:-1],False),(a+"::"+b,False),(a+"\n",False),
        (" "+a,False),(a+":"+b+":bad",False),
    ):
        execute(admin,"UPDATE public.sales_iiko_snapshots SET fingerprint=%s",(fingerprint,))
        result=run(runtime)
        assert result["status"]=="missing_guard_schema"
        assert result["stored_snapshot_observed"] is observed
    execute(admin,"UPDATE public.sales_iiko_snapshots SET fingerprint=%s, observed_at=now()+interval '1 hour'",(a+":"+b+":"+c,))
    assert run(runtime)["stored_snapshot_observed"] is False
