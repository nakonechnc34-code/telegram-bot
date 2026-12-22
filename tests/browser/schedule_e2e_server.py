"""Disposable, real application server for schedule browser E2E; never use production."""
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlparse

dsn = urlparse(os.environ.get("DATABASE_URL", ""))
if dsn.hostname not in ("127.0.0.1", "localhost") or dsn.path != "/schedule_browser_test":
    raise RuntimeError("Only a local disposable schedule_browser_test database is allowed")

# Enable the real unified entry only inside this throwaway local server.
os.environ.update(WOKKER_PORTAL_PRIMARY="1", WOKKER_PORTAL_PILOT="1",
                  WOKKER_PORTAL_SESSION_SECRET=os.urandom(32).hex())

from aiohttp import web
from multidict import CIMultiDict
from app import app, run_migrations
from routes.portal_session import PORTAL_HOST, PORTAL_ORIGIN
from db import get_conn, init_pool, close_pool
from utils.security import hash_password
from utils.schedule_workspace import comparable_dates
from utils.schedule_repository import save_day

@web.middleware
async def loopback_portal(request, handler):
    # The browser never contacts production. Map the exact local origin/Host to
    # their production equivalents so the actual portal routing and gates run.
    if request.host != "127.0.0.1:8766":
        raise web.HTTPBadRequest()
    headers = CIMultiDict(request.headers)
    if headers.get("Origin") == "http://127.0.0.1:8766":
        headers["Origin"] = PORTAL_ORIGIN
    return await handler(request.clone(headers=headers, host=PORTAL_HOST))

app.middlewares.insert(0, loopback_portal)
init_pool()
run_migrations()
today = datetime.now(ZoneInfo("Europe/Moscow")).date()
monday = today - timedelta(days=today.weekday())
publication_day = monday + timedelta(days=14)
os.environ['WOKKER_SCHEDULE_PUBLICATION_START'] = publication_day.isoformat()
os.environ['WOKKER_SCHEDULE_PERSONAL_ALL_STAFF'] = "1"
os.environ['WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED'] = "1"
password = hash_password("schedule-ci-only")

with get_conn() as conn, conn.cursor() as cur:
    cur.execute("""INSERT INTO positions(name) VALUES ('Тестовый холодный цех')
                   ON CONFLICT(name) DO NOTHING""")
    cur.execute("INSERT INTO positions(name) VALUES ('Тестовый горячий цех') ON CONFLICT(name) DO NOTHING")
    cur.execute("SELECT id FROM positions WHERE name='Тестовый холодный цех'")
    role_id = cur.fetchone()[0]
    for key, name, status in (
        ("schedule-ci-a", "Тест А1", "open"),
        ("schedule-ci-b", "Тест А2", "open"),
        ("schedule-ci-closed", "Тест закрыт", "closed"),
        ("schedule-ci-temp", "Тест пауза", "temporary_closed"),
        ("office", "Офис", "open"),
    ):
        cur.execute("""INSERT INTO restaurants(key,name,force_status) VALUES (%s,%s,%s)
                       ON CONFLICT(key) DO UPDATE SET name=EXCLUDED.name,force_status=EXCLUDED.force_status""",
                    (key,name,status))
    cur.execute("UPDATE restaurants SET hours=%s WHERE key='schedule-ci-b'", ("Пн–Вс: 10:00–22:00",))
    for login, name, position, restaurant, admin, super_admin in (
        ("sch01","Тестовый ТУ","Территориальный управляющий","schedule-ci-a",True,False),
        ("sch02","Другой ТУ","Территориальный управляющий","schedule-ci-b",True,False),
        ("sch03","Тестовый HR","HR","schedule-ci-a",False,False),
        ("sch05","Тестовый руководитель","Руководитель проекта","schedule-ci-b",False,False),
        ("sch06","Тестовый владелец","Администратор","schedule-ci-a",True,True),
        ("sch07","Тестовый УС","Управляющий сменой","schedule-ci-a",False,False),
        ("sch08","Переведённый сотрудник","Тестовый холодный цех","schedule-ci-a",False,False),
        ("sch04","Тестовый сотрудник","Тестовый холодный цех","schedule-ci-a",False,False),
    ):
        cur.execute("""INSERT INTO users(login,password_hash,full_name,position,restaurant_key,is_admin,is_super_admin)
                       VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING user_id""",
                    (login,password,name,position,restaurant,admin,super_admin))
        uid = cur.fetchone()[0]
        if login in ("sch01","sch02"):
            cur.execute("UPDATE restaurants SET territory_manager_id=%s WHERE key=%s",(uid,restaurant))
        if login=="sch01":
            tu=uid
            cur.execute("UPDATE restaurants SET territory_manager_id=%s WHERE key='schedule-ci-temp'",(tu,))
        if login=="sch04":
            publication_employee=uid
        if login=="sch08":
            moved=uid
    cur.execute("INSERT INTO schedule_role_rules(position_id,hourly_rate,minimum_present) VALUES (%s,400,1)",(role_id,))
    cur.execute("INSERT INTO schedule_restaurant_settings(restaurant_key,fot_percent) VALUES ('schedule-ci-a',0.5)")
    cur.execute("""INSERT INTO schedule_restaurant_hours
                   SELECT 'schedule-ci-a',i,600,1380 FROM generate_series(0,6) i""")
    cur.execute("""INSERT INTO sales_daily_plans(restaurant_key,plan_date,amount,updated_by)
                   SELECT 'schedule-ci-a',%s::date+i,100000,%s FROM generate_series(0,6) i""",(monday,tu))
    cur.execute("""INSERT INTO sales_daily_plans(restaurant_key,plan_date,amount,updated_by)
                   SELECT 'schedule-ci-a',%s::date+21+i,10000000,%s FROM generate_series(0,6) i""",(monday,tu))
    cur.execute("""INSERT INTO sales_imports(restaurant_key,filename,file_path,status)
                   VALUES ('schedule-ci-a','synthetic.xlsx','/tmp/synthetic.xlsx','completed') RETURNING id""")
    import_id=cur.fetchone()[0]
    for day,amount in zip(comparable_dates(monday,today),(6000,9000,12000)):
        cur.execute("""INSERT INTO sales_records(import_id,restaurant_key,sale_date,total_amount,extra_data)
                       VALUES (%s,'schedule-ci-a',%s,%s,'{"opening_hour":10}')""",
                    (import_id,day,amount))

# Save a real shift, then move that employee outside the TU's scope.
save_day(tu, "schedule-ci-a", monday+timedelta(days=7), 0,
         [dict(employee_id=moved,role_id=role_id,start=600,end=690,breaks=[])])
with get_conn() as conn, conn.cursor() as cur:
    cur.execute("UPDATE users SET restaurant_key='schedule-ci-b' WHERE user_id=%s",(moved,))

save_day(tu, "schedule-ci-a", publication_day, 0,
         [dict(employee_id=publication_employee,role_id=role_id,start=600,end=690,breaks=[])])
try:
    web.run_app(app, host="127.0.0.1", port=8766, print=None)
finally:
    close_pool()
