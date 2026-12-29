"""Real TLS and one-transaction owner/scope lock on a disposable PG16/17."""
import os
import asyncio
import hashlib
from contextlib import contextmanager
from pathlib import Path

import psycopg2
import pytest
from routes import stoplists_draft as draft
from utils import stoplists_plan_direct as direct

DB="portal_test"
HOST="db.employee.fixture.test"
ADMIN="postgresql://portal:ci-only@127.0.0.1:5432/"+DB
ROOT=Path(__file__).resolve().parents[1]
SQL1=(ROOT/"docs/sql/stoplists-plan-drafts-role-review.sql").read_text()
SQL2=(ROOT/"docs/sql/stoplists-plan-direct-runtime-review.sql").read_text()


@pytest.mark.skipif(os.getenv("STOPLIST_DIRECT_TLS_FIXTURE")!="1",
                    reason="only isolated TLS fixture")
def test_direct_scope_save_and_acl(monkeypatch):
    from config import DB_URL
    import config
    ca=Path(os.environ["WOKKER_EMPLOYEE_AUTH_TLS_FIXTURE_CA"])
    digest=hashlib.sha256(ca.read_bytes()).hexdigest()
    dsn=f"postgresql://wokker_legacy_runtime:fixture_legacy@{HOST}:5432/{DB}?sslmode=verify-full"
    feature=f"postgresql://{direct.RUNTIME}:fixture_feature@{HOST}:5432/{DB}?sslmode=verify-full"
    @contextmanager
    def operator():
        db=psycopg2.connect(ADMIN)
        try:
            with db:yield db
        finally:db.close()
    with operator() as db,db.cursor() as cur:
        assert db.info.dbname==DB
        cur.execute("""CREATE ROLE wokker_legacy_runtime LOGIN NOINHERIT PASSWORD 'fixture_legacy';
            CREATE ROLE wokker_stoplist_plan_runtime LOGIN NOINHERIT PASSWORD 'fixture_feature';
            CREATE ROLE wokker_stoplist_scope_definer NOLOGIN NOINHERIT;
            CREATE ROLE wokker_stoplist_plan_owner NOLOGIN NOINHERIT;
            CREATE ROLE wokker_stoplist_plan_writer NOLOGIN NOINHERIT;
            CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
            CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,
                 position text,full_name text,private_note text);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text,sort integer,territory_manager_id bigint);
            INSERT INTO public.users VALUES (91,true,false,'Владелец','A','private'),
              (92,true,false,'Владелец','B','private'),(10,false,false,'ТУ','Territory A','private'),
              (20,false,false,'ТУ','Territory B','private'),(94,true,true,'Владелец','Fired','private'),
              (95,true,false,'тайный гость','Guest','private'),(93,false,false,'HR','HR','private');
            INSERT INTO public.restaurants VALUES ('city','Москва-Сити','open',1,10),('other','Океания','open',2,20),
                 ('closed','Закрыт','closed',3,10),('office','Офис','open',4,10);
            GRANT USAGE ON SCHEMA public TO wokker_legacy_runtime;
            GRANT SELECT,UPDATE ON public.users,public.restaurants TO wokker_legacy_runtime;
            SET LOCAL wokker.stoplist_install_intent='reviewed_off_plan_v1';
            SET LOCAL wokker.stoplist_app_role='wokker_legacy_runtime';""")
        cur.execute(SQL1)
        # Exact target restore: source privileged caller/writer assignment is
        # deliberately not replayed for new no-membership primary runtime.
        cur.execute("REVOKE wokker_stoplist_plan_writer FROM wokker_legacy_runtime")
        cur.execute("SET LOCAL wokker.stoplist_direct_install_intent='reviewed_off_direct_plan_v1'")
        cur.execute(SQL2)
        cur.execute("SELECT current_setting('server_version_num')::integer/10000")
        major=str(cur.fetchone()[0])
    monkeypatch.setattr(config,"DB_URL",dsn)
    env={"WOKKER_DIRECT_DATABASE_VERIFY_FULL":"1","WOKKER_DIRECT_DATABASE_HOST":HOST,
         "WOKKER_DIRECT_DATABASE_PORT":"5432","WOKKER_DIRECT_DATABASE_DB":DB,
         "WOKKER_DIRECT_DATABASE_MAJOR":major,"WOKKER_DIRECT_DATABASE_CA_FILE":str(ca),
         "WOKKER_DIRECT_DATABASE_CA_SHA256":digest,"RUN_MIGRATIONS":"false",
         direct.FLAG:"1",direct.DSN:feature}
    for k,v in env.items():monkeypatch.setenv(k,v)
    def no_legacy():
        raise AssertionError("direct save/list must never use legacy or fallback")
    monkeypatch.setattr(draft,"get_conn",no_legacy)
    plan={"territory":"10","restaurants":["city"],"chat":"-100123","topic":"","time":"",
          "days":[],"report":False,"monitor":True}
    uid="22222222-2222-4222-8222-222222222222"
    body={"id":uid,"revision":0,"plan":plan}
    monkeypatch.delenv(direct.FLAG)
    with pytest.raises(RuntimeError):draft.save_draft(91,body)
    assert direct.declared_ready() is False
    monkeypatch.setenv(direct.FLAG,"1")
    assert direct.declared_ready() is True
    for bad in (feature.replace(HOST,"wrong.employee.fixture.test"),feature.replace(direct.RUNTIME,"postgres"),
                feature.replace("fixture_feature","fixture_legacy"),feature.replace("verify-full","require")):
        monkeypatch.setenv(direct.DSN,bad)
        with pytest.raises(RuntimeError):draft.list_drafts(91)
    monkeypatch.setenv(direct.DSN,feature)
    for actor in (93,94,95):
        with pytest.raises(PermissionError):draft.save_draft(actor,body)
    for k in ("closed","office","other"):
        with pytest.raises(ValueError):draft.save_draft(91,{**body,"plan":{**plan,"restaurants":[k]}})
    saved=draft.save_draft(91,body)
    assert saved=={"id":uid,"revision":1,"saved":True,"active":False}
    assert draft.save_draft(91,body)==saved
    assert draft.list_drafts(92)=={"drafts":[],"active":False}
    with pytest.raises(draft.RevisionConflict):draft.save_draft(92,body)
    changed={**body,"revision":1,"plan":{**plan,"topic":"42"}}
    assert draft.save_draft(91,changed)["revision"]==2
    with pytest.raises(draft.RevisionConflict):draft.save_draft(91,changed)
    with direct.connection() as db,db.cursor() as cur:
        assert [p["key"] for p in direct.catalog_rows(cur,91,True)]==["city","other"]
        # The same transaction holds owner and restaurant locks until writer tx commits.
        for sql in ("UPDATE public.users SET is_super_admin=FALSE WHERE user_id=91",
                    "UPDATE public.restaurants SET force_status='closed' WHERE key='city'"):
            with pytest.raises(psycopg2.errors.LockNotAvailable),operator() as other,other.cursor() as c:
                c.execute("SET LOCAL lock_timeout='150ms'")
                c.execute(sql)
        draft._plan_scope(cur,91)
        cur.execute("SELECT count(*) FROM wokker_stoplists_plan.plan_drafts")
        assert cur.fetchone()==(1,)
    with operator() as db,db.cursor() as cur:
        cur.execute("UPDATE public.restaurants SET force_status='closed' WHERE key='city'")
    assert draft.list_drafts(91)["drafts"][0]["needs_recheck"] is True
    with pytest.raises(ValueError):draft.save_draft(91,{**changed,"revision":2})
    # Each new physical session reattests metadata, not trusted config.
    for grant,revoke in (
        (f"GRANT SELECT ON public.users TO {direct.RUNTIME}",
         f"REVOKE SELECT ON public.users FROM {direct.RUNTIME}"),
        (f"GRANT UPDATE(position) ON public.users TO {direct.DEFINER}",
         f"REVOKE UPDATE(position) ON public.users FROM {direct.DEFINER}"),
        (f"GRANT USAGE ON SCHEMA public TO {direct.RUNTIME}; CREATE FUNCTION public.unexpected() RETURNS integer LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS 'SELECT 1'",
         "DROP FUNCTION public.unexpected()"),
        (f"ALTER ROLE {direct.RUNTIME} INHERIT",f"ALTER ROLE {direct.RUNTIME} NOINHERIT")):
        with operator() as db,db.cursor() as cur:cur.execute(grant)
        with pytest.raises(RuntimeError):draft.list_drafts(91)
        with operator() as db,db.cursor() as cur:cur.execute(revoke)
    # Exact policy expressions and scope function body are independently pinned.
    with operator() as db,db.cursor() as cur:
        cur.execute("ALTER POLICY plan_select_actor ON wokker_stoplists_plan.plan_drafts USING (true)")
    with pytest.raises(RuntimeError):draft.list_drafts(91)
    with operator() as db,db.cursor() as cur:
        cur.execute("ALTER POLICY plan_select_actor ON wokker_stoplists_plan.plan_drafts USING (owner_user_id = NULLIF(current_setting('wokker.stoplists_actor',true),'')::bigint)")
        cur.execute("""CREATE OR REPLACE FUNCTION wokker_stoplists_plan.direct_catalog(actor bigint, lock_catalog boolean)
            RETURNS TABLE(point_key text,point_name text,territory bigint,territory_name text)
            LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS 'BEGIN RETURN; END;'""")
    with pytest.raises(RuntimeError):draft.list_drafts(91)
    with operator() as db,db.cursor() as cur:
        cur.execute("""CREATE OR REPLACE FUNCTION wokker_stoplists_plan.direct_catalog(actor bigint, lock_catalog boolean)
            RETURNS TABLE(point_key text,point_name text,territory bigint,territory_name text)
            LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS %s""",(direct._SCOPE_BODY,))
    # Runtime cannot directly read data; writer cannot alter owner or delete.
    with pytest.raises(psycopg2.errors.InsufficientPrivilege),direct.connection() as db,db.cursor() as cur:
        cur.execute("SELECT private_note FROM public.users")
    with pytest.raises(psycopg2.errors.InsufficientPrivilege),direct.connection() as db,db.cursor() as cur:
        direct.catalog_rows(cur,91,True);draft._plan_scope(cur,91)
        cur.execute("DELETE FROM wokker_stoplists_plan.plan_drafts")
    # Real HTTP route uses same direct transaction; portal identity is fixture-authenticated.
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    async def auth(request):
        actor=int(request.headers.get("X-Fixture-Actor","91"))
        return {"user_id":actor,"is_super_admin":actor in (91,92,94)},None
    monkeypatch.setattr(draft,"get_admin_user",auth)
    monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
    monkeypatch.setenv(draft.FLAG,"1");monkeypatch.setenv(draft.PERSIST_FLAG,"1")
    async def api():
        app=web.Application();app.add_routes(draft.routes)
        async with TestClient(TestServer(app)) as client:
            hdr={"X-Wokker-Portal":"admin"}
            own=await client.post("/api/admin/stoplists-draft/list",json={},headers=hdr)
            assert own.status==200 and (await own.json())["data"]["drafts"][0]["revision"]==2
            other=await client.post("/api/admin/stoplists-draft/list",json={},headers={**hdr,"X-Fixture-Actor":"92"})
            assert other.status==200 and (await other.json())["data"]["drafts"]==[]
            denied=await client.post("/api/admin/stoplists-draft/list",json={},headers={**hdr,"X-Fixture-Actor":"94"})
            assert denied.status==403
            monkeypatch.delenv(direct.FLAG)
            assert (await client.post("/api/admin/stoplists-draft/list",json={},headers=hdr)).status==404
            @contextmanager
            def legacy_read():
                conn=psycopg2.connect(dsn,sslrootcert=str(ca))
                try:
                    with conn:yield conn
                finally:conn.close()
            monkeypatch.setattr(draft,"get_conn",legacy_read)
            preview=await client.post("/api/admin/stoplists-draft/read",json={},headers=hdr)
            assert preview.status==200 and (await preview.json())["data"]["persistence"] is False
            monkeypatch.setattr(draft,"get_conn",no_legacy)
            monkeypatch.setenv(direct.FLAG,"1")
    asyncio.run(api())
    with operator() as db,db.cursor() as cur:
        cur.execute("UPDATE public.users SET is_super_admin=FALSE WHERE user_id=91")
    with pytest.raises(PermissionError):draft.list_drafts(91)
