"""Проверки настроек адресатов Sales без обращения к почтовому серверу."""

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import sales
from routes.sales_daily_report import _parse_recipients

URL = "/api/sales/settings/daily-report"
MIGRATION = Path(__file__).resolve().parents[1] / "database/038_sales_daily_report_settings.sql"
DSN = os.getenv("SALES_TEST_DSN")


@pytest.mark.parametrize("value", ["", True, {}, "test@example.org", [None], ["x@example.org"] * 21,
                                  ["\r\nx@example.org"], ["x@example.org\nBcc: other@example.org"],
                                  ["person <x@example.org>"], ["a@localhost"], ["a@bad_.org"],
                                  ["a..b@example.org"], ["a@пример.рф"], ["x@y@example.org"]])
def test_invalid_or_non_bare_address_is_rejected(value):
    with pytest.raises(ValueError):
        _parse_recipients(value)


def test_recipients_are_ordered_and_deduplicated_without_modifying_local_part():
    assert _parse_recipients([" Report+Morning@EXAMPLE.org ", "x@example.net", "Report+Morning@example.org"]) == [
        "Report+Morning@example.org", "x@example.net",
    ]
    assert _parse_recipients([]) == []


def test_non_superadmin_cannot_access_settings(monkeypatch):
    async def get_sales_user(request):
        return {"is_super_admin": False} if "Authorization" in request.headers else None

    monkeypatch.setattr(sales, "_sales_user", get_sales_user)
    def no_pool(app):
        pytest.fail("Запрещённый запрос дошёл до настроек в БД")
    monkeypatch.setattr(sales.db, "get_pool", no_pool)

    async def scenario():
        app = web.Application()
        app.router.add_routes(sales.routes)
        async with TestClient(TestServer(app)) as client:
            for headers in ({}, {"Authorization": "Bearer scoped-test"}):
                assert (await client.get(URL, headers=headers)).status == 403
                assert (await client.put(URL, json={"recipients": []}, headers=headers)).status == 403
    asyncio.run(scenario())


@pytest.mark.skipif(not DSN, reason="SALES_TEST_DSN not configured")
def test_authenticated_settings_api_persists_without_sending_or_enabling(monkeypatch):
    async def get_sales_user(request):
        return {"is_super_admin": True}

    monkeypatch.setattr(sales, "_sales_user", get_sales_user)

    async def scenario():
        conn = await asyncpg.connect(DSN)
        schema = "sales_email_ci_" + uuid4().hex
        class Pool:
            @asynccontextmanager
            async def acquire(self):
                yield conn
        monkeypatch.setattr(sales.db, "get_pool", lambda app: Pool())
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            app = web.Application()
            app.router.add_routes(sales.routes)
            async with TestClient(TestServer(app)) as client:
                before_migration = await client.get(URL)
                assert before_migration.status == 503
                migration = MIGRATION.read_text(encoding="utf-8")
                await conn.execute(migration)
                await conn.execute(migration)
                response = await client.get(URL)
                assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
                assert await response.json() == {"ok": True, "recipients": [], "delivery_enabled": False,
                                                    "schedule": "10:00", "timezone": "Europe/Moscow"}
                recipients = ["sales@example.org", "reports@example.net"]
                valid = await client.put(URL, json={"recipients": recipients})
                assert valid.status == 200
                assert (await valid.json())["delivery_enabled"] is False
                assert (await (await client.get(URL)).json())["recipients"] == recipients
                assert await conn.fetchval("SELECT recipients FROM sales_daily_report_settings") == recipients
                assert (await client.put(URL, json={"recipients": [], "delivery_enabled": True})).status == 400
                assert (await client.put(URL, json={"recipients": ["public@example.org", "malformed"]})).status == 400
                assert (await client.put(URL, data="{}", headers={"Content-Type":"text/plain"})).status == 415
                assert (await client.put(URL, data=b" " * 8200, headers={"Content-Type":"application/json"})).status == 413
                async def chunks():
                    for _ in range(3):
                        yield b" " * 4096
                assert (await client.put(URL, data=chunks(), headers={"Content-Type":"application/json"})).status == 413
                assert await conn.fetchval("SELECT recipients FROM sales_daily_report_settings") == recipients
                touched_at = await conn.fetchval("SELECT updated_at FROM sales_daily_report_settings")
                assert (await client.put(URL, json={"recipients": recipients})).status == 200
                assert await conn.fetchval("SELECT updated_at FROM sales_daily_report_settings") == touched_at
                assert (await client.put(URL, json={"recipients": []})).status == 200
                assert await conn.fetchval("SELECT recipients FROM sales_daily_report_settings") == []
        finally:
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()

    asyncio.run(scenario())
