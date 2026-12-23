"""Loopback-only Android test server using the real native routes and synthetic PostgreSQL."""
import os
import secrets
from datetime import datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from aiohttp import web

# No configurable database or host: this helper must never touch a deployed Wokker.
EXPECTED_DSN = "postgresql://native_ci:ci-only@127.0.0.1:5432/wokker_native_test"
if os.getenv("DATABASE_URL") != EXPECTED_DSN or os.getenv("ENV") != "test":
    raise SystemExit("Expected the disposable Android CI database")
os.environ["WOKKER_MOBILE_MEDBOOKS_ENABLED"] = "0"
os.environ["WOKKER_PORTAL_PILOT"] = "1"
os.environ["WOKKER_PORTAL_PRIMARY"] = "1"
os.environ["WOKKER_PORTAL_SESSION_SECRET"] = secrets.token_hex(32)
os.environ["WOKKER_NATIVE_ANDROID_ENABLED"] = "1"
os.environ["WOKKER_NATIVE_ANDROID_ALL_STAFF"] = "1"
os.environ["WOKKER_NATIVE_ANDROID_SESSION_SECRET"] = secrets.token_hex(32)

import db
from routes import schedule_iiko_network
from routes.wokker_native import PREFIX, register_wokker_native
from utils import iiko_roster_sync_store as snapshot_store
from utils.iiko_roster_network import NetworkPoint
from utils.security import hash_password

MIGRATIONS = (
    "000_create_core_tables.sql", "002_create_sales_tables.sql",
    "004_sales_order_type_settings.sql", "008_control_templates.sql", "009_control_checks.sql",
    "014_control_photos.sql", "016_control_guest.sql", "023_sales_daily_plans.sql",
    "027_control_report_management.sql", "028_control_self_start.sql", "034_medbook_test_rules.sql",
    "036_sales_iiko_pilot.sql", "037_restaurant_integrations.sql",
    "041_sales_hall_plans.sql", "044_sales_rating_goals.sql",
    "045_sales_rating_products.sql", "046_sales_rating_facts.sql",
    "049_sales_plan_hall_methods.sql", "051_sales_rating_attempt.sql",
    "052_admin_office_employee.sql", "054_supplier_orders.sql", "055_procurement_item_blocks.sql",
    "057_procurement_dispatch.sql", "058_mobile_staff_assignment.sql",
    "059_procurement_admin_workspace.sql", "060_procurement_territory_matrix.sql",
    "061_procurement_order_cancellation.sql", "062_procurement_replacement_orders.sql", "063_mobile_medbooks_audit.sql",
)
PASSWORD = "testOnly42"
PORT = 39147
ROSTER_V16 = bool(os.getenv("NATIVE_CI_ROSTER_CLIENT"))
ROSTER_V7 = os.getenv("NATIVE_CI_ROSTER_V7") == "1"
ROSTER_POINT = web.AppKey("roster_point", NetworkPoint)


def seed_roster(app, cur, source, now):
    day = now.date()
    os.environ.update(WOKKER_SCHEDULE_SUPERVISOR_ROSTER="1",
                      WOKKER_SCHEDULE_PUBLICATION_START=(day - timedelta(days=7)).isoformat(),
                      WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED="1",
                      WOKKER_NATIVE_ANDROID_IIKO_FACTS_ENABLED="1",
                      WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED="1",
                      WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED="1")
    if ROSTER_V7:
        os.environ.update(WOKKER_SCHEDULE_ROSTER_V7_ENABLED="1",
                          WOKKER_SCHEDULE_ROSTER_V7_MANAGER_PLAN_ENABLED="1",
                          WOKKER_SCHEDULE_ROSTER_V7_SUPERVISOR_FACTS_ENABLED="1")
    for name in ("018_control_guest_identity_history.sql", "043_schedule.sql", "iiko_sync_core.sql"):
        cur.execute((source / name).read_text(encoding="utf-8"))
    cur.execute("""INSERT INTO positions(name) VALUES ('Тестовый повар') RETURNING id""")
    role_id = cur.fetchone()[0]
    cur.execute("""UPDATE restaurants SET sort=CASE key WHEN 'a' THEN -2 ELSE -1 END WHERE key IN ('a','b');
                   INSERT INTO users(user_id,full_name,position,restaurant_key) VALUES
                       (81,'Тестовый повар А','Тестовый повар','a'),
                       (82,'Тестовый повар Б','Тестовый повар','b'),
                       (83,'Тест В','Кассир','a');
                   INSERT INTO schedule_day_publications (restaurant_key,work_date,revision,shifts) VALUES
                       ('a',%s,1,jsonb_build_array(
                         jsonb_build_object('employee_id',81,'role_id',%s,'start',540,'end',720),
                         jsonb_build_object('employee_id',81,'role_id',%s,'start',780,'end',1200),
                         jsonb_build_object('employee_id',83,'role_id',%s,'start',540,'end',900))),
                       ('b',%s,1,jsonb_build_array(
                         jsonb_build_object('employee_id',82,'role_id',%s,'start',600,'end',900)))""",
                (day,role_id,role_id,role_id,day,role_id))
    if ROSTER_V7:
        cur.execute("""INSERT INTO users(user_id,full_name,position,restaurant_key) VALUES
                    (84,'Тестовый повар Икс','Тестовый повар','x');
                    INSERT INTO schedule_day_publications (restaurant_key,work_date,revision,shifts) VALUES
                    ('x',%s,1,jsonb_build_array(jsonb_build_object('employee_id',84,'role_id',%s,'start',540,'end',1260)))""", (day,role_id))
    point = NetworkPoint("a", "fixture-org", ("fixture-type",),
                         ((81, "fixture-employee"), (83, "fixture-new-role")),
                         day, "fixture-app", "fixture-secret", "fixture-key", day + timedelta(days=7))
    ticket, observed = snapshot_store.issue_ticket(cur)
    scope = snapshot_store.scope_from_point(point, (81, 83))
    marks = tuple(snapshot_store.Fact(uid, datetime.combine(day, time.min, tzinfo=now.tzinfo))
                  for uid in (81, 83))
    assert snapshot_store.publish(cur, scope, ticket, observed, observed, now + timedelta(days=1),
                                  marks, complete=True, **({"source_counts":(2,2)} if ROSTER_V7 else {}))
    app[ROSTER_POINT] = point


async def open_database(app):
    source = Path(__file__).resolve().parents[2] / "database"
    now = datetime.now(ZoneInfo("Europe/Moscow"))
    today = now.date()
    yesterday = today - timedelta(days=1)
    pw = hash_password(PASSWORD)
    with db.get_conn() as conn, conn.cursor() as cur:
        for name in MIGRATIONS:
            cur.execute((source / name).read_text(encoding="utf-8"))
        cur.execute("""INSERT INTO users(user_id,full_name,login,password_hash,position,is_admin,permissions,restaurant_key) VALUES
           (1,'Демо','dem01',%s,'Территориальный управляющий',TRUE,'{"sales_access":true}','a'),
           (2,'Без доступа','dem02',%s,'Сотрудник',FALSE,'{}','b')""", (pw, pw))
        cur.execute("""INSERT INTO restaurants(key,name,territory_manager_id) VALUES
           ('a','Точка А',1),('b','Точка Б',2);
           INSERT INTO restaurants(key,name,territory_manager_id,force_status) VALUES
           ('closed-home','Точка закрыта',1,'closed'),('office','Офис',1,'open');
           INSERT INTO news(title,restaurant_key,status,created_at) VALUES
           ('Общая опубликованная новость',NULL,'published',now()-interval '2 hours'),
           ('Только для точки А','a','published',now()-interval '1 hour'),
           ('Неопубликованная новость','a','pending',now()),
           ('Закрытая точка','closed-home','published',now());
           INSERT INTO sales_imports(id,restaurant_key,filename,file_path)
           VALUES (1,'a','fixture.xlsx','no-file');
           INSERT INTO sales_records(import_id,restaurant_key,sale_date,total_amount,payment_method)
           VALUES (1,'a',%s,62000,'Наличные'),(1,'b',%s,9000,'Наличные');
           INSERT INTO sales_daily_plans(restaurant_key,plan_date,amount,updated_by)
           VALUES ('a',%s,80000,1);
           INSERT INTO sales_order_type_settings(id,mapping,hall_methods)
           VALUES (1,'{"Наличные":"Зал"}','["Наличные"]')
           ON CONFLICT(id) DO UPDATE SET mapping=EXCLUDED.mapping,hall_methods=EXCLUDED.hall_methods;
           INSERT INTO sales_rating_product_settings(category,product_ids,updated_by) VALUES
           ('starters',ARRAY['11111111-1111-1111-1111-111111111111'::uuid],1),
           ('extras',ARRAY['22222222-2222-2222-2222-222222222222'::uuid],1),
           ('topping',ARRAY['33333333-3333-3333-3333-333333333333'::uuid],1);
           INSERT INTO sales_rating_goal_versions(effective_from,extras,topping,updated_by)
           VALUES (%s,6,8,1)""", (yesterday, yesterday, yesterday, yesterday))
        cur.execute("""INSERT INTO users(user_id,full_name,login,password_hash,position,
                is_admin,is_super_admin,permissions,restaurant_key,additional_restaurant_keys) VALUES
            (3,'Демо владелец','dem03',%s,'Администратор',TRUE,TRUE,'{}','',ARRAY[]::text[]),
            (4,'Демо менеджер','dem04',%s,'Управляющий сменой',FALSE,FALSE,'{}','x',
                ARRAY['y','b','office','closed-home']);
            INSERT INTO restaurants(key,name,territory_manager_id) VALUES
            ('x','Ресторан Икс',3),('y','Ресторан Игрек',3);
            INSERT INTO procurement_suppliers(name,items) VALUES
            ('Демо поставщик','[{"sku":"RICE","name":"Рис","unit":"кг"}]'::jsonb)""", (pw,pw))
        cur.execute("""INSERT INTO users(user_id,full_name,login,password_hash,position,
                is_admin,is_super_admin,permissions,restaurant_key) VALUES
            (5,'Демо специалист','dem05',%s,'Специалист по стандартам',FALSE,FALSE,
                '{"mobile_medbooks_network":true}','a'),
            (6,'ALPHAMED','dem06',%s,'Сотрудник',FALSE,FALSE,'{}','a'),
            (7,'BETAMED','dem07',%s,'Сотрудник',FALSE,FALSE,'{}','b');
            INSERT INTO medbook_doctors(name,required,validity_months)
            VALUES ('Синтетический осмотр',TRUE,12)""", (pw,pw,pw))
        cur.execute("""UPDATE restaurants SET org='fixture/123456', address='Синтетический адрес, 1',
                        hours='10:00 – 22:00', phone='+7 (000) 000-01-01' WHERE key='a';
            INSERT INTO procurement_suppliers(name,items) VALUES
                ('Поставщик ТУ','[]'::jsonb),('Чужая партия ТУ','[]'::jsonb);
            WITH batches AS (
                INSERT INTO procurement_batches(territory_id,supplier_id,delivery_date,catalog)
                    SELECT 1,id,%s,items FROM procurement_suppliers
                     WHERE name IN ('Поставщик ТУ','Чужая партия ТУ')
                RETURNING id,supplier_id,delivery_date
            )
            INSERT INTO procurement_orders(batch_id,supplier_id,delivery_date,restaurant_key,restaurant_name,submitted_by,original)
                SELECT b.id,b.supplier_id,b.delivery_date,
                       CASE WHEN s.name='Поставщик ТУ' THEN 'a' ELSE 'b' END,
                       CASE WHEN s.name='Поставщик ТУ' THEN 'Точка А' ELSE 'Точка Б' END,
                       1,'{}'::jsonb
                  FROM batches b JOIN procurement_suppliers s ON b.supplier_id=s.id""", (today,))
        cur.execute("""INSERT INTO control_templates(id,title,created_by) VALUES
            (9001,'Тестовое качество',3);
            INSERT INTO control_template_versions(id,template_id,version,definition) VALUES
            (9001,9001,1,'{"title":"Тестовое качество","category":"audit","sections":[{"title":"Зал","questions":[]}]}'),
            (9002,9001,2,'{"title":"Скрытый гостевой аудит","category":"audit","sections":[{"title":"Зал","questions":[]}]}'),
            (9004,9001,3,'{"title":"Проверка другой территории","category":"audit","sections":[{"title":"Зал","questions":[]}]}');
            INSERT INTO control_checks(id,restaurant_key,version_id,assigned_by,due_at,completed_by,completed_at,answers,score,guest_id) VALUES
            (9001,'a',9001,3,now(),3,'2026-12-14T22:00:00Z','{"private":"Непубличный ответ"}',80,NULL),
            (9002,'a',9002,3,now(),3,now(),'{}',70,2),
            (9003,'closed-home',9001,3,now(),3,now(),'{}',65,NULL),
            (9004,'b',9004,3,now(),3,'2026-12-10T12:00:00Z','{"private":"Непубличный ответ"}',82,NULL)""")
        if ROSTER_V16 or ROSTER_V7:
            seed_roster(app, cur, source, now)
    await db.init_async_pool()
    yield
    await db.close_async_pool()
    db.close_pool()


@web.middleware
async def isolated_ingress(request, handler):
    if request.remote != "127.0.0.1" or not request.path.startswith(PREFIX + "/"):
        raise web.HTTPNotFound()
    return await handler(request)


async def enable_medbooks_fixture(request):
    os.environ["WOKKER_MOBILE_MEDBOOKS_ENABLED"] = "1"
    return web.json_response({"ok": True})


def main():
    app = web.Application(middlewares=[isolated_ingress])
    app.cleanup_ctx.append(open_database)
    register_wokker_native(app)
    app.router.add_post(PREFIX + "/__fixture_medbooks_on", enable_medbooks_fixture)
    # The canonical production Host guard is covered in the web integration tests.
    # Here only the deliberately isolated emulator loopback ingress is accepted.
    loopback_host = lambda request: request.host == f"127.0.0.1:{PORT}"
    def fixture_point(restaurant, now, *, attendance_date):
        point = app.get(ROSTER_POINT)
        return point if point and point.restaurant_key == restaurant and point.date == attendance_date else None

    with patch("routes.wokker_native.is_portal_host", loopback_host), \
            patch("routes.portal_pilot.is_portal_host", loopback_host), \
            patch.object(schedule_iiko_network, "load_network_point", fixture_point):
        web.run_app(app, host="127.0.0.1", port=PORT, access_log=None, print=None)


if __name__ == "__main__":
    main()
