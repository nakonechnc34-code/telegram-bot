"""Run the existing WOKKER HTTP handlers on loopback with a disposable test DB."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import secrets
import ssl
import string
import sys
from contextlib import asynccontextmanager

from aiohttp import ClientSession, web

ROOT = Path(__file__).resolve().parents[2]


async def seed(pool):
    run_id = secrets.token_hex(5)
    restaurant = f"mobile-{run_id}"
    from utils.security import hash_password

    login = "".join(secrets.choice(string.ascii_lowercase) for _ in range(3)) + "01"
    password = secrets.token_hex(14)
    uid = secrets.randbelow(900_000_000) + 1_000_000_000
    tokens = {name: secrets.token_urlsafe(48) for name in ("desktop", "control", "sales", "timesheet")}
    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    async with pool.acquire() as db, db.transaction():
        await db.execute("INSERT INTO restaurants(key,name) VALUES ($1,'Учебный ресторан')", restaurant)
        await db.execute(
            """INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_admin,is_super_admin,password_hash)
               VALUES ($1,'Тестовый сотрудник',$2,'HR',$3,TRUE,TRUE,$4)""",
            uid, login, restaurant, hash_password(password),
        )
        await db.execute("""
            INSERT INTO news(title,body,restaurant_key,status) VALUES
            ('Обновление стандартов открытия','В разделе «Стандарты» опубликована памятка по открытию ресторана.',$1,'published')
        """, restaurant)
        await db.execute("""
            INSERT INTO standards(title,body,category,restaurant_key,status) VALUES
            ('Открытие ресторана','Подготовьте зал и проверьте кассу перед открытием.','Операции',$1,'published')
        """, restaurant)
        await db.execute("""
            INSERT INTO users(full_name,login,position,restaurant_key) VALUES
            ('Сотрудник А',$1,'Кассир',$2),('Сотрудник Б',$3,'Повар',$2)
        """, f"fixture-{run_id}-a", restaurant, f"fixture-{run_id}-b")
        for name, kind in (("desktop", "desktop"), ("control", "mobile")):
            await db.execute(
                "INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES ($1,$2,$3)",
                digest(tokens[name]), uid, kind,
            )
        await db.execute(
            "INSERT INTO sales_sessions(token_hash,user_id) VALUES ($1,$2)", digest(tokens["sales"]), uid,
        )
        await db.execute(
            "INSERT INTO timesheet_sessions(token_hash,user_id) VALUES ($1,$2)", digest(tokens["timesheet"]), uid,
        )
        sales_id = await db.fetchval(
            """INSERT INTO sales_imports(restaurant_key,filename,file_path,uploaded_by,status)
               VALUES ($1,'sample.xlsx','fixture',$2,'completed') RETURNING id""", restaurant, uid,
        )
        await db.execute(
            """INSERT INTO sales_records(import_id,restaurant_key,sale_date,product_name,quantity,total_amount)
               VALUES ($1,$2,'2026-01-15','Учебная позиция',2,340)""", sales_id, restaurant,
        )
        await db.execute(
            """INSERT INTO timesheet_approvals(restaurant_key,month_start,status,revision)
               VALUES ($1,'2026-01-01','approved',1)""", restaurant,
        )
        await db.execute(
            """INSERT INTO timesheet_approval_history(restaurant_key,month_start,revision,previous_status,new_status)
               VALUES ($1,'2026-01-01',1,'pending','approved')""", restaurant,
        )
        await db.execute(
            """INSERT INTO timesheet_accrual_snapshots(
                restaurant_key,month_start,revision,user_id,full_name,position,restaurant_name,rate,worked_minutes,total_salary)
               VALUES ($1,'2026-01-01',1,$2,'Тестовый сотрудник','HR','Учебный ресторан',300,480,2400)""",
            restaurant, uid,
        )
    return restaurant, tokens, {"login": login, "password": password}


@asynccontextmanager
async def stand(key, cert, port):
    # Build the DSN in this file. External DATABASE_URL values cannot select the database.
    os.environ.update(
        DATABASE_URL="postgresql://mobile_ci:mobile_ci_fixture@127.0.0.1:54329/wokker_mobile_test",
        ADMIN_PASSWORD=secrets.token_urlsafe(32),
        ENV="development",
        ENABLE_MOBILE_SESSIONS="true",
    )
    sys.path.insert(0, str(ROOT))
    from app import app, run_migrations
    from db import close_async_pool, close_pool, get_pool, init_async_pool

    await asyncio.to_thread(run_migrations)
    await init_async_pool()
    runner = web.AppRunner(app, access_log=None)
    try:
        restaurant, tokens, account = await seed(get_pool())
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", port, ssl_context=context)
        await site.start()
        origin = f"https://127.0.0.1:{runner.addresses[0][1]}"
        tls = ssl.create_default_context(cafile=cert)
        async with ClientSession() as client:
            async def post(path, body, token, status):
                headers = {"Authorization": f"Bearer {token}"}
                async with client.post(origin + "/api/control/" + path, json=body, ssl=tls, headers=headers) as res:
                    if res.status != status:
                        raise RuntimeError(f"Fixture {path}: HTTP {res.status}, {await res.text()}")
                    return await res.json()

            template = await post("templates/save", {
                "title": f"Учебная проверка {restaurant}", "category": "audit", "sections": [
                    {"title": "Кухня", "questions": [
                        {"text": "Чистая поверхность", "type": "yes_no_na", "weight": 1, "required": True}
                    ]}
                ],
            }, tokens["desktop"], 200)
            check = await post("checks/assign", {
                "restaurant_key": restaurant, "template_id": template["id"], "version": template["version"],
                "due_at": "2090-01-01T12:00:00+03:00",
            }, tokens["control"], 201)
            audit_template = await post("templates/save", {
                "title": f"Пилотный аудит CONTROL {restaurant}", "category": "audit", "receipt_required": True,
                "sections": [{"title": "Зал", "questions": [{"text": "Чистые столы", "type": "yes_no_na",
                    "weight": 1, "required": True, "comment_required": True, "photo_required": True,
                    "create_task": True}]}],
            }, tokens["desktop"], 200)
        async with get_pool().acquire() as conn:
            task = await conn.fetchval("""
                INSERT INTO control_tasks(check_id,question_key,description,assignee_id)
                VALUES($1,'0:0','Проверить подготовку зала',(SELECT user_id FROM users WHERE login=$2))
                RETURNING id
            """, check["id"], account["login"])
            await conn.execute("""
                INSERT INTO control_notifications(recipient_id,restaurant_key,event_kind,source_id)
                VALUES((SELECT user_id FROM users WHERE login=$1),$2,'task_assigned',$3)
            """, account["login"], restaurant, task)
        yield {"origin": origin, "restaurant": restaurant, "check": check["id"], "audit_template": audit_template["id"], "account": account,
               **{name: tokens[name] for name in ("control", "sales", "timesheet")}}
    finally:
        await runner.cleanup()
        await close_async_pool()
        await asyncio.to_thread(close_pool)


async def main(key, cert, ready, port="0"):
    async with stand(key, cert, int(port)) as fixture:
        path = Path(ready)
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(fixture), encoding="utf-8")
        pending.replace(path)
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
