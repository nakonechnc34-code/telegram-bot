import asyncio
import hashlib
import os
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import asyncpg
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import sales, sales_rating_products as picker

ROOT = "/api/sales/settings/rating-products"
A = "48240115-c33d-4c33-9abf-e5ca6787b346"
B = "d1f6b173-5a3b-4d3e-bfe9-a588fcdd2865"


def test_catalogue_paginates_with_one_token_and_no_sales_reports(monkeypatch):
    def item(uid):
        return {"productId": uid, "name": "Позиция", "type": "MODIFIER"}
    monkeypatch.setattr(picker, "PAGE", 1)
    monkeypatch.setattr(picker.access, "credentials", lambda **_: {"fixture": True})
    monkeypatch.setattr(picker.access, "manual_session", lambda: nullcontext("opener"))
    monkeypatch.setattr(picker.access, "report_token", lambda _: "token")
    def respond(i, total=2):
        return {"items": [item(i)], "offset": int(i == B), "totalCount": total}
    req = Mock(side_effect=[{}, respond(A), respond(B)])
    monkeypatch.setattr(picker.access, "iiko_request", req)
    assert list(picker._download()) == [A, B]
    assert req.call_args_list[0].args[1] == 0
    assert [c.args[2]["offset"] for c in req.call_args_list[1:]] == [0, 1]
    assert all(c.args[3] == "token" for c in req.call_args_list[1:])
    req.side_effect = [{}, respond(A), {"items": [item(A)], "offset": 1, "totalCount": 2}]
    with pytest.raises(ValueError):
        picker._download()
    req.side_effect = [{}, respond(A), respond(B, total=3)]
    with pytest.raises(ValueError):
        picker._download()


@pytest.mark.parametrize("body", [
    {"revision": True, "product_ids": []},
    {"revision": 0, "product_ids": [A, A]},
    {"revision": 0, "product_ids": ["not-a-uuid"]},
    {"revision": 0, "product_ids": [None]},
    {"revision": 0, "product_ids": [A] * 301},
])
def test_bad_selection_rejected(body):
    with pytest.raises(ValueError):
        picker._parse(body)


def test_catalogue_requires_sales_superadmin_and_reuses_snapshot(monkeypatch):
    monkeypatch.setattr(sales, "_sales_user", AsyncMock(side_effect=[
        None, {"is_super_admin": False}, {"is_super_admin": True}, {"is_super_admin": True},
    ]))
    read = Mock(return_value={A: {"name": "Моти", "code": "12", "id": A, "kind": "DISH"}})
    monkeypatch.setattr(picker, "_download", read)

    async def scenario():
        app = web.Application()
        picker.init_catalogue(app)
        app.add_routes(sales.routes)
        async with TestClient(TestServer(app)) as client:
            for _ in range(2):
                assert (await client.get(ROOT + "/catalogue")).status == 403
            read.assert_not_called()
            for _ in range(2):
                r = await client.get(ROOT + "/catalogue")
                assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
                assert (await r.json())["items"][0]["id"] == A
            read.assert_called_once()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv("SALES_TEST_DSN"), reason="requires PostgreSQL")
def test_selections_save_independently_and_goals_are_unchanged(monkeypatch):
    async def scenario():
        conn = await asyncpg.connect(os.environ["SALES_TEST_DSN"])
        schema = "rating_products_" + uuid4().hex

        class Pool:
            @asynccontextmanager
            async def acquire(self):
                yield conn

        monkeypatch.setattr(sales.db, "get_pool", lambda _app: Pool())
        monkeypatch.setattr(picker, "_download", lambda: {
            uid: {"id": uid, "name": uid, "code": "", "kind": "MODIFIER"}
            for uid in (A, B)
        })
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"; SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE users (user_id bigint PRIMARY KEY, is_super_admin boolean, is_admin boolean,
                    is_fired boolean, permissions jsonb);
                CREATE TABLE sales_sessions (
                    token_hash text PRIMARY KEY, user_id bigint NOT NULL, expires_at timestamptz NOT NULL
                );
                INSERT INTO users VALUES (1,true,true,false,'{}'), (2,false,true,false,'{"sales_access":true}');
            """)
            for filename in ("044_sales_rating_goals.sql", "045_sales_rating_products.sql"):
                ddl = (Path("database") / filename).read_text(encoding="utf-8")
                await conn.execute(ddl)
                await conn.execute(ddl)
            await conn.execute("INSERT INTO sales_rating_goal_versions(effective_from,topping,updated_by) VALUES(CURRENT_DATE,20,1)")
            headers = {}
            for user in (1, 2):
                token = uuid4().hex
                await conn.execute("INSERT INTO sales_sessions VALUES($1,$2,NOW()+INTERVAL '1 hour')",
                                   hashlib.sha256(token.encode()).hexdigest(), user)
                headers[user] = {"Authorization": f"Bearer {token}"}
            app = web.Application()
            picker.init_catalogue(app)
            app.add_routes(sales.routes)
            async with TestClient(TestServer(app)) as client:
                t, e = ROOT + "/topping", ROOT + "/extras"
                h = headers[1]
                init = await client.get(t, headers=h)
                assert await init.json() == {"category": "topping", "revision": 0, "product_ids": []}
                assert (await client.put(t, headers=headers[2], json={"revision": 0, "product_ids": [A]})).status == 403
                assert (await client.put(t, headers=h, json={"revision": 0, "product_ids": [str(uuid4())]})).status == 409
                put = await client.put(t, headers=h, json={"revision": 0, "product_ids": [A, B]})
                assert put.status == 200 and (await put.json())["revision"] == 1
                assert (await client.put(t, headers=h, json={"revision": 0, "product_ids": []})).status == 409
                assert (await client.put(e, headers=h, json={"revision": 0, "product_ids": [B]})).status == 200
                assert (await client.put(t, headers=h, json={"revision": 1, "product_ids": [B]})).status == 200
                assert (await (await client.get(t, headers=h)).json())["product_ids"] == [B]
                assert await conn.fetchval("SELECT topping FROM sales_rating_goal_versions") == 20
                assert await conn.fetchval("SELECT count(*) FROM sales_rating_product_settings") == 2
                assert (await conn.fetchval("SELECT product_ids FROM sales_rating_product_settings WHERE category='extras'")) == [UUID(B)]
                await conn.execute("UPDATE users SET is_fired=true WHERE user_id=1")
                assert (await client.get(t, headers=h)).status == 403
        finally:
            await conn.execute("RESET search_path")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()
    asyncio.run(scenario())


def test_catalogue_loads_896_positions_with_smaller_and_short_pages(monkeypatch):
    seen = []
    items = [
        {"productId": str(UUID(int=i)), "name": f"Топпинг {i}", "code": str(i),
         "type": "MODIFIER", "parentGroupId": "00000000-0000-0000-0000-000000000000"}
        for i in range(1, 897)
    ]
    items[45].update(name="Соус\nострый", code=None, type=None)
    monkeypatch.setattr(picker.access, "credentials", lambda **_: {})
    monkeypatch.setattr(picker.access, "manual_session", lambda: nullcontext("opener"))
    monkeypatch.setattr(picker.access, "report_token", lambda _: "token")

    def read(_opener, index, payload, token=None, **kw):
        if index == 0:
            return {}
        assert token == "token" and kw["timeout"] <= 15
        offset, limit = payload["offset"], payload["limit"]
        seen.append((offset, limit))
        if limit > 50:
            error = picker.access.ProbeError("fixture")
            error.reason = "response_too_large"
            raise error
        return {"items": items[offset:offset + min(limit, 40)], "offset": offset, "totalCount": len(items)}

    monkeypatch.setattr(picker.access, "iiko_request", read)
    data = picker._download()
    assert len(data) == 896 and seen[:3] == [(0, 100), (0, 50), (40, 50)]
    assert data[items[45]["productId"]]["name"] == "Соус острый"
    assert data[items[45]["productId"]]["kind"] == ""


@pytest.mark.parametrize("entries,total,reason", [
    ([], 2, "page_size"),
    ([{"productId": "secret-wrong-id", "name": "private name"}], 1, "product_identity"),
    ([{"productId": A, "isDeleted": True, "name": "private name"}], 1, "product_identity"),
])
def test_bad_pages_expose_only_fixed_diagnostics(entries, total, reason):
    with pytest.raises(picker.CatalogueFormatError) as caught:
        picker._picker_page({"offset": 0, "totalCount": total, "items": entries}, limit=100, offset=0)
    assert str(caught.value) == reason and caught.value.offset == 0


def test_catalogue_limit_is_not_retried_at_smaller_page(monkeypatch):
    monkeypatch.setattr(picker.access, "credentials", lambda **_: {})
    monkeypatch.setattr(picker.access, "manual_session", lambda: nullcontext("opener"))
    monkeypatch.setattr(picker.access, "report_token", lambda _: "token")
    req = Mock(side_effect=[{}, picker.access.ProbeHTTPError("private message", status=429)])
    monkeypatch.setattr(picker.access, "iiko_request", req)
    with pytest.raises(picker.access.ProbeHTTPError):
        picker._download()
    assert req.call_count == 2
