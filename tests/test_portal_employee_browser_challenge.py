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
