"""Disposable, real application server for schedule browser E2E; never use production."""
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlparse

dsn = urlparse(os.environ.get("DATABASE_URL", ""))
if dsn.hostname not in ("127.0.0.1", "localhost") or dsn.path != "/schedule_browser_test":
    raise RuntimeError("Only a local disposable schedule_browser_test database is allowed")

from aiohttp import web
from app import app, run_migrations
from db import get_conn, init_pool, close_pool
from utils.security import hash_password
from utils.schedule_workspace import comparable_dates

init_pool()
run_migrations()
today = datetime.now(ZoneInfo("Europe/Moscow")).date()
monday = today - timedelta(days=today.weekday())
password = hash_password("schedule-ci-only")

with get_conn() as conn, conn.cursor() as cur:
    cur.execute("""INSERT INTO positions(name) VALUES ('Тестовый холодный цех')
                   ON CONFLICT(name) DO NOTHING""")
    cur.execute("SELECT id FROM positions WHERE name='Тестовый холодный цех'")
    role_id = cur.fetchone()[0]
    for key, name, status in (
        ("schedule-ci-a", "Тест А1", "open"),
        ("schedule-ci-b", "Тест А2", "open"),
        ("schedule-ci-closed", "Тест закрыт", "closed"),
        ("office", "Офис", "open"),
    ):
        cur.execute("""INSERT INTO restaurants(key,name,force_status) VALUES (%s,%s,%s)
                       ON CONFLICT(key) DO UPDATE SET name=EXCLUDED.name,force_status=EXCLUDED.force_status""",
                    (key,name,status))
    for login, name, position, restaurant, admin in (
        ("sch01","Тестовый ТУ","Территориальный управляющий","schedule-ci-a",True),
        ("sch02","Другой ТУ","Территориальный управляющий","schedule-ci-b",True),
        ("sch03","Тестовый HR","HR","schedule-ci-a",True),
        ("sch05","Тестовый руководитель","Руководитель проекта","schedule-ci-b",True),
        ("sch04","Тестовый сотрудник","Тестовый холодный цех","schedule-ci-a",False),
    ):
        cur.execute("""INSERT INTO users(login,password_hash,full_name,position,restaurant_key,is_admin)
                       VALUES (%s,%s,%s,%s,%s,%s) RETURNING user_id""",
                    (login,password,name,position,restaurant,admin))
        uid = cur.fetchone()[0]
        if login in ("sch01","sch02"):
            cur.execute("UPDATE restaurants SET territory_manager_id=%s WHERE key=%s",(uid,restaurant))
        if login=="sch01":
            tu=uid
    cur.execute("INSERT INTO schedule_role_rules(position_id,hourly_rate,minimum_present) VALUES (%s,400,1)",(role_id,))
    cur.execute("INSERT INTO schedule_restaurant_settings(restaurant_key,fot_percent) VALUES ('schedule-ci-a',0.5)")
    cur.execute("""INSERT INTO schedule_restaurant_hours
                   SELECT 'schedule-ci-a',i,600,1380 FROM generate_series(0,6) i""")
    cur.execute("""INSERT INTO sales_daily_plans(restaurant_key,plan_date,amount,updated_by)
                   SELECT 'schedule-ci-a',%s::date+i,100000,%s FROM generate_series(0,6) i""",(monday,tu))
    cur.execute("""INSERT INTO sales_imports(restaurant_key,filename,file_path,status)
                   VALUES ('schedule-ci-a','synthetic.xlsx','/tmp/synthetic.xlsx','completed') RETURNING id""")
    import_id=cur.fetchone()[0]
    for day,amount in zip(comparable_dates(monday,today),(6000,9000,12000)):
        cur.execute("""INSERT INTO sales_records(import_id,restaurant_key,sale_date,total_amount,extra_data)
                       VALUES (%s,'schedule-ci-a',%s,%s,'{"opening_hour":10}')""",
                    (import_id,day,amount))

try:
    web.run_app(app, host="127.0.0.1", port=8766, print=None)
finally:
    close_pool()
