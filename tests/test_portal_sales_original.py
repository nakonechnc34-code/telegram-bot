"""Original web Sales uses the primary portal session only for explicit browser opt-in."""
import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_session, sales


def test_sales_screen_uses_separate_browser_context(monkeypatch):
    for key, value in {
        "WOKKER_PORTAL_PILOT": "1",
        "WOKKER_PORTAL_PRIMARY": "1",
        "WOKKER_PORTAL_SESSION_SECRET": "b9" * 32,
    }.items():
        monkeypatch.setenv(key, value)
    user = {"user_id": 41, "full_name": "Тестовый ТУ", "position": "Территориальный управляющий",
            "is_admin": True, "permissions": {"sales_access": True}}
    cookie = "Z" * 43
    digest = portal_session._session_db_key(cookie, portal_session._portal_secret())
    live_db = {digest: 41}
    monkeypatch.setattr(portal_session, "_sync_get_session_user", live_db.get)
    monkeypatch.setattr(portal_session, "_sync_get_user", lambda uid: user if uid == 41 else None)

    async def legacy(request):
        return user if request.headers.get("Authorization") == "Bearer legacy-fixture" else None

    monkeypatch.setattr(sales, "_sales_user", legacy)

    async def scenario():
        app = web.Application()
        app.add_routes(sales.routes)
        async with TestClient(TestServer(app)) as client:
            owner = {"Host": portal_session.PORTAL_HOST, "Origin": portal_session.PORTAL_ORIGIN}
            portal = {**owner, "X-Wokker-Portal": "sales",
                      "Cookie": f"{portal_session.PORTAL_COOKIE_NAME}={cookie}"}
            async def me(headers):
                return await client.post("/api/sales/me", headers=headers, json={})

            response = await me(portal)
            assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
            body = await response.json()
            assert body.get("full_name") == user["full_name"] and "token" not in body
            assert (await me({**portal, "Origin": "https://other.invalid"})).status == 401
            assert (await me({**portal, "Sec-Fetch-Site": "same-site"})).status == 401
            assert (await me({**portal, "Host": "alias.invalid"})).status == 403
            assert (await me([*portal.items(), ("X-Wokker-Portal", "sales")])).status == 403
            assert (await me({**portal, "X-Wokker-Portal": "admin"})).status == 403
            assert (await me({**owner, "X-Wokker-Portal": "sales",
                              "Authorization": "Bearer legacy-fixture"})).status == 401
            assert (await me({**owner, "Cookie": portal["Cookie"]})).status == 403
            assert (await me({"Authorization": "Bearer legacy-fixture"})).status == 200
            user["permissions"] = {}
            assert (await me(portal)).status == 403
            user["permissions"] = {"sales_access": True}
            monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "0")
            assert (await me(portal)).status == 403
            assert (await me({"Authorization": "Bearer legacy-fixture"})).status == 200
            monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
            live_db.clear()
            assert (await me(portal)).status == 401

    asyncio.run(scenario())
