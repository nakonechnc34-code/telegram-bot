import asyncio
import os
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import sales
from utils import sales_daily_email as email

ROOT = Path(__file__).resolve().parents[1]
DSN = os.getenv("SALES_TEST_DSN")
PREVIEW = "/api/sales/settings/daily-report/preview"


def test_report_clock_is_moscow_and_only_yesterday():
    assert email.report_date(datetime(2026, 12, 4, 6, 59, tzinfo=timezone.utc)) is None
    assert email.report_date(datetime(2026, 12, 4, 7, 0, tzinfo=timezone.utc)) == date(2026, 12, 3)
    assert email.report_date(datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)) is None


def test_smtp_off_without_explicit_enable_and_credentials(monkeypatch):
    for name in ("SALES_SMTP_HOST", "SALES_SMTP_PASSWORD", "SALES_DAILY_REPORT_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    assert not email.smtp_enabled()
    monkeypatch.setenv("SALES_SMTP_HOST", "smtp.example.net")
    monkeypatch.setenv("SALES_SMTP_PASSWORD", "test")
    assert not email.smtp_enabled()
    monkeypatch.setenv("SALES_DAILY_REPORT_ENABLED", "true")
    assert email.smtp_enabled()
    assert email.configured_smtp() == ("smtp.example.net", 465, email.SENDER, "test", email.SENDER, "ssl")


def test_render_data_coverage_sort_and_privacy():
    rows = [{"key": "m", "name": "Нет факта", "plan": Decimal("99"), "actual": None},
            {"key": "b", "name": "Нулевой пример", "plan": Decimal("0"), "actual": Decimal("0")},
            {"key": "a", "name": "<script>alert(1)</script>", "plan": None, "actual": Decimal("12.34")}]
    report = email.render(date(2026, 12, 3), rows, preview=True)
    subject, plain, html = report
    assert "3 декабря 2026" in subject
    assert "Сравнение по сети не рассчитано" in plain and "Факт сети · неполные данные" in html
    assert html.index("&lt;script&gt;") < html.index("Нулевой пример") < html.index("Нет факта")
    assert "<script>" not in html and "0 ₽" in html and "12,34 ₽" in html and "План не задан" in html
    msg = email.message("one@example.net", report)
    assert msg["To"] == "one@example.net" and str(msg["From"]).endswith("<reports@wokkeruser.ru>")
    assert {part.get_content_type() for part in msg.iter_parts()} == {"text/plain", "text/html"}


def test_only_superadmin_can_preview(monkeypatch):
    async def user(_):
        return {"is_super_admin": False}

    monkeypatch.setattr(sales, "_sales_user", user)
    monkeypatch.setattr(sales.db, "get_pool", lambda _: pytest.fail("Unauthorized database access"))

    async def scenario():
        app = web.Application()
        app.router.add_routes(sales.routes)
        async with TestClient(TestServer(app)) as client:
            assert (await client.get(PREVIEW)).status == 403
    asyncio.run(scenario())


@pytest.mark.skipif(not DSN, reason="SALES_TEST_DSN not configured")
def test_preview_and_daily_delivery_on_isolated_postgres(monkeypatch):
    async def user(_):
        return {"is_super_admin": True}

    monkeypatch.setattr(sales, "_sales_user", user)

    async def scenario():
        schema = "sales_daily_mail_" + uuid4().hex
        admin = await asyncpg.connect(DSN)
        await admin.execute(f'CREATE SCHEMA "{schema}"')
        pool = await asyncpg.create_pool(DSN, min_size=1, max_size=3, server_settings={"search_path": schema})
        monkeypatch.setattr(sales.db, "get_pool", lambda app: pool)
        day = datetime.now(email.CLOCK).date()
        report_day = day.fromordinal(day.toordinal() - 1)
        now = datetime.combine(day, datetime.min.time(), email.CLOCK).replace(hour=10, minute=1)
        try:
            async with pool.acquire() as conn:
                await conn.execute("""
                    CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL, force_status text);
                    CREATE TABLE users (user_id bigint PRIMARY KEY);
                    CREATE TABLE sales_records (sale_date date, restaurant_key text, payment_method text, total_amount numeric);
                    INSERT INTO restaurants VALUES ('a','Тест А','open'),('b','Тест Б','open'),
                                                   ('closed','Закрытый тест','closed'),('office','Офис','open');
                    INSERT INTO users VALUES (1);
                """)
                for name in ("004_sales_order_type_settings.sql", "038_sales_daily_report_settings.sql",
                             "041_sales_hall_plans.sql", "042_sales_daily_report_dispatch.sql"):
                    sql = (ROOT / "database" / name).read_text(encoding="utf-8")
                    await conn.execute(sql)
                    await conn.execute(sql)
                await conn.execute("""
                   INSERT INTO sales_daily_report_settings VALUES (1, ARRAY['one@example.org','two@example.org'],now());
                   INSERT INTO sales_order_type_settings(id,mapping) VALUES (1,'{"Cash":"Зал","App":"Доставка"}');
                """)
                await conn.execute("""
                   INSERT INTO sales_records VALUES ($1,'a','Cash',50),($1,'b','Cash',100),
                                                    ($1,'a','App',1000),($1,'office','Cash',3000);
                """, report_day)
                await conn.execute("INSERT INTO sales_hall_daily_plans(restaurant_key,plan_date,amount,updated_by)"
                                   " VALUES ('a',$1,40,1),('b',$1,120,1)", report_day)
            app = web.Application()
            app.router.add_routes(sales.routes)
            async with TestClient(TestServer(app)) as client:
                response = await client.get(PREVIEW)
                html = await response.text()
                assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
                assert html.index("Тест Б") < html.index("Тест А")
                assert "150 ₽" in html and "93,8%" in html
                assert all(x not in html for x in ("Офис", "Закрытый тест", "1 000", "example.org"))
                assert not await pool.fetchval("SELECT count(*) FROM sales_daily_report_dispatch")

            sent = []

            def transport(config, msg, recipient):
                sent.append((recipient, str(msg["To"])))
                return ("unknown", "mock") if recipient == "two@example.org" else ("sent", None)

            assert await email.dispatch(pool, now.replace(hour=9), ("fake",), transport) is False
            results = await asyncio.gather(*(email.dispatch(pool, now, ("fake",), transport) for _ in range(2)))
            assert sorted(results) == [False, True]
            assert await email.dispatch(pool, now, ("fake",), transport) is False
            assert sorted(sent) == [("one@example.org", "one@example.org"), ("two@example.org", "two@example.org")]
            row = await pool.fetchrow("SELECT status,accepted_count,recipient_count FROM sales_daily_report_dispatch")
            assert tuple(row) == ("unconfirmed", 1, 2)
        finally:
            await pool.close()
            await admin.execute(f'DROP SCHEMA "{schema}" CASCADE')
            await admin.close()
    asyncio.run(scenario())
