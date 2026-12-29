"""Disposable PostgreSQL 16/17 proof: non-super legacy DB owner commissions a distinct OFF provisioner.

All passwords and rows are synthetic. Never connect this test to production.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier, Event

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
import pytest

from routes import stoplists_draft as draft


DSN=os.getenv("STOPLIST_DRAFT_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN or os.getenv("STOPLIST_DRAFT_TEST_ISOLATED")!="1",
                              reason="isolated stop-list PostgreSQL fixture not configured")
LEGACY="stoplists_legacy_fixture"
OPERATOR="stoplists_operator_fixture"
WRONG="stoplists_wrong_fixture"
OWNER="wokker_stoplist_plan_owner"
WRITER="wokker_stoplist_plan_writer"
API_ROLES=("anon","authenticated","service_role")
ROLES=(LEGACY,OPERATOR,WRONG,OWNER,WRITER,*API_ROLES)
PASSWORD={"stoplists_legacy_fixture":"legacy_fixture_only_password",
          "stoplists_operator_fixture":"operator_fixture_only_password",
          "stoplists_wrong_fixture":"wrong_fixture_only_password"}
MIGRATION=Path(__file__).resolve().parents[1]/"docs/sql/stoplists-plan-drafts-role-review.sql"
PLAN={"territory":"10","restaurants":["city"],"chat":"-100123","topic":"42","time":"15:30",
      "days":[1,3,7],"report":True,"monitor":True}
UID="a7d4838b-9e7d-4343-a5ea-9c70c1a61677"


@contextmanager
def _connection(role=None):
    cfg=parse_dsn(DSN)
    assert cfg.get("host") in ("127.0.0.1","localhost") and cfg.get("dbname")=="stoplists_draft_test" and cfg.get("user")=="stoplists_fixture"
    if role is not None:
        cfg={**cfg,"user":role,"password":PASSWORD[role]}
    conn=psycopg2.connect(**cfg)
    try:
        with conn:yield conn
    finally:
        conn.close()


def _role_attributes(conn,role):
    with conn.cursor() as cur:
        cur.execute("""SELECT rolsuper,rolcanlogin,rolinherit,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication
                       FROM pg_roles WHERE rolname=%s""",(role,))
        return cur.fetchone()


def _install_as_operator(db):
    # The independent non-super creator gets PostgreSQL's automatic admin-only
    # membership of each new role. Its explicit temporary SET grant is separate.
    with db.cursor() as cur:
        cur.execute("""CREATE ROLE wokker_stoplist_plan_owner NOLOGIN NOINHERIT;
            CREATE ROLE wokker_stoplist_plan_writer NOLOGIN NOINHERIT;
            GRANT wokker_stoplist_plan_owner TO stoplists_operator_fixture
                WITH ADMIN FALSE, INHERIT FALSE, SET TRUE GRANTED BY CURRENT_USER;
            SET LOCAL ROLE wokker_stoplist_plan_owner;
            ALTER DEFAULT PRIVILEGES GRANT ALL ON TABLES TO anon,authenticated,service_role;
            ALTER DEFAULT PRIVILEGES GRANT ALL ON SCHEMAS TO anon,authenticated,service_role;
            RESET ROLE;
            SET LOCAL wokker.stoplist_install_intent='reviewed_off_plan_v1';
            SET LOCAL wokker.stoplist_app_role='stoplists_legacy_fixture';""")
        cur.execute(MIGRATION.read_text())
        cur.execute("""REVOKE wokker_stoplist_plan_owner FROM stoplists_operator_fixture
            GRANTED BY stoplists_operator_fixture""")
        cur.execute("""SELECT r.rolname,m.admin_option,m.inherit_option,m.set_option
            FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
            JOIN pg_roles u ON u.oid=m.member
            WHERE r.rolname IN ('wokker_stoplist_plan_owner','wokker_stoplist_plan_writer')
              AND u.rolname=current_user ORDER BY r.rolname""")
        assert cur.fetchall()==[(OWNER,True,False,False),(WRITER,True,False,False)]


@pytest.fixture
def commissioned(monkeypatch):
    try:
        with _connection() as db,db.cursor() as cur:
            # Fixture bootstrap creates a realistic non-super DB owner with the
            # same elevated attributes as the legacy role; it is not the installer.
            cur.execute("""CREATE ROLE stoplists_legacy_fixture LOGIN CREATEROLE CREATEDB BYPASSRLS
                           PASSWORD 'legacy_fixture_only_password';
                CREATE ROLE stoplists_wrong_fixture LOGIN NOINHERIT PASSWORD 'wrong_fixture_only_password';
                CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
                ALTER DATABASE stoplists_draft_test OWNER TO stoplists_legacy_fixture;""")
            before=_role_attributes(db,LEGACY)
        with _connection(LEGACY) as db,db.cursor() as cur:
            cur.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,
                position text,full_name text);
                CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text,sort integer,territory_manager_id bigint);
                INSERT INTO public.users VALUES (91,true,false,'Владелец','A'),(92,true,false,'Владелец','B'),
                  (10,false,false,'ТУ','Территория A'),(20,false,false,'ТУ','Территория B'),
                  (93,false,false,'HR','HR'),(94,true,true,'Владелец','Уволен');
                INSERT INTO public.restaurants VALUES ('city','Москва-Сити','open',1,10),('other','Океания','open',2,20);
                GRANT USAGE ON SCHEMA public TO stoplists_wrong_fixture;
                GRANT SELECT,UPDATE ON public.users,public.restaurants TO stoplists_wrong_fixture;
                CREATE ROLE stoplists_operator_fixture LOGIN CREATEROLE NOINHERIT
                  PASSWORD 'operator_fixture_only_password';
                GRANT CONNECT ON DATABASE stoplists_draft_test TO stoplists_operator_fixture;
                GRANT CREATE ON DATABASE stoplists_draft_test TO stoplists_operator_fixture WITH GRANT OPTION;""")
        # No access to existing application rows or legacy role for operator.
        with pytest.raises(psycopg2.errors.InsufficientPrivilege),_connection(OPERATOR) as db,db.cursor() as cur:
            cur.execute("SELECT full_name FROM public.users")
        with pytest.raises(psycopg2.errors.InsufficientPrivilege),_connection(OPERATOR) as db,db.cursor() as cur:
            cur.execute("SET ROLE stoplists_legacy_fixture")
        # Actual complete additive migration then rollback; no feature namespace,
        # roles or membership survives, old data/privileges stay unchanged.
        with pytest.raises(RuntimeError,match="fixture rollback"),_connection(OPERATOR) as db:
            _install_as_operator(db)
            raise RuntimeError("fixture rollback")
        with _connection() as db,db.cursor() as cur:
            cur.execute("""SELECT to_regnamespace('wokker_stoplists_plan') IS NULL,
                count(*) FROM pg_roles WHERE rolname IN ('wokker_stoplist_plan_owner','wokker_stoplist_plan_writer')""")
            assert cur.fetchone()==(True,0)
            assert _role_attributes(db,LEGACY)==before
            cur.execute("SELECT count(*) FROM public.users")
            assert cur.fetchone()==(6,)
        # Repeat only in this fully reviewed disposable fixture.
        with _connection(OPERATOR) as db:
            _install_as_operator(db)
        with pytest.raises(psycopg2.errors.InsufficientPrivilege),_connection(OPERATOR) as db,db.cursor() as cur:
            cur.execute("SELECT id FROM wokker_stoplists_plan.plan_drafts")
        # Revoke delegated DB create and retire this operator, no legacy role or
        # DATABASE_URL changes. PostgreSQL may retain automatic admin-only grants.
        with _connection(LEGACY) as db,db.cursor() as cur:
            cur.execute("""REVOKE CREATE,CONNECT ON DATABASE stoplists_draft_test FROM stoplists_operator_fixture;
                ALTER ROLE stoplists_operator_fixture NOLOGIN NOCREATEROLE PASSWORD NULL;""")
        with _connection() as db,db.cursor() as cur:
            assert _role_attributes(db,LEGACY)==before
            assert _role_attributes(db,OPERATOR)==(False,False,False,False,False,False,False)
            cur.execute("""SELECT has_database_privilege('stoplists_operator_fixture',current_database(),'CREATE'),
                has_database_privilege('wokker_stoplist_plan_owner',current_database(),'CREATE'),
                has_database_privilege('wokker_stoplist_plan_writer',current_database(),'CREATE'),
                pg_has_role('stoplists_legacy_fixture','wokker_stoplist_plan_writer','USAGE'),
                pg_has_role('stoplists_legacy_fixture','wokker_stoplist_plan_writer','SET')""")
            assert cur.fetchone()==(False,False,False,False,True)
            cur.execute("""SELECT r.rolname,m.admin_option,m.inherit_option,m.set_option
                FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
                JOIN pg_roles u ON u.oid=m.member
                WHERE r.rolname IN ('wokker_stoplist_plan_owner','wokker_stoplist_plan_writer')
                  AND u.rolname='stoplists_operator_fixture' ORDER BY r.rolname""")
            assert cur.fetchall()==[(OWNER,True,False,False),(WRITER,True,False,False)]
        monkeypatch.setattr(draft,"get_conn",lambda:_connection(LEGACY))
        yield
    finally:
        # All of this runs only on the exact disposable fixture DB.
        with _connection() as db,db.cursor() as cur:
            cur.execute("ALTER DATABASE stoplists_draft_test OWNER TO stoplists_fixture")
            cur.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)",(list(ROLES),))
            present=[x[0] for x in cur.fetchall()]
            if present:
                # Explicitly remove the intentional cross-role default ACLs
                # before DROP OWNED BY multiple roles (PG16/17 catalog issue).
                if "wokker_stoplist_plan_owner" in present and all(r in present for r in ("anon","authenticated","service_role")):
                    cur.execute("ALTER DEFAULT PRIVILEGES FOR ROLE wokker_stoplist_plan_owner REVOKE ALL ON TABLES FROM anon,authenticated,service_role")
                    cur.execute("ALTER DEFAULT PRIVILEGES FOR ROLE wokker_stoplist_plan_owner REVOKE ALL ON SCHEMAS FROM anon,authenticated,service_role")
                names=sql.SQL(",").join(map(sql.Identifier,present))
                cur.execute(sql.SQL("DROP OWNED BY {}").format(names))
                cur.execute(sql.SQL("DROP ROLE {}").format(names))


def test_non_super_operator_retired_and_same_connection_acl(commissioned,monkeypatch):
    body={"id":UID,"revision":0,"plan":PLAN}
    with monkeypatch.context() as patch:
        patch.setattr(draft,"get_conn",lambda:_connection(WRONG))
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            draft.save_draft(91,body)
    assert draft.list_drafts(91)=={"drafts":[],"active":False}
    # The route itself must fail bounded if a conflicting legacy lock holds.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with _connection(LEGACY) as db,db.cursor() as cur:
            cur.execute("UPDATE public.users SET is_super_admin=is_super_admin WHERE user_id=91")
            waiting=pool.submit(draft.save_draft,91,body)
            with pytest.raises(psycopg2.errors.LockNotAvailable):waiting.result(timeout=4)
    assert draft.list_drafts(91)=={"drafts":[],"active":False}
    assert draft.save_draft(91,body)=={"id":UID,"revision":1,"saved":True,"active":False}
    assert draft.save_draft(91,body)["revision"]==1
    assert draft.list_drafts(92)=={"drafts":[],"active":False}
    with pytest.raises(draft.RevisionConflict):draft.save_draft(92,body)
    # Hostile Data API defaults are removed by exact review migration.
    for role in API_ROLES:
        with pytest.raises(psycopg2.errors.InsufficientPrivilege),_connection() as db,db.cursor() as cur:
            cur.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
            cur.execute("SELECT id FROM wokker_stoplists_plan.plan_drafts")
    # Legacy owner continues to hold its old DB privileges, but no direct
    # inheritance on the newly created private table.
    with pytest.raises(psycopg2.errors.InsufficientPrivilege),_connection(LEGACY) as db,db.cursor() as cur:
        cur.execute("SELECT id FROM wokker_stoplists_plan.plan_drafts")
    for statement in (
        "SELECT full_name FROM public.users",
        "UPDATE public.users SET is_super_admin=TRUE",
        "UPDATE public.restaurants SET force_status='closed'",
        "UPDATE wokker_stoplists_plan.plan_drafts SET owner_user_id=92",
        "DELETE FROM wokker_stoplists_plan.plan_drafts",
        "ALTER TABLE wokker_stoplists_plan.plan_drafts ADD COLUMN invalid text",
    ):
        with pytest.raises(psycopg2.errors.InsufficientPrivilege),_connection(LEGACY) as db,db.cursor() as cur:
            draft._plan_scope(cur,91)
            cur.execute(statement)
    assert draft.list_drafts(91)["drafts"][0]["revision"]==1


def test_owner_restaurant_locks_survive_switch_and_concurrent_revision(commissioned,monkeypatch):
    body={"id":UID,"revision":0,"plan":PLAN}
    locked,release=Event(),Event()
    original=draft._plan_scope
    def pause(cur,actor):
        original(cur,actor)
        locked.set()
        assert release.wait(5)
    with monkeypatch.context() as patch,ThreadPoolExecutor(max_workers=1) as pool:
        patch.setattr(draft,"_plan_scope",pause)
        submitted=pool.submit(draft.save_draft,91,body)
        try:
            assert locked.wait(5)
            for statement in ("UPDATE public.users SET is_super_admin=FALSE WHERE user_id=91",
                              "UPDATE public.restaurants SET force_status='closed' WHERE key='city'"):
                with pytest.raises(psycopg2.errors.LockNotAvailable),_connection(LEGACY) as db,db.cursor() as cur:
                    cur.execute("SET LOCAL lock_timeout='200ms'")
                    cur.execute(statement)
        finally:
            release.set()
        assert submitted.result(timeout=8)["revision"]==1
    with _connection(LEGACY) as db,db.cursor() as cur:
        cur.execute("UPDATE public.restaurants SET force_status='closed' WHERE key='city'")
    with pytest.raises(ValueError):draft.save_draft(91,{**body,"revision":1})
    assert draft.list_drafts(91)["drafts"][0]["needs_recheck"] is True
    with _connection(LEGACY) as db,db.cursor() as cur:
        cur.execute("UPDATE public.restaurants SET force_status='open' WHERE key='city'")
        cur.execute("UPDATE public.users SET is_super_admin=FALSE WHERE user_id=91")
    with pytest.raises(PermissionError):draft.save_draft(91,{**body,"revision":1})
    with _connection(LEGACY) as db,db.cursor() as cur:
        cur.execute("UPDATE public.users SET is_super_admin=TRUE WHERE user_id=91")
    barrier=Barrier(2)
    def both(cur,actor):
        original(cur,actor)
        barrier.wait(timeout=5)
    def update(topic):
        try:return draft.save_draft(91,{**body,"revision":1,"plan":{**PLAN,"topic":topic}})
        except draft.RevisionConflict:return "conflict"
    with monkeypatch.context() as patch,ThreadPoolExecutor(max_workers=2) as pool:
        patch.setattr(draft,"_plan_scope",both)
        result=[f.result(timeout=8) for f in (pool.submit(update,"43"),pool.submit(update,"44"))]
    assert sum(r=="conflict" for r in result)==1
    assert [r["revision"] for r in result if isinstance(r,dict)]==[2]
    assert draft.list_drafts(91)["drafts"][0]["revision"]==2
