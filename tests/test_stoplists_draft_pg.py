"""Explicit isolated stop-list draft PostgreSQL rehearsal; never production."""
import os
from contextlib import contextmanager
from pathlib import Path
import psycopg2
from psycopg2.extensions import parse_dsn
import pytest
from routes import stoplists_draft as draft


DSN=os.getenv("STOPLIST_DRAFT_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN or os.getenv("STOPLIST_DRAFT_TEST_ISOLATED")!="1",reason="isolated stop-list PostgreSQL fixture not configured")


@pytest.fixture
def isolated(monkeypatch):
    cfg=parse_dsn(DSN)
    assert cfg.get("host") in ("127.0.0.1","localhost") and cfg.get("dbname")=="stoplists_draft_test" and cfg.get("user")=="stoplists_fixture"
    @contextmanager
    def operator():
        conn=psycopg2.connect(DSN)
        try:
            with conn: yield conn
        finally:
            conn.close()

    @contextmanager
    def connect():
        # Actual distinct non-super login, not a superuser SET ROLE.
        conn=psycopg2.connect(**{**cfg,"user":"stoplists_app_fixture","password":"stoplists_actor_fixture_password"})
        try:
            with conn: yield conn
        finally:
            conn.close()

    with operator() as db,db.cursor() as cur:
        cur.execute("""CREATE ROLE stoplists_app_fixture LOGIN NOSUPERUSER NOINHERIT NOBYPASSRLS PASSWORD 'stoplists_actor_fixture_password';
            CREATE ROLE wokker_stoplist_plan_owner NOLOGIN NOSUPERUSER NOINHERIT NOBYPASSRLS;
            CREATE ROLE wokker_stoplist_plan_writer NOLOGIN NOSUPERUSER NOINHERIT NOBYPASSRLS;
            CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
            CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,
            position text,full_name text);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text,sort integer,territory_manager_id bigint);
            INSERT INTO public.users VALUES (91,true,false,'Владелец','A'),(92,true,false,'Владелец','B'),
              (10,false,false,'ТУ','Территория A'),(20,false,false,'ТУ','Территория B'),
              (93,false,false,'HR','HR'),(94,true,true,'Владелец','Уволен'),(95,true,false,'тайный гость','Guest');
            INSERT INTO public.restaurants VALUES ('city','Москва-Сити','open',1,10),('other','Океания','open',2,20),
              ('closed','Закрыт','closed',3,10),('office','Офис','open',4,10);
            GRANT USAGE ON SCHEMA public TO stoplists_app_fixture;
            GRANT SELECT,UPDATE ON public.users,public.restaurants TO stoplists_app_fixture;
            ALTER DEFAULT PRIVILEGES FOR ROLE wokker_stoplist_plan_owner GRANT ALL ON TABLES TO anon,authenticated,service_role;
            ALTER DEFAULT PRIVILEGES FOR ROLE wokker_stoplist_plan_owner GRANT ALL ON SCHEMAS TO anon,authenticated,service_role;
            SET LOCAL wokker.stoplist_install_intent='reviewed_off_plan_v1';
            SET LOCAL wokker.stoplist_app_role='stoplists_app_fixture';""")
        cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/stoplists-plan-drafts-role-review.sql").read_text())
    monkeypatch.setattr(draft,"get_conn",connect)
    try:
        yield operator
    finally:
        with operator() as db,db.cursor() as cur:
            cur.execute("""DROP SCHEMA IF EXISTS wokker_stoplists_plan CASCADE;
                DROP TABLE IF EXISTS public.restaurants,public.users;
                ALTER DEFAULT PRIVILEGES FOR ROLE wokker_stoplist_plan_owner REVOKE ALL ON TABLES FROM anon,authenticated,service_role;
                ALTER DEFAULT PRIVILEGES FOR ROLE wokker_stoplist_plan_owner REVOKE ALL ON SCHEMAS FROM anon,authenticated,service_role;
                REVOKE USAGE ON SCHEMA public FROM stoplists_app_fixture;
                REVOKE wokker_stoplist_plan_writer FROM stoplists_app_fixture;
                DROP ROLE stoplists_app_fixture,wokker_stoplist_plan_owner,wokker_stoplist_plan_writer,anon,authenticated,service_role;""")


def test_actual_scope_revision_idempotency_and_missing_table(isolated):
    plan={"territory":"10","restaurants":["city"],"chat":"-100123","topic":"","time":"",
          "days":[],"report":False,"monitor":True}
    uid="55555555-5555-5555-5555-555555555555"
    body={"id":uid,"revision":0,"plan":plan}
    assert [p["key"] for p in draft.catalog(91)]==["city","other"]
    for actor in (93,94,95):
        with pytest.raises(PermissionError): draft.save_draft(actor,body)
    for restaurant in ("closed","office","other"):
        with pytest.raises(ValueError): draft.save_draft(91,{**body,"plan":{**plan,"restaurants":[restaurant]}})
    saved=draft.save_draft(91,body)
    assert saved=={"id":uid,"revision":1,"saved":True,"active":False}
    assert draft.save_draft(91,body)==saved
    with pytest.raises(draft.RevisionConflict): draft.save_draft(92,body)
    assert draft.list_drafts(92)=={"drafts":[],"active":False}
    update={**body,"revision":1,"plan":{**plan,"topic":"42"}}
    assert draft.save_draft(91,update)["revision"]==2
    with pytest.raises(draft.RevisionConflict): draft.save_draft(91,update)
    with pytest.raises(draft.RevisionConflict): draft.save_draft(91,body)
    assert draft.list_drafts(91)["drafts"]==[{"id":uid,"revision":2,"plan":update["plan"],"needs_recheck":False}]
    with isolated() as db,db.cursor() as cur:
        cur.execute("UPDATE public.restaurants SET force_status='closed' WHERE key='city'")
    assert draft.list_drafts(91)["drafts"][0]["needs_recheck"] is True
    with pytest.raises(ValueError): draft.save_draft(91,{**update,"revision":2})
    with isolated() as db,db.cursor() as cur:
        cur.execute("UPDATE public.users SET is_super_admin=FALSE WHERE user_id=91")
    with pytest.raises(PermissionError): draft.list_drafts(91)
    with isolated() as db,db.cursor() as cur:
        cur.execute("DROP TABLE wokker_stoplists_plan.plan_drafts")
    with pytest.raises(RuntimeError): draft.list_drafts(92)


def _seed():
    plan={"territory":"10","restaurants":["city"],"chat":"-100123","topic":"42","time":"15:30",
          "days":[1,3,7],"report":True,"monitor":True}
    uid="22222222-2222-2222-2222-222222222222"
    body={"id":uid,"revision":0,"plan":plan}
    assert draft.save_draft(91,body)["saved"]
    return uid, body


def test_actual_rls_acl_and_local_scope_reset(isolated):
    uid,body=_seed()
    # Existing app has no inherited access to feature table.
    with pytest.raises(psycopg2.errors.InsufficientPrivilege),draft.get_conn() as db,db.cursor() as cur:
        cur.execute("SELECT id FROM wokker_stoplists_plan.plan_drafts")
    # Row-level protection: deliberate broad read/write under another owner.
    with draft.get_conn() as db,db.cursor() as cur:
        draft._plan_scope(cur,92)
        cur.execute("SELECT count(*) FROM wokker_stoplists_plan.plan_drafts")
        assert cur.fetchone()==(0,)
        cur.execute("UPDATE wokker_stoplists_plan.plan_drafts SET revision=revision+1")
        assert cur.rowcount==0
        # Reset happens at transaction commit, not by returning an elevated conn.
        db.commit()
        cur.execute("SELECT current_user::text,COALESCE(current_setting('wokker.stoplists_actor',true),'')")
        assert cur.fetchone()==("stoplists_app_fixture","")
    with draft.get_conn() as db,db.cursor() as cur:
        cur.execute("SET LOCAL ROLE wokker_stoplist_plan_writer")
        cur.execute("SELECT count(*) FROM wokker_stoplists_plan.plan_drafts")
        assert cur.fetchone()==(0,)
    with pytest.raises(psycopg2.errors.InsufficientPrivilege),draft.get_conn() as db,db.cursor() as cur:
        draft._plan_scope(cur,92)
        cur.execute("INSERT INTO wokker_stoplists_plan.plan_drafts(id,owner_user_id,revision,plan) VALUES (%s,91,1,'{}')",
                    ("33333333-3333-3333-3333-333333333333",))
    for sql in ("UPDATE wokker_stoplists_plan.plan_drafts SET owner_user_id=92",
                "UPDATE wokker_stoplists_plan.plan_drafts SET id='44444444-4444-4444-4444-444444444444'",
                "DELETE FROM wokker_stoplists_plan.plan_drafts",
                "TRUNCATE wokker_stoplists_plan.plan_drafts",
                "ALTER TABLE wokker_stoplists_plan.plan_drafts ADD COLUMN invalid text",
                "CREATE TABLE wokker_stoplists_plan.invalid(id int)",
                "SELECT full_name FROM public.users",
                "UPDATE public.users SET is_super_admin=TRUE",
                "UPDATE public.restaurants SET force_status='closed'"):
        with pytest.raises(psycopg2.errors.InsufficientPrivilege),draft.get_conn() as db,db.cursor() as cur:
            draft._plan_scope(cur,91)
            cur.execute(sql)
    # Hostile Supabase-like default ACLs were removed; no anon/auth/service path.
    for role in ("anon","authenticated","service_role"):
        with pytest.raises(psycopg2.errors.InsufficientPrivilege),isolated() as db,db.cursor() as cur:
            cur.execute(f"SET LOCAL ROLE {role}")
            cur.execute("SELECT id FROM wokker_stoplists_plan.plan_drafts")
    with isolated() as db,db.cursor() as cur:
        cur.execute("ALTER ROLE wokker_stoplist_plan_writer LOGIN")
    with pytest.raises(RuntimeError):draft.list_drafts(91)
    with isolated() as db,db.cursor() as cur:
        cur.execute("ALTER ROLE wokker_stoplist_plan_writer NOLOGIN")
    assert draft.list_drafts(91)["drafts"]==[{"id":uid,"revision":1,"plan":body["plan"],"needs_recheck":False}]


def test_real_admin_http_persistence_off_then_owner_save(isolated,monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    uid="77777777-7777-7777-7777-777777777777"
    plan={"territory":"10","restaurants":["city"],"chat":"-100123","topic":"42","time":"15:30",
          "days":[1,3,7],"report":True,"monitor":True}
    async def auth(request):
        actor=int(request.headers.get("X-Fixture-Actor","91"))
        return {"user_id":actor,"is_super_admin":actor in (91,92,94)},None
    monkeypatch.setattr(draft,"get_admin_user",auth)
    monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
    monkeypatch.delenv(draft.FLAG,raising=False)
    monkeypatch.delenv(draft.PERSIST_FLAG,raising=False)
    async def run():
        app=web.Application()
        app.add_routes(draft.routes)
        async with TestClient(TestServer(app)) as client:
            headers={"X-Wokker-Portal":"admin"}
            async def post(op,body,replace=None):
                return await client.post("/api/admin/stoplists-draft/"+op,json=body,
                                         headers=headers if replace is None else replace)
            assert (await post("read",{})).status==404
            monkeypatch.setenv(draft.FLAG,"1")
            read=await post("read",{})
            assert read.status==200 and (await read.json())["data"]["persistence"] is False
            assert (await post("list",{})).status==404
            monkeypatch.setenv(draft.PERSIST_FLAG,"1")
            assert (await post("save",{"id":uid,"revision":0,"plan":plan},{})).status==403
            assert (await post("save",{"id":uid,"revision":0,"plan":plan},{**headers,"X-Fixture-Actor":"93"})).status==403
            assert (await post("save",{"id":uid,"revision":0,"plan":plan},{**headers,"X-Fixture-Actor":"94"})).status==403
            saved=await post("save",{"id":uid,"revision":0,"plan":plan})
            assert saved.status==200 and (await saved.json())["data"]=={"id":uid,"revision":1,"saved":True,"active":False}
            own=await post("list",{})
            assert own.status==200 and (await own.json())["data"]["drafts"][0]["plan"]==plan
            other=await post("list",{},{**headers,"X-Fixture-Actor":"92"})
            assert other.status==200 and (await other.json())["data"]=={"drafts":[],"active":False}
            monkeypatch.delenv(draft.PERSIST_FLAG)
            assert (await post("list",{})).status==404
    asyncio.run(run())


def test_actual_owner_readiness_matches_sync_async_without_feature_storage(isolated,monkeypatch):
    import asyncio
    import asyncpg
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    # Production may have no feature schema/roles; readiness must not rely
    # on the plan table or its permissions, and cannot create it.
    with isolated() as db,db.cursor() as cur:
        cur.execute("DROP TABLE wokker_stoplists_plan.plan_drafts")
    cfg=parse_dsn(DSN)
    async def auth(request):
        actor=int(request.headers.get("X-Fixture-Actor","91"))
        return {"user_id":actor,"is_super_admin":actor in (91,92,94)},None
    monkeypatch.setattr(draft,"get_admin_user",auth)
    monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
    monkeypatch.setenv(draft.FLAG,"1")
    monkeypatch.delenv(draft.PERSIST_FLAG,raising=False)
    async def run():
        pool=await asyncpg.create_pool(host=cfg["host"],port=int(cfg.get("port","5432")),
            database=cfg["dbname"],user="stoplists_app_fixture",password="stoplists_actor_fixture_password",
            min_size=1,max_size=1,timeout=3)
        try:
            monkeypatch.setattr(draft,"get_pool",lambda _:pool)
            app=web.Application()
            app.add_routes(draft.routes)
            async with TestClient(TestServer(app)) as client:
                headers={"X-Wokker-Portal":"admin"}
                url="/api/admin/stoplists-draft/readiness"
                async def post(actor=91):
                    return await client.post(url,json={},headers={**headers,"X-Fixture-Actor":str(actor)})
                result=await post()
                body=(await result.json())["data"]
                assert result.status==200 and result.headers["Cache-Control"]=="no-store"
                assert set(body)=={"status","identity_confirmed","active","runtime_role","postgres_version_num","role"}
                assert body["status"]=="identity_confirmed" and body["identity_confirmed"] is True
                assert body["runtime_role"]=="stoplists_app_fixture" and body["active"] is False
                assert body["postgres_version_num"]//10000 in (16,17)
                assert body["role"]["can_login"] and not body["role"]["superuser"] and not body["role"]["bypass_rls"]
                assert cfg["dbname"] not in str(body) and "stoplists_actor_fixture_password" not in str(body)
                assert (await post(93)).status==403
                assert (await post(94)).status==403
                monkeypatch.setenv(draft.PERSIST_FLAG,"1")
                assert (await post()).status==404
                monkeypatch.delenv(draft.PERSIST_FLAG)
                async with pool.acquire() as conn:
                    assert await conn.fetchval("SELECT current_user::text")=="stoplists_app_fixture"
                    assert await conn.fetchval("SHOW transaction_read_only")=="off"
        finally:
            await pool.close()
    asyncio.run(run())
    with isolated() as db,db.cursor() as cur:
        cur.execute("SELECT to_regclass('wokker_stoplists_plan.plan_drafts')")
        assert cur.fetchone()==(None,)



def test_actual_source_identity_rechecks_current_owner_without_write(isolated,monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from utils import iiko_shared_admission as admission
    async def auth(request):
        actor=int(request.headers.get("X-Fixture-Actor","91"))
        return {"user_id":actor,"is_super_admin":actor in (91,92,94)},None
    monkeypatch.setattr(draft,"get_admin_user",auth)
    monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
    monkeypatch.setenv(draft.FLAG,"1")
    monkeypatch.setenv(draft.PERSIST_FLAG,"1")
    monkeypatch.setenv(draft.SOURCE_IDENTITY_FLAG,"1")
    for names in (admission._CREDENTIALS,admission._ROSTER_CREDENTIALS):
        for k,name in names.items():monkeypatch.setenv(name,"SYNTHETIC-"+k)
    monkeypatch.setenv(admission._ROSTER_CREDENTIALS["appId"],"SYNTHETIC-DIFFERENT-APP")
    async def run():
        app=web.Application()
        app.add_routes(draft.routes)
        async with TestClient(TestServer(app)) as client:
            url="/api/admin/stoplists-draft/source-identity"
            async def post(actor=91,body=None):
                return await client.post(url,json={} if body is None else body,
                        headers={"X-Wokker-Portal":"admin","X-Fixture-Actor":str(actor)})
            result=await post()
            assert result.status==200 and result.headers["Cache-Control"]=="no-store"
            body=(await result.json())["data"]
            assert body["same_company_key"] is True and body["same_full_credential"] is False
            assert body["provider_calls"]==0 and not body["stoplist_permission_verified"]
            assert "SYNTHETIC" not in str(body) and not body["publication_allowed"]
            assert (await post(93)).status==403
            assert (await post(94)).status==403
            assert (await post(body={"extra":True})).status==400
            monkeypatch.delenv(draft.SOURCE_IDENTITY_FLAG)
            assert (await post()).status==404
    with isolated() as db,db.cursor() as cur:
        cur.execute("SELECT count(*) FROM wokker_stoplists_plan.plan_drafts")
        before=cur.fetchone()
    asyncio.run(run())
    with isolated() as db,db.cursor() as cur:
        cur.execute("SELECT count(*) FROM wokker_stoplists_plan.plan_drafts")
        assert cur.fetchone()==before

def test_actual_common_gate_diagnostic_is_owner_only_and_off_by_default(isolated,monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from utils import iiko_stoplists_owner_preflight as owner
    async def auth(request):
        actor=int(request.headers.get("X-Fixture-Actor","91"))
        return {"user_id":actor,"is_super_admin":actor in (91,94)},None
    monkeypatch.setattr(draft,"get_admin_user",auth)
    monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
    monkeypatch.setenv(draft.FLAG,"1")
    monkeypatch.setenv(draft.PERSIST_FLAG,"1")
    calls=[]
    def proof():
        calls.append(True)
        return {"status":"grant_inactive","both_lanes_verified":True,"provider_calls":0,"publication_allowed":False}
    monkeypatch.setattr(owner,"common_grant_off",proof)
    async def run():
        app=web.Application()
        app.add_routes(draft.routes)
        async with TestClient(TestServer(app)) as client:
            url="/api/admin/stoplists-draft/common-gate-off"
            async def post(actor=91,body=None):
                return await client.post(url,json={} if body is None else body,
                        headers={"X-Wokker-Portal":"admin","X-Fixture-Actor":str(actor)})
            assert (await post()).status==404
            monkeypatch.setenv(draft.GATE_PREFLIGHT_FLAG,"1")
            assert (await post(93)).status==403
            assert (await post(94)).status==403
            assert (await post(body={"extra":True})).status==400
            assert not calls
            result=await post()
            assert result.status==200 and result.headers["Cache-Control"]=="no-store"
            assert (await result.json())["data"]==proof()
            assert len(calls)==2
            monkeypatch.delenv(draft.GATE_PREFLIGHT_FLAG)
            assert (await post()).status==404
    asyncio.run(run())

def test_actual_operator_tls_diagnostic_is_separate_and_owner_only(isolated,monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from utils import iiko_stoplists_owner_preflight as owner
    async def auth(request):
        actor=int(request.headers.get("X-Fixture-Actor","91"))
        return {"user_id":actor,"is_super_admin":actor in (91,94)},None
    monkeypatch.setattr(draft,"get_admin_user",auth)
    monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
    monkeypatch.setenv(draft.FLAG,"1")
    monkeypatch.setenv(draft.PERSIST_FLAG,"1")
    calls=[]
    def proof(_dsn):
        calls.append(True)
        return {"dsn_matches":True,"ca_matches":True,"tls_verified":False,
                "operator_role_verified":False,"provider_calls":0,"publication_allowed":False}
    monkeypatch.setattr(owner,"operator_transport_off",proof)
    async def run():
        app=web.Application()
        app.add_routes(draft.routes)
        async with TestClient(TestServer(app)) as client:
            url="/api/admin/stoplists-draft/operator-transport"
            async def post(actor=91,body=None):
                return await client.post(url,json={} if body is None else body,
                        headers={"X-Wokker-Portal":"admin","X-Fixture-Actor":str(actor)})
            assert (await post()).status==404
            monkeypatch.setenv(draft.OPERATOR_TLS_FLAG,"1")
            assert (await post(93)).status==403
            assert (await post(94)).status==403
            assert (await post(body={"dsn":"fixture-not-accepted"})).status==400
            assert not calls
            result=await post()
            assert result.status==200 and result.headers["Cache-Control"]=="no-store"
            assert (await result.json())["data"]==proof(None)
            assert len(calls)==2
            monkeypatch.delenv(draft.OPERATOR_TLS_FLAG)
            assert (await post()).status==404
    asyncio.run(run())

def test_actual_derived_owner_transport_diagnostic_separate_off_and_no_input(isolated,monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from utils import iiko_gate_provision_once as provision
    async def auth(request):
        actor=int(request.headers.get("X-Fixture-Actor","91"))
        return {"user_id":actor,"is_super_admin":actor in (91,94)},None
    monkeypatch.setattr(draft,"get_admin_user",auth)
    monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
    monkeypatch.setenv(draft.FLAG,"1")
    monkeypatch.setenv(draft.PERSIST_FLAG,"1")
    monkeypatch.setenv(draft.OPERATOR_TLS_FLAG,"1")
    calls=[]
    def proof(_dsn,*,detailed=False):
        assert detailed is True
        calls.append(True)
        return {"dsn_matches":True,"ca_matches":True,"tls_verified":False,
                "operator_role_verified":False,"provider_calls":0,"publication_allowed":False,"reason":"backend_tls_false"}
    monkeypatch.setattr(provision,"derived_operator_transport_off",proof)
    async def run():
        app=web.Application()
        app.add_routes(draft.routes)
        async with TestClient(TestServer(app)) as client:
            url="/api/admin/stoplists-draft/derived-operator-transport"
            async def post(actor=91,body=None):
                return await client.post(url,json={} if body is None else body,
                        headers={"X-Wokker-Portal":"admin","X-Fixture-Actor":str(actor)})
            assert (await post()).status==404
            monkeypatch.setenv(draft.DERIVED_OPERATOR_TLS_FLAG,"1")
            assert (await post(93)).status==403
            assert (await post(94)).status==403
            assert (await post(body={"secret":"fixture-not-accepted"})).status==400
            assert not calls
            result=await post()
            assert result.status==200 and result.headers["Cache-Control"]=="no-store"
            assert (await result.json())["data"]==proof(None,detailed=True)
            assert len(calls)==2
            monkeypatch.setattr(provision,"derived_operator_transport_off",lambda _dsn,**kw:{**proof(None,detailed=True),"reason":"fixture-secret-raw-error"})
            bad=await post()
            assert bad.status==503 and "fixture-secret-raw-error" not in await bad.text()
            monkeypatch.delenv(draft.DERIVED_OPERATOR_TLS_FLAG)
            assert (await post()).status==404
    asyncio.run(run())

def test_actual_direct_tls_probe_is_owner_only_off_and_credential_free(isolated,monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from utils import iiko_direct_tls_probe as probe
    async def auth(request):
        actor=int(request.headers.get("X-Fixture-Actor","91"))
        return {"user_id":actor,"is_super_admin":actor in (91,94)},None
    monkeypatch.setattr(draft,"get_admin_user",auth)
    monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
    monkeypatch.setenv(draft.FLAG,"1")
    monkeypatch.setenv(draft.PERSIST_FLAG,"1")
    monkeypatch.setenv(draft.DERIVED_OPERATOR_TLS_FLAG,"1")
    calls=[]
    async def proof():
        calls.append(True)
        return {"reason":"network_unavailable","dns_resolved":True,"address_family":"ipv6",
                "tcp_connected":False,"ssl_negotiation_accepted":False,"tls_verified":False,
                "credentials_sent":False,"database_queries":0,"provider_calls":0,"publication_allowed":False}
    monkeypatch.setattr(probe,"direct_tls_probe",proof)
    async def run():
        app=web.Application()
        app.add_routes(draft.routes)
        async with TestClient(TestServer(app)) as client:
            url="/api/admin/stoplists-draft/direct-tls-probe"
            async def post(actor=91,body=None):
                return await client.post(url,json={} if body is None else body,
                        headers={"X-Wokker-Portal":"admin","X-Fixture-Actor":str(actor)})
            assert (await post()).status==404
            monkeypatch.setenv(draft.DIRECT_TLS_FLAG,"1")
            assert (await post(93)).status==403
            assert (await post(94)).status==403
            assert (await post(body={"host":"fixture-not-accepted","password":"fixture-secret"})).status==400
            assert not calls
            result=await post()
            assert result.status==200 and result.headers["Cache-Control"]=="no-store"
            assert (await result.json())["data"]==await proof()
            assert len(calls)==2
            monkeypatch.delenv(draft.DIRECT_TLS_FLAG)
            assert (await post()).status==404
    asyncio.run(run())

def test_actual_legacy_tls_compatibility_owner_only_and_no_secret(isolated,monkeypatch):
    import asyncio
    import asyncpg
    import config
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    async def auth(request):
        actor=int(request.headers.get("X-Fixture-Actor","91"))
        return {"user_id":actor,"is_super_admin":actor in (91,94)},None
    monkeypatch.setattr(draft,"get_admin_user",auth)
    monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
    monkeypatch.setenv(draft.FLAG,"1")
    monkeypatch.setenv(draft.PERSIST_FLAG,"1")
    monkeypatch.delenv(draft.LEGACY_TLS_FLAG,raising=False)
    monkeypatch.setattr(config,"DB_URL","postgresql://fixture:synthetic-secret@localhost/test?sslmode=verify-full")
    cfg=parse_dsn(DSN)
    async def run():
        pool=await asyncpg.create_pool(host=cfg["host"],port=int(cfg.get("port","5432")),
            database=cfg["dbname"],user="stoplists_app_fixture",password="stoplists_actor_fixture_password",
            ssl=False,min_size=1,max_size=1)
        monkeypatch.setattr(draft,"get_pool",lambda _:pool)
        try:
            app=web.Application()
            app.add_routes(draft.routes)
            async with TestClient(TestServer(app)) as client:
                url="/api/admin/stoplists-draft/legacy-tls-compatibility"
                async def post(actor=91,body=None):
                    return await client.post(url,json={} if body is None else body,
                        headers={"X-Wokker-Portal":"admin","X-Fixture-Actor":str(actor)})
                assert (await post()).status==404
                monkeypatch.setenv(draft.LEGACY_TLS_FLAG,"1")
                assert (await post(93)).status==403
                assert (await post(94)).status==403
                assert (await post(body={"password":"fixture-secret"})).status==400
                result=await post()
                assert result.status==200 and result.headers["Cache-Control"]=="no-store"
                payload=await result.json()
                d=payload["data"]
                assert d["configured_sslmode"]=="verify-full"
                assert d["database_names_match"] and d["principal_names_match"]
                assert d["async_client_tls"]=="unverified" and d["async_backend_tls"]=="no"
                assert d["sync_effective_sslmode"] in draft._LEGACY_TLS_MODES
                assert d["sync_client_tls"] in ("yes","no")
                assert d["provider_calls"]==0 and d["publication_allowed"] is False
                assert not any(value in str(payload) for value in ("synthetic-secret","fixture-secret","stoplists_app_fixture","stoplists_draft_test","localhost"))
                monkeypatch.delenv(draft.LEGACY_TLS_FLAG)
                assert (await post()).status==404
        finally:
            await pool.close()
    asyncio.run(run())

def test_legacy_mode_unknown_and_result_rejects_nonreadonly(monkeypatch):
    import config
    monkeypatch.setattr(config,"DB_URL","malformed-credential-fixture")
    assert draft._legacy_mode()=="unverified"
    with pytest.raises(RuntimeError):
        draft._legacy_tls_result((("fixture","x","x",False,False),"yes","prefer"),
            ("fixture","x","x",False,True),"prefer")

def test_actual_legacy_sync_pool_reconnect_after_backend_termination(isolated,monkeypatch):
    # Only the disposable PostgreSQL backend created below is terminated.
    import db as legacy
    from psycopg2.pool import ThreadedConnectionPool
    cfg=parse_dsn(DSN)
    pool=ThreadedConnectionPool(1,1,**{**cfg,"user":"stoplists_app_fixture","password":"stoplists_actor_fixture_password"})
    monkeypatch.setattr(legacy,"_pool",pool)
    try:
        with legacy.get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT pg_backend_pid()")
            pid=cur.fetchone()[0]
        with isolated() as conn,conn.cursor() as cur:
            cur.execute("SELECT pg_terminate_backend(%s,5000)",(pid,))
            assert cur.fetchone()[0]
        # The first request may fail on the stale connection; retry of a
        # safe read only (never a side-effecting operation) must recover.
        try:
            with legacy.get_conn() as conn,conn.cursor() as cur:
                cur.execute("SELECT 1")
                assert cur.fetchone()[0]==1
        except psycopg2.Error:
            pass
        with legacy.get_conn() as conn,conn.cursor() as cur:
            cur.execute("SELECT 1")
            assert cur.fetchone()[0]==1
    finally:
        pool.closeall()

def test_actual_legacy_async_pool_reconnect_after_backend_termination(isolated,monkeypatch):
    import asyncio
    import asyncpg
    import db as legacy
    cfg=parse_dsn(DSN)
    async def run():
        pool=await asyncpg.create_pool(host=cfg["host"],port=int(cfg.get("port","5432")),
            database=cfg["dbname"],user="stoplists_app_fixture",password="stoplists_actor_fixture_password",
            ssl=False,min_size=1,max_size=1,statement_cache_size=0)
        monkeypatch.setattr(legacy,"_async_pool",pool)
        try:
            async with legacy.get_pool().acquire() as conn:
                pid=await conn.fetchval("SELECT pg_backend_pid()")
            with isolated() as conn,conn.cursor() as cur:
                cur.execute("SELECT pg_terminate_backend(%s,5000)",(pid,))
                assert cur.fetchone()[0]
            try:
                async with legacy.get_pool().acquire(timeout=3) as conn:
                    assert await conn.fetchval("SELECT 1")==1
            except (asyncpg.PostgresError,asyncpg.InterfaceError,ConnectionError):
                pass
            async with legacy.get_pool().acquire(timeout=3) as conn:
                assert await conn.fetchval("SELECT 1")==1
        finally:
            await pool.close()
    asyncio.run(run())

def test_actual_strict_legacy_preflight_owner_only_and_separate_flag(isolated,monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from utils import legacy_pool_tls as strict
    async def auth(request):
        actor=int(request.headers.get("X-Fixture-Actor","91"))
        return {"user_id":actor,"is_super_admin":actor in (91,94)},None
    monkeypatch.setattr(draft,"get_admin_user",auth)
    monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
    monkeypatch.setenv(draft.FLAG,"1")
    monkeypatch.setenv(draft.PERSIST_FLAG,"1")
    monkeypatch.setenv(draft.LEGACY_TLS_FLAG,"1")
    monkeypatch.delenv(draft.STRICT_TLS_FLAG,raising=False)
    monkeypatch.delenv(strict.MODE,raising=False)
    calls=[]
    async def proof(raw,actor,sql):
        assert actor==91 and sql==draft._ID_OWNER
        calls.append(True)
        return strict._result("verified",qualified=True,sync=True,asynchronous=True,
            sync_backend="no",async_backend="no",identity=True)
    monkeypatch.setattr(strict,"preflight",proof)
    async def run():
        app=web.Application()
        app.add_routes(draft.routes)
        async with TestClient(TestServer(app)) as client:
            url="/api/admin/stoplists-draft/legacy-tls-strict-preflight"
            async def post(actor=91,body=None):
                return await client.post(url,json={} if body is None else body,
                    headers={"X-Wokker-Portal":"admin","X-Fixture-Actor":str(actor)})
            assert (await post()).status==404
            monkeypatch.setenv(draft.STRICT_TLS_FLAG,"1")
            assert (await post(93)).status==403
            assert (await post(94)).status==403
            assert (await post(body={"password":"fixture-secret"})).status==400
            assert not calls
            result=await post()
            assert result.status==200 and result.headers["Cache-Control"]=="no-store"
            assert (await result.json())["data"]==strict._result("verified",qualified=True,sync=True,asynchronous=True,
                sync_backend="no",async_backend="no",identity=True)
            assert len(calls)==1 and not strict.enabled()
            monkeypatch.setenv(strict.MODE,"1")
            assert (await post()).status==404 and len(calls)==1
            monkeypatch.delenv(strict.MODE)
            monkeypatch.delenv(draft.STRICT_TLS_FLAG)
            assert (await post()).status==404
    asyncio.run(run())
