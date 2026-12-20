"""One real portal login with scoped Control session and no staff session."""
import asyncio
import hashlib
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from app import handle_control_guest_workspace
from routes import control, portal_session as portal
from routes.portal_staff_mobile import register_mobile_content
from utils.security import hash_password


@pytest.mark.parametrize("entry", ("/api/portal/login", "/api/portal/mobile/login"))
def test_guest_from_main_login_can_only_use_own_control(entry, monkeypatch):
    guest = {
        "user_id": 41, "login": "gst01", "full_name": "Private Test Person",
        "password_hash": hash_password("test password"), "position": "Тайный гость",
        "is_fired": False, "permissions": {"control_access": True},
    }
    sessions = {}

    class Connection:
        def transaction(self):
            return self.acquire()

        @asynccontextmanager
        async def acquire(self):
            yield self

        async def execute(self, query, *args):
            if query.startswith("INSERT INTO control_sessions"):
                assert args[1] == guest["user_id"] and "'mobile'" in query
                sessions[args[0]] = "mobile"
            elif query.startswith("DELETE FROM control_sessions"):
                sessions.pop(args[0], None)
            else:
                raise AssertionError(query)

        async def fetch(self, query, *args):
            assert "SELECT key,name,address,hours,phone,org FROM restaurants" in query
            from utils.restaurant_directory import DIRECTORY_SQL
            assert query == DIRECTORY_SQL and not args
            return [{"key": "test", "name": "Тестовый ресторан", "address": "Москва, Тестовая 1",
                     "hours": "10:00–22:00", "phone": "+70000000000", "org": "123456",
                     "territory_manager_id": 41},
                    {"key": "other", "name": "Точка другой территории", "address": "Москва, Тестовая 2",
                     "hours": "11:00–22:00", "phone": None, "org": None,
                     "territory_manager_id": 99}]

        async def fetchrow(self, query, *args):
            if query.startswith("SELECT * FROM users"):
                assert args == (guest["user_id"],) and "FOR UPDATE" in query
                return dict(guest)
            assert "s.expires_at>NOW()" in query
            kind = sessions.get(args[0])
            if not kind or ("s.client_kind=" in query and kind != "mobile"):
                return None
            return dict(guest, control_client_kind=kind)

    conn = Connection()
    monkeypatch.setattr(control.db, "get_pool", lambda _app: conn)
    monkeypatch.setattr(portal, "_check_rate_limit", lambda _ip: True)
    monkeypatch.setattr(portal, "_reset_rate_limit", lambda _ip: None)
    monkeypatch.setattr(portal, "_sync_get_user_by_login", lambda login: guest if login == "gst01" else None)
    monkeypatch.setattr(portal, "_sync_rotate_portal_session", lambda *_a, **_kw: pytest.fail("guest must not mint staff session"))
    for name in ("WOKKER_PORTAL_PRIMARY", "WOKKER_PORTAL_PILOT"):
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    headers = {"Host": portal.PORTAL_HOST, "Origin": portal.PORTAL_ORIGIN, "Sec-Fetch-Site": "same-origin"}
    path = control.GUEST_WORKSPACE_PATH
    credentials = {"login": "gst01", "password": "test password"}

    async def scenario():
        app = web.Application()
        portal.register_portal_session_routes(app)
        app.add_routes(control.routes)
        app.router.add_get(path, handle_control_guest_workspace, allow_head=False)
        register_mobile_content(app, Path(__file__).resolve().parents[1] / "frontend", lambda _u, _m: False)
        async with TestClient(TestServer(app)) as client:
            response = await client.get(path, headers=headers, allow_redirects=False)
            assert response.status == 303 and response.headers["Location"] == "/"
            response = await client.post(entry, headers=dict(headers, Origin="https://other.invalid"), json=credentials)
            assert response.status == 403 and not sessions
            response = await client.post(entry, headers=headers, json=dict(credentials, password="wrong"))
            assert response.status == 401 and not sessions
            guest["permissions"] = {}
            response = await client.post(entry, headers=headers, json=credentials)
            assert response.status == 403 and not sessions
            guest["permissions"] = {"control_access": True}
            response = await client.post(entry, headers=headers, json=credentials)
            assert response.status == 200 and await response.json() == {"ok": True, "control_guest": True}
            assert response.cookies[portal.PORTAL_COOKIE_NAME]["max-age"] == "0"
            cookie = response.cookies[control.SESSION_COOKIE_NAMES["mobile"]]
            assert cookie["secure"] and cookie["httponly"] and cookie["path"] == "/api/control"
            raw = cookie.value
            assert hashlib.sha256(raw.encode()).hexdigest() in sessions and raw not in sessions
            with_cookie = dict(headers, Cookie=f"{control.SESSION_COOKIE_NAMES['mobile']}={raw}")
            assert (await client.get("/api/portal/session", headers=with_cookie)).status == 401
            home = await client.get("/api/control/guest/home", headers=with_cookie)
            assert home.status == 200 and await home.json() == {"workdesk_role": "secret_guest"}
            assert (await client.get("/api/control/guest/home", headers=headers)).status == 401
            for view in ("profile", "directory"):
                page_url = "/api/control/guest/" + view
                data_url = "/api/control/guest/data/" + view
                assert (await client.get(page_url, headers=headers, allow_redirects=False)).status == 303
                assert (await client.get(data_url, headers=headers)).status == 401
                doc = await client.get(page_url, headers=with_cookie)
                assert doc.status == 200 and doc.headers["Cache-Control"] == "no-store"
                html = await doc.text()
                assert "data-portal-guest" in html and raw not in html and guest["full_name"] not in html
                assert 'href="/api/control/guest/directory"' in html
                assert 'href="/api/control/guest/profile"' in html
                data = await client.get(data_url, headers=with_cookie)
                assert data.status == 200 and data.headers["Cache-Control"] == "no-store"
                result = await data.json()
                if view == "profile":
                    assert result == {"profile": {"full_name": guest["full_name"], "position": "Тайный гость"}}
                else:
                    assert [row["key"] for row in result["items"]] == ["test","other"]
                    assert set(result["items"][0]) == {"key", "name", "address", "hours", "phone", "org"}
                assert (await client.get(data_url + "?user_id=72", headers=with_cookie)).status == 401
            assert (await client.post("/api/portal/employee/mobile/profile", headers=with_cookie, json={})).status == 401
            response = await client.get(path, headers=with_cookie)
            assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
            document = await response.text()
            assert "data-control-guest-entry" in document and raw not in document
            assert (await client.get(path + "?next=/admin", headers=with_cookie, allow_redirects=False)).status == 303
            bearer = dict(with_cookie, Authorization="Bearer " + raw, **{"X-Control-Session": "mobile"})
            response = await client.post("/api/control/me", headers=bearer)
            assert response.status == 200
            profile = await response.json()
            assert profile["mystery_guest"] and profile["full_name"] == "Тайный гость"
            assert (await client.post("/api/control/settings", headers=bearer, json={})).status == 403
            guest["is_fired"] = True
            assert (await client.get(path, headers=with_cookie, allow_redirects=False)).status == 303
            assert (await client.post("/api/control/me", headers=bearer)).status == 403
            guest["is_fired"] = False
            response = await client.post("/api/control/guest/logout", headers=with_cookie)
            assert response.status == 200 and not sessions
            assert (await client.get("/api/control/guest/home", headers=with_cookie)).status == 401
            assert (await client.get(path, headers=with_cookie, allow_redirects=False)).status == 303
            assert (await client.get("/api/control/guest/data/profile", headers=with_cookie)).status == 401
            assert (await client.get("/api/control/guest/data/directory", headers=with_cookie)).status == 401

    asyncio.run(scenario())
