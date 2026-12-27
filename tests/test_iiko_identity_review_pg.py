"""Read-only desktop Admin export and reconciliation against disposable PostgreSQL."""
import asyncio
import os
from urllib.parse import urlsplit

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg2
import pytest


@pytest.mark.skipif(not os.getenv("WOKKER_IIKO_IDENTITY_TEST_DSN"), reason="requires disposable PostgreSQL")
def test_admin_identity_export_and_aggregate_preview_read_only(monkeypatch):
    dsn = os.environ["WOKKER_IIKO_IDENTITY_TEST_DSN"]
    url = urlsplit(dsn)
    assert url.scheme == "postgresql" and url.hostname == "127.0.0.1" and url.path == "/wokker_identity_review_test"
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("ADMIN_PASSWORD", "synthetic-only")
    secret = bytes.fromhex("ab" * 32)
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", secret.hex())
    monkeypatch.delenv("WOKKER_IIKO_IDENTITY_REVIEW_ENABLED", raising=False)
    from routes import iiko_identity_review, portal_session
    import db

    monkeypatch.setattr(db,"DB_URL",dsn)
    monkeypatch.setattr(db,"_pool",None)
    monkeypatch.setattr(iiko_identity_review,"primary_enabled",portal_session.is_portal_host)
    cookies = {i:chr(96+i) * 43 for i in range(1,10)}
    mobile = "m." + "z" * 43
    conn = psycopg2.connect(dsn)

    def uid(n):
        return f"00000000-0000-4000-8000-{n:012x}"

    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace")
            assert not cur.fetchall()
            cur.execute("""
                CREATE TABLE users(user_id bigint PRIMARY KEY, position text, is_admin boolean,
                     is_super_admin boolean, is_fired boolean DEFAULT false, office_employee boolean DEFAULT false,
                     permissions jsonb DEFAULT '{}', personnel_number text, restaurant_key text, login text UNIQUE);
                CREATE TABLE restaurants(key text PRIMARY KEY, name text, force_status text, sort int DEFAULT 0);
                CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                CREATE TABLE control_guest_identity_history(user_id bigint PRIMARY KEY);
                INSERT INTO restaurants(key,name,force_status) VALUES ('alpha','Альфа','open'),('beta','Бета','open'),('closed','Закрыт','closed'),
                  ('admin','\u00a0Офис\u00a0','open'),('blank','\t','open');
                INSERT INTO users(user_id,position,is_admin,is_super_admin,permissions,personnel_number,restaurant_key) VALUES
                  (1,'HR-специалист',true,false,'{}',NULL,NULL),
                  (2,'Сотрудник',true,true,'{}',NULL,NULL),
                  (3,'Руководитель проекта',true,false,'{}',NULL,NULL),
                  (4,'Территориальный управляющий',true,false,'{"admin_access":true}',NULL,'alpha'),
                  (5,'Повар',false,false,'{}','007','alpha'),
                  (6,'Повар',false,false,'{}','7','beta'),
                  (7,'Тайный гость',true,false,'{}','012','alpha'),
                  (8,'Повар',false,false,'{}','020','alpha'),
                  (9,'Повар',false,false,'{}','021','closed'),
                  (10,'Повар',false,false,'{}','013','alpha');
                UPDATE users SET is_fired=TRUE WHERE user_id=8;
                INSERT INTO control_guest_identity_history VALUES (10);
            """)
            for uid_, cookie in cookies.items():
                cur.execute("INSERT INTO web_sessions VALUES (%s,%s,NOW())",
                            (portal_session._session_db_key(cookie,secret),uid_))
            cur.execute("INSERT INTO web_sessions VALUES (%s,1,NOW())",(portal_session._session_db_key(mobile,secret),))
            cur.execute("SELECT token,last_used_at FROM web_sessions ORDER BY token")
            before = cur.fetchall()

        async def run():
            app=web.Application()
            iiko_identity_review.register_iiko_identity_review(app)
            async with TestClient(TestServer(app)) as client:
                parent="/api/admin/iiko-identity-review/"
                h={"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN,"X-Wokker-Portal":"admin"}

                async def post(uid_,mode,body,expected,*,headers=None,raw_cookie=None):
                    h2=(headers if headers is not None else h).copy()
                    if uid_:
                        h2["Cookie"]=f"{portal_session.PORTAL_COOKIE_NAME}={raw_cookie or cookies[uid_]}"
                    async with client.post(parent+mode,headers=h2,json=body) as r:
                        assert r.status==expected,await r.text()
                        assert r.headers["Cache-Control"]=="no-store"
                        return await r.json()

                selection={"restaurants":["alpha"]}
                await post(1,"export",selection,404)
                await post(1,"scope",{},404)
                await post(2,"scope",{"check":"backend_role"},404)
                monkeypatch.setenv("WOKKER_IIKO_IDENTITY_REVIEW_ENABLED","1")
                await post(None,"export",selection,401)
                await post(None,"scope",{},401)
                assert (await post(1,"scope",{},200))["restaurants"]==[
                    {"key":"alpha","name":"Альфа"},{"key":"beta","name":"Бета"}
                ]
                await post(3,"scope",{},403)
                await post(1,"scope",{"restaurants":["alpha"]},400)
                # Role probe uses existing desktop scope POST, requires configured
                # session + genuine superadmin, and reveals only one fixed verdict.
                from utils import iiko_runtime_preflight as runtime_probe
                role_body={"check":"backend_role"}
                linked_body={"check":"dedicated_link_store"}
                from utils import iiko_review_connection as isolated
                with monkeypatch.context() as fresh:
                    for key in (isolated.URL_KEY,isolated.MODE_KEY,isolated.CA_KEY,isolated.ROLE_KEY):
                        fresh.delenv(key,raising=False)
                    fresh.setattr(runtime_probe,"_running",False)
                    fresh.setattr(runtime_probe,"_not_before",0.0)
                    assert (await post(2,"scope",{},200))["dedicated_link_check"] is True
                    assert "dedicated_link_check" not in await post(1,"scope",{},200)
                    await post(None,"scope",linked_body,401)
                    await post(2,"scope",linked_body,403,raw_cookie=mobile)
                    await post(2,"scope",linked_body,403,headers={**h,"Origin":"https://other.invalid"})
                    for who in (1,3,4,5,7,8):
                        await post(who,"scope",linked_body,401 if who==8 else 403)
                    await post(2,"scope",{**linked_body,"role":"operator"},400)
                    # No fallback even though the ordinary elevated test DB is up.
                    assert await post(2,"scope",linked_body,200)=={"verdict":"not_configured"}
                    assert await post(2,"scope",linked_body,429)=={"error":"busy"}
                with monkeypatch.context() as checked:
                    checked.setattr(runtime_probe,"acquire",lambda:True)
                    checked.setattr(runtime_probe,"release",lambda:None)
                    for value in ("dedicated_candidate","dedicated_ready","operator_review","private_value"):
                        def test_verdict(cur):
                            cur.execute("SHOW transaction_read_only")
                            assert cur.fetchone()["transaction_read_only"]=="on"
                            return value
                        checked.setattr(isolated,"preflight",test_verdict)
                        if value=="private_value":
                            assert await post(2,"scope",linked_body,503)=={"error":"unavailable"}
                        else:
                            assert await post(2,"scope",linked_body,200)=={"verdict":value}
                # Real HTTP entry, real service role from the app's get_conn(), and
                # the checked-in catalog SQL. The disposable CI DB has an elevated
                # service login; return exactly one coarse denial, never its name.
                with monkeypatch.context() as actual_gate:
                    actual_gate.setattr(runtime_probe,"_running",False)
                    actual_gate.setattr(runtime_probe,"_not_before",0.0)
                    assert await post(2,"scope",role_body,200)=={"verdict":"privileged_or_shared"}
                    assert await post(2,"scope",role_body,429)=={"error":"busy"}
                with monkeypatch.context() as role_patch:
                    role_calls=[]; claims=[]; releases=[]; mode=["restricted_candidate"]
                    def claim():
                        claims.append(1)
                        return mode[0]!="busy"
                    def release():
                        releases.append(1)
                    def inspect(cur):
                        role_calls.append(1)
                        cur.execute("SHOW transaction_read_only")
                        assert cur.fetchone()["transaction_read_only"]=="on"
                        cur.execute("SHOW transaction_isolation")
                        assert cur.fetchone()["transaction_isolation"]=="read committed"
                        cur.execute("SHOW statement_timeout")
                        assert cur.fetchone()["statement_timeout"]=="2s"
                        if mode[0]=="revoke":
                            with conn,conn.cursor() as c:
                                c.execute("UPDATE users SET is_super_admin=FALSE WHERE user_id=2")
                            return "restricted_candidate"
                        if mode[0]=="expire":
                            with conn,conn.cursor() as c:
                                c.execute("DELETE FROM web_sessions WHERE token=%s",
                                          (portal_session._session_db_key(cookies[2],secret),))
                            return "restricted_candidate"
                        if mode[0]=="db_error":
                            raise psycopg2.OperationalError("synthetic private detail")
                        if mode[0]=="unavailable":
                            raise runtime_probe.PreflightUnavailable()
                        return mode[0]
                    role_patch.setattr(runtime_probe,"acquire",claim)
                    role_patch.setattr(runtime_probe,"release",release)
                    role_patch.setattr(runtime_probe,"inspect",inspect)
                    assert (await post(2,"scope",{},200))["runtime_role_check"] is True
                    assert "runtime_role_check" not in await post(1,"scope",{},200)
                    assert claims==role_calls==releases==[]
                    await post(None,"scope",role_body,401)
                    await post(2,"scope",role_body,403,raw_cookie=mobile)
                    await post(2,"scope",role_body,403,headers={**h,"Origin":"https://other.invalid"})
                    for who in (1,3,4,5,7,8):
                        await post(who,"scope",role_body,401 if who==8 else 403)
                    await post(2,"scope",{"check":"backend_role","role":"postgres"},400)
                    await post(2,"scope",{"check":"role"},400)
                    await post(2,"scope",{"check":True},400)
                    assert claims==role_calls==releases==[]
                    for verdict in ("restricted_candidate","privileged_or_shared","operator_review"):
                        mode[0]=verdict
                        assert await post(2,"scope",role_body,200)=={"verdict":verdict}
                    assert len(claims)==len(role_calls)==len(releases)==3
                    mode[0]="busy"
                    assert await post(2,"scope",role_body,429)=={"error":"busy"}
                    assert len(role_calls)==len(releases)==3
                    for verdict in ("unexpected_private_value","db_error","unavailable"):
                        mode[0]=verdict
                        assert await post(2,"scope",role_body,503)=={"error":"unavailable"}
                    mode[0]="revoke"
                    try:
                        assert await post(2,"scope",role_body,403)=={"error":"forbidden"}
                    finally:
                        with conn,conn.cursor() as c:
                            c.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=2")
                    mode[0]="expire"
                    try:
                        assert await post(2,"scope",role_body,401)=={"error":"unauthorized"}
                    finally:
                        token=portal_session._session_db_key(cookies[2],secret)
                        original=next(value for key,value in before if key==token)
                        with conn,conn.cursor() as c:
                            c.execute("INSERT INTO web_sessions VALUES (%s,2,%s)",(token,original))
                    assert len(role_calls)==len(releases)==8 and len(claims)==9

                await post(1,"export",selection,403,raw_cookie=mobile)
                await post(1,"export",selection,403,headers={**h,"Origin":"https://other.invalid"})
                for uid_ in (3,4,5,7,8):
                    await post(uid_,"export",selection,401 if uid_==8 else 403)
                for excluded in ("closed", "admin", "blank"):
                    await post(1,"export",{"restaurants":["alpha",excluded]},403)
                await post(1,"export",{"restaurants":["alpha","alpha"]},400)
                assert (await post(1,"export",selection,200))["items"]==[
                    {"wokker_user_id":"5","restaurant_key":"alpha","personnel_number":"007"}]
                with conn,conn.cursor() as c:
                    c.execute("UPDATE users SET position=%s WHERE user_id=7", ("СПЕЦИАЛИСТ\u00a0по стандартам",))
                assert (await post(1,"export",selection,200))["items"]==[
                    {"wokker_user_id":"5","restaurant_key":"alpha","personnel_number":"007"}]
                assert (await post(2,"export",{"restaurants":["alpha","beta"]},200))["items"][1]["personnel_number"]=="7"

                payload={"locations":[{"restaurant_key":"alpha","organization_id":uid(1),"attendance_type_ids":[uid(2)]}],
                         "employees":[
                             {"organization_id":uid(1),"iiko_employee_id":uid(3),"personnel_number":"007","is_fired":False},
                             {"organization_id":uid(1),"iiko_employee_id":uid(4),"personnel_number":"7","is_fired":False},
                         ]}
                for uid_ in (1,2):
                    result=await post(uid_,"preview",payload,200)
                    assert set(result)=={"counts","onboarding_verified"}
                    assert result["onboarding_verified"] is False
                    assert result["counts"]["matched_employees"]==1
                    assert result["counts"]["onboarding_unverified"]==1
                    assert "onboarding_confirmed_missing" not in result["counts"]
                # Explicit same-home review; one live-equivalent mocked provider result,
                # real desktop auth, PostgreSQL locks, store, single-use handle and ACL.
                import json
                from pathlib import Path
                from datetime import datetime,timezone,timedelta
                from routes import iiko_same_point_review as links
                from utils import iiko_identity_verify as source
                from utils import iiko_roster_link_review as store
                now=datetime.now(timezone.utc); today=now.astimezone(store.MSK).date()
                with monkeypatch.context() as m:
                    m.setattr(links,"primary_enabled",portal_session.is_portal_host)
                    with conn,conn.cursor() as c:
                        c.execute("ALTER TABLE users ADD COLUMN full_name text DEFAULT 'Сотрудник теста'")
                        c.execute("ALTER TABLE restaurants ADD COLUMN territory_manager_id bigint")
                        c.execute(Path("tests/fixtures/iiko_roster_link_review.sql").read_text())
                        c.execute("ALTER TABLE wokker_review_private.roster_link_review FORCE ROW LEVEL SECURITY")
                        c.execute("CREATE ROLE review_runtime_ci LOGIN; CREATE ROLE review_verifier_ci NOLOGIN")
                        c.execute("GRANT USAGE ON SCHEMA wokker_review_private TO review_runtime_ci")
                        c.execute("GRANT SELECT, INSERT ON wokker_review_private.roster_link_review TO review_runtime_ci")
                        c.execute("CREATE POLICY ci_review_read ON wokker_review_private.roster_link_review FOR SELECT TO review_runtime_ci USING(true)")
                        c.execute("CREATE POLICY ci_review_insert ON wokker_review_private.roster_link_review FOR INSERT TO review_runtime_ci WITH CHECK(true)")
                        migration=Path("ops/iiko_home_links/dedicated_guards.sql").read_text()
                        c.execute(migration.replace("REPLACE_WITH_VERIFIED_RUNTIME_ROLE","review_runtime_ci").replace(
                            "REPLACE_WITH_APPROVED_NOLOGIN_VERIFIER","review_verifier_ci"))
                    from contextlib import contextmanager
                    from psycopg2.extras import RealDictCursor
                    from utils import iiko_review_connection as restricted
                    @contextmanager
                    def isolated_review_tx(*,read_only,serializable,primary_cur):
                        assert primary_cur is not None
                        other=psycopg2.connect(dsn)
                        try:
                            # Fixture admin may set synthetic session authorization;
                            # production guard accepts only exact LOGIN, not SET ROLE.
                            other.autocommit=True
                            with other.cursor() as setup:
                                setup.execute("SET SESSION AUTHORIZATION review_runtime_ci")
                            other.autocommit=False
                            with other,other.cursor(cursor_factory=RealDictCursor) as c:
                                c.execute("SET TRANSACTION ISOLATION LEVEL "+("SERIALIZABLE" if serializable else "READ COMMITTED")+
                                          (", READ ONLY" if read_only else ", READ WRITE"))
                                c.execute("SET LOCAL lock_timeout='800ms'")
                                c.execute("SET LOCAL statement_timeout='2s'")
                                yield c
                        finally:
                            other.close()
                    m.setattr(restricted,"transaction",isolated_review_tx)
                    # Verify direct runtime disallows raw public card/session and guard
                    # only accepts actual actor/session/point/card in restricted SERIALIZABLE.
                    with conn,conn.cursor() as c:
                        c.execute("""SELECT has_any_column_privilege('review_runtime_ci','public.users','SELECT,INSERT,UPDATE'),
                          has_any_column_privilege('review_runtime_ci','public.web_sessions','SELECT,INSERT,UPDATE'),
                          has_function_privilege('review_runtime_ci','wokker_review_acl.guard_approval(bigint,text,text,bigint)','EXECUTE')""")
                        assert c.fetchone()==(False,False,True)
                    with conn,conn.cursor() as primary:
                        with isolated_review_tx(read_only=False,serializable=True,primary_cur=primary) as c:
                            badtoken=portal_session._session_db_key(cookies[1],secret)
                            c.execute("SELECT * FROM wokker_review_acl.guard_approval(%s,%s,%s,%s)",(1,badtoken,"alpha",5))
                            assert c.fetchall()==[]
                            c.execute("SELECT * FROM wokker_review_acl.guard_approval(%s,%s,%s,%s)",(2,badtoken,"alpha",5))
                            assert c.fetchall()==[]
                            token=portal_session._session_db_key(cookies[2],secret)
                            c.execute("SELECT * FROM wokker_review_acl.guard_approval(%s,%s,%s,%s)",(2,token,"beta",5))
                            assert c.fetchone()=={"eligible":False,"exact_code":None}
                            c.execute("SELECT * FROM wokker_review_acl.guard_approval(%s,%s,%s,%s)",(2,token,"alpha",5))
                            assert c.fetchone()=={"eligible":True,"exact_code":"007"}

                    q={"restaurant":"alpha","wokker_user_id":"5"}
                    path="same-point/"
                    await post(2,path+"staff",{"restaurant":"alpha"},404)
                    for n in ("WOKKER_SCHEDULE_SUPERVISOR_ROSTER","WOKKER_IIKO_ROSTER_LINK_REVIEW_ENABLED",
                              "WOKKER_IIKO_IDENTITY_VERIFY_ENABLED","WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED",
                              "WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED","WOKKER_IIKO_ACCOUNT_HOLD_ENABLED"):
                        m.setenv(n,"1")
                    m.setenv("WOKKER_IIKO_ROSTER_LINK_BASE_GENERATION","1")
                    m.setenv("WOKKER_SCHEDULE_PUBLICATION_START",(today-timedelta(days=3)).isoformat())
                    for n in ("APP_ID","CLIENT_SECRET","API_KEY"):
                        m.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_"+n,"synthetic-value")
                    base={"version":1,"source":"iiko_cloud_attendance","valid_from":today.isoformat(),
                          "valid_until":(today+timedelta(days=3)).isoformat(),"restaurants":[
                          {"restaurant_key":"alpha","organization_id":uid(1),"attendance_type_ids":[uid(2)],
                           "employees":[{"wokker_user_id":11,"iiko_employee_id":uid(11)}]},
                          {"restaurant_key":"beta","organization_id":uid(20),"attendance_type_ids":[uid(21)],
                           "employees":[{"wokker_user_id":12,"iiko_employee_id":uid(22)}]}]}
                    m.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP",json.dumps(base))
                    calls=[]
                    async def verify(point,number,*,recheck):
                        assert await recheck() is True and number=="007" and point.restaurant_key=="alpha"
                        calls.append(1)
                        return source.Verification("verified",uid(3),datetime.now(timezone.utc))
                    m.setattr(source,"verify",verify)
                    assert "same_point_review" not in await post(1,"scope",{},200)
                    assert (await post(2,"scope",{},200))["same_point_review"] is True
                    await post(1,path+"staff",{"restaurant":"alpha"},403)
                    await post(2,path+"staff",{"restaurant":"alpha"},403,raw_cookie=mobile)
                    await post(2,path+"verify",{**q,"employee_id":uid(3)},400)
                    assert (await post(2,path+"staff",{"restaurant":"alpha"},200))=={
                        "items":[{"display_name":"Сотрудник теста","wokker_user_id":"5"}]}
                    assert await post(2,path+"verify",{**q,"wokker_user_id":"7"},200)=={"status":"conflict"}
                    assert not calls
                    with m.context() as missing:
                        @contextmanager
                        def unavailable(**kwargs):
                            raise restricted.DedicatedUnavailable()
                            yield
                        missing.setattr(restricted,"transaction",unavailable)
                        assert await post(2,path+"staff",{"restaurant":"alpha"},200)=={"status":"unavailable"}
                        assert await post(2,path+"verify",q,200)=={"status":"unavailable"}
                        assert not calls
                    out=await post(2,path+"verify",q,200)
                    assert set(out)=={"status","expires_at","review_handle"} and out["status"]=="verified"
                    assert len(calls)==1
                    with conn,conn.cursor() as c:
                        c.execute("UPDATE users SET personnel_number='08' WHERE user_id=5")
                    approval={**q,"review_handle":out["review_handle"]}
                    assert (await post(2,path+"approve",approval,200))["status"]=="conflict"
                    with conn,conn.cursor() as c:
                        c.execute("SELECT COUNT(*) FROM wokker_review_private.roster_link_review");assert c.fetchone()[0]==0
                        c.execute("UPDATE users SET personnel_number='007' WHERE user_id=5")
                    out=await post(2,path+"verify",q,200);approval={**q,"review_handle":out["review_handle"]}
                    # Two independently reviewed proposals race for the same identity.
                    second=await post(2,path+"verify",q,200)
                    rival={**q,"review_handle":second["review_handle"]}
                    answers=await asyncio.gather(post(2,path+"approve",approval,200),
                                                 post(2,path+"approve",rival,200))
                    assert sum(r["status"]=="approved" for r in answers)==1
                    assert all(r["status"] in ("approved","conflict","recheck","unavailable") for r in answers)
                    assert (await post(2,path+"approve",approval,200))=={"status":"recheck"}
                    assert (await post(2,path+"staff",{"restaurant":"alpha"},200))=={"status":"no_eligible"}
                    # Separate public/private reads preserve original global
                    # exclusion-before-LIMIT semantics, even after a transfer.
                    attempted=len(calls)
                    with conn,conn.cursor() as c:
                        c.execute("""INSERT INTO users(user_id,position,restaurant_key,personnel_number,full_name)
                          SELECT i,'Повар','alpha','card-'||i,'Synthetic '||i
                          FROM generate_series(1001,1100) AS i""")
                    try:
                        result=await post(2,path+"staff",{"restaurant":"alpha"},200)
                        assert len(result["items"])==100
                        assert {row["wokker_user_id"] for row in result["items"]}=={str(i) for i in range(1001,1101)}
                        with conn,conn.cursor() as c:
                            c.execute("""INSERT INTO users(user_id,position,restaurant_key,personnel_number,full_name)
                                         VALUES(1101,'Повар','alpha','card-1101','Overflow')""")
                        assert await post(2,path+"staff",{"restaurant":"alpha"},200)=={"status":"conflict"}
                    finally:
                        with conn,conn.cursor() as c:
                            c.execute("DELETE FROM users WHERE user_id BETWEEN 1001 AND 1101")
                    with conn,conn.cursor() as c:
                        c.execute("UPDATE users SET restaurant_key='beta' WHERE user_id=5")
                    try:
                        result=await post(2,path+"staff",{"restaurant":"beta"},200)
                        assert {row["wokker_user_id"] for row in result["items"]}=={"6"}
                        assert await post(2,path+"verify",{"restaurant":"beta","wokker_user_id":"5"},200)=={"status":"conflict"}
                        assert len(calls)==attempted  # do not contact iiko for existing approved ID
                    finally:
                        with conn,conn.cursor() as c:
                            c.execute("UPDATE users SET restaurant_key='alpha' WHERE user_id=5")
                    with conn,conn.cursor() as c:
                        c.execute("SELECT staff_id,remote_id::text,effective_from FROM wokker_review_private.roster_link_review")
                        assert c.fetchall()==[(5,uid(3),today)]
                await post(3,"preview",payload,403)
                await post(1,"preview",{**payload,"anchors":[{"personnel_number":"7","anchor_status":"absent"}]},400)
                await post(1,"preview",{**payload,"employees":[{**payload["employees"][0],"name":"Данные не нужны"}]},400)

        asyncio.run(run())
        with conn, conn.cursor() as cur:
            cur.execute("SELECT token,last_used_at FROM web_sessions ORDER BY token")
            assert cur.fetchall()==before
            cur.execute("SELECT count(*) FROM users")
            assert cur.fetchone()[0]==10
    finally:
        db.close_pool()
        try:
            with conn,conn.cursor() as c:
                c.execute("DROP SCHEMA IF EXISTS wokker_review_acl CASCADE")
                for name in ("review_runtime_ci","review_verifier_ci"):
                    c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s",(name,))
                    if c.fetchone():
                        from psycopg2 import sql
                        c.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(name)))
                        c.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))
        finally:
            conn.close()
