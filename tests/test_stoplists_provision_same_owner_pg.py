"""Disposable PG16/17 same-owner fallback, no production connections."""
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
LEGACY="postgres"
WRONG="stoplists_wrong_fixture"
OWNER="wokker_stoplist_plan_owner"
WRITER="wokker_stoplist_plan_writer"
API_ROLES=("anon","authenticated","service_role")
ROLES=(LEGACY,WRONG,OWNER,WRITER,*API_ROLES)
PASSWORD={"postgres":"legacy_fixture_only_password",
          "stoplists_wrong_fixture":"wrong_fixture_only_password"}
MIGRATION=Path(__file__).resolve().parents[1]/"docs/sql/stoplists-plan-drafts-same-owner-review.sql"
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


def _legacy_state(db):
    with db.cursor() as cur:
        cur.execute("""SELECT oid,rolname,rolsuper,rolcanlogin,rolinherit,rolbypassrls,
            rolcreaterole,rolcreatedb,rolreplication FROM pg_roles WHERE rolname='postgres'""")
        roles=cur.fetchall()
        cur.execute("""SELECT n.nspname,c.relname,c.relowner,c.relacl::text FROM pg_class c
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'
            ORDER BY c.relname""")
        rels=cur.fetchall()
        cur.execute("SELECT * FROM public.users ORDER BY user_id")
        users=cur.fetchall()
        cur.execute("SELECT * FROM public.restaurants ORDER BY key")
        restaurants=cur.fetchall()
        cur.execute("SELECT defaclrole,defaclnamespace,defaclobjtype,defaclacl::text FROM pg_default_acl ORDER BY 1,2,3")
        defaults=cur.fetchall()
        cur.execute("SELECT datdba,datacl::text FROM pg_database WHERE datname=current_database()")
        db_acl=cur.fetchall()
        return roles,rels,users,restaurants,defaults,db_acl


@pytest.fixture
def commissioned(monkeypatch):
    try:
        with _connection() as db,db.cursor() as cur:
            cur.execute("""CREATE ROLE postgres LOGIN INHERIT CREATEROLE CREATEDB BYPASSRLS REPLICATION
                           PASSWORD 'legacy_fixture_only_password';
                CREATE ROLE stoplists_wrong_fixture LOGIN NOINHERIT PASSWORD 'wrong_fixture_only_password';
                CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
                ALTER DATABASE stoplists_draft_test OWNER TO postgres;""")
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
                ALTER DEFAULT PRIVILEGES GRANT ALL ON TABLES TO anon,authenticated,service_role;
                ALTER DEFAULT PRIVILEGES GRANT ALL ON SCHEMAS TO anon,authenticated,service_role;""")
        with _connection() as db: before=_legacy_state(db)
        exact=MIGRATION.read_text()
        # Wrong privileged session (superuser not exact app actor) must refuse.
        with pytest.raises(psycopg2.errors.RaiseException),_connection() as db,db.cursor() as cur:
            cur.execute(exact)
        # Entire additive installation rolls back, including roles and grants.
        with _connection(LEGACY) as db,db.cursor() as cur:
            cur.execute(exact.removesuffix("COMMIT;\n")+"ROLLBACK;\n")
        with _connection() as db,db.cursor() as cur:
            cur.execute("""SELECT to_regnamespace('wokker_stoplists_plan') IS NULL,
                count(*) FROM pg_roles WHERE rolname IN ('wokker_stoplist_plan_owner','wokker_stoplist_plan_writer')""")
            assert cur.fetchone()==(True,0)
            assert _legacy_state(db)==before
        # A hostile PUBLIC legacy ACL is refused; do not silently revoke it.
        with _connection(LEGACY) as db,db.cursor() as cur:
            cur.execute("GRANT SELECT ON public.users TO PUBLIC")
        with pytest.raises(psycopg2.errors.RaiseException),_connection(LEGACY) as db,db.cursor() as cur:
            cur.execute(exact)
        with _connection(LEGACY) as db,db.cursor() as cur:
            cur.execute("REVOKE SELECT ON public.users FROM PUBLIC")
        with _connection() as db: before=_legacy_state(db)
        with _connection(LEGACY) as db,db.cursor() as cur:
            cur.execute(exact)
        with _connection() as db,db.cursor() as cur:
            assert _legacy_state(db)==before
            cur.execute("""SELECT r.rolname,m.admin_option,m.inherit_option,m.set_option
                FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
                JOIN pg_roles u ON u.oid=m.member
                WHERE r.rolname IN ('wokker_stoplist_plan_owner','wokker_stoplist_plan_writer')
                  AND u.rolname='postgres' ORDER BY r.rolname,m.admin_option""")
            assert cur.fetchall()==[(OWNER,True,False,False),(WRITER,False,False,True),(WRITER,True,False,False)]
        # Repeated install must refuse, preserving existing objects.
        with pytest.raises(psycopg2.errors.RaiseException),_connection(LEGACY) as db,db.cursor() as cur:
            cur.execute(exact)
        monkeypatch.setattr(draft,"get_conn",lambda:_connection(LEGACY))
        yield
    finally:
        with _connection() as db,db.cursor() as cur:
            cur.execute("ALTER DATABASE stoplists_draft_test OWNER TO stoplists_fixture")
            cur.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)",(list(ROLES),))
            present=[x[0] for x in cur.fetchall()]
            if all(x in present for x in (LEGACY,*API_ROLES)):
                # Remove synthetic default grants explicitly before bulk DROP OWNED;
                # PG16/17 otherwise can process the same default-ACL tuple twice.
                cur.execute("""ALTER DEFAULT PRIVILEGES FOR ROLE postgres REVOKE ALL ON TABLES FROM anon,authenticated,service_role;
                    ALTER DEFAULT PRIVILEGES FOR ROLE postgres REVOKE ALL ON SCHEMAS FROM anon,authenticated,service_role;""")
            if present:
                names=sql.SQL(",").join(map(sql.Identifier,present))
                cur.execute(sql.SQL("DROP OWNED BY {}").format(names))
                cur.execute(sql.SQL("DROP ROLE {}").format(names))


def test_same_owner_no_inheritance_and_restricted_writer(commissioned,monkeypatch):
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
