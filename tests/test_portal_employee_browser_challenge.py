"""Desktop password change must not authenticate before consuming the challenge."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
import uuid

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg2
from psycopg2 import sql
import pytest

@pytest.fixture(autouse=True)
def _isolated_behavior_connections(monkeypatch):
    # These pre-existing behavior tests supply disposable/fake legacy factories.
    # Dedicated production routing/role assertions live in the separate
    # test_portal_employee_auth_pool.py contract; no runtime bypass is present.
    from utils import employee_auth_pool
    from contextlib import asynccontextmanager

    monkeypatch.setattr(employee_auth_pool, "sync_connection", lambda factory: factory())

    @asynccontextmanager
    async def supplied_connection(pool):
        async with pool.acquire() as conn:
            yield conn

    monkeypatch.setattr(employee_auth_pool, "async_connection", supplied_connection)


from routes import portal_session as portal, employee_first_login as route, users
from utils import employee_first_login as first, employee_browser_challenge as challenge
from utils.security import hash_password, verify_password

HEADERS={"Host": portal.PORTAL_HOST,"Origin":portal.PORTAL_ORIGIN}
SECRET=bytes.fromhex("5e"*32)
NEXT="synthetic next password"


def test_browser_flag_and_legacy_mobile_stay_off(monkeypatch):
    monkeypatch.delenv("WOKKER_EMPLOYEE_BROWSER_CHALLENGE",raising=False)
    monkeypatch.setenv("WOKKER_EMPLOYEE_FIRST_LOGIN","1")
    assert not challenge.enabled()
    monkeypatch.setenv("WOKKER_EMPLOYEE_BROWSER_CHALLENGE","1")
    request=type("Request",(),{"cookies":{},"host":portal.PORTAL_HOST})()
    res=asyncio.run(portal._first_login_response(request,{"user_id":1},{"login":"emp01","password":"fake"},SECRET,True))
    assert res.status==409 and not res.cookies


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"),reason="isolated PostgreSQL required")
def test_browser_challenge_end_to_end_atomic_reload_expiry_roles_and_rollback(monkeypatch):
    schema="browser_challenge_"+uuid.uuid4().hex
    dsn=os.environ["PORTAL_TEST_DSN"]
    @contextmanager
    def connect():
        conn=psycopg2.connect(dsn,options=f"-c search_path={schema}")
        try:
            with conn: yield conn
        finally: conn.close()
    monkeypatch.setattr(first,"get_conn",connect)
    monkeypatch.setattr(challenge,"get_conn",connect)
    monkeypatch.setattr(portal,"get_conn",connect)
    monkeypatch.setattr(users,"get_conn",connect)
    for name in ("WOKKER_EMPLOYEE_BROWSER_CHALLENGE","WOKKER_EMPLOYEE_FIRST_LOGIN","WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN"):
        monkeypatch.setenv(name,"1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET",SECRET.hex())
    root=Path(__file__).resolve().parents[1]
    pw=[first.issue() for _ in range(6)]
    ordinary="synthetic current campaign password"
    def user(login):
        with connect() as db,db.cursor() as cur:
            cur.execute("SELECT user_id,login,password_hash,is_fired,is_super_admin,position FROM users WHERE login=%s",(login,))
            row=cur.fetchone()
            return dict(zip([x.name for x in cur.description],row)) if row else None
    monkeypatch.setattr(portal,"_sync_get_user_by_login",user)
    monkeypatch.setattr(portal,"_check_rate_limit",lambda _:True)
    monkeypatch.setattr(route,"_check_rate_limit",lambda _:True)
    def lookup_session(key):
        with connect() as db,db.cursor() as cur:
            cur.execute("SELECT user_id FROM web_sessions WHERE token=%s",(key,))
            row=cur.fetchone()
            return row[0] if row else None
    monkeypatch.setattr(portal,"_sync_get_session_user",lookup_session)
    monkeypatch.setattr(portal,"_sync_get_user",lambda uid:user(f"emp0{uid}"))
    with connect() as db,db.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        cur.execute("""CREATE TABLE users(user_id bigint PRIMARY KEY, login text UNIQUE,password_hash text,
                   is_fired boolean DEFAULT false,is_super_admin boolean DEFAULT false,position text DEFAULT 'Сотрудник',
                   is_admin boolean DEFAULT false,restaurant_key text,permissions jsonb DEFAULT '{}');
                   CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                   CREATE TABLE sales_sessions(token_hash text PRIMARY KEY,user_id bigint);
                   CREATE TABLE timesheet_sessions(token_hash text PRIMARY KEY,user_id bigint);
                   CREATE TABLE control_sessions(token_hash text PRIMARY KEY,user_id bigint);
                   CREATE TABLE admin_audit(admin_id bigint,action text,target_type text,target_id text,details text);""")
        for filename in ("065_employee_first_login.sql","067_employee_password_campaign.sql","068_employee_browser_challenge.sql"):
            cur.execute((root/"database"/filename).read_text())
    try:
        with connect() as db,db.cursor() as cur:
            cur.execute("INSERT INTO wokker_employee_password_campaign(singleton) VALUES(true)")
            for i in range(1,7):
                cur.execute("INSERT INTO users(user_id,login,password_hash) VALUES(%s,%s,%s)",
                            (i,f"emp0{i}",hash_password(ordinary) if i==2 else first.PENDING_PASSWORD))
                if i!=2: first.install(cur,i,f"emp0{i}",pw[i-1])
                cur.execute("INSERT INTO wokker_employee_password_campaign_members(user_id) VALUES(%s)",(i,))
            cur.execute("UPDATE users SET position='Тайный гость' WHERE user_id=6")
            cur.execute("INSERT INTO users(user_id,login,password_hash) VALUES(7,'emp07',%s)",(hash_password(ordinary),))
            cur.execute("INSERT INTO users(user_id,login,is_super_admin,is_admin) VALUES(9,'adm09',true,true)")
            cur.execute("INSERT INTO wokker_employee_password_campaign_members(user_id) VALUES(7)")
            cur.execute("INSERT INTO web_sessions(token,user_id,last_used_at) VALUES('verified-admin',9,NOW()),('target-old',7,NOW())")
            for table,column in (("web_sessions","token"),("sales_sessions","token_hash"),("timesheet_sessions","token_hash"),("control_sessions","token_hash")):
                cur.execute(sql.SQL("INSERT INTO {}({},user_id) VALUES('old',1)").format(sql.Identifier(table),sql.Identifier(column)))
        async def scenario():
            app=web.Application()
            portal.register_portal_session_routes(app)
            app.add_routes(route.routes)
            async with TestClient(TestServer(app)) as client:
                endpoint="/api/portal/first-login-challenge"
                login=await client.post("/api/portal/login",headers=HEADERS,json={"login":"emp01","password":pw[0]})
                assert login.status==409
                assert (await login.json())["browser_challenge"] is True
                c=login.cookies[challenge.COOKIE]
                assert c["secure"] and c["httponly"] and c["samesite"]=="Strict" and c["path"]=="/"
                assert login.cookies[portal.PORTAL_COOKIE_NAME]["max-age"]=="0"
                cookie={"Cookie":f"{challenge.COOKIE}={c.value}",**HEADERS}
                assert (await client.get("/api/portal/session",headers=cookie)).status==401
                assert (await client.get(endpoint,headers=cookie)).status==200  # reload
                assert (await client.post(endpoint,headers={**cookie,"Origin":"https://evil.invalid"},json={"new_password":NEXT})).status==403
                assert (await client.post(endpoint,headers=cookie,json={"new_password":pw[0]})).status==400
                response=await client.post(endpoint,headers=cookie,json={"new_password":NEXT})
                assert response.status==200
                assert response.cookies[challenge.COOKIE]["max-age"]=="0"
                session=response.cookies[portal.PORTAL_COOKIE_NAME].value
                assert (await client.get("/api/portal/session",headers={**HEADERS,"Cookie":f"{portal.PORTAL_COOKIE_NAME}={session}"})).status==200
                assert (await client.post(endpoint,headers=cookie,json={"new_password":NEXT})).status==401
                assert verify_password(NEXT,user("emp01")["password_hash"])
                with connect() as db,db.cursor() as cur:
                    cur.execute("SELECT count(*) FROM web_sessions WHERE user_id=1")
                    assert cur.fetchone()[0]==1
                    for table in ("sales_sessions","timesheet_sessions","control_sessions"):
                        cur.execute(sql.SQL("SELECT count(*) FROM {} WHERE user_id=1").format(sql.Identifier(table)))
                        assert cur.fetchone()[0]==0
                # Both campaign and invitation revoke on success, and concurrent replay is single winner.
                token=challenge.issue(2,"emp02",ordinary,SECRET,None)
                assert token
                keys=[portal._session_db_key(portal.secrets.token_urlsafe(32),SECRET) for _ in range(2)]
                with ThreadPoolExecutor(2) as pool:
                    results=list(pool.map(lambda key:challenge.complete(token,NEXT,SECRET,key),keys))
                assert sorted(results)==["invalid","ok"]
                # Rotation, reset, expiry and cancellation invalidate the exact old capability.
                a=challenge.issue(3,"emp03",pw[2],SECRET,None)
                b=challenge.issue(3,"emp03",pw[2],SECRET,None)
                assert a!=b and not challenge.available(a,SECRET) and challenge.available(b,SECRET)
                with connect() as db,db.cursor() as cur:
                    cur.execute("DELETE FROM wokker_employee_first_login WHERE user_id=3")
                    first.install(cur,3,"emp03",first.issue())
                assert not challenge.available(b,SECRET)
                d=challenge.issue(4,"emp04",pw[3],SECRET,None)
                with connect() as db,db.cursor() as cur:
                    cur.execute("UPDATE wokker_employee_browser_challenge SET expires_at=clock_timestamp()-interval '1 second' WHERE user_id=4")
                assert not challenge.available(d,SECRET)
                e=challenge.issue(5,"emp05",pw[4],SECRET,None)
                # Force session insertion failure; challenge consumption and password change must roll back.
                with connect() as db,db.cursor() as cur:
                    cur.execute("INSERT INTO web_sessions(token,user_id) VALUES('duplicate',1)")
                with pytest.raises(psycopg2.IntegrityError):
                    challenge.complete(e,NEXT,SECRET,"duplicate")
                assert user("emp05")["password_hash"]==first.PENDING_PASSWORD
                assert challenge.available(e,SECRET)
                with connect() as db,db.cursor() as cur:
                    cur.execute("SELECT completed_at FROM wokker_employee_password_campaign_members WHERE user_id=5")
                    assert cur.fetchone()[0] is None
                    cur.execute("SELECT relrowsecurity FROM pg_class WHERE oid='wokker_employee_browser_challenge'::regclass")
                    assert cur.fetchone()[0] is True
                    cur.execute("SELECT count(*) FROM aclexplode((SELECT relacl FROM pg_class WHERE oid='wokker_employee_browser_challenge'::regclass)) WHERE grantee=0")
                    assert cur.fetchone()[0]==0
                challenge.cancel(e,SECRET)
                assert not challenge.available(e,SECRET)
                assert challenge.issue(6,"emp06",pw[5],SECRET,None) is None
                # Joined contract: the real admin reset implementation replaces a prior challenge,
                # revokes old staff sessions, and its temporary credential permits only the new flow.
                stale=challenge.issue(7,"emp07",ordinary,SECRET,None)
                assert stale
                replacement=first.issue()
                assert users._sync_reset_employee_password(9,7,"verified-admin",replacement)=="emp07"
                assert not challenge.available(stale,SECRET)
                assert lookup_session("target-old") is None
                assert (await client.post("/api/portal/login",headers=HEADERS,
                                          json={"login":"emp07","password":ordinary})).status==401
                reset_login=await client.post("/api/portal/login",headers=HEADERS,
                                              json={"login":"emp07","password":replacement})
                assert reset_login.status==409 and (await reset_login.json())["browser_challenge"] is True
                new_cookie=reset_login.cookies[challenge.COOKIE].value
                after_reset={**HEADERS,"Cookie":f"{challenge.COOKIE}={new_cookie}"}
                assert (await client.get("/api/portal/session",headers=after_reset)).status==401
                completed=await client.post(endpoint,headers=after_reset,json={"new_password":NEXT})
                assert completed.status==200
                actual_session=completed.cookies[portal.PORTAL_COOKIE_NAME].value
                assert (await client.get("/api/portal/session",headers={**HEADERS,"Cookie":f"{portal.PORTAL_COOKIE_NAME}={actual_session}"})).status==200
                assert verify_password(NEXT,user("emp07")["password_hash"])
                assert not challenge.available(new_cookie,SECRET)
                with connect() as db,db.cursor() as cur:
                    cur.execute("SELECT count(*) FROM admin_audit WHERE action='employee_password_reset' AND target_id='7'")
                    assert cur.fetchone()[0]==1
                    cur.execute("SELECT count(*) FROM web_sessions WHERE user_id=7")
                    assert cur.fetchone()[0]==1
                monkeypatch.delenv("WOKKER_EMPLOYEE_BROWSER_CHALLENGE")
                assert (await client.get("/first-login/change",headers=HEADERS)).status==404
                assert (await client.get("/first-login",headers=HEADERS)).status==200
        asyncio.run(scenario())
        with connect() as db,db.cursor() as cur:
            cur.execute("DROP TABLE wokker_employee_browser_challenge")
            cur.execute("SELECT count(*) FROM users")
            assert cur.fetchone()[0]==8
            cur.execute("SELECT count(*) FROM wokker_employee_password_campaign_members")
            assert cur.fetchone()[0]==7
    finally:
        with connect() as db,db.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def _supplementary_preflight(cur):
    root=Path(__file__).resolve().parents[1]
    sql_text=(root/"ops/employee_password_campaign/preflight_four_tables.sql").read_text()
    statements="\n".join(line for line in sql_text.splitlines()
                         if not line.lstrip().startswith("--")).split(";")
    reports=[]
    try:
        for statement in statements:
            if statement.strip():
                cur.execute(statement)
                if cur.description:
                    names=[col.name for col in cur.description]
                    reports.append([dict(zip(names,row)) for row in cur.fetchall()])
        return reports
    finally:
        cur.execute("ROLLBACK")


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"),reason="isolated PostgreSQL required")
def test_four_table_runtime_preflight_scope_and_rollback_on_disposable_pg():
    """Never use a production DSN. Exercise the exact operator report and start."""
    from psycopg2.extensions import parse_dsn
    import asyncpg
    from utils import employee_password_preflight as runtime
    dsn=os.environ["PORTAL_TEST_DSN"]
    spec=parse_dsn(dsn)
    if spec.get("host") not in {"127.0.0.1","localhost","::1"} or spec.get("dbname")!="portal_test":
        pytest.skip("operator rehearsal requires isolated loopback portal_test")
    suffix=uuid.uuid4().hex
    schema="activation_synthetic_"+suffix
    owner="activation_owner_"+suffix
    reader="activation_reader_"+suffix
    conn=psycopg2.connect(dsn)
    conn.autocommit=True
    created=[]
    schema_created=False
    root=Path(__file__).resolve().parents[1]
    async def runtime_report():
        ac=await asyncpg.connect(dsn)
        try:
            await ac.execute(f'SET search_path TO "{schema}"')
            await ac.execute(f'SET ROLE "{owner}"')
            result=await runtime.inspect_connection(ac)
            assert not ac.is_in_transaction()
            return result
        finally:
            await ac.close()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), rolsuper FROM pg_roles WHERE rolname=current_user")
            if cur.fetchone()!=("portal_test",True):
                pytest.skip("requires isolated provisioning test role")
            cur.execute("SELECT count(*) FROM pg_roles WHERE rolname='authenticated'")
            assert cur.fetchone()[0]==0, "disposable test cluster required"
            for role in (owner,reader,"authenticated"):
                cur.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(sql.Identifier(role)))
                created.append(role)
            cur.execute("ALTER ROLE authenticated NOINHERIT")
            cur.execute(sql.SQL("CREATE SCHEMA {} AUTHORIZATION {}").format(sql.Identifier(schema),sql.Identifier(owner)))
            schema_created=True
            cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(owner)))
            cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            cur.execute("""CREATE TABLE users(user_id bigint PRIMARY KEY, login text,
                       password_hash text, is_fired boolean, is_super_admin boolean);
                       CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                       CREATE TABLE sales_sessions(token_hash text PRIMARY KEY,user_id bigint);
                       CREATE TABLE timesheet_sessions(token_hash text PRIMARY KEY,user_id bigint);
                       CREATE TABLE control_sessions(token_hash text PRIMARY KEY,user_id bigint);
                       CREATE TABLE admin_audit(admin_id bigint,action text,target_type text,target_id text,details text);
                       INSERT INTO users(user_id,login,is_fired,is_super_admin)
                       VALUES (1,'emp01',false,false),(2,'gst02',false,false),
                              (3,'adm03',false,true),(4,'emp04',true,false),
                              (5,'bad login',false,false),(6,'EMP01',NULL,false);
                       INSERT INTO web_sessions(token,user_id) VALUES('synthetic-existing',1)""")
            for name in ("065_employee_first_login.sql","067_employee_password_campaign.sql","068_employee_browser_challenge.sql"):
                cur.execute((root/"database"/name).read_text())
            report=_supplementary_preflight(cur)
            assert report[0]==[{"runtime_schema":schema,"not_superuser":True,"not_bypassrls":True,"fresh_install_schema_ready":True}]
            assert len(report[1])==4
            for row in report[1]:
                assert all(row[k] is True for k in ("installed","in_runtime_schema","regular_table","runtime_owns_table","row_security","may_select","may_insert","may_update","may_delete"))
                assert row["forced_row_security"] is row["runtime_row_security_active"] is False
                assert all(row[k]==0 for k in ("public_acl_entries","non_owner_acl_entries","non_owner_column_acl_entries","owned_sequences",
                                               "policies","data_api_roles_with_privileges","data_api_owner_memberships",
                                               "data_api_roles_with_column_privileges","data_api_roles_with_maintain"))
            assert len(report[2])==6
            assert all(row["runtime_row_security_active"] is False and all(row[k] is True for k in (
                "installed","in_runtime_schema","may_select_user_id","may_read_account",
                "may_update_password","may_insert_required","may_revoke_required")) for row in report[2])
            assert report[3][0]["unknown_account_flags"]==1
            assert report[3][0]["invalid_eligible_logins"]==1
            assert report[3][0]["eligible_login_collision_groups"]==1
            assert asyncio.run(runtime_report())["status"]=="blocked_cohort"
            # Deliberately create a narrow unexpected ACL, then prove it is detected.
            cur.execute(sql.SQL("GRANT SELECT ON wokker_employee_browser_challenge TO {}").format(sql.Identifier(reader)))
            assert next(row for row in _supplementary_preflight(cur)[1]
                        if row["name"]=="wokker_employee_browser_challenge")["non_owner_acl_entries"]>0
            assert asyncio.run(runtime_report())=={"status":"blocked_table_security"}
            cur.execute(sql.SQL("REVOKE SELECT ON wokker_employee_browser_challenge FROM {}").format(sql.Identifier(reader)))
            # Post-install drift that a relation-only ACL report could miss.
            cur.execute(sql.SQL("GRANT SELECT(token_digest) ON wokker_employee_browser_challenge TO {}").format(sql.Identifier(reader)))
            assert next(row for row in _supplementary_preflight(cur)[1]
                        if row["name"]=="wokker_employee_browser_challenge")["non_owner_column_acl_entries"]>0
            assert asyncio.run(runtime_report())=={"status":"blocked_table_security"}
            cur.execute(sql.SQL("REVOKE SELECT(token_digest) ON wokker_employee_browser_challenge FROM {}").format(sql.Identifier(reader)))
            cur.execute("CREATE SEQUENCE unexpected_employee_seq OWNED BY wokker_employee_browser_challenge.user_id")
            assert next(row for row in _supplementary_preflight(cur)[1]
                        if row["name"]=="wokker_employee_browser_challenge")["owned_sequences"]==1
            assert asyncio.run(runtime_report())=={"status":"blocked_table_security"}
            cur.execute("DROP SEQUENCE unexpected_employee_seq")
            cur.execute("RESET ROLE")
            cur.execute(sql.SQL("GRANT {} TO authenticated").format(sql.Identifier(owner)))
            cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(owner)))
            assert all(row["data_api_owner_memberships"]==1 for row in _supplementary_preflight(cur)[1])
            assert asyncio.run(runtime_report())=={"status":"blocked_table_security"}
            cur.execute("RESET ROLE")
            cur.execute(sql.SQL("REVOKE {} FROM authenticated").format(sql.Identifier(owner)))
            cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(owner)))
            cur.execute("SELECT current_setting('server_version_num')::integer")
            if cur.fetchone()[0]>=170000:
                cur.execute("GRANT MAINTAIN ON wokker_employee_browser_challenge TO authenticated")
                assert next(row for row in _supplementary_preflight(cur)[1]
                            if row["name"]=="wokker_employee_browser_challenge")["data_api_roles_with_maintain"]==1
                assert asyncio.run(runtime_report())=={"status":"blocked_table_security"}
                cur.execute("REVOKE MAINTAIN ON wokker_employee_browser_challenge FROM authenticated")
            # Abort first enrollment with invalid/unknown/colliding synthetic accounts.
            start=(root/"ops/employee_password_campaign/start.sql").read_text()
            with pytest.raises(psycopg2.Error,match="cohort preflight failed"):
                cur.execute(start)
            cur.execute("ROLLBACK")
            assert _supplementary_preflight(cur)[4][0]["already_started"] is False
            assert _supplementary_preflight(cur)[4][0]["enrolled"]==0
            cur.execute("DELETE FROM users WHERE user_id IN (5,6)")
            before=_supplementary_preflight(cur)
            assert before[3]==[{"eligible":2,"excluded_superadmins":1,"unknown_account_flags":0,
                                "invalid_eligible_logins":0,"eligible_login_collision_groups":0}]
            assert before[4][0]["already_started"] is False
            assert before[4][0]["enrolled"]==before[4][0]["pending"]==before[4][0]["completed"]==0
            assert before[5]==[{"eligible_not_enrolled":2}]
            assert before[6]==[{"open_individual_first_logins":0,"challenge_rows":0,"live_challenges":0}]
            assert asyncio.run(runtime_report())["status"]=="database_preflight_ready"
            cur.execute("ALTER TABLE web_sessions ENABLE ROW LEVEL SECURITY")
            cur.execute("ALTER TABLE web_sessions FORCE ROW LEVEL SECURITY")
            assert asyncio.run(runtime_report())=={"status":"blocked_dependency_security"}
            cur.execute("ALTER TABLE web_sessions NO FORCE ROW LEVEL SECURITY")
            cur.execute("ALTER TABLE web_sessions DISABLE ROW LEVEL SECURITY")
            # The report must fail instead of returning filtered users.
            cur.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
            cur.execute("ALTER TABLE users FORCE ROW LEVEL SECURITY")
            with pytest.raises(psycopg2.errors.InsufficientPrivilege,match="row-level security"):
                _supplementary_preflight(cur)
            cur.execute("ALTER TABLE users NO FORCE ROW LEVEL SECURITY")
            cur.execute("ALTER TABLE users DISABLE ROW LEVEL SECURITY")
            assert _supplementary_preflight(cur)==before
            # Emulate a changed login after the separately successful preflight.
            cur.execute("INSERT INTO users(user_id,login,is_fired,is_super_admin) VALUES(7,'emp01',false,false)")
            with pytest.raises(psycopg2.Error,match="cohort preflight failed"):
                cur.execute(start)
            cur.execute("ROLLBACK")
            assert _supplementary_preflight(cur)[4][0]["already_started"] is False
            cur.execute("DELETE FROM users WHERE user_id=7")
            assert _supplementary_preflight(cur)==before
            cur.execute(start)
            after=_supplementary_preflight(cur)
            assert after[4]==[{"already_started":True,"enrolled":2,"pending":2,"completed":0,
                              "enrolled_superadmins":0,"enrolled_fired":0,"unknown_member_status":0}]
            assert after[5]==[{"eligible_not_enrolled":0}]
            assert asyncio.run(runtime_report())["status"]=="blocked_cohort"
            cur.execute(start)  # one-shot marker prevents a second cohort.
            assert _supplementary_preflight(cur)==after
            cur.execute("SELECT count(*) FROM web_sessions")
            assert cur.fetchone()[0]==1
            # DISPOSABLE schema rollback rehearsal only; never do this on live campaign.
            cur.execute("""DROP TABLE wokker_employee_browser_challenge;
                           DROP TABLE wokker_employee_password_campaign_members;
                           DROP TABLE wokker_employee_password_campaign;
                           DROP TABLE wokker_employee_first_login""")
            cur.execute("SELECT count(*) FROM users")
            assert cur.fetchone()[0]==4
            cur.execute("SELECT count(*) FROM web_sessions")
            assert cur.fetchone()[0]==1
    finally:
        with conn.cursor() as cur:
            cur.execute("ROLLBACK")
            cur.execute("RESET ROLE")
            cur.execute("RESET search_path")
            if schema_created:
                cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
            for role in reversed(created):
                cur.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        conn.close()
