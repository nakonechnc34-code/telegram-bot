import asyncio
import hashlib
import json
import os
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import asyncpg
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import sales, sales_rating_board as board
from utils import iiko_rating_worker as worker

TODAY = date(2026, 12, 5)
BODY = {"category": "topping", "date_from": "2026-12-03", "date_to": "2026-12-04", "restaurant_keys": []}
A = {"key": "bel", "name": "Беляево", "iiko_name": "A", "iiko_code": "a"}
B = {"key": "t", "name": "Цветной", "iiko_name": "T", "iiko_code": "t"}
MAP = {"Карта": "Зал"}
GROUPS = {"topping": {"id"}}


def test_background_priority_and_settings_fingerprint():
    now = datetime(2026, 12, 5, 15, tzinfo=worker.CLOCK)
    v = worker.fingerprint(A, MAP, GROUPS)
    assert v != worker.fingerprint(A, {"Карта": "Киоск"}, GROUPS)
    assert v != worker.fingerprint(dict(A, iiko_code="new"), MAP, GROUPS)
    assert worker.pick([(A, v)], {}, now) == (A, TODAY, v)
    today = (A["key"], TODAY)
    assert worker.pick([(A, v)], {today: {"fingerprint": v, "checked_at": now}}, now) == (
        A, TODAY - timedelta(days=1), v)
    assert worker.quantities({"topping": {"outcome": "ambiguous_payments"},
        "extras": {"outcome": "no_cash_receipts"}, "lemonades": {"outcome": "no_product_rows"},
        "starters": {"outcome": "no_selected_products"}}) == {
            "topping": None, "extras": 0, "lemonades": None, "starters": 0,
        }


def test_live_rating_not_queued_behind_any_yesterday_backlog():
    now = datetime(2026, 12, 5, 15, tzinfo=worker.CLOCK)
    cards = [(card, worker.fingerprint(card, MAP, GROUPS)) for card in (A, B)]
    a, b = [v for _, v in cards]
    today_a, today_b = (A["key"], TODAY), (B["key"], TODAY)
    snapshots = {today_a: {"fingerprint": a, "checked_at": now}}
    assert worker.pick(cards, snapshots, now) == (B, TODAY, b)
    snapshots[today_b] = {"fingerprint": b, "checked_at": now-worker.REFRESH_TODAY}
    assert worker.pick(cards, snapshots, now) == (B, TODAY, b)
    snapshots[today_b]["checked_at"] = now
    assert worker.pick(cards, snapshots, now) == (A, TODAY-timedelta(days=1), a)


def test_rating_logs_use_category_and_fixed_outcome_without_sales_details():
    results = {
        "topping": {"outcome": "ambiguous_payments", "payment_label": "Private"},
        "extras": {"outcome": "preview", "quantity": 891},
        "lemonades": {"outcome": "custom unexpected private text"},
        "wrong category": {"outcome": "invalid_rows"},
    }
    assert worker.outcome_summary(results) == "extras=preview,lemonades=unknown,topping=ambiguous_payments"


def test_missing_day_and_old_settings_are_not_zero():
    days = [TODAY - timedelta(days=2), TODAY - timedelta(days=1)]
    def fact(key, day, version, n):
        return {"restaurant_key": key, "sale_date": day, "fingerprint": version,
                "quantities": {"topping": n}}
    records = [fact("bel", days[0], "current", 19), fact("bel", days[1], "current", 0),
               fact("t", days[0], "current", 20), fact("t", days[1], "old", 50)]
    assert board.summarize({"bel": "Беляево", "t": "Цветной"}, records,
                           {"bel": "current", "t": "current"}, "topping", days) == [
        {"key": "bel", "name": "Беляево", "quantity": 19},
        {"key": "t", "name": "Цветной", "quantity": None},
    ]


@pytest.mark.parametrize("changes", [
    {"date_from": "2026-10-01"}, {"date_to": "2026-12-06"},
    {"restaurant_keys": ["t", "t"]}, {"category": "unknown"}, {"restaurant_keys": [True]},
])
def test_wrong_requests_rejected(changes):
    with pytest.raises(ValueError):
        board.parse(dict(BODY, **changes), TODAY)


@pytest.mark.skipif(not os.getenv("SALES_TEST_DSN"), reason="requires PostgreSQL")
def test_board_reads_saved_quantities_and_versioned_goal_with_sales_scope(monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 5, 15, tzinfo=tz)

    async def scenario():
        conn = await asyncpg.connect(os.environ["SALES_TEST_DSN"])
        schema = "rating_board_" + uuid4().hex

        class Pool:
            @asynccontextmanager
            async def acquire(self):
                yield conn

        monkeypatch.setattr(board, "datetime", FixedClock)
        monkeypatch.setattr(board.db, "get_pool", lambda _app: Pool())
        monkeypatch.setattr(sales, "_allowed_rests", AsyncMock(return_value=["bel", "office", "closed"]))
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"; SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE users (user_id bigint PRIMARY KEY, is_super_admin boolean, is_admin boolean,
                    is_fired boolean, permissions jsonb);
                CREATE TABLE sales_sessions (
                    token_hash text PRIMARY KEY, user_id bigint NOT NULL, expires_at timestamptz NOT NULL
                );
                CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL, force_status text);
                CREATE TABLE restaurant_integrations (restaurant_key text PRIMARY KEY, iiko_name text, iiko_code text);
                CREATE TABLE sales_order_type_settings (id int PRIMARY KEY, mapping jsonb);
                CREATE TABLE sales_iiko_schedule (state text, next_attempt timestamptz);
                INSERT INTO users VALUES (1,false,true,false,'{"sales_access":true}'), (2,false,true,false,'{}');
                INSERT INTO restaurants VALUES ('bel','Беляево','open'),('t','Цветной','open'),
                    ('office','Офис','open'),('closed','Закрытый','closed');
                INSERT INTO restaurant_integrations VALUES ('bel','A','a'),('t','T','t');
                INSERT INTO sales_order_type_settings VALUES (1, '{"Карта":"Зал"}');
            """)
            for filename in ("044_sales_rating_goals.sql", "045_sales_rating_products.sql", "046_sales_rating_facts.sql"):
                ddl = (Path("database") / filename).read_text(encoding="utf-8")
                await conn.execute(ddl)
                await conn.execute(ddl)
            p = uuid4()
            await conn.execute("INSERT INTO sales_rating_product_settings(category,product_ids,updated_by) VALUES ('topping',$1,1)", [p])
            await conn.execute("""
                INSERT INTO sales_rating_goal_versions(effective_from,topping,updated_by)
                VALUES ('2026-12-03',20,1),('2026-12-04',25,1)
            """)
            for card, n in ((A, 10), (B, 100)):
                version = worker.fingerprint(card, MAP, {"topping": {str(p)}})
                for day in (date(2026,12,3),date(2026,12,4)):
                    await conn.execute("""
                        INSERT INTO sales_rating_daily_facts VALUES($1,$2,$3,$4,now())
                    """, card["key"], day, version, json.dumps({"topping": n}))
            headers = {}
            for user in (1, 2):
                token = uuid4().hex
                await conn.execute("INSERT INTO sales_sessions VALUES($1,$2,NOW()+INTERVAL '1 hour')",
                                   hashlib.sha256(token.encode()).hexdigest(), user)
                headers[user] = {"Authorization": f"Bearer {token}"}
            app = web.Application()
            app.add_routes(sales.routes)
            async with TestClient(TestServer(app)) as client:
                url = "/api/sales/rating"
                assert (await client.post(url, json=BODY)).status == 403
                assert (await client.post(url, headers=headers[2], json=BODY)).status == 403
                for hidden in ("t", "office", "closed"):
                    assert (await client.post(url, headers=headers[1], json=dict(BODY, restaurant_keys=[hidden]))).status == 403
                response = await client.post(url, headers=headers[1], json=BODY)
                assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
                assert await response.json() == {"success":True,"category":"topping","period_goal":45,
                   "configured":True,"rows":[{"key":"bel","name":"Беляево","quantity":20}]}
                check = Mock(return_value={"topping":{"outcome":"preview","quantity":7}})
                monkeypatch.setattr(worker.iiko_rating_cash_check, "check_categories", check)
                now=FixedClock.now(worker.CLOCK)
                await conn.execute("INSERT INTO sales_iiko_schedule VALUES('rate_limited',NOW()+interval '1 hour')")
                await worker.run_once(Pool(), now)
                check.assert_not_called()
                await conn.execute("DELETE FROM sales_iiko_schedule")
                await worker.run_once(Pool(), now)
                check.assert_called_once_with("A","a",TODAY,{"topping":{str(p)}},MAP)
                live = await client.post(url, headers=headers[1], json=dict(BODY,date_from=str(TODAY),date_to=str(TODAY)))
                assert (await live.json())["rows"][0]["quantity"] == 7
                await worker.run_once(Pool(), now)
                check.assert_called_once()
                await conn.execute("UPDATE sales_order_type_settings SET mapping = '{\"Карта\":\"Киоск\"}'")
                response = await client.post(url, headers=headers[1], json=BODY)
                assert (await response.json())["rows"][0]["quantity"] is None
        finally:
            await conn.execute("RESET search_path")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()
    asyncio.run(scenario())
