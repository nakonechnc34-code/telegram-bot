"""Mobile staff entry, ACL, and projected data."""
import asyncio
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg2
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_staff_mobile as mobile
from routes.portal_original import employee_document, retire_pilot_documents
from routes.portal_session import PORTAL_COOKIE_NAME, PORTAL_HOST, PORTAL_ORIGIN, is_portal_same_origin


def _headers(cookie="", origin=PORTAL_ORIGIN):
    return {"Host": PORTAL_HOST, "Origin": origin, "Cookie": f"{PORTAL_COOKIE_NAME}={cookie}"}


def test_home_preview_reads_only_abbreviated_names():
    class Reader:
        def execute(self, query, args):
            assert not any(key in query.lower() for key in ("phone", "medbook", "birth_date", "hire_date", "u.*"))
            assert "LIMIT 3" in query
            assert args == (1, True, "one", False, 1)
        def fetchall(self):
            return [{"given":"Анна", "initial":"Л"}, {"given":"1234", "initial":"Б"}]

    assert mobile._team_preview(Reader(), {"position":"Управляющий сменой","restaurant_key":"one","user_id":1}) == (
        200, {"names":["Анна Л."]})
    for user in ({"position":"Тайный гость"},{"position":"Повар"},{"position":"Управляющий сменой","is_fired":True}):
        assert mobile._team_preview(None, user)[0]==403


def test_mobile_staff_entry_routes(monkeypatch):
    cookie = "m." + "a" * 43
    user = {"user_id": 1}

    async def current(request):
        token = request.cookies.get(PORTAL_COOKIE_NAME)
        return user if token in {cookie, "a" * 43} and (request.method == "GET" or is_portal_same_origin(request)) else None

    monkeypatch.setattr(mobile, "get_portal_session_user", current)
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    monkeypatch.setattr(mobile, "_team_data", lambda *_:(403, {"error":"forbidden"}))

    async def run():
        app = web.Application(middlewares=[retire_pilot_documents])
        mobile.register_mobile_content(app, Path("frontend"), lambda _,key: key=="staff")
        app.router.add_get("/employer", employee_document)
        async with TestClient(TestServer(app)) as client:
            for view in ("team","news","standards","directory","profile"):
                bookmark = await client.get(f"/employer?view={view}",
                    headers={**_headers(),"User-Agent":"Mozilla/5.0 (iPhone) Safari/605.1.15"},
                    allow_redirects=False)
                assert bookmark.headers["Location"] == f"/mobile/{view}"
                alias = await client.get(f"/portal-pilot/employee?view={view}", headers=_headers(cookie), allow_redirects=False)
                assert alias.headers["Location"] == f"/mobile/{view}"
                page = await client.get(f"/mobile/{view}", headers=_headers(cookie))
                assert page.status == 200 and "portal-staff-mobile.js" in await page.text()
                assert page.headers["Cache-Control"] == "no-store"
                assert "'unsafe-inline'" not in page.headers["Content-Security-Policy"]
                for unauth in ("","a"*43):
                    api=await client.post(f"/api/portal/employee/mobile/{view}",headers=_headers(unauth),json={})
                    assert api.status==401
            for body in ({"id":True},{"offset":True},{"id":1,"offset":30},{"preview":0}):
                response=await client.post("/api/portal/employee/mobile/news",headers=_headers(cookie),json=body)
                assert response.status==400
            for body in ({"preview":1},{"preview":True,"id":2},{"offset":0}):
                assert (await client.post("/api/portal/employee/mobile/team",headers=_headers(cookie),json=body)).status==400
            for body in ({}, {"preview":True}):
                assert (await client.post("/api/portal/employee/mobile/team",headers=_headers(cookie),json=body)).status==403
            assert (await client.post("/api/portal/employee/mobile/team",headers=_headers(cookie,"https://outside.invalid"),json={})).status==401
    asyncio.run(run())


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"), reason="isolated PostgreSQL required")
def test_mobile_staff_data_postgres(monkeypatch):
    dsn=os.environ["PORTAL_TEST_DSN"]
    schema="staff_mobile_"+uuid4().hex
    admin=psycopg2.connect(dsn);admin.autocommit=True
    with admin.cursor() as cur:
        cur.execute(f"CREATE SCHEMA {schema}")

    @contextmanager
    def connect():
        conn=psycopg2.connect(dsn,options=f"-c search_path={schema}")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    monkeypatch.setattr(mobile,"get_conn",connect)
    monkeypatch.setattr(mobile,"_read_medbook_refs",lambda _:([],[],[]))
    try:
        with connect() as db,db.cursor() as cur:
            cur.execute(Path("database/000_create_core_tables.sql").read_text())
            cur.execute("""
                ALTER TABLE news ADD COLUMN level TEXT, ADD COLUMN publish_at TIMESTAMPTZ;
                ALTER TABLE standards ADD COLUMN number TEXT, ADD COLUMN group_name TEXT,
                    ADD COLUMN content_type TEXT, ADD COLUMN content_data JSONB,
                    ADD COLUMN image_url TEXT, ADD COLUMN file_name TEXT;
                INSERT INTO restaurants(key,name,force_status) VALUES ('one','Ресторан А','open'),('two','Ресторан Б','open');
                INSERT INTO users(user_id,login,full_name,position,restaurant_key,phone) VALUES
                    (1,'mgr01','Управляющий А','Управляющий сменой','one',NULL),
                    (2,'emp02','Летова Анна Олеговна','Повар','one','+70000000000'),
                    (3,'oth03','Смирнова Ольга','Повар','two','private'),
                    (4,'gst04','Скрытый гость','Тайный гость','one',NULL);
                INSERT INTO news(id,title,restaurant_key,status,image_url,created_at) VALUES
                    (1,'Глобальная',NULL,'published','/uploads/a.png','2026-11-01'),
                    (2,'Своя','one','published',NULL,'2026-12-01'),
                    (3,'Чужая','two','published',NULL,'2026-12-04'),
                    (4,'Черновик',NULL,'pending',NULL,'2026-12-05');
                INSERT INTO standards(id,title,restaurant_key,status,file_url) VALUES
                    (1,'Доступный стандарт',NULL,'published','/uploads/a.pdf'),
                    (2,'Закрытый доступ','two','published','/uploads/b.pdf');
            """)
        manager={"user_id":1,"position":"Управляющий сменой","restaurant_key":"one"}
        employee={"user_id":2,"position":"Повар","restaurant_key":"one"}
        status,payload=mobile._team_data(manager)
        assert status==200 and [row["user_id"] for row in payload["items"]]==[2]
        assert set(payload["items"][0])=={"user_id","full_name","position","restaurant_key","restaurant_name"}
        assert mobile._team_data(manager,preview=True)==(200, {"names":["Анна Л."]})
        with connect() as db, db.cursor() as cur:
            cur.execute("UPDATE restaurants SET territory_manager_id=1 WHERE key='one'")
        territory={"user_id":1,"position":"Территориальный управляющий"}
        assert mobile._team_data(territory,preview=True)==(200, {"names":["Анна Л."]})
        assert mobile._team_data(employee,preview=True)[0]==403
        assert mobile._team_data(employee)[0]==403
        assert mobile._team_data(manager,3)[0]==404 and mobile._team_data(manager,4)[0]==404
        person=mobile._team_data(manager,2)[1]["item"]
        assert person["phone"]=="+70000000000" and "medbook" not in person
        assert [row["id"] for row in mobile._read_content(employee,"news",preview=True)[1]["items"]]==[2]
        assert mobile._read_content(employee,"news",1)[1]["item"]["image_url"]=="/api/portal/employee/media/news-image/1"
        assert mobile._read_content(employee,"news",3)[0]==404 and mobile._read_content(employee,"news",4)[0]==404
        assert mobile._read_content(employee,"standards",2)[0]==404
        assert mobile._read_content(employee,"standards",1)[1]["item"]["file_url"]=="/api/portal/employee/media/standard-file/1"
    finally:
        with admin.cursor() as cur:
            cur.execute(f"DROP SCHEMA {schema} CASCADE")
        admin.close()
