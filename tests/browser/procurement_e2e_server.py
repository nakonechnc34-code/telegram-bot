"""Run the real app only against a disposable local browser-test database."""
import asyncio
import os
from urllib.parse import urlparse

dsn = urlparse(os.environ.get("DATABASE_URL", ""))
if dsn.hostname not in ("127.0.0.1", "localhost") or dsn.path != "/procurement_browser_test":
    raise RuntimeError("Only a local disposable procurement_browser_test database is allowed")

from aiohttp import web
from routes import portal_session

# Distinct loopback host lets the browser exercise the actual portal cookie flow
# while keeping the legacy and supplier scenarios on 127.0.0.1.
portal_session.PORTAL_HOST = "localhost:8769"
portal_session.PORTAL_ORIGIN = "http://localhost:8769"
os.environ.update(WOKKER_PORTAL_PRIMARY="1", WOKKER_PORTAL_PILOT="1",
                  WOKKER_PORTAL_SESSION_SECRET="34" * 32)

from app import app, run_migrations
from db import get_conn, close_pool, init_async_pool, close_async_pool
from utils.security import hash_password


async def run():
    for _ in range(2):
        run_migrations()
    password = hash_password("order-ci-only")
    with get_conn() as conn, conn.cursor() as cur:
        for login, position, key, superuser in (
            ("ord01","Территориальный управляющий","order-a",True),
            ("ord02","Управляющий рестораном","order-a",False),
            ("ord03","Управляющий ресторана","order-b",False),
            ("ord04","Управляющий","order-c",False),
            ("ord05","Управляющий сменой","order-a",False),
        ):
            cur.execute("""INSERT INTO users(login,password_hash,full_name,position,restaurant_key,is_super_admin)
                           VALUES (%s,%s,%s,%s,%s,%s) RETURNING user_id""",
                        (login,password,login,position,key,superuser))
            if superuser:
                lead=cur.fetchone()[0]
        for key, name in (("order-a","Тест Сокол"),("order-b","Тест Арбат"),("order-c","Тест Выхино")):
            cur.execute("INSERT INTO restaurants(key,name,territory_manager_id) VALUES (%s,%s,%s)",(key,name,lead))
        cur.execute("UPDATE users SET additional_restaurant_keys=ARRAY['order-b'] WHERE login='ord05'")
        cur.execute("INSERT INTO users(login,password_hash,full_name,position) VALUES ('ord06',%s,'ord06','Территориальный управляющий') RETURNING user_id",(password,))
        foreign=cur.fetchone()[0]
        cur.execute("INSERT INTO restaurants(key,name,territory_manager_id) VALUES ('order-foreign','Чужой ресторан',%s)",(foreign,))
    await init_async_pool()
    runner=web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner,"127.0.0.1",8769).start()
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await close_async_pool()
        close_pool()


asyncio.run(run())
