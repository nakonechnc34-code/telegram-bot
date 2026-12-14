"""Mobile Wokker uses the same account and one scoped cookie, never a client role."""
import asyncio
import json
import re
from html import unescape
import secrets

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_pilot as pilot, portal_session as portal
from routes.portal_original import retire_pilot_documents
from utils.security import hash_password


def test_mobile_app_single_session_and_admin_denial(monkeypatch):
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED", "0")
    user = {"user_id": 41, "login": "emp01", "full_name": "Проверка",
            "is_super_admin": True, "position": "Администратор",
            "password_hash": hash_password("test password")}
    rows = {}
    monkeypatch.setattr(portal, "_check_rate_limit", lambda _: True)
    monkeypatch.setattr(portal, "_reset_rate_limit", lambda _: None)
    monkeypatch.setattr(portal, "_sync_get_user_by_login", lambda login: user if login == "emp01" else None)
    monkeypatch.setattr(portal, "_sync_get_user", lambda uid: user if uid == 41 else None)
    monkeypatch.setattr(portal, "_sync_get_session_user", rows.get)
    monkeypatch.setattr(portal, "_sync_delete_session", lambda key: rows.pop(key, None))

    def rotate(uid, expected_hash, old_key, secret, *, mobile=False):
        assert expected_hash == user["password_hash"]
        token = ("m." if mobile else "") + secrets.token_urlsafe(32)
        rows[portal._session_db_key(token, secret)] = uid
        rows.pop(old_key, None)
        return token

    monkeypatch.setattr(portal, "_sync_rotate_portal_session", rotate)

    def headers(cookie=""):
        return {"Host": portal.PORTAL_HOST, "Origin": portal.PORTAL_ORIGIN,
                "Cookie": f"{portal.PORTAL_COOKIE_NAME}={cookie}"}

    async def bootstrap(client, token):
        reply = await client.get("/mobile", headers=headers(token))
        assert reply.status == 200 and reply.headers["Cache-Control"] == "no-store"
        assert reply.headers["Vary"] == "Cookie"
        source = await reply.text()
        raw = re.search(r'<meta name="wokker-mobile-boot" content="([^"]*)">', source).group(1)
        assert "test password" not in source and "Проверка" not in source
        assert "MEDBOOK-ONLY-FIXTURE" not in source and "2026-03-19" not in source
        if token:
            assert token not in source
        return json.loads(unescape(raw)) if raw else "fallback"

    async def scenario():
        app = web.Application(middlewares=[retire_pilot_documents])
        assert pilot.register_portal_pilot(app)

        async def desktop_marker(_):
            return web.Response(text="desktop")

        app.router.add_get("/", desktop_marker)
        app.router.add_get("/admin", desktop_marker)
        app.router.add_post("/api/admin/me", desktop_marker)
        async with TestClient(TestServer(app)) as client:
            response = await client.get("/mobile", headers=headers())
            assert response.status == 200 and '<link rel="manifest"' in await response.text()
            assert "worker-src 'self'" in response.headers["Content-Security-Policy"]
            assert response.headers["Cache-Control"] == "no-store"
            assert (await client.get("/mobile", headers={"Host": "invalid.example"})).status == 404
            assert (await client.get("/api/portal/mobile/workspace", headers=headers())).status == 401
            assert await bootstrap(client, "") is None
            credentials = {"login": "emp01", "password": "test password"}
            response = await client.post("/api/portal/mobile/login",
                                         headers={**headers(), "Origin": "https://invalid.example"}, json=credentials)
            assert response.status == 403
            response = await client.post("/api/portal/mobile/login", headers=headers(),
                                         json={"login": "emp01", "password": "wrong synthetic password"})
            assert response.status == 401
            assert portal.PORTAL_COOKIE_NAME not in response.cookies
            assert await bootstrap(client, "") is None
            response = await client.post("/api/portal/mobile/login", headers=headers(), json=credentials)
            assert response.status == 200
            mobile = response.cookies[portal.PORTAL_COOKIE_NAME]
            assert mobile["httponly"] and mobile["secure"] and mobile.value.startswith("m.")
            assert (await client.get("/api/portal/session", headers=headers(mobile.value))).status == 200
            assert (await client.get("/api/portal/session", headers=headers(mobile.value[2:]))).status == 401
            response = await client.get("/api/portal/mobile/workspace", headers=headers(mobile.value))
            grants = (await response.json())["connected_modules"]
            assert grants["sales"] == "/sales" and "admin" not in grants
            fast = await bootstrap(client, mobile.value)
            assert fast["connected_modules"] == grants
            assert fast["workdesk_role"] == "owner"
            assert set(fast) <= {"connected_modules", "workdesk_role", "kitchen_schedule_preview", "control_mobile"}
            assert fast["kitchen_schedule_preview"] is False
            def unavailable(key):
                raise OSError("test store unavailable")
            with monkeypatch.context() as simulated:
                simulated.setattr(portal, "_sync_get_session_user", unavailable)
                assert await bootstrap(client, mobile.value) == "fallback"
            assert (await client.get("/admin", headers=headers(mobile.value))).status == 403
            assert (await client.post("/api/admin/me", headers=headers(mobile.value))).status == 403
            redirect = await client.get("/", headers=headers(mobile.value), allow_redirects=False)
            assert redirect.status == 303 and redirect.headers["Location"] == "/mobile"
            user.update(is_super_admin=False, position="Повар горячего цеха")
            response = await client.get("/api/portal/mobile/workspace", headers=headers(mobile.value))
            assert "sales" not in (await response.json())["connected_modules"]
            changed = await bootstrap(client, mobile.value)
            assert "sales" not in changed["connected_modules"] and changed["kitchen_schedule_preview"] is True
            user.update(is_super_admin=False, position="Специалист по стандартам",
                        permissions={"mobile_medbooks_network": True},
                        medbook={"doctors":{"MEDBOOK-ONLY-FIXTURE":"2026-03-19"}})
            assert "medbooks" not in (await bootstrap(client, mobile.value))["connected_modules"]
            monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED", "1")
            fast = await bootstrap(client, mobile.value)
            assert fast["connected_modules"]["medbooks"] == "/mobile/medbooks"
            assert set(fast) <= {"connected_modules", "workdesk_role", "kitchen_schedule_preview", "control_mobile"}
            response = await client.get("/api/portal/mobile/workspace", headers=headers(mobile.value))
            assert fast["connected_modules"] == (await response.json())["connected_modules"]
            user["permissions"] = {}
            assert "medbooks" not in (await bootstrap(client, mobile.value))["connected_modules"]
            monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED", "0")
            user.update(is_super_admin=True, position="Администратор")
            response = await client.post("/api/portal/login", headers=headers(mobile.value), json=credentials)
            renewed = response.cookies[portal.PORTAL_COOKIE_NAME].value
            assert renewed.startswith("m.")
            assert (await client.post("/api/portal/logout", headers=headers(renewed))).status == 200
            assert (await client.get("/api/portal/mobile/workspace", headers=headers(renewed))).status == 401
            assert await bootstrap(client, renewed) is None
            response = await client.post("/api/portal/login", headers=headers(), json=credentials)
            desktop = response.cookies[portal.PORTAL_COOKIE_NAME].value
            assert not desktop.startswith("m.")
            assert (await client.get("/admin", headers=headers(desktop))).status == 200
            assert (await client.get("/api/portal/mobile/workspace", headers=headers(desktop))).status == 401
            assert await bootstrap(client, desktop) is None

    asyncio.run(scenario())
