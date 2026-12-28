"""Only a disposable PG17 service; never a production migration."""
import os
from pathlib import Path
from contextlib import contextmanager,closing
import psycopg2
import pytest
from psycopg2.errors import RaiseException

DSN="postgresql://ci:ci@127.0.0.1:5432/wokker_push_acl_ci"
pytestmark=pytest.mark.skipif(os.getenv("WOKKER_NOTIFICATION_ACL_CI_DSN")!=DSN,reason="dedicated disposable PG17 only")
SQL=Path("docs/sql")
STAGE=(SQL/"wokker-ios-news-subscription-draft.sql").read_text()
CATALOG=(SQL/"wokker-notification-staff-acl-inventory.sql").read_text()
GUARD=Path("tests/sql/notification-clean-acl-fixture-guard.sql").read_text()

def transaction_body(script,end="COMMIT;"):
    lines=script.splitlines(keepends=True)
    opener="BEGIN;" if end=="COMMIT;" else "BEGIN TRANSACTION READ ONLY;"
    assert sum(l.strip()==opener for l in lines)==1
    assert sum(l.strip()==end for l in lines)==1
    return "".join(l for l in lines if l.strip() not in (opener,end))

@contextmanager
def fixture():
    with closing(psycopg2.connect(DSN)) as conn,conn.cursor() as c:
        c.execute("SELECT current_database(),session_user,current_setting('server_version_num')::int")
        db,user,ver=c.fetchone()
        assert db=="wokker_push_acl_ci" and user=="ci" and 170000<=ver<180000
        # All fixture objects, roles and defaults disappear with the outer rollback.
        c.execute("""CREATE ROLE wk_acl_owner NOLOGIN NOSUPERUSER NOBYPASSRLS;
          CREATE ROLE wk_acl_group NOLOGIN;
          CREATE ROLE anon NOLOGIN;
          CREATE ROLE authenticated NOLOGIN;
          CREATE ROLE authenticator NOLOGIN;
          CREATE ROLE service_role NOLOGIN BYPASSRLS;
          GRANT wk_acl_group TO authenticated;
          GRANT CREATE ON DATABASE wokker_push_acl_ci TO wk_acl_owner;
          CREATE TABLE public.web_sessions(token text PRIMARY KEY);
          ALTER TABLE public.web_sessions ENABLE ROW LEVEL SECURITY;
          INSERT INTO public.web_sessions VALUES ('synthetic');
          CREATE TABLE public.wokker_native_push_devices(id bigint PRIMARY KEY);
          ALTER TABLE public.wokker_native_push_devices ENABLE ROW LEVEL SECURITY;
          INSERT INTO public.wokker_native_push_devices VALUES (1);
          GRANT REFERENCES ON public.web_sessions TO wk_acl_owner;
          SET ROLE wk_acl_owner;""")
        try:yield c
        finally:conn.rollback()

def inventory(c):
    c.execute("SHOW search_path")
    previous=c.fetchone()[0]
    c.execute(transaction_body(CATALOG,"ROLLBACK;"))
    result=c.fetchone()[0]
    c.execute("SELECT set_config('search_path',%s,true)",(previous,))
    return result

def by_object(report,name):
    return next(x for x in report["relations"] if x["object"]==name)

def api(row,role):
    return next(x for x in row["effective_api"] if x["role"]==role)

def legacy(c):
    # No actual employee data. Exact ACL, owner, RLS policy/trigger shape and synthetic contents.
    c.execute("RESET ROLE")
    c.execute("""SELECT c.relname, c.relowner, c.relacl::text,c.relrowsecurity,c.relforcerowsecurity,
      (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid),
      (SELECT count(*) FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal),
      (SELECT count(*) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped)
      FROM pg_class c WHERE c.oid IN ('public.web_sessions'::regclass,'public.wokker_native_push_devices'::regclass)
      ORDER BY c.relname""")
    shape=c.fetchall()
    c.execute("SELECT (SELECT count(*) FROM public.web_sessions),(SELECT count(*) FROM public.wokker_native_push_devices)")
    rows=c.fetchone()
    c.execute("SET ROLE wk_acl_owner")
    return shape,rows

@pytest.mark.parametrize("acl",[
 "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon",
 "ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO wk_acl_group",
 "ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO authenticated",
 "ALTER DEFAULT PRIVILEGES GRANT USAGE ON SEQUENCES TO service_role",
 "ALTER DEFAULT PRIVILEGES GRANT USAGE ON SCHEMAS TO service_role"
])
def test_hostile_defaults_stop_before_stage(acl):
    with fixture() as c:
        before=legacy(c)
        c.execute(acl)
        report=inventory(c)
        assert any(x["creator"]=="wk_acl_owner" and x["grantee"]!="wk_acl_owner" for x in report["default_acl"])
        c.execute("SAVEPOINT before_guard")
        with pytest.raises(RaiseException,match="unsafe default ACL"):c.execute(GUARD)
        c.execute("ROLLBACK TO SAVEPOINT before_guard")
        c.execute("SELECT to_regnamespace('wokker_ios_news')")
        assert c.fetchone()==(None,)
        assert legacy(c)==before

def test_exact_stage_clean_private_and_audit_inherited_column_grant():
    with fixture() as c:
        before=legacy(c)
        c.execute(GUARD)
        c.execute(transaction_body(STAGE))
        # Never change legacy ACL, owner, columns or triggers; only FK internal trigger.
        assert legacy(c)==before
        report=inventory(c)
        info=by_object(report,"wokker_ios_news.subscriptions")
        assert info["owner"]=="wk_acl_owner" and info["rls"] is True
        assert not any(a["select"] or a["column_select"] or a["schema_usage"] for a in info["effective_api"])
        # Direct column ACL via an inherited group; table SELECT still false.
        c.execute("GRANT USAGE ON SCHEMA wokker_ios_news TO wk_acl_group; GRANT SELECT(endpoint) ON wokker_ios_news.subscriptions TO wk_acl_group")
        report=inventory(c)
        a=api(by_object(report,"wokker_ios_news.subscriptions"),"authenticated")
        assert a["schema_usage"] and a["column_select"] and not a["select"]
        assert any(x["object"]=="wokker_ios_news.subscriptions.endpoint" and x["grantee"]=="wk_acl_group" and x["privilege"]=="SELECT" for x in report["explicit_acl"])
        assert any(x["role"]=="authenticated" and x["member_of"]=="wk_acl_group" for x in report["effective_membership"])
        assert legacy(c)==before
        c.execute("SAVEPOINT second_guard")
        with pytest.raises(RaiseException,match="fixture-only guard"):c.execute(GUARD)
        c.execute("ROLLBACK TO SAVEPOINT second_guard")

def test_old_exact_stage_public_revoke_does_not_remove_direct_default_grants():
    with fixture() as c:
        before=legacy(c)
        c.execute("""ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO service_role;
                     ALTER DEFAULT PRIVILEGES GRANT USAGE ON SCHEMAS TO service_role""")
        # Intentionally unguarded repository stage in disposable transaction ONLY.
        c.execute(transaction_body(STAGE))
        report=inventory(c)
        a=api(by_object(report,"wokker_ios_news.subscriptions"),"service_role")
        assert a["schema_usage"] and a["select"]
        c.execute("""INSERT INTO wokker_ios_news.subscriptions(session_key,endpoint,p256dh,auth)
                     VALUES ('synthetic','https://fixture.invalid',repeat('a',87),repeat('a',22))""")
        c.execute("RESET ROLE; SET ROLE service_role")
        c.execute("SELECT count(*) FROM wokker_ios_news.subscriptions")
        assert c.fetchone()==(1,) # No private row values printed; hostile BYPASSRLS.
        c.execute("RESET ROLE; SET ROLE wk_acl_owner")
        assert legacy(c)==before

def test_guard_rejects_non_owner_and_catalog_read_only_transaction():
    with fixture() as c:
        c.execute("RESET ROLE; SAVEPOINT wrong_role")
        with pytest.raises(RaiseException,match="fixture-only guard"):c.execute(GUARD)
        c.execute("ROLLBACK TO SAVEPOINT wrong_role")
        assert CATALOG.startswith("-- READ-ONLY") and "BEGIN TRANSACTION READ ONLY;" in CATALOG and CATALOG.rstrip().endswith("ROLLBACK;")
        # Verify the exact catalogue script on a fresh transaction; this fixture
        # cannot expose committed objects outside the isolated read-only check.
    with closing(psycopg2.connect(DSN)) as conn,conn.cursor() as c:
        conn.autocommit=True
        c.execute(CATALOG)
        c.execute("SELECT to_regnamespace('wokker_ios_news'),to_regclass('public.web_sessions')")
        assert c.fetchone()==(None,None)


def test_public_scoped_defaults_match_observed_shape_and_expose_public_fixture_only():
    """The known public-schema defaults are not global/private defaults.

    This is a throwaway test of exact SQL semantics, not an installer or
    permission to ignore the conservative guard in a live migration.
    """
    with fixture() as c:
        before=legacy(c)
        c.execute("""
            RESET ROLE;
            GRANT CREATE ON SCHEMA public TO wk_acl_owner;
            SET ROLE wk_acl_owner;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon,authenticated,service_role;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon,authenticated,service_role;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO anon,authenticated,service_role;
        """)
        defaults=[x for x in inventory(c)["default_acl"]
                  if x["creator"]=="wk_acl_owner" and x["schema"]=="public"
                  and x["grantee"] in ("anon","authenticated","service_role")]
        # In PG17, 8 table + 3 sequence + 1 function rights for each role.
        assert len(defaults)==36
        assert {x["privilege"] for x in defaults if x["object_type"]=="r"} == {
            "SELECT","INSERT","UPDATE","DELETE","TRUNCATE","REFERENCES","TRIGGER","MAINTAIN"
        }
        c.execute("SAVEPOINT conservative_guard")
        with pytest.raises(RaiseException,match="unsafe default ACL"):
            c.execute(GUARD)
        c.execute("ROLLBACK TO SAVEPOINT conservative_guard")
        # A controlled negative control: the same scoped defaults are applied
        # only to an intentionally disposable public table, not a live object.
        c.execute("CREATE TABLE public.wokker_notification_acl_public_fixture (id integer PRIMARY KEY)")
        c.execute("ALTER TABLE public.wokker_notification_acl_public_fixture ENABLE ROW LEVEL SECURITY")
        report=inventory(c)
        public=by_object(report,"public.wokker_notification_acl_public_fixture")
        for role in ("anon","authenticated","service_role"):
            rights=api(public,role)
            assert all(rights[k] for k in ("select","truncate","trigger","references","maintain"))
        assert any(x["role"]=="authenticated" and x["member_of"]=="wk_acl_group" and x["set"]
                   for x in report["effective_membership"])
        # Exact predecessor creates only new private schema/table. The scoped
        # public defaults do not apply to them on this synthetic PostgreSQL.
        c.execute(transaction_body(STAGE))
        private=by_object(inventory(c),"wokker_ios_news.subscriptions")
        assert private["rls"] is True
        for role in ("anon","authenticated","service_role","authenticator"):
            rights=api(private,role)
            assert not any(rights[k] for k in ("schema_usage","schema_create","select",
                "column_select","truncate","trigger","references","maintain"))
        assert legacy(c)==before
