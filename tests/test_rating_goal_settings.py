import asyncio
from contextlib import asynccontextmanager
from datetime import date
import hashlib

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import sales, sales_rating_goals as goals

URL = "/api/sales/settings/rating-goals"
VALID = {"starters": 30, "extras": 24, "topping": 18, "lemonades": None}


@pytest.mark.parametrize("bad", [True, -1, 0, "24", 2.5, 100001])
def test_bad_values(bad):
    today = date(2026, 12, 5)
    payload = {"goals": dict(VALID, extras=bad), "day": today.isoformat(), "revision": 0}
    with pytest.raises(ValueError):
        goals._parse(payload, today)


def test_no_backdating_or_unknown_fields():
    today = date(2026, 12, 5)
    with pytest.raises(ValueError):
        goals._parse({"goals": VALID, "day": "2026-12-04", "revision": 0}, today)
    with pytest.raises(ValueError):
        goals._parse({"goals": dict(VALID, admin=True), "day": today.isoformat(), "revision": 0}, today)


def test_sales_session_and_settings_http(monkeypatch):
    tokens = {x: x * 40 for x in "ast"}
    role_by_hash = {hashlib.sha256(tokens[k].encode()).hexdigest(): u for k, u in (
        ("a", {"user_id": 1, "is_super_admin": True}),
        ("s", {"user_id": 2, "is_admin": True, "permissions": {"sales_access": True}}),
        ("t", {"user_id": 3, "is_admin": True, "permissions": {"sales_access": False}}),
    )}
    saved = {}
    class Pool:
        @asynccontextmanager
        async def acquire(self):
            yield self
        async def fetchrow(self, sql, *args):
            if "FROM sales_sessions" in sql:
                return role_by_hash.get(args[0])
            if "INSERT INTO sales_rating_goal_versions" in sql:
                today, a, b, c, d, who, rev = args
                if rev != saved.get("revision", 0):
                    return None
                assert who == 1
                saved.update(effective_from=today, starters=a, extras=b, topping=c, lemonades=d, revision=rev + 1)
            else:
                assert sql == goals._READ
            return dict(saved) if saved else None
    monkeypatch.setattr(sales.db, "get_pool", lambda _app: Pool())

    async def scenario():
        app = web.Application()
        app.router.add_routes(sales.routes)
        async with TestClient(TestServer(app)) as client:
            def h(who):
                return {"Authorization": f"Bearer {tokens[who]}"}
            for h0 in ({}, h("s"), h("t")):
                assert (await client.get(URL, headers=h0)).status == 403
                assert (await client.put(URL, headers=h0, json={})).status == 403
            before = await client.get(URL, headers=h("a"))
            assert before.status == 200 and before.headers["Cache-Control"] == "no-store"
            initial = await before.json()
            data = {"goals": VALID, "day": initial["day"], "revision": initial["revision"]}
            assert initial["revision"] == 0 and all(n is None for n in initial["goals"].values())
            first = await client.put(URL, headers=h("a"), json=data)
            assert first.status == 200 and (await first.json())["goals"] == VALID
            assert (await client.put(URL, headers=h("a"), json=data)).status == 409
            data["revision"] = 1
            second = await client.put(URL, headers=h("a"), json=data)
            assert second.status == 200 and (await second.json())["revision"] == 2
            role_by_hash.clear()
            assert (await client.get(URL, headers=h("a"))).status == 403
    asyncio.run(scenario())


def test_goals_persist_on_postgresql(monkeypatch):
    """Run the exact Sales auth and settings handlers against isolated PostgreSQL."""
    import os
    from datetime import datetime, timedelta
    from pathlib import Path
    from uuid import uuid4
    from zoneinfo import ZoneInfo
    import asyncpg

    dsn = os.environ.get("SALES_TEST_DSN")
    if not dsn:
        pytest.skip("SALES_TEST_DSN not configured")

    async def scenario():
        conn = await asyncpg.connect(dsn)
        schema = "sales_goals_ci_" + uuid4().hex
        class Pool:
            @asynccontextmanager
            async def acquire(self):
                yield conn
        monkeypatch.setattr(sales.db, "get_pool", lambda _app: Pool())
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE users (
                    user_id bigint PRIMARY KEY, is_super_admin boolean, is_admin boolean,
                    is_fired boolean, permissions jsonb
                );
                CREATE TABLE sales_sessions (
                    token_hash text PRIMARY KEY, user_id bigint NOT NULL, expires_at timestamptz NOT NULL
                );
                INSERT INTO users VALUES
                    (1,true,true,false,'{}'), (2,false,true,false,'{"sales_access":true}'),
                    (3,false,true,false,'{"sales_access":false}');
            """)
            headers = {}
            for user_id in (1, 2, 3):
                token = uuid4().hex
                await conn.execute(
                    "INSERT INTO sales_sessions VALUES ($1, $2, now() + interval '1 hour')",
                    hashlib.sha256(token.encode()).hexdigest(), user_id
                )
                headers[user_id] = {"Authorization": f"Bearer {token}"}
            app = web.Application()
            app.router.add_routes(sales.routes)
            async with TestClient(TestServer(app)) as client:
                assert (await client.get(URL, headers=headers[1])).status == 503
                migration = Path("database/044_sales_rating_goals.sql").read_text(encoding="utf-8")
                await conn.execute(migration)
                await conn.execute(migration)
                for h in ({}, headers[2], headers[3]):
                    assert (await client.get(URL, headers=h)).status == 403
                    assert (await client.put(URL, headers=h, json={})).status == 403
                yesterday = datetime.now(ZoneInfo("Europe/Moscow")).date() - timedelta(days=1)
                await conn.execute("""
                    INSERT INTO sales_rating_goal_versions (effective_from, starters, updated_by)
                    VALUES ($1, 22, 1)
                """, yesterday)
                first = await client.get(URL, headers=headers[1])
                assert first.status == 200 and first.headers["Cache-Control"] == "no-store"
                baseline = await first.json()
                assert baseline["goals"]["starters"] == 22 and baseline["revision"] == 0
                body = {"day": baseline["day"], "revision": 0, "goals": VALID}
                put = await client.put(URL, headers=headers[1], json=body)
                assert put.status == 200 and (await put.json())["revision"] == 1
                assert (await client.put(URL, headers=headers[1], json=body)).status == 409
                body = dict(body, revision=1, goals=dict(VALID, extras=28))
                changed = await client.put(URL, headers=headers[1], json=body)
                assert changed.status == 200 and (await changed.json())["revision"] == 2
                again = await client.get(URL, headers=headers[1])
                assert (await again.json())["goals"] == body["goals"]
                assert await conn.fetchval(
                    "SELECT starters FROM sales_rating_goal_versions WHERE effective_from = $1", yesterday
                ) == 22
                assert await conn.fetchval("SELECT count(*) FROM sales_rating_goal_versions") == 2
                await conn.execute("UPDATE users SET is_fired=true WHERE user_id=1")
                assert (await client.get(URL, headers=headers[1])).status == 403
        finally:
            await conn.execute("RESET search_path")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()
    asyncio.run(scenario())
