"""Authorization and concurrent writes through the actual Sales HTTP routes."""
import asyncio
import hashlib
import os
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import asyncpg
import pytest

from routes import sales
from routes.sales_manual_turnover import _save_values

DSN = os.getenv("SALES_TEST_DSN")
DATABASE = Path(__file__).resolve().parents[1] / "database"


def test_manual_amount_and_day_validation():
    form = {"day":"2025-12-01", "restaurant_key":"one", "revision":"0", "note":"Кассовый отчёт"}
    assert _save_values({**form, "amount":"0"})[2] == Decimal(0)
    assert _save_values({**form, "amount":"1234,05"})[2] == Decimal("1234.05")
    for amount in ("-1", "1.001", "1e2", " 12", "NaN", 1, None, "1000000000000"):
        with pytest.raises(ValueError):
            _save_values({**form, "amount":amount})
    tomorrow = datetime.now(ZoneInfo("Europe/Moscow")).date() + timedelta(days=1)
    for day in ("20251201", "wrong", tomorrow.isoformat()):
        with pytest.raises(ValueError):
            _save_values({**form, "amount":"100", "day":day})


@pytest.mark.skipif(not DSN, reason="SALES_TEST_DSN not configured")
def test_manual_turnover_http_saves_separate_immutable_revisions(monkeypatch):
    async def scenario():
        bootstrap = await asyncpg.connect(DSN)
        schema = "sales_manual_" + uuid4().hex
        pool = None
        try:
            await bootstrap.execute(f'CREATE SCHEMA "{schema}"')
            await bootstrap.execute(f'SET search_path TO "{schema}"')
            await bootstrap.execute("""
                CREATE TABLE users(user_id bigint PRIMARY KEY, full_name text, position text,
                    is_admin bool, is_super_admin bool, is_fired bool, permissions jsonb);
                CREATE TABLE restaurants(key text PRIMARY KEY, name text NOT NULL, sort int, force_status text);
                INSERT INTO restaurants VALUES ('one','Первый',1,'open'), ('zero','Нулевой',2,NULL),
                    ('office','Офис',3,'open'), ('closed','Закрыт',4,'closed'),
                    ('temp','Временно закрыт',5,' temporarily_closed ');
                INSERT INTO users VALUES
                    (1,'Владелец','Owner',true,true,false,'{}'), (2,'Руководитель','Руководитель проекта',true,false,false,'{}'),
                    (3,'Кадры','HR',true,false,false,'{}'), (4,'Администратор','Другой',true,false,false,'{"sales_access": true}'),
                    (5,'Сотрудник','HR',false,false,false,'{"sales_access": true}'),
                    (6,'Уволен','HR',true,false,true,'{"sales_access": true}');
            """)
            for name in ("002_create_sales_tables.sql", "005_sales_sessions.sql", "053_sales_manual_turnover.sql"):
                await bootstrap.execute((DATABASE / name).read_text(encoding="utf-8"))
            await bootstrap.execute((DATABASE / "053_sales_manual_turnover.sql").read_text(encoding="utf-8"))
            await bootstrap.execute("""
                INSERT INTO sales_imports (restaurant_key,filename,file_path,status)
                    VALUES ('one','iiko','unused','completed');
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,total_amount)
                    VALUES (1,'one','2025-12-01',950.50);
            """)
            tokens = [uuid4().hex for _ in range(6)]
            await bootstrap.executemany("INSERT INTO sales_sessions(token_hash,user_id) VALUES ($1,$2)",
                [(hashlib.sha256(token.encode()).hexdigest(), i) for i, token in enumerate(tokens, 1)])
            pool = await asyncpg.create_pool(DSN, min_size=1, max_size=5, server_settings={"search_path": schema})
            monkeypatch.setattr(sales.db, "get_pool", lambda _app: pool)
            app = web.Application()
            app.add_routes(sales.routes)
            url = "/api/sales/manual-turnover"
            form = {"day":"2025-12-01", "restaurant_key":"one", "revision":"0", "amount":"1234,05", "note":"Отчёт смены"}
            def auth(i):
                return {"Authorization": "Bearer " + tokens[i-1]}
            async with TestClient(TestServer(app)) as client:
                for i in (1, 2, 3):
                    capability = await client.post("/api/sales/me", headers=auth(i), json={})
                    assert capability.status == 200 and (await capability.json())["can_enter_sales_turnover"]
                    result = await client.get(url, headers=auth(i), params={"day":form["day"]})
                    assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
                    first, second = (await result.json())["restaurants"]
                    assert (first["key"], first["has_sales"], first["amount"]) == ("one", True, None)
                    assert (second["key"],second["has_sales"],second["amount"]) == ("zero",False,None)
                denied = await client.post("/api/sales/me", headers=auth(4), json={})
                assert denied.status == 200 and not (await denied.json())["can_enter_sales_turnover"]
                for i in (4, 5, 6):
                    assert (await client.post(url, headers=auth(i), json=form)).status == 403
                    assert (await client.get(url, headers=auth(i), params={"day":form["day"]})).status == 403
                assert (await client.post(url, json=form)).status == 403
                for restaurant in ("closed","temp","office","unknown"):
                    assert (await client.post(url, headers=auth(1), json={**form,"restaurant_key":restaurant})).status == 403
                result = await client.post(url, headers=auth(2), json=form)
                assert result.status == 200, await result.text()
                rev = (await result.json())["revision"]
                assert rev != "0"
                status_one, status_two = await asyncio.gather(
                    client.post(url,headers=auth(3),json={**form,"revision":rev,"amount":"0"}),
                    client.post(url,headers=auth(3),json={**form,"revision":rev,"amount":"0"}),
                )
                assert sorted([status_one.status,status_two.status]) == [200,409]
                result = await client.get(url, headers=auth(3), params={"day":form["day"]})
                first = (await result.json())["restaurants"][0]
                assert first["amount"] == "0.00" and first["has_sales"] is True
                rows = await bootstrap.fetch("SELECT amount,actor_id FROM sales_manual_turnover ORDER BY revision")
                assert [(r["amount"],r["actor_id"]) for r in rows] == [(Decimal("1234.05"),2),(Decimal("0.00"),3)]
                assert await bootstrap.fetchval("SELECT sum(total_amount) FROM sales_records") == Decimal("950.50")
        finally:
            if pool:
                await pool.close()
            await bootstrap.execute(f'DROP SCHEMA "{schema}" CASCADE')
            await bootstrap.close()
    asyncio.run(scenario())
