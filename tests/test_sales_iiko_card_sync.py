import asyncio
import json
import os
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

from routes import sales
from utils import iiko_sales as iiko, iiko_sales_worker as worker

DAY = date(2026, 12, 2)
CARD = iiko.Pilot("a", "Organization.Code", "К", "HourOpen", "PayTypes",
                  "DishDiscountSumInt", "CheckMetric", "DiscountMetric", "Точка", True)
ROW = {iiko.DAY_FIELD: DAY.isoformat(), "Organization": "Точка", "Organization.Code": "К",
       "HourOpen": 13, "PayTypes": "Карта", "DishDiscountSumInt": 12.35, "CheckMetric": 2, "DiscountMetric": 1.15}


def test_resolve_from_live_columns_and_check_scope(monkeypatch):
    labels = {"HourOpen": "Час открытия", "PayTypes": "Тип оплаты",
              "CheckMetric": "Количество чеков", "DiscountMetric": "Сумма скидки"}
    columns = [
        {"name": name, "displayName": labels.get(name, ""), "canGroup": name in CARD.groups,
         "canAggregate": name in CARD.aggregates, "canFilter": name in [iiko.DAY_FIELD, *CARD.identity]}
        for name in CARD.groups + CARD.aggregates
    ]
    report_calls = []

    def request(opener, method, body, token=None, *, timeout):
        if method == 0:
            return {"token": "synthetic-token"}
        if method == 4:
            return [{"children": [{"type": "DEPARTMENT", "name": "Точка", "code": "К"}]}]
        report_calls.append(body)
        return {"data": [ROW]}

    monkeypatch.setattr(iiko.access, "credentials", lambda **kwargs: {})
    monkeypatch.setattr(iiko.access, "report_token", lambda auth: auth["token"])
    monkeypatch.setattr(iiko.access, "iiko_request", request)
    monkeypatch.setattr(iiko.access, "sales_report_columns", lambda *args, **kwargs: columns)
    pilot, rows = iiko.fetch_card_reference("a", "Точка", "К", DAY, opener=object())
    assert pilot == CARD and rows == iiko.parse_report(CARD, DAY, {"data": [ROW]})
    assert report_calls[0]["filters"][-2:] == [
        {"name": "Organization", "filterType": "IncludeValues", "values": ["Точка"]},
        {"name": "Organization.Code", "filterType": "IncludeValues", "values": ["К"]},
    ]
    columns.append(dict(columns[-1], name="AnotherDiscount"))
    with pytest.raises(iiko.SyncError, match="однозначно"):
        iiko.fetch_card_reference("a", "Точка", "К", DAY, opener=object())
    assert len(report_calls) == 1


def test_stored_profile_bound_to_identity_and_digest():
    raw = json.dumps(CARD.to_mapping())
    assert iiko.read_verified_card_mapping(raw, "a", "Точка", "К", CARD.digest) == CARD
    for args in [("b", "Точка", "К", CARD.digest), ("a", "Новое имя", "К", CARD.digest),
                 ("a", "Точка", "Л", CARD.digest), ("a", "Точка", "К", "x")]:
        assert iiko.read_verified_card_mapping(raw, *args) is None
    with pytest.raises(iiko.SyncError):
        iiko.sales_mappings({iiko.MAPPINGS_ENV: json.dumps([CARD.to_mapping()])})


@pytest.mark.skipif(not os.getenv("SALES_TEST_DSN"), reason="isolated PostgreSQL required")
def test_full_card_reconciliation_then_import_guards(monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 3, 10, tzinfo=tz)

    class Request(dict):
        app = None

        async def json(self):
            return {"day": DAY.isoformat(), "restaurant_key": "a", "by_card": True}

    class Pool:
        @asynccontextmanager
        async def acquire(self):
            yield conn

    async def scenario():
        nonlocal conn
        conn = await asyncpg.connect(os.environ["SALES_TEST_DSN"])
        schema = "sales_card_ci_" + uuid4().hex
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL, force_status text DEFAULT 'open');
                CREATE TABLE users (user_id bigint PRIMARY KEY);
                INSERT INTO restaurants(key,name) VALUES ('a','Точка');
            """)
            for file in ("002_create_sales_tables.sql", "036_sales_iiko_pilot.sql", "037_restaurant_integrations.sql",
                         "039_sales_iiko_card_profiles.sql"):
                sql = (Path(__file__).resolve().parents[1] / "database" / file).read_text()
                await conn.execute(sql)
                await conn.execute(sql)
            await conn.execute("""
                INSERT INTO restaurant_integrations(restaurant_key,iiko_name,iiko_code) VALUES ('a','Точка','К');
                INSERT INTO sales_imports(restaurant_key,filename,file_path,status) VALUES ('a','test.xlsx','','completed');
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES (1,'a','2026-12-02',2,12.35,'Карта','{"opening_hour":13,"check_count":2,"reported_discount":1.15}');
            """)
            fake_rows = iiko.parse_report(CARD, DAY, {"data": [ROW]})
            monkeypatch.setattr(sales.db, "get_pool", lambda app: Pool())
            monkeypatch.setattr(sales, "datetime", FixedClock)
            monkeypatch.setattr(sales, "_iiko_next_check", 0)
            monkeypatch.setattr(sales, "_iiko_check_running", False)
            monkeypatch.setattr(iiko, "fetch_card_reference", lambda *args: (CARD, fake_rows))
            assert await worker.card_mappings(Pool()) == ()
            response = await sales.sales_iiko_preview.__wrapped__(Request(user={"is_super_admin": False}))
            assert response.status == 403
            response = await sales.sales_iiko_preview.__wrapped__(Request(user={"is_super_admin": True}))
            assert response.status == 200 and json.loads(response.text)["matches"], response.text
            assert await worker.card_mappings(Pool()) == (CARD,)
            assert await conn.fetchval("SELECT count(*) FROM sales_records") == 1
            tomorrow = date(2026,12,3)
            def fetch_and_edit(p, day):
                asyncio.run_coroutine_threadsafe(conn.execute(
                    "UPDATE restaurant_integrations SET iiko_code='Л' WHERE restaurant_key='a'"), loop).result()
                return [dict(fake_rows[0], sale_date=tomorrow)]
            result = await worker.run_once(Pool(), CARD, tomorrow, save_records=sales._save_records,
                                          recalc_summary=sales._recalc_summary, fetch=fetch_and_edit)
            assert result == "not_verified"
            assert await worker.card_mappings(Pool()) == ()
            assert await conn.fetchval("SELECT count(*) FROM sales_records") == 1
            await conn.execute("UPDATE restaurant_integrations SET iiko_code='К' WHERE restaurant_key='a'")
            await conn.execute("UPDATE sales_iiko_schedule SET next_attempt=NOW()-INTERVAL '1 sec'")
            result = await worker.run_once(Pool(), CARD, tomorrow, save_records=sales._save_records,
                                          recalc_summary=sales._recalc_summary,
                                          fetch=lambda p,d: [dict(fake_rows[0], sale_date=tomorrow)])
            assert result == "imported"
            assert await conn.fetchval("SELECT count(*) FROM sales_records") == 2
            assert await worker.run_once(Pool(), CARD, tomorrow, save_records=sales._save_records,
                                         recalc_summary=sales._recalc_summary) == "not_due"
        finally:
            await conn.execute("SET search_path TO public")
            await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
            await conn.close()
    conn = None
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(scenario())
    finally:
        loop.close()
