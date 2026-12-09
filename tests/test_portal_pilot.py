"""Portal entry and session tests; legacy routes are not gated by the pilot."""
import asyncio
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import asyncpg
import psycopg2
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import academy, auth, portal_academy, portal_pilot as pilot, portal_session as session, procurement, portal_staff, core, timesheet
from utils import auth_helpers, schedule_repository
from utils.security import hash_password


def test_pilot_is_disabled_by_default(monkeypatch):
    for enabled in (None, "0", "1"):
        monkeypatch.delenv("WOKKER_PORTAL_SESSION_SECRET", raising=False)
        if enabled is None:
            monkeypatch.delenv("WOKKER_PORTAL_PILOT", raising=False)
        else:
            monkeypatch.setenv("WOKKER_PORTAL_PILOT", enabled)
        app = web.Application()
        assert not pilot.register_portal_pilot(app)
        assert not list(app.router.routes())


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"), reason="isolated PostgreSQL required")
def test_pilot_login_live_role_and_logout(monkeypatch, tmp_path):
    dsn = os.environ["PORTAL_TEST_DSN"]
    schema = "portal_pilot_" + uuid4().hex
    source = Path(__file__).resolve().parents[1]
    admin = psycopg2.connect(dsn)
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute(f"CREATE SCHEMA {schema}")

    @contextmanager
    def connect():
        conn = psycopg2.connect(dsn, options=f"-c search_path={schema}")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    async def scenario():
        with connect() as db, db.cursor() as cur:
            for migration in ("000_create_core_tables.sql", "002_create_sales_tables.sql",
                              "007_attendance_imports.sql", "011_timesheet_rounding_settings.sql",
                              "012_timesheet_individual_rates.sql", "023_sales_daily_plans.sql",
                              "043_schedule.sql", "054_supplier_orders.sql", "055_procurement_item_blocks.sql"):
                cur.execute((source / "database" / migration).read_text())
            cur.execute("ALTER TABLE news ADD COLUMN publish_at TIMESTAMPTZ")
            cur.execute("CREATE TABLE control_guest_identity_history (user_id BIGINT NOT NULL)")
            cur.execute("ALTER TABLE timesheet_records ADD COLUMN restaurant_key TEXT, ADD COLUMN start_time TIME, ADD COLUMN end_time TIME")
            cur.execute("""INSERT INTO users(user_id,full_name,login,password_hash,position)
                VALUES (1,'Тест УС','emp01',%s,'Управляющий сменой')""", (hash_password("test password"),))
            cur.execute("""INSERT INTO academy_courses(id,title,is_published) VALUES
                (1,'Курс для сотрудника',TRUE),(2,'Черновик',FALSE);
                INSERT INTO academy_lessons(id,course_id,title,content) VALUES
                (11,1,'Урок','Вложение: /uploads/lesson.txt'),(22,2,'Черновик','/uploads/hidden.txt');
                INSERT INTO academy_questions(id,course_id,question,options,correct_index)
                    VALUES (33,1,'Вопрос','["Нет","Да"]',1);
                INSERT INTO users(user_id,full_name,position) VALUES (2,'ТУ 2','Территориальный управляющий');
                INSERT INTO restaurants(key,name,territory_manager_id) VALUES ('my','Мой',2),('other','Другой',2);
                UPDATE users SET restaurant_key='my' WHERE user_id=1;
                INSERT INTO news(id,title,restaurant_key,status,image_url) VALUES
                    (41,'News own','my','published','/uploads/lesson.png'),
                    (42,'News other','other','published','/uploads/lesson.png'),
                    (43,'News unpublished','my','pending','/uploads/lesson.png');
                INSERT INTO procurement_suppliers(name,items)
                    VALUES ('Поставщик','[{"sku":"RICE","name":"Рис","unit":"кг"}]');""")
        (tmp_path / "lesson.txt").write_text("материал")
        (tmp_path / "lesson.png").write_bytes(b"fixture-image")
        (tmp_path / "hidden.txt").write_text("черновик")
        monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
        monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
        for module in (auth, auth_helpers, session, portal_academy, academy, portal_staff, core, schedule_repository, timesheet):
            monkeypatch.setattr(module, "get_conn", connect)

        monkeypatch.setattr(core, "_read_medbook_refs", lambda _cursor: ([], [], []))
        monkeypatch.setattr(timesheet, "_sync_employee_payment_summary", lambda uid, *_: {"account": uid})
        app = web.Application()

        async def original(request):
            return web.Response(text="legacy")

        app.router.add_get("/", original)
        app.router.add_get("/orders", original)
        assert pilot.register_portal_pilot(app, upload_dir=tmp_path)
        headers = {"Host": session.PORTAL_HOST, "Origin": session.PORTAL_ORIGIN}
        async with asyncpg.create_pool(dsn, min_size=1, max_size=2, server_settings={"search_path": schema}) as pool, \
                TestClient(TestServer(app)) as client:
            monkeypatch.setattr(procurement.db, "get_pool", lambda _app: pool)
            for path in ("/", "/orders"):
                assert await (await client.get(path, headers=headers)).text() == "legacy"
            assert (await client.get("/portal-pilot")).status == 404
            page = await client.get("/portal-pilot", headers=headers)
            assert page.status == 200 and "Добро пожаловать" in await page.text()
            assert "no-store" == page.headers["Cache-Control"]
            assert (await client.get("/api/portal/workspace", headers=headers)).status == 401
            front = "/portal-pilot/academy"
            api = "/api/portal/academy"
            denied = await client.get(front, headers=headers, allow_redirects=False)
            assert denied.status == 303 and denied.headers["Location"] == "/portal-pilot"
            assert (await client.post(api + "/courses", headers=headers, json={})).status == 401
            orders = "/api/portal/orders"
            orders_page = "/portal-pilot/orders"
            assert (await client.get(orders_page, headers=headers, allow_redirects=False)).status == 303
            assert (await client.post(orders + "/setup", headers=headers, json={})).status == 401
            schedule = "/api/portal/schedule"
            schedule_page = "/portal-pilot/schedule"
            week = {"monday": "2026-12-07"}
            assert (await client.get(schedule_page, headers=headers, allow_redirects=False)).status == 303
            assert (await client.post(schedule + "/overview", headers={**headers, "Authorization": "Bearer legacy"}, json=week)).status == 401
            time_api = "/api/portal/timesheet"
            time_page = "/portal-pilot/timesheet"
            time_form = {"month":"2026-12", "restaurant":"my"}
            assert (await client.get(time_page, headers=headers, allow_redirects=False)).status == 303
            assert (await client.post(time_api + "/matrix", headers=headers, json=time_form)).status == 401
            form = {"login": "emp01", "password": "test password"}
            response = await client.post("/api/portal/login", headers=headers, json=form)
            assert response.status == 200, await response.text()
            cookie = response.cookies[session.PORTAL_COOKIE_NAME]
            assert cookie["secure"] and cookie["httponly"]
            signed_in = {**headers, "Cookie": f"{session.PORTAL_COOKIE_NAME}={cookie.value}"}
            result = await client.get("/api/portal/workspace", headers=signed_in)
            assert await result.json() == {"name": "Тест УС", "position": "Управляющий сменой",
                                           "preview_modules": ["staff", "academy", "orders"],
                                           "connected_modules": {"academy": front, "orders": "/portal-pilot/orders", "staff": "/portal-pilot/employee"}}
            assert (await client.get(schedule_page, headers=signed_in, allow_redirects=False)).status == 303
            assert (await client.post(schedule + "/overview", headers=signed_in, json=week)).status == 403
            assert (await client.post(time_api + "/matrix", headers=signed_in, json=time_form)).status == 403
            staff = "/api/portal/employee"
            assert (await client.get("/portal-pilot/employee", headers=headers, allow_redirects=False)).status == 303
            assert (await client.get("/portal-pilot/employee", headers=signed_in)).status == 200
            boot = await client.post(staff + "/bootstrap", headers=signed_in, json={})
            assert boot.status == 200, await boot.text()
            boot_data = await boot.json()
            assert boot_data["profile"]["user_id"] == 1
            assert boot_data["profile"]["can_access_timesheet"] is False
            assert [row["id"] for row in boot_data["news"]] == [41]
            assert await (await client.get(boot_data["news"][0]["image_url"], headers=signed_in)).read() == b"fixture-image"
            for ident in (42,43):
                assert (await client.get(staff + f"/media/news-image/{ident}", headers=signed_in)).status == 404
            pay = await client.post(staff + "/pay", headers=signed_in,
                                    json={"user_id":2,"date_from":"2026-12-01","date_to":"2026-12-03"})
            assert await pay.json() == {"account": 1}
            order_page = await client.get(orders_page, headers=signed_in)
            assert order_page.status == 200 and '<section id="login" class="card entry" hidden>' in await order_page.text()
            response = await client.post(orders + "/setup", headers=signed_in, json={})
            setup = (await response.json())["data"]
            assert setup["restaurants"] == [{"key": "my", "name": "Мой"}]
            assert setup["territory"] == [] and setup["configure"] is False
            base = {"supplier": 1, "date": setup["today"], "quantities": {"RICE":"2"}}
            assert (await client.post(orders + "/form", headers=signed_in, json={**base,"restaurant":"other"})).status == 403
            assert (await client.post(orders + "/submit", headers={**signed_in,"Origin":"https://other.invalid"}, json={**base,"restaurant":"my"})).status == 401
            assert (await client.post(orders + "/supplier", headers=signed_in, json=base)).status == 403
            assert (await client.post(orders + "/configure", headers=signed_in, json={})).status == 403
            assert (await client.post(orders + "/submit", headers=signed_in, json={**base,"restaurant":"my"})).status == 200
            assert (await client.post(orders + "/submit", headers=signed_in, json={**base,"restaurant":"my"})).status == 409
            assert (await client.get(front, headers=signed_in)).status == 200
            assert (await client.post(api + "/courses", headers={**signed_in, "Origin":"https://other.invalid"}, json={})).status == 401
            courses = await client.post(api + "/courses", headers=signed_in, json={})
            assert [c["id"] for c in (await courses.json())["courses"]] == [1]
            course = await client.post(api + "/course", headers=signed_in, json={"course_id":1})
            assert (await course.json())["questions"] == [{"id":33,"course_id":1,"question":"Вопрос","options":["Нет","Да"]}]
            draft = await client.post(api + "/course", headers=signed_in, json={"course_id":2})
            assert draft.status == 404
            answer = await client.post(api + "/submit", headers=signed_in, json={"course_id":1,"answers":{"33":1}})
            assert (await answer.json())["score"] == 100
            file = await client.get(api + "/lessons/11/attachment?file=lesson.txt", headers=signed_in)
            assert file.status == 200 and await file.read() == "материал".encode()
            assert file.headers["Content-Disposition"].startswith("attachment;")
            assert (await client.get(api + "/lessons/22/attachment?file=hidden.txt", headers=signed_in)).status == 404
            assert (await client.get(api + "/lessons/11/attachment?file=hidden.txt", headers=signed_in)).status == 404
            with connect() as db, db.cursor() as cur:
                cur.execute("SELECT user_id,score_pct FROM academy_test_results")
                assert cur.fetchall() == [(1,100)]
                cur.execute("""UPDATE users SET position='Территориальный управляющий' WHERE user_id=1;
                    UPDATE restaurants SET territory_manager_id=1 WHERE key='my';
                    INSERT INTO schedule_restaurant_settings(restaurant_key,fot_percent) VALUES ('my',18);
                    INSERT INTO schedule_restaurant_hours
                        SELECT 'my',i,600,1380 FROM generate_series(0,6) i""")
            result = await client.get("/api/portal/workspace", headers=signed_in)
            assert (await result.json())["connected_modules"]["schedule"] == schedule_page
            assert "schedule.js" in await (await client.get(schedule_page, headers=signed_in)).text()
            listing = await client.post(schedule + "/overview", headers=signed_in, json=week)
            assert listing.status == 200, await listing.text()
            overview = (await listing.json())["data"]
            assert [row["key"] for row in overview["restaurants"]] == ["my"]
            assert not overview["can_configure"]
            for key, status in (("other", 403), ("my", 200)):
                assert (await client.post(schedule + "/week", headers=signed_in,
                                          json={**week, "restaurant_key": key})).status == status
                payload = {"date": week["monday"], "restaurant_key": key, "revision": 0, "shifts": []}
                assert (await client.post(schedule + "/day/save", headers={**signed_in, "Origin":"https://other.invalid"},
                                          json=payload)).status == 401
                assert (await client.post(schedule + "/day/save", headers=signed_in, json=payload)).status == status
            assert (await client.post(schedule + "/settings", headers=signed_in, json={})).status == 403
            assert (await client.post(time_api + "/matrix", headers=signed_in, json=time_form)).status == 403
            with connect() as db, db.cursor() as cur:
                cur.execute("""UPDATE users SET is_admin=TRUE,permissions='{"timesheet_access":true}' WHERE user_id=1;
                    INSERT INTO users(user_id,full_name,login,position,restaurant_key) VALUES
                        (31,'Свой повар','cook01','Жарщик','my'),
                        (32,'Другой повар','cook02','Жарщик','other'),
                        (33,'Закрытая роль','hidden01','Тайный гость','my'),
                        (34,'Закрытая история','hidden02','Жарщик','my');
                    INSERT INTO control_guest_identity_history VALUES (34);
                    INSERT INTO timesheet_individual_rates(user_id,hourly_rate) VALUES (31,456);
                    INSERT INTO timesheet_records(user_id,work_date,hours,restaurant_key) VALUES
                        (31,'2026-12-07',8,'my'),(31,'2026-12-08',9,'my'),(31,'2026-12-09',7,'other'),
                        (32,'2026-12-07',8,'other'),(33,'2026-12-07',8,'my'),(34,'2026-12-07',8,'my');
                    INSERT INTO attendance_imports(date_from,date_to) VALUES ('2026-12-08','2026-12-08');
                    INSERT INTO attendance_import_days(import_id,user_id,work_date,restaurant_key,status,worked_minutes)
                    VALUES (1,31,'2026-12-08','my','work',425)""")
            result = await client.get("/api/portal/workspace", headers=signed_in)
            assert (await result.json())["connected_modules"]["time"] == time_page
            assert "Только просмотр часов" in await (await client.get(time_page, headers=signed_in)).text()
            allowed_restaurants = await client.post(time_api + "/restaurants", headers=signed_in, json={})
            assert await allowed_restaurants.json() == {"restaurants":[{"key":"my","name":"Мой"}]}
            matrix = await client.post(time_api + "/matrix", headers=signed_in, json=time_form)
            assert matrix.status == 200, await matrix.text()
            assert await matrix.json() == {"first":"2026-12-01", "last":"2026-12-31", "employees":[
                {"name":"Свой повар","position":"Жарщик","days":{
                    "2026-12-07":{"minutes":480,"status":"work","imported":False},
                    "2026-12-08":{"minutes":425,"status":"work","imported":True}}}
            ]}
            assert (await client.post(time_api + "/matrix", headers=signed_in,
                                      json={**time_form,"restaurant":"other"})).status == 403
            assert (await client.post(time_api + "/matrix", headers=signed_in,
                                      json={**time_form,"month":"2026-13"})).status == 400
            assert (await client.post(time_api + "/matrix", headers={**signed_in,"Origin":"https://other.invalid"},
                                      json=time_form)).status == 401
            for excluded in ("save_cell", "export_excel", "approval/transition", "payment-registers"):
                assert (await client.post(time_api + "/" + excluded, headers=signed_in, json=time_form)).status == 404
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET position='HR',permissions='{}' WHERE user_id=1")
            hr_list = await client.post(time_api + "/restaurants", headers=signed_in, json={})
            assert {row["key"] for row in (await hr_list.json())["restaurants"]} == {"my", "other"}
            hr_matrix = await client.post(time_api + "/matrix", headers=signed_in, json=time_form)
            assert hr_matrix.status == 200 and await hr_matrix.json() == await matrix.json()
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET position='Территориальный управляющий' WHERE user_id=1")
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET is_admin=FALSE,permissions='{}' WHERE user_id=1")
            assert (await client.post(time_api + "/matrix", headers=signed_in, json=time_form)).status == 403
            with connect() as db, db.cursor() as cur:
                cur.execute("SELECT restaurant_key,actor_id FROM schedule_day_history")
                assert cur.fetchall() == [("my", 1)]
                cur.execute("UPDATE users SET position='Сотрудник' WHERE user_id=1")
            assert (await client.post(schedule + "/overview", headers=signed_in, json=week)).status == 403
            result = await client.get("/api/portal/workspace", headers=signed_in)
            assert (await result.json())["preview_modules"] == ["staff", "academy"]
            assert (await client.post(orders + "/setup", headers=signed_in, json={})).status == 403
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET is_admin=TRUE,permissions='{}' WHERE user_id=1")
            assert (await client.post(api + "/courses", headers=signed_in, json={})).status == 403
            assert (await client.get(front, headers=signed_in, allow_redirects=False)).status == 303
            assert (await client.post("/api/portal/logout", headers=signed_in, json={})).status == 200
            assert (await client.get(api + "/lessons/11/attachment?file=lesson.txt", headers=signed_in)).status == 404
            assert (await client.get("/api/portal/workspace", headers=signed_in)).status == 401
            assert (await client.post(schedule + "/overview", headers=signed_in, json=week)).status == 401
            assert (await client.post(time_api + "/matrix", headers=signed_in, json=time_form)).status == 401

    try:
        asyncio.run(scenario())
    finally:
        with admin.cursor() as cur:
            cur.execute(f"DROP SCHEMA {schema} CASCADE")
        admin.close()
