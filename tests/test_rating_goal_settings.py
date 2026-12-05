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
