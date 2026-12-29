"""Portal entry and session tests; legacy routes are not gated by the pilot."""
import asyncio
from io import BytesIO
import os
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from uuid import uuid4

import asyncpg
import psycopg2
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request
from openpyxl import load_workbook

from routes import academy, auth, portal_academy, portal_pilot as pilot, portal_session as session, procurement, portal_staff, core, timesheet, sales
from routes import portal_workdesk_events, portal_staff_mobile, wokker_native, wokker_native_team
from utils import auth_helpers, iiko_rating_worker, schedule_repository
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


def test_primary_home_is_opt_in_and_host_bound(monkeypatch):
    canonical = make_mocked_request("GET", "/", headers={"Host": session.PORTAL_HOST})
    other = make_mocked_request("GET", "/", headers={"Host": "alias.invalid"})
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.delenv("WOKKER_PORTAL_PILOT", raising=False)
    monkeypatch.delenv("WOKKER_PORTAL_SESSION_SECRET", raising=False)
    assert pilot.primary_portal_page(canonical) is None
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    assert pilot.primary_portal_page(canonical) is None
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    assert pilot.primary_portal_page(other) is None
    response = pilot.primary_portal_page(canonical)
    assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
    assert "Доступные разделы" in response.text
    assert "unsafe-inline" not in response.headers["Content-Security-Policy"]
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "0")
    assert pilot.primary_portal_page(canonical) is None


def test_primary_home_routes_iphone_and_android_to_same_mobile_login(monkeypatch):
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    for agent in (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1",
        "Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36",
    ):
        request = make_mocked_request("GET", "/?next=https://untrusted.invalid",
                                      headers={"Host": session.PORTAL_HOST, "User-Agent": agent})
        response = pilot.primary_portal_page(request)
        assert response.status == 303 and response.headers["Location"] == "/mobile"
        assert response.headers["Cache-Control"] == "no-store"
    request = make_mocked_request("GET", "/", headers={"Host": session.PORTAL_HOST,
                         "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X) Safari/605.1.15"})
    assert pilot.primary_portal_page(request).status == 200
    invalid_host = make_mocked_request("GET", "/", headers={"Host": "alias.invalid",
                              "User-Agent": "iPhone"})
    assert pilot.primary_portal_page(invalid_host) is None


def test_primary_legacy_pilot_home_returns_to_canonical_entry(monkeypatch):
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)

    async def scenario():
        app = web.Application()
        assert pilot.register_portal_pilot(app)
        async with TestClient(TestServer(app)) as client:
            response = await client.get("/portal-pilot?next=https://untrusted.invalid",
                headers={"Host": session.PORTAL_HOST}, allow_redirects=False)
            assert response.status == 303 and response.headers["Location"] == "/"
            assert response.headers["Cache-Control"] == "no-store"
            assert (await client.get("/portal-pilot", allow_redirects=False)).status == 404

    asyncio.run(scenario())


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
                              "004_sales_order_type_settings.sql",
                              "008_control_templates.sql", "009_control_checks.sql", "014_control_photos.sql",
                              "016_control_guest.sql", "027_control_report_management.sql", "028_control_self_start.sql",
                              "007_attendance_imports.sql", "008_timesheet_approval.sql",
                              "009_timesheet_approval_locks.sql", "010_timesheet_accrual_snapshots.sql",
                              "011_timesheet_rounding_settings.sql",
                              "012_timesheet_individual_rates.sql", "013_timesheet_daily_snapshots.sql",
                              "021_timesheet_cell_edits.sql", "023_sales_daily_plans.sql",
                              "024_timesheet_tu_approval.sql",
                              "036_sales_iiko_pilot.sql", "037_restaurant_integrations.sql",
                              "041_sales_hall_plans.sql", "043_schedule.sql", "044_sales_rating_goals.sql",
                              "045_sales_rating_products.sql", "046_sales_rating_facts.sql",
                              "049_sales_plan_hall_methods.sql", "051_sales_rating_attempt.sql",
                              "052_admin_office_employee.sql", "054_supplier_orders.sql", "055_procurement_item_blocks.sql","057_procurement_dispatch.sql", "058_mobile_staff_assignment.sql", "059_procurement_admin_workspace.sql", "060_procurement_territory_matrix.sql", "061_procurement_order_cancellation.sql", "062_procurement_replacement_orders.sql"):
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
                INSERT INTO users(user_id,full_name,login,position,restaurant_key,birth_date)
                    VALUES (701,'Карточка своего ресторана','tst70','Сотрудник','my','18.04.2001'),
                           (702,'Карточка другого ресторана','tst71','Сотрудник','other','19.05.2002'),
                           (703,'Сотрудник без ресторана','tst72','Сотрудник',NULL,NULL);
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
        for module in (auth, auth_helpers, session, portal_academy, academy, portal_staff, portal_workdesk_events, core, schedule_repository, timesheet, wokker_native,
                       portal_staff_mobile, wokker_native_team):
            monkeypatch.setattr(module, "get_conn", connect)

        monkeypatch.setattr(core, "_read_medbook_refs", lambda _cursor: ([], [], []))
        monkeypatch.setattr(timesheet, "_sync_employee_payment_summary", lambda uid, *_: {"account": uid})
        app = web.Application()

        async def original(request):
            return web.Response(text="legacy")

        app.router.add_get("/", original)
        app.router.add_get("/orders", original)
        app.add_routes(sales.routes)
        assert pilot.register_portal_pilot(app, upload_dir=tmp_path)
        wokker_native.register_wokker_native(app)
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
            sales_api = "/api/portal/sales/overview"
            sales_page = "/portal-pilot/sales"
            assert (await client.get(sales_page, headers=headers, allow_redirects=False)).status == 303
            assert (await client.post(sales_api, headers=headers, json={})).status == 401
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
            assert [person["user_id"] for person in boot_data["team"]] == [701]
            assert boot_data["team"][0]["birth_date"] == "18.04.2001"
            assert boot_data["team"][0]["medbook_issues"] == []
            with connect() as db, db.cursor() as cur:
                cur.execute("""INSERT INTO restaurants(key,name,territory_manager_id,force_status)
                    VALUES ('foreign-location','Чужая точка',3,'open'),('inactive-location','Закрыта',2,'temporarily_closed');
                    UPDATE users SET additional_restaurant_keys=ARRAY['other','foreign-location','inactive-location'] WHERE user_id=1""")
            personal = await client.post(staff + "/bootstrap", headers=signed_in, json={})
            assert (await personal.json())["profile"]["work_restaurants"] == ["Мой","Другой"]
            mobile_orders = await client.post(orders + "/setup", headers=signed_in, json={})
            assert mobile_orders.status == 200
            mobile_data = (await mobile_orders.json())["data"]
            assert [r["key"] for r in mobile_data["restaurants"]] == ["my","other"]
            args = {"date":mobile_data["today"],"supplier":mobile_data["suppliers"][0]["id"]}
            allowed = await client.post(orders + "/form", headers=signed_in, json={**args,"restaurant":"other"})
            assert allowed.status == 200, await allowed.text()
            for key in ("foreign-location","inactive-location"):
                for action in ("supplier_choices","form","submit"):
                    blocked = await client.post(orders + "/" + action, headers=signed_in,
                                                json={**args,"restaurant":key,"quantities":{"RICE":"1"}})
                    assert blocked.status == 403
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET additional_restaurant_keys='{}' WHERE user_id=1")
                cur.execute("DELETE FROM restaurants WHERE key IN ('foreign-location','inactive-location')")
            revoked = await client.post(orders + "/submit", headers=signed_in,
                                        json={**args,"restaurant":"other","quantities":{"RICE":"1"}})
            assert revoked.status == 403
            assert (await client.post(staff + "/workdesk", headers=headers, json={})).status == 401
            desk = await client.post(staff + "/workdesk", headers=signed_in, json={})
            assert desk.status == 200 and desk.headers["Cache-Control"] == "no-store"
            assert await desk.json() == {"profile": True, "can_see_team": True, "personal": None,
                                         "news": [{"title":"News own","status":"published"}]}
            monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
            shift_desk = await (await client.get("/api/portal/workspace", headers=signed_in)).json()
            assert "schedule" not in shift_desk["connected_modules"]
            assert (await client.post(schedule + "/overview", headers=signed_in, json=week)).status == 403
            assert (await client.post(schedule + "/week", headers=signed_in,
                                      json={**week, "restaurant_key": "my"})).status == 403
            assert (await client.post(schedule + "/day/save", headers=signed_in, json={})).status == 403
            assert (await client.get("/api/portal/workdesk/events", headers=signed_in)).status == 403
            monkeypatch.delenv("WOKKER_PORTAL_PRIMARY")
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET password_hash=%s WHERE user_id=701",
                            (hash_password("employee test password"),))
                cur.execute("""INSERT INTO schedule_days(restaurant_key,work_date,revision,shifts)
                             VALUES ('my',(NOW() AT TIME ZONE 'Europe/Moscow')::date + 1,1,
                                     '[{"employee_id":702,"start":500,"end":600},
                                       {"employee_id":701,"start":700,"end":900}]')""")
            worker_login = await client.post("/api/portal/login", headers=headers,
                json={"login":"tst70", "password":"employee test password"})
            assert worker_login.status == 200
            worker_cookie = worker_login.cookies[session.PORTAL_COOKIE_NAME].value
            own_staff = {**headers, "Cookie": f"{session.PORTAL_COOKIE_NAME}={worker_cookie}"}
            own_view = await client.post(staff + "/workdesk", headers=own_staff, json={"user_id":702})
            assert own_view.status == 200, await own_view.text()
            own_data = await own_view.json()
            assert not own_data["can_see_team"]
            assert own_data["personal"]["shift"]["start"] == 700
            assert own_data["personal"]["approved_minutes"] is None
            assert "team" not in own_data and "medbook" not in own_data
            with connect() as db, db.cursor() as cur:
                cur.execute("DELETE FROM schedule_days WHERE restaurant_key='my'")
                cur.execute("DELETE FROM users WHERE user_id IN (701,702,703)")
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
            history = await client.post(orders + "/history", headers=signed_in, json={"restaurant":"other"})
            assert history.status == 200
            assert [(r["restaurant"],r["status"]) for r in (await history.json())["data"]["orders"]]==[("my","submitted")]
            assert (await client.post(orders + "/save_supplier_routes", headers=signed_in, json={})).status == 403
            assert (await client.post(orders + "/territory_queue", headers=signed_in, json={})).status == 403
            for action in ("matrix_save", "move_delivery", "matrix_send"):
                response = await client.post(orders + "/" + action, headers=signed_in, json=base)
                assert response.status == 403, (action, await response.text())
            assert (await client.post(orders + "/history", headers={**signed_in,"Origin":"https://other.invalid"}, json={})).status == 401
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
            with connect() as db, db.cursor() as cur:
                cur.execute("""INSERT INTO schedule_day_history(restaurant_key,work_date,revision,shifts,actor_id)
                             VALUES ('other','2026-12-07',1,'[]',2)""")
            monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
            events_response = await client.get("/api/portal/workdesk/events", headers=signed_in)
            assert events_response.status == 200 and events_response.headers["Cache-Control"] == "no-store"
            events = (await events_response.json())["events"]
            assert events and {e["restaurant"] for e in events} == {"Мой"}
            assert any(e["module"] == "schedule" for e in events)
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET position='HR',is_admin=TRUE WHERE user_id=1")
            hr_events = await client.get("/api/portal/workdesk/events", headers=signed_in)
            assert hr_events.status == 200
            assert {e["restaurant"] for e in (await hr_events.json())["events"]} == {"Мой", "Другой"}
            monkeypatch.delenv("WOKKER_PORTAL_PRIMARY")
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET position='Территориальный управляющий',is_admin=FALSE WHERE user_id=1")
                cur.execute("DELETE FROM schedule_day_history WHERE restaurant_key='other'")
            assert (await client.post(time_api + "/matrix", headers=signed_in, json=time_form)).status == 403
            with connect() as db, db.cursor() as cur:
                cur.execute("""UPDATE users SET is_admin=TRUE,permissions='{"timesheet_access":true}' WHERE user_id=1;
                    INSERT INTO users(user_id,full_name,login,position,restaurant_key) VALUES
                        (31,'Свой повар','cook01','Жарщик','my'),
                        (32,'Другой повар','cook02','Жарщик','other'),
                        (33,'Закрытая роль','hidden01','Тайный гость','my'),
                        (34,'Закрытая история','hidden02','Жарщик','my');
                    INSERT INTO control_guest_identity_history VALUES (34);
                    INSERT INTO timesheet_individual_rates(user_id,hourly_rate) VALUES (31,456),(33,400),(34,400);
                    INSERT INTO timesheet_records(user_id,work_date,hours,restaurant_key) VALUES
                        (31,'2026-12-07',8,'my'),(31,'2026-12-08',9,'my'),(31,'2026-12-09',7,'other'),
                        (32,'2026-12-07',8,'other'),(33,'2026-12-07',8,'my'),(34,'2026-12-07',8,'my');
                    INSERT INTO attendance_imports(date_from,date_to) VALUES ('2026-12-08','2026-12-08');
                    INSERT INTO attendance_import_days(import_id,user_id,work_date,restaurant_key,status,worked_minutes)
                    VALUES (1,31,'2026-12-08','my','work',425)""")
            result = await client.get("/api/portal/workspace", headers=signed_in)
            assert (await result.json())["connected_modules"]["time"] == time_page
            assert "Рабочий табель" in await (await client.get(time_page, headers=signed_in)).text()
            allowed_restaurants = await client.post(time_api + "/restaurants", headers=signed_in, json={})
            assert await allowed_restaurants.json() == {"restaurants":[{"key":"my","name":"Мой"}]}
            matrix = await client.post(time_api + "/matrix", headers=signed_in, json=time_form)
            assert matrix.status == 200, await matrix.text()
            matrix_data = await matrix.json()
            assert matrix_data["approval"] == {"status":"draft","revision":0,"actions":["tu_confirm"],"can_edit":True}
            manual = matrix_data["employees"][0]["days"]["2026-12-07"]
            assert manual["expected"] and matrix_data["employees"] == [
                {"employee":"31","home":True,"name":"Свой повар","position":"Жарщик","days":{
                    "2026-12-07":{"minutes":480,"status":"work","imported":False,"start":"","end":"",
                                  "input_minutes":480,"expected":manual["expected"]},
                    "2026-12-08":{"minutes":425,"status":"work","imported":True}}}
            ]
            exported = await client.post(time_api + "/export", headers=signed_in, json=time_form)
            assert exported.status == 200 and exported.headers["Content-Disposition"].endswith('"timesheet.xlsx"')
            sheet = load_workbook(BytesIO(await exported.read())).active
            assert list(sheet.values)[1][:3] == ("Свой повар","Жарщик","my")
            assert sheet.max_row == 2
            assert (await client.post(time_api + "/export", headers=signed_in,
                                      json={**time_form,"restaurant":"other"})).status == 403
            change = {**time_form,"employee":"31","day":"2026-12-07","minutes":450,"status":"work",
                      "start":"11:00","end":"19:00","reason":"Проверка правки","expected":manual["expected"]}
            async def submit_edit(body):
                return await client.post(time_api + "/edit", headers=signed_in, json=body)
            for hidden in ("32","33","34"):
                assert (await submit_edit({**change,"employee":hidden})).status == 403
            assert (await submit_edit({**change,"day":"2026-12-08","expected":None})).status == 409
            writes = await asyncio.gather(submit_edit(change), submit_edit({**change,"minutes":465}))
            assert sorted(response.status for response in writes) == [200,409]
            changed = await (await client.post(time_api + "/matrix", headers=signed_in, json=time_form)).json()
            updated = changed["employees"][0]["days"]["2026-12-07"]
            assert updated["minutes"] in (450,465) and updated["start"] == "11:00"
            with connect() as db, db.cursor() as cur:
                cur.execute("SELECT actor_id,reason FROM timesheet_cell_edits")
                assert cur.fetchall() == [(1,"Проверка правки")]
            async def approve(action, revision, comment=""):
                return await client.post(time_api + "/transition", headers=signed_in,
                                         json={**time_form,"action":action,"revision":revision,"comment":comment})
            assert (await approve("approve",0)).status == 403
            assert await (await approve("tu_confirm",0)).json() == {"status":"tu_approved","revision":1}
            assert (await submit_edit({**change,"expected":updated["expected"]})).status == 409
            assert await (await approve("submit",1)).json() == {"status":"pending","revision":2}
            assert (await approve("approve",2)).status == 403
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
            assert hr_matrix.status == 200
            hr_data = await hr_matrix.json()
            assert hr_data["employees"] == changed["employees"]
            assert hr_data["approval"] == {"status":"pending","revision":2,"actions":["return","approve"],"can_edit":False}
            assert (await approve("approve",1)).status == 409
            approved = await approve("approve",2)
            assert approved.status == 200, await approved.text()
            assert await approved.json() == {"status":"approved","revision":3}
            with connect() as db, db.cursor() as cur:
                cur.execute("SELECT worked_minutes FROM timesheet_accrual_snapshots WHERE restaurant_key='my' AND revision=3 AND user_id=31")
                assert cur.fetchone() == (updated["minutes"] + 425,)

            with connect() as db, db.cursor() as cur:
                cur.execute("""UPDATE users SET position='Территориальный управляющий',is_admin=TRUE,
                                  permissions='{"control_access":true}' WHERE user_id=1;
                    INSERT INTO restaurants(key,name,territory_manager_id,force_status) VALUES
                        ('zero','Открыт без продаж',1,NULL),('closed','Закрыт',1,'closed'),
                        ('paused','Временно закрыт',1,'temporarily_closed'),('office','Офис',1,NULL);
                    INSERT INTO sales_imports(id,restaurant_key,filename,file_path)
                        VALUES (91,'my','Не выдавать.xlsx','test path');
                    INSERT INTO sales_records(import_id,restaurant_key,sale_date,total_amount,payment_method) VALUES
                        (91,'my','2020-05-01',120.50,'Наличные'), (91,'my','2020-05-01',30.25,'Яндекс.Еда'),
                        (91,'other','2020-05-01',800,'Наличные'), (91,'closed','2020-05-01',90,'Наличные'),
                        (91,'paused','2020-05-01',50,'Наличные'), (91,'office','2020-05-01',450,'Наличные');""")
            control_api, control_page = "/api/portal/control", "/portal-pilot/control"
            assert (await client.post(control_api + "/registry", headers=headers, json={})).status == 401
            assert (await client.get(control_page, headers=headers, allow_redirects=False)).status == 303
            with connect() as db, db.cursor() as cur:
                cur.execute("""INSERT INTO control_templates (id,title,created_by) VALUES
                    (70,'Обычная проверка',1),(71,'Закрытая категория',1);
                    INSERT INTO control_template_versions(id,template_id,version,definition) VALUES
                        (70,70,1,'{"title":"Аудит зала","category":"audit","sections":[{"title":"Зал","questions":[
                         {"text":"Стандарт","type":"yes_no_na","weight":5,"photo_required":true}]}]}'),
                        (71,71,1,'{"title":"Гостевой отчёт","category":"mystery_guest","sections":[]}');
                    INSERT INTO control_checks(id,restaurant_key,version_id,assigned_by,due_at,completed_at,score,answers,guest_id)
                       VALUES (70,'my',70,1,'2026-12-01 10:00+03','2026-12-01 09:00+03',100,
                          '{"0:0":{"value":"yes","comment":"Скрытый текст"}}',NULL),
                        (71,'other',70,1,'2026-12-01 10:00+03','2026-12-01 09:00+03',82,'{}',NULL),
                        (72,'my',71,1,'2026-12-01 10:00+03','2026-12-01 09:00+03',95,'{}',NULL),
                        (73,'my',70,1,'2026-12-02 10:00+03','2026-12-01 09:00+03',60,'{}',33),
                        (74,'paused',70,1,'2026-12-01 10:00+03','2026-12-01 09:00+03',75,'{}',NULL),
                        (75,'my',70,1,'2026-12-03 10:00+03',NULL,NULL,NULL,NULL),
                        (76,'my',70,1,'2026-12-04 10:00+03',NULL,NULL,NULL,NULL),
                        (77,'office',70,1,'2026-12-01 10:00+03','2026-12-01 09:00+03',75,'{}',NULL);
                    UPDATE control_checks SET self_started_by=2 WHERE id=76;
                    INSERT INTO control_check_photos(check_id,question_key,uploaded_by,content_type,content)
                        VALUES (70,'0:0',1,'image/png',decode('1234','hex'));
                    UPDATE users SET permissions='{"control_access":true,"control_view_all":true}' WHERE user_id=1;""")
            workspace = await (await client.get("/api/portal/workspace", headers=signed_in)).json()
            assert workspace["connected_modules"]["control"] == control_page
            response = await client.get(control_page, headers=signed_in)
            assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
            async def get_registry(mode, search=""):
                return await client.post(control_api + "/registry", headers=signed_in, json={"mode":mode,"search":search})
            pending = await get_registry("pending")
            assert pending.status == 200, await pending.text()
            assert [item["id"] for item in (await pending.json())["checks"]] == ["75"]
            done = await get_registry("completed","ЗАЛ")
            assert [item["id"] for item in (await done.json())["checks"]] == ["70"]
            assert (await get_registry("trash")).status == 400
            detail = await client.post(control_api + "/report", headers=signed_in, json={"id":"70"})
            assert detail.status == 200, await detail.text()
            summary = await detail.json()
            assert set(summary) == {"check","sections"}
            assert summary["sections"] == [{"title":"Зал","earned":5,"possible":5,"score":100.0,
                                            "passed":1,"failed":0,"unanswered":0}]
            assert "Скрытый текст" not in str(summary) and "photo" not in str(summary)
            for hidden in ("71","72","73","74","75","77"):
                assert (await client.post(control_api + "/report", headers=signed_in,json={"id":hidden})).status == 404
            for invalid in ("9223372036854775808", "0000", 70, ["70"]):
                assert (await client.post(control_api + "/report", headers=signed_in,json={"id":invalid})).status == 400
            assert (await client.post(control_api + "/report",headers={**signed_in,"Origin":"https://other.invalid"},
                                      json={"id":"70"})).status == 401
            for excluded in ("assign", "delete", "draft", "photos", "pdf", "guest"):
                assert (await client.post(control_api + "/" + excluded, headers=signed_in, json={})).status == 404
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET position='HR' WHERE user_id=1")
            network_control = await get_registry("completed")
            assert {item["id"] for item in (await network_control.json())["checks"]} == {"70","71"}
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET position='Тайный гость' WHERE user_id=1")
            assert (await get_registry("completed")).status == 401
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET position='Территориальный управляющий' WHERE user_id=1")

            sales_filter = {"period":"custom","date_from":"2020-05-01","date_to":"2020-05-01"}
            assert (await client.post(sales_api, headers=signed_in, json=sales_filter)).status == 403
            assert "sales" not in (await (await client.get("/api/portal/workspace", headers=signed_in)).json())["preview_modules"]
            with connect() as db, db.cursor() as cur:
                cur.execute("""UPDATE users SET permissions='{"sales_access": true}' WHERE user_id=1""")
            assert (await get_registry("completed")).status == 403
            assert (await client.get(control_page, headers=signed_in, allow_redirects=False)).status == 303
            assert (await client.get(sales_page, headers=signed_in)).status == 200
            assert (await client.get("/api/portal/workspace", headers=signed_in)).status == 200
            workspace = await (await client.get("/api/portal/workspace", headers=signed_in)).json()
            assert workspace["connected_modules"]["sales"] == sales_page
            overview = await client.post(sales_api, headers=signed_in, json=sales_filter)
            assert overview.status == 200, await overview.text()
            assert overview.headers["Cache-Control"] == "no-store"
            assert await overview.json() == {"date_from":"2020-05-01","date_to":"2020-05-01",
                "cutoff_hour":None,"turnover":950.75,"has_data":True,
                "history_coverage":{"requested_days":1,"selected_points":3,"points_with_data":2,
                                    "stored_point_days":2,"requested_point_days":3},
                "restaurants":[{"key":"other","name":"Другой","turnover":800.0},
                               {"key":"my","name":"Мой","turnover":150.75},
                               {"key":"zero","name":"Открыт без продаж","turnover":None}]}
            mobile_page = "/sales/mobile"
            assert (await client.get(mobile_page, headers=signed_in)).status == 404
            with monkeypatch.context() as primary:
                primary.setenv("WOKKER_PORTAL_PRIMARY", "1")
                anon = await client.get(mobile_page, headers=headers, allow_redirects=False)
                assert anon.status == 303 and anon.headers["Location"] == "/"
                page = await client.get(mobile_page, headers=signed_in)
                assert page.status == 200 and '<link rel="manifest"' in await page.text()
                assert "manifest-src 'self'" in page.headers["Content-Security-Policy"]
                manifest = await client.get(mobile_page + "/manifest.webmanifest", headers=headers)
                assert manifest.content_type == "application/manifest+json"
                assert (await manifest.json(content_type=None))["start_url"] == mobile_page
                assert (await client.get(mobile_page, headers={"Host": "alias.invalid"})).status == 404

                # Issue a true restricted session in PostgreSQL, leaving the independent
                # desktop test session untouched for the remaining regression checks.
                app_mobile = await client.post("/api/portal/mobile/login", headers=headers,
                                               json={"login": "emp01", "password": "test password"})
                assert app_mobile.status == 200
                marker = app_mobile.cookies[session.PORTAL_COOKIE_NAME].value
                assert marker.startswith("m.")
                app_headers = {**headers, "Cookie": f"{session.PORTAL_COOKIE_NAME}={marker}"}
                app_workspace = await client.get("/api/portal/mobile/workspace", headers=app_headers)
                assert app_workspace.status == 200
                grants = (await app_workspace.json())["connected_modules"]
                assert grants["sales"] == "/sales"
                assert grants["control"] == "/mobile/control" and grants["orders"] == "/orders"
                assert grants["staff"] == "/employer" and "admin" not in grants
                setup = await client.post(orders + "/setup", headers=app_headers, json={})
                assert {r["key"] for r in (await setup.json())["data"]["territory"]} == {"my", "zero"}
                desk = await client.post(staff + "/workdesk", headers=app_headers, json={})
                assert (await desk.json())["can_see_team"]
                members = await client.post(staff + "/mobile/team", headers=app_headers, json={})
                assert {r["user_id"] for r in (await members.json())["items"]} == {31, 34}
                forbidden = await client.post(staff + "/mobile/team", headers=app_headers, json={"id":32})
                assert forbidden.status == 404
                reports = await client.post(control_api + "/registry", headers=app_headers, json={"mode":"completed"})
                assert {r["id"] for r in (await reports.json())["checks"]} == {"70", "71"}
                assert (await client.get(mobile_page, headers=app_headers)).status == 200
                mobile_network = await client.post(sales_api,headers=app_headers,json={
                    **sales_filter,"mobile_summary":True,"restaurant_keys":["other"]})
                assert mobile_network.status == 200 and (await mobile_network.json())["turnover"] == 800
                with connect() as db, db.cursor() as cur:
                    cur.execute("UPDATE users SET permissions='{}' WHERE user_id=1")
                denied = await client.get(mobile_page, headers=app_headers, allow_redirects=False)
                assert denied.status == 303 and denied.headers["Location"] == "/"
                assert (await client.post(sales_api, headers=app_headers, json=sales_filter)).status == 403

                # Incident reproduction, using the existing authenticated mobile
                # session and real synthetic PostgreSQL account; no role alias.
                with connect() as db, db.cursor() as cur:
                    cur.execute("UPDATE users SET position='Руководитель проекта',is_admin=true,permissions='{}' WHERE user_id=1")
                empty_project = (await (await client.get("/api/portal/mobile/workspace", headers=app_headers)).json())["connected_modules"]
                assert "sales" not in empty_project and empty_project["control"] == "/mobile/control"
                assert (await client.post(sales_api, headers=app_headers, json=sales_filter)).status == 403
                with connect() as db, db.cursor() as cur:
                    cur.execute("""UPDATE users SET permissions='{"sales_access":true,"control_access":true}' WHERE user_id=1""")
                project = (await (await client.get("/api/portal/mobile/workspace", headers=app_headers)).json())["connected_modules"]
                assert {k:project[k] for k in ("staff","sales","control","schedule","time","academy")} == {
                    "staff":"/employer","sales":"/sales","control":"/mobile/control","schedule":"/schedule","time":"/timesheet","academy":"/academy"}
                assert "admin" not in project and "orders" not in project
                response = await client.post(sales_api,headers=app_headers,json={**sales_filter,"mobile_summary":True,"restaurant_keys":["other"]})
                assert response.status == 200 and (await response.json())["turnover"] == 800
                assert (await client.post(control_api + "/registry",headers=app_headers,json={"mode":"completed"})).status == 200
                with connect() as db, db.cursor() as cur:
                    cur.execute("UPDATE users SET position='HR' WHERE user_id=1")
                hr_modules = (await (await client.get("/api/portal/mobile/workspace", headers=app_headers)).json())["connected_modules"]
                assert {k:hr_modules[k] for k in ("staff","sales","control","schedule","time","academy")} == {
                    k:project[k] for k in ("staff","sales","control","schedule","time","academy")}
                assert "admin" not in hr_modules
                with connect() as db, db.cursor() as cur:
                    cur.execute("""UPDATE users SET position='Территориальный управляющий',permissions='{"sales_access":true}' WHERE user_id=1""")
                assert (await client.post("/api/portal/logout", headers=app_headers)).status == 200
                assert (await client.get("/api/portal/mobile/workspace", headers=app_headers)).status == 401

            directory = "/api/portal/sales/restaurants"
            assert (await client.get(directory, headers=headers)).status == 401
            scoped = await client.get(directory, headers=signed_in)
            assert scoped.headers["Cache-Control"] == "no-store"
            assert {r["key"] for r in (await scoped.json())["restaurants"]} == {"my","other","zero"}
            summary = {**sales_filter,"mobile_summary":True,"restaurant_keys":["my"]}
            mobile = await client.post(sales_api, headers=signed_in, json=summary)
            assert mobile.status == 200, await mobile.text()
            report = await mobile.json()
            assert report["turnover"] == 150.75 and report["previous_turnover"] is None
            assert report["metrics"] == {"checks":None,"avg_check":None,"discount_share":None}
            assert [r["key"] for r in report["restaurants"]] == ["my"]
            other_summary = await client.post(sales_api, headers=signed_in,
                                               json={**summary,"restaurant_keys":["other"]})
            assert other_summary.status == 200 and (await other_summary.json())["turnover"] == 800
            today_overview = await client.post(sales_api, headers=signed_in,
                                              json={"period":"1d","mobile_summary":True})
            assert today_overview.status == 200, await today_overview.text()
            assert "live_today" in await today_overview.json()
            live_form = {"period":"1d","mobile_summary":True,"mobile_refresh":True,"restaurant_keys":["my"]}
            live_response = await client.post(sales_api, headers=signed_in, json=live_form)
            assert live_response.status == 200 and set(await live_response.json()) == {"live_today"}
            assert (await client.post(sales_api, headers=signed_in,
                                      json={**live_form,"restaurant_keys":["other"]})).status == 200
            assert (await client.post(sales_api, headers=signed_in,
                                      json={**live_form,"period":"yesterday"})).status == 400
            assert report["comparisons"] == [{"key":"my","name":"Мой","current":
                {"sales":150.75,"checks":None,"avg_check":None,"hall":120.5,"delivery":30.25,
                 "app":0,"kiosk":0,"other":0,"hall_checks":None,"delivery_checks":None,
                 "app_checks":0,"kiosk_checks":0,"other_checks":0},"previous":None}]
            assert {row["key"]: row["checks"] for row in report["channels"]} == {"hall":None,"delivery":None}
            actual_now = datetime.now(ZoneInfo("Europe/Moscow"))
            with monkeypatch.context() as frozen:
                class FixedDatetime(datetime):
                    @classmethod
                    def now(cls, tz=None):
                        return actual_now.replace(year=2026,month=12,day=10,hour=15).astimezone(tz)
                frozen.setattr(sales, "datetime", FixedDatetime)
                with connect() as db, db.cursor() as cur:
                    cur.execute("""INSERT INTO sales_imports(id,restaurant_key,filename,file_path)
                        VALUES (1000,'my','mobile-fixture.xlsx','/tmp/mobile-fixture.xlsx');
                        INSERT INTO sales_records(import_id,restaurant_key,sale_date,total_amount,payment_method,extra_data)
                        VALUES (1000,'my','2026-12-01',950,'Наличные','{"opening_hour":"13","reported_discount":50}'),
                               (1000,'my','2026-11-01',960,'Наличные','{"opening_hour":"13","reported_discount":40}'),
                               (1000,'my','2026-12-10',500,'Наличные','{"opening_hour":"14","reported_discount":400,"check_count":7}'),
                               (1000,'my','2026-12-03',450,'Наличные','{"opening_hour":"14","check_count":8,"reported_discount":0}'),
                               (1000,'other','2026-12-01',10000,'Наличные','{"opening_hour":"13","reported_discount":1000}'),
                               (1000,'zero','2026-12-01',10000,'Наличные','{"opening_hour":"13","reported_discount":1000}')""")
                current = await client.post(sales_api,headers=signed_in,
                    json={"period":"1d","mobile_summary":True,"restaurant_keys":["my"]})
                assert current.status==200, await current.text()
                current_data=await current.json()
                hall=next(r for r in current_data["channels"] if r["key"]=="hall")
                assert hall["turnover"]==500 and hall["previous"]==450
                assert hall["checks"]==7 and hall["previous_checks"]==8
                assert current_data["comparisons"][0]["current"]["hall_checks"]==7
                assert current_data["cutoff_hour"]==15
                assert current_data["timeline"]==[{"label":"14:00","actual":500,"previous":450}]
                dated = await client.post(sales_api, headers=signed_in, json=summary)
                assert dated.status == 200, await dated.text()
                discount = (await dated.json())["discount_month"]
                assert (discount["start"], discount["end"], discount["previous_start"],
                        discount["previous_end"]) == ("2026-12-01","2026-12-09","2026-11-01","2026-11-09")
                assert (discount["current"], discount["previous"]) == pytest.approx((50/1400, 40/960))
                assert discount["matched"]==1 and discount["total"]==1
                assert [row["key"] for row in discount["restaurants"]] == ["my"]
                assert discount["restaurants"][0]["current"]["discount_share"] == pytest.approx(50/1400)
                full = await client.post(sales_api,headers=signed_in,json={**sales_filter,"mobile_summary":True})
                paired = (await full.json())["discount_month"]
                assert paired["matched"]==1 and paired["total"]==3
                assert (paired["current"],paired["previous"]) == pytest.approx((50/1400,40/960))
                assert next(r for r in paired["restaurants"] if r["key"]=="zero")["previous"] is None
                with connect() as db, db.cursor() as cur:
                    cur.execute("DELETE FROM sales_imports WHERE id=1000")
            cash = await client.post(sales_api, headers=signed_in, json={**sales_filter,"channel":"hall"})
            assert (await cash.json())["turnover"] == 920.5
            for forbidden in ("closed", "paused", "office"):
                assert (await client.post(sales_api, headers=signed_in,
                    json={**sales_filter,"restaurant_key":forbidden})).status == 403
            for invalid in ({"live_turnover":"only"}, {"restaurant_keys":[]}, {"period":[]}, {"channel":"bad"},
                            {"date_from":"2020-06-02"}, {"restaurant_key":""}):
                assert (await client.post(sales_api, headers=signed_in, json={**sales_filter,**invalid})).status == 400
            assert (await client.post(sales_api, headers={**signed_in,"Origin":"https://other.invalid"},
                                      json=sales_filter)).status == 401
            assert (await client.post("/api/sales/dashboard", headers=signed_in, json=sales_filter)).status == 403
            plans_api, rating_api = "/api/portal/sales/plans", "/api/portal/sales/rating"
            period = {k: v for k,v in sales_filter.items() if k != "period"}
            today = datetime.now(ZoneInfo("Europe/Moscow")).date()
            rating_form = {"category":"extras","date_from":today.isoformat(),"date_to":today.isoformat(),
                           "restaurant_keys":[]}
            with connect() as db, db.cursor() as cur:
                cur.execute("""INSERT INTO sales_daily_plans(restaurant_key,plan_date,amount,updated_by)
                    VALUES ('my','2020-05-01',300,1),('other','2020-05-01',1000,1),
                           ('zero','2020-05-01',400,1),('closed','2020-05-01',500,1);
                    INSERT INTO sales_hall_daily_plans(restaurant_key,plan_date,amount,updated_by)
                    VALUES ('my','2020-05-01',800,1);
                    INSERT INTO sales_order_type_settings(id,mapping,hall_methods)
                       VALUES (1,'{"Наличные":"Зал","Яндекс.Еда":"Доставка"}','["Наличные"]')
                       ON CONFLICT(id) DO UPDATE SET mapping=EXCLUDED.mapping,hall_methods=EXCLUDED.hall_methods;
                    INSERT INTO sales_rating_product_settings(category,product_ids,updated_by)
                       VALUES ('extras',ARRAY['11111111-1111-1111-1111-111111111111'::uuid],1);
                    INSERT INTO restaurant_integrations(restaurant_key,iiko_name,iiko_code)
                       VALUES ('my','Наш','one'),('other','Чужой','two');""")
                cur.execute("INSERT INTO sales_rating_goal_versions(effective_from,extras,updated_by) VALUES (%s,6,1)",(today,))
                for key, name, code, num in (("my","Наш","one",4),("other","Чужой","two",9)):
                    fingerprint = iiko_rating_worker.fingerprint({"iiko_name":name,"iiko_code":code},
                        {"Наличные":"Зал","Яндекс.Еда":"Доставка"},{"extras":{"11111111-1111-1111-1111-111111111111"}})
                    cur.execute("""INSERT INTO sales_rating_daily_facts(restaurant_key,sale_date,fingerprint,quantities)
                          VALUES (%s,%s,%s,jsonb_build_object('extras',%s))""",(key,today,fingerprint,num))
            report = await client.post(plans_api, headers=signed_in, json=period)
            assert report.status == 200, await report.text()
            plan_data = (await report.json())["data"]
            by_key = {row["key"]:row for row in plan_data["restaurants"]}
            assert set(by_key) == {"my","other","zero"} and not plan_data["can_edit"]
            assert (by_key["my"]["plan"],by_key["my"]["actual"],by_key["zero"]["plan"]) == (300,150.75,400)
            hall = await client.post(plans_api, headers=signed_in, json={**period,"channel":"hall","restaurant_key":"my"})
            hall_data = (await hall.json())["data"]["restaurants"][0]
            assert (hall_data["plan"],hall_data["actual"]) == (800,120.50)
            other_plan = await client.post(plans_api, headers=signed_in, json={**period,"restaurant_key":"other"})
            assert other_plan.status == 200
            assert [(r["key"],r["plan"],r["actual"]) for r in (await other_plan.json())["data"]["restaurants"]] == [("other",1000,800)]
            rating = await client.post(rating_api, headers=signed_in, json=rating_form)
            assert rating.status == 200, await rating.text()
            rating_data = await rating.json()
            assert rating_data["success"] and rating_data["configured"] and rating_data["period_goal"] == 6
            assert {r["key"]:r["quantity"] for r in rating_data["rows"]} == {"my":4,"zero":None,"other":9}
            other_rating = await client.post(rating_api, headers=signed_in, json={**rating_form,"restaurant_keys":["other"]})
            assert other_rating.status == 200
            assert (await other_rating.json())["rows"] == [{"key":"other","name":"Другой","quantity":9}]
            assert (await client.post(rating_api, headers={**signed_in,"Origin":"https://other.invalid"},json=rating_form)).status == 401
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=1")
            assert (await client.post(plans_api, headers=signed_in, json={**period,"action":"save",
                                      "amount":950,"restaurant_key":"my"})).status == 400
            with connect() as db, db.cursor() as cur:
                cur.execute("SELECT amount FROM sales_daily_plans WHERE restaurant_key='my' AND plan_date='2020-05-01'")
                assert cur.fetchone() == (300,)
                cur.execute("UPDATE users SET is_super_admin=FALSE WHERE user_id=1")
            for excluded in ("import", "settings", "manual-turnover"):
                assert (await client.post("/api/portal/sales/" + excluded, headers=signed_in, json={})).status == 404
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE restaurants SET territory_manager_id=2 WHERE territory_manager_id=1")
            unassigned = await client.post(sales_api, headers=signed_in, json=sales_filter)
            assert (await unassigned.json())["turnover"] == 950.75
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET position='HR' WHERE user_id=1")
            network = await client.post(sales_api, headers=signed_in, json=sales_filter)
            assert (await network.json())["turnover"] == 950.75
            with connect() as db, db.cursor() as cur:
                cur.execute("""UPDATE users SET position='Управляющий' WHERE user_id=1""")
            forged = {**signed_in,"X-Role":"territorial_manager","X-Position":"territorial_manager"}
            assert (await client.post(sales_api, headers=forged, json=sales_filter)).status == 403
            with connect() as db, db.cursor() as cur:
                cur.execute("""UPDATE users SET position='Территориальный управляющий',
                                is_admin=FALSE,permissions='{}' WHERE user_id=1""")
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
            assert (await client.post(sales_api, headers=signed_in, json=sales_filter)).status == 401

            # Native Wokker with the real PostgreSQL-backed credential store.
            native = wokker_native.PREFIX
            native_host = {"Host": session.PORTAL_HOST}
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ENABLED", "1")
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS", "emp01")
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_SESSION_SECRET", "91" * 32)
            with connect() as db, db.cursor() as cur:
                cur.execute("""UPDATE users SET is_admin=TRUE, position='Территориальный управляющий',
                                permissions='{"sales_access": true}' WHERE user_id=1;
                               UPDATE restaurants SET territory_manager_id=1 WHERE key='my'""")
            sign_in = await client.post(native + "/login", headers=native_host, json=form)
            assert sign_in.status == 200 and not sign_in.cookies
            raw_native = (await sign_in.json())["access_token"]
            native_auth = {**native_host, "Authorization": "Bearer " + raw_native}
            assert (await client.get("/api/portal/session", headers=native_auth)).status == 401
            native_home = await client.get(native + "/workspace", headers=native_auth)
            assert native_home.status == 200
            assert (await native_home.json())["modules"] == ["sales", "orders_owner_read", "team"]
            assert (await client.post(native + "/control/registry", headers=native_auth, json={})).status == 403
            rows = await client.get(native + "/sales/restaurants", headers=native_auth)
            assert rows.status == 200 and {x["key"] for x in (await rows.json())["restaurants"]} == {"my","other","zero"}
            overview = await client.post(native + "/sales/overview", headers=native_auth, json=sales_filter)
            assert overview.status == 200 and (await overview.json())["turnover"] == 950.75
            for operation, query in (
                ("overview", {**sales_filter,"restaurant_key":"other"}),
                ("plans", {**period,"restaurant_key":"other"}),
                ("rating", {**rating_form,"restaurant_keys":["other"]}),
            ):
                checked = await client.post(native + "/sales/" + operation, headers=native_auth, json=query)
                assert checked.status == 200, await checked.text()
                result = await checked.json()
                if operation == "overview":
                    assert result["turnover"] == 800
                elif operation == "plans":
                    assert result["data"]["restaurants"][0]["plan"] == 1000 and not result["data"]["can_edit"]
                else:
                    assert result["rows"] == [{"key":"other","name":"Другой","quantity":9}]
            assert (await client.post(native + "/sales/plans",headers=native_auth,
                    json={**period,"action":"save","restaurant_key":"other","amount":300})).status == 400
            for excluded in ("import", "settings", "manual-turnover"):
                assert (await client.post(native + "/sales/" + excluded,headers=native_auth,json={})).status == 404
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET permissions='{}' WHERE user_id=1")
            assert (await client.get(native + "/sales/restaurants", headers=native_auth)).status == 403
            # Same native token; no admin status or individual Control grant.
            monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET is_admin=FALSE WHERE user_id=1")
            async def post_native(route, body=None):
                return await client.post(native + route, headers=native_auth, json=body or {})
            workspace = await (await client.get(native + "/workspace", headers=native_auth)).json()
            assert workspace["modules"] == ["control", "orders_owner_read", "team"]
            assert {"orders", "team", "control"} <= set(workspace["home"]["tiles"])
            assert "admin" not in workspace["home"]["tiles"]
            directory = await (await client.get(native + "/team", headers=native_auth)).json()
            assert {r["full_name"] for r in directory["items"]} == {"Свой повар", "Закрытая история"}
            assert all(set(r) == {"full_name", "position", "restaurant_name"} and
                       r["restaurant_name"] == "Мой" for r in directory["items"])
            assert (await (await post_native("/orders/owner_queue")).json())["data"]["assigned"]
            assert (await post_native("/orders/submit")).status == 403
            reports = await (await post_native("/control/registry")).json()
            assert {r["id"] for r in reports["checks"]} == {"70", "71"}
            assert (await post_native("/control/report", {"id":"71"})).status == 200
            assert (await post_native("/control/report", {"id":"72"})).status == 404
            # Existing native bearer rechecks live role and explicit Sales
            # permission. HR and project lead both keep the narrower native
            # Control/Team adapters; a card flag cannot unlock those APIs.
            for role in ("Руководитель проекта", "HR"):
                with connect() as db, db.cursor() as cur:
                    cur.execute("""UPDATE users SET position=%s,is_admin=true,permissions='{"sales_access":true,"control_access":true}' WHERE user_id=1""",(role,))
                native_role = await (await client.get(native + "/workspace", headers=native_auth)).json()
                assert "sales" in native_role["modules"]
                assert "control" not in native_role["modules"] and "team" not in native_role["modules"]
                response = await client.post(native + "/sales/overview",headers=native_auth,json=sales_filter)
                assert response.status == 200 and (await response.json())["turnover"] == 950.75
                assert (await post_native("/control/registry")).status == 403
                assert (await client.get(native + "/team",headers=native_auth)).status == 403
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET position='Территориальный управляющий',is_admin=false,permissions='{}' WHERE user_id=1")
                cur.execute("UPDATE restaurants SET territory_manager_id=2 WHERE territory_manager_id=1")
            assert (await (await client.get(native + "/team", headers=native_auth)).json())["items"] == []
            empty = await (await post_native("/orders/owner_queue")).json()
            assert empty["data"] == {"assigned":False, "orders":[], "next_offset":None}
            with connect() as db, db.cursor() as cur:
                cur.execute("UPDATE users SET position='Сотрудник' WHERE user_id=1")
            assert (await client.get(native + "/team", headers=native_auth)).status == 403
            assert (await post_native("/orders/owner_queue")).status == 403
            assert (await post_native("/control/registry")).status == 403
            assert (await client.post(native + "/logout", headers=native_auth)).status == 200
            assert (await client.get(native + "/workspace", headers=native_auth)).status == 401

    try:
        asyncio.run(scenario())
    finally:
        with admin.cursor() as cur:
            cur.execute(f"DROP SCHEMA {schema} CASCADE")
        admin.close()
