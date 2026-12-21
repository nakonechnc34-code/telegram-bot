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
                     permissions jsonb DEFAULT '{}', personnel_number text, restaurant_key text);
                CREATE TABLE restaurants(key text PRIMARY KEY, name text, force_status text, sort int DEFAULT 0);
                CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                CREATE TABLE control_guest_identity_history(user_id bigint PRIMARY KEY);
                INSERT INTO restaurants(key,name,force_status) VALUES ('alpha','Альфа','open'),('beta','Бета','open'),('closed','Закрыт','closed');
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
                monkeypatch.setenv("WOKKER_IIKO_IDENTITY_REVIEW_ENABLED","1")
                await post(None,"export",selection,401)
                await post(None,"scope",{},401)
                assert (await post(1,"scope",{},200))["restaurants"]==[
                    {"key":"alpha","name":"Альфа"},{"key":"beta","name":"Бета"}
                ]
                await post(3,"scope",{},403)
                await post(1,"scope",{"restaurants":["alpha"]},400)
                await post(1,"export",selection,403,raw_cookie=mobile)
                await post(1,"export",selection,403,headers={**h,"Origin":"https://other.invalid"})
                for uid_ in (3,4,5,7,8):
                    await post(uid_,"export",selection,401 if uid_==8 else 403)
                await post(1,"export",{"restaurants":["closed"]},403)
                await post(1,"export",{"restaurants":["alpha","alpha"]},400)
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
        conn.close()
