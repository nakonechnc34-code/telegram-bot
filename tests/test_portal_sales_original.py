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


def test_home_sales_preview_uses_only_mobile_portal_sales_grants(monkeypatch, tmp_path):
    from routes import portal_sales

    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    user = {"user_id": 41, "is_admin": True, "position": "Территориальный управляющий",
            "permissions": {"sales_access": True}}
    cookie = "m." + "a" * 43
    desktop = "a" * 43
    live = {portal_session._session_db_key(s, portal_session._portal_secret()): 41 for s in (cookie, desktop)}
    monkeypatch.setattr(portal_session, "_sync_get_session_user", live.get)
    monkeypatch.setattr(portal_session, "_sync_get_user", lambda uid: user if uid == 41 else None)

    calls = []

    async def report(request, body, *, portal_user, home_preview):
        calls.append((body, portal_user["user_id"], home_preview))
        return web.json_response({"has_data": True})

    monkeypatch.setattr(portal_sales, "sales_dashboard_data", report)
    endpoint = "/api/portal/sales/home-preview"

    async def scenario():
        app = web.Application()
        portal_sales.register_sales(app, tmp_path)
        async with TestClient(TestServer(app)) as client:
            base = {"Host": portal_session.PORTAL_HOST, "Origin": portal_session.PORTAL_ORIGIN}
            def headers(token):
                return {**base, "Cookie": f"{portal_session.PORTAL_COOKIE_NAME}={token}"}
            assert (await client.post(endpoint, headers=base, json={})).status == 401
            assert (await client.post(endpoint, headers=headers(desktop), json={})).status == 401
            assert (await client.get(endpoint, headers=headers(cookie))).status == 405
            assert (await client.post(endpoint, headers={**headers(cookie), "Origin": "https://other.invalid"}, json={})).status == 401
            assert (await client.post(endpoint, headers=headers(cookie), json={"key": "other"})).status == 400
            assert not calls
            result = await client.post(endpoint, headers=headers(cookie), json={})
            assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
            assert calls == [({"period": "1d", "mobile_summary": True}, 41, True)]
            user["permissions"] = {}
            assert (await client.post(endpoint, headers=headers(cookie), json={})).status == 403
            live.clear()
            assert (await client.post(endpoint, headers=headers(cookie), json={})).status == 401
            assert len(calls) == 1

    asyncio.run(scenario())
