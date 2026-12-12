"""Mobile Wokker uses the same account and one scoped cookie, never a client role."""
import asyncio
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
            credentials = {"login": "emp01", "password": "test password"}
            response = await client.post("/api/portal/mobile/login",
                                         headers={**headers(), "Origin": "https://invalid.example"}, json=credentials)
            assert response.status == 403
            response = await client.post("/api/portal/mobile/login", headers=headers(), json=credentials)
            assert response.status == 200
            mobile = response.cookies[portal.PORTAL_COOKIE_NAME]
            assert mobile["httponly"] and mobile["secure"] and mobile.value.startswith("m.")
            assert (await client.get("/api/portal/session", headers=headers(mobile.value))).status == 200
            assert (await client.get("/api/portal/session", headers=headers(mobile.value[2:]))).status == 401
            response = await client.get("/api/portal/mobile/workspace", headers=headers(mobile.value))
            grants = (await response.json())["connected_modules"]
            assert grants["sales"] == "/sales" and "admin" not in grants
            assert (await client.get("/admin", headers=headers(mobile.value))).status == 403
            assert (await client.post("/api/admin/me", headers=headers(mobile.value))).status == 403
            redirect = await client.get("/", headers=headers(mobile.value), allow_redirects=False)
            assert redirect.status == 303 and redirect.headers["Location"] == "/mobile"
            user.update(is_super_admin=False, position="Повар")
            response = await client.get("/api/portal/mobile/workspace", headers=headers(mobile.value))
            assert "sales" not in (await response.json())["connected_modules"]
            user.update(is_super_admin=True, position="Администратор")
            response = await client.post("/api/portal/login", headers=headers(mobile.value), json=credentials)
            renewed = response.cookies[portal.PORTAL_COOKIE_NAME].value
            assert renewed.startswith("m.")
            assert (await client.post("/api/portal/logout", headers=headers(renewed))).status == 200
            assert (await client.get("/api/portal/mobile/workspace", headers=headers(renewed))).status == 401
            response = await client.post("/api/portal/login", headers=headers(), json=credentials)
            desktop = response.cookies[portal.PORTAL_COOKIE_NAME].value
            assert not desktop.startswith("m.")
            assert (await client.get("/admin", headers=headers(desktop))).status == 200
            assert (await client.get("/api/portal/mobile/workspace", headers=headers(desktop))).status == 401

    asyncio.run(scenario())


def test_control_guest_cookie_is_isolated_and_retains_existing_mobile_permissions(monkeypatch):
    from routes import control, portal_control, portal_launch

    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.delenv("WOKKER_PORTAL_CONTROL_MOBILE", raising=False)
    password = hash_password("test password")
    acl = {"control_access": True}
    guest = {"user_id": 41, "login": "guest", "position": "Тайный гость", "permissions": acl,
             "password_hash": password, "full_name": "Полное Имя Тайного Гостя"}
    users = {u["login"]: u for u in [
        guest,
        {"user_id": 42, "login": "owner", "position": "Администратор", "is_admin": True, "is_super_admin": True},
        {"user_id": 43, "login": "region", "position": "Территориальный управляющий", "permissions": acl},
        {"user_id": 44, "login": "shift", "position": "Управляющий сменой", "permissions": acl, "restaurant_key": "test"},
        {"user_id": 45, "login": "audit", "position": "Аудитор", "permissions": acl, "restaurant_key": "test"},
        {"user_id": 46, "login": "cook", "position": "Повар", "permissions": {}},
    ]}
    rows = {}
    monkeypatch.setattr(portal, "_check_rate_limit", lambda _: True)
    monkeypatch.setattr(portal, "_reset_rate_limit", lambda _: None)
    login_codes = {f"usr{user['user_id']}": user for user in users.values()}
    monkeypatch.setattr(portal, "_sync_get_user_by_login",
                        lambda login: {**login_codes[login], "password_hash": password})
    monkeypatch.setattr(portal, "_sync_get_user",
                        lambda uid: next((u for u in users.values() if u["user_id"] == uid), None))
    monkeypatch.setattr(portal, "_sync_get_session_user", rows.get)
    monkeypatch.setattr(portal, "_sync_delete_session", lambda key: rows.pop(key, None))

    def rotate(uid, expected_hash, previous, secret, *, mobile=False, control_guest=False):
        assert expected_hash == password and not (mobile and control_guest)
        cookie = ("g." if control_guest else "m." if mobile else "") + secrets.token_urlsafe(32)
        rows[portal._session_db_key(cookie, secret)] = uid
        rows.pop(previous, None)
        return cookie

    monkeypatch.setattr(portal, "_sync_rotate_portal_session", rotate)

    class Directory:
        def acquire(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def fetch(self, sql):
            assert "SELECT name,address,phone,org" in sql and control.SELF_START_RESTAURANT_ACTIVE in sql
            return [{"name": "Проверочный ресторан", "address": "Москва", "phone": "+74950000000", "org": "1234"}]

    monkeypatch.setattr(portal_control.db, "get_pool", lambda _: Directory())

    def headers(cookie="", ticket="", marker="", origin=portal.PORTAL_ORIGIN):
        cookies = (f"{portal.PORTAL_COOKIE_NAME}={cookie}; " if cookie else "")
        if ticket:
            cookies += f"{portal_launch._COOKIE}={ticket}"
        return {"Host": portal.PORTAL_HOST, "Origin": origin, "Cookie": cookies,
                **({"X-Wokker-Portal": marker} if marker else {})}

    async def scenario():
        app = web.Application(middlewares=[portal_launch.browser_portal_gate, retire_pilot_documents])
        assert pilot.register_portal_pilot(app)
        app.router.add_post("/api/portal/launch", portal_launch.launch_module)

        async def principal(request):
            user = await control.control_user(request)
            if not user:
                return web.Response(status=403)
            return web.json_response({"mobile": control.mobile_session(user),
                                      "guest": control.is_mystery_guest(user),
                                      "self_start": control.can_self_start(user)})

        for path in ("/api/control/checks/self-start", "/api/control/checks/operational",
                     "/api/control/tasks", "/api/control/templates"):
            app.router.add_post(path, principal)
        async with TestClient(TestServer(app)) as client:
            async def login(name, previous=""):
                return await client.post("/api/portal/mobile/login", headers=headers(previous),
                                         json={"login": f"usr{users[name]['user_id']}", "password": "test password"})

            async def open_(destination, cookie):
                return await client.post("/api/portal/launch", headers=headers(cookie),
                                         data={"destination": destination}, allow_redirects=False)

            assert (await login("guest")).status == 403
            monkeypatch.setenv("WOKKER_PORTAL_CONTROL_MOBILE", "1")
            prior = (await login("owner")).cookies[portal.PORTAL_COOKIE_NAME].value
            response = await login("guest", prior)
            assert response.status == 200
            assert portal._session_db_key(prior, portal._portal_secret()) not in rows
            cookie = response.cookies[portal.PORTAL_COOKIE_NAME].value
            assert cookie.startswith("g.")
            for path in ("/api/portal/mobile/workspace", "/api/portal/workspace"):
                response = await client.get(path, headers=headers(cookie))
                assert await response.json() == {"control_guest": True, "control_mobile": control.PORTAL_CONTROL_MOBILE}
            assert (await client.get("/api/portal/session", headers=headers(cookie))).status == 401
            assert (await client.post("/api/portal/employee/workdesk", headers=headers(cookie), json={})).status == 401
            assert (await client.post("/api/portal/sales/overview", headers=headers(cookie), json={})).status == 401
            assert (await open_("/sales/mobile", cookie)).headers["Location"] == "/"
            target = control.PORTAL_CONTROL_MOBILE
            assert (await client.get(target, headers=headers(cookie), allow_redirects=False)).headers["Location"] == "/"
            opened = await open_(target, cookie)
            assert opened.headers["Location"] == target
            doc = await client.get(target, headers=headers(cookie, opened.cookies[portal_launch._COOKIE].value))
            html = await doc.text()
            assert doc.status == 200 and '<meta name="wokker-portal" content="control-guest">' in html
            assert "control-mobile-pwa.js" not in html and "control-mobile.webmanifest" not in html
            profile = await (await client.get("/api/portal/guest/control/profile", headers=headers(cookie))).json()
            assert profile == {"full_name":"Полное Имя Тайного Гостя", "position":"Тайный гость"}
            directory = await (await client.get("/api/portal/guest/control/restaurants", headers=headers(cookie))).json()
            assert list(directory["restaurants"][0]) == ["name", "address", "phone", "org"]
            for path in ("/api/control/checks/self-start", "/api/control/checks/operational"):
                good = await client.post(path, headers=headers(cookie, marker="control-guest"))
                assert await good.json() == {"mobile": True, "guest": True, "self_start": True}
            for path in ("/api/control/tasks", "/api/control/templates"):
                assert (await client.post(path, headers=headers(cookie, marker="control-guest"))).status == 403
            assert (await client.post("/api/control/checks/self-start",
                                      headers=headers(cookie, marker="control-mobile"))).status == 403
            assert (await client.post("/api/control/checks/self-start", headers=headers(
                cookie, marker="control-guest", origin="https://invalid.example"))).status == 403
            guest.update(position="Управляющий сменой")
            assert (await client.get("/api/portal/session", headers=headers(cookie))).status == 401
            assert (await client.get("/api/portal/guest/control/profile", headers=headers(cookie))).status == 403
            guest.update(position="Тайный гость")
            assert (await client.post("/api/portal/logout", headers=headers(cookie))).status == 200
            assert (await client.get("/api/portal/guest/control/profile", headers=headers(cookie))).status == 403

            for login_name in ("owner", "region", "shift", "audit", "cook"):
                staff = (await login(login_name)).cookies[portal.PORTAL_COOKIE_NAME].value
                assert staff.startswith("m.")
                response = await client.get("/api/portal/mobile/workspace", headers=headers(staff))
                workspace = await response.json()
                if login_name in {"audit", "cook"}:
                    assert workspace.get("control_mobile") != target
                else:
                    assert workspace["control_mobile"] == target
                assert (await client.get("/api/portal/guest/control/profile", headers=headers(staff))).status == 403
                opened = await open_(target, staff)
                assert opened.headers["Location"] == ("/" if login_name in {"audit", "cook"} else target)
            assert control.control_allowed(users["audit"]) is True

    asyncio.run(scenario())
