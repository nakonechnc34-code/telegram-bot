"""HTTP behavior of the unified browser session, independent of module ACL."""
import asyncio
import secrets

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_session as portal
from utils import auth_helpers
from utils.security import hash_password


def _headers(cookie=None, **extra):
    result = {"Host": portal.PORTAL_HOST, "Origin": portal.PORTAL_ORIGIN, **extra}
    if cookie is not None:
        result["Cookie"] = f"{portal.PORTAL_COOKIE_NAME}={cookie}"
    return result


def test_portal_http_lifecycle(monkeypatch):
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    user = {
        "user_id": 41, "login": "emp01", "full_name": "private name",
        "password_hash": hash_password("test password"),
    }
    sessions = {"native-session": 41}
    lookup_calls = []
    attempts = []
    monkeypatch.setattr(portal, "_check_rate_limit", lambda ip: attempts.append(ip) or True)
    monkeypatch.setattr(portal, "_reset_rate_limit", lambda ip: None)
    monkeypatch.setattr(portal, "_sync_get_user_by_login", lambda login: user if login == "emp01" else None)
    monkeypatch.setattr(portal, "_sync_get_user", lambda user_id: user if user_id == 41 else None)

    def lookup(key):
        lookup_calls.append(key)
        return sessions.get(key)

    monkeypatch.setattr(portal, "_sync_get_session_user", lookup)
    monkeypatch.setattr(auth_helpers, "_sync_get_session_user", lookup)
    monkeypatch.setattr(auth_helpers, "_sync_get_user", portal._sync_get_user)
    monkeypatch.setattr(portal, "_sync_delete_session", lambda key: sessions.pop(key, None))

    def rotate(user_id, expected_hash, old_key, secret):
        if user["password_hash"] != expected_hash:
            return None
        raw = secrets.token_urlsafe(32)
        sessions[portal._session_db_key(raw, secret)] = user_id
        sessions.pop(old_key, None)
        return raw

    monkeypatch.setattr(portal, "_sync_rotate_portal_session", rotate)

    async def scenario():
        app = web.Application()
        portal.register_portal_session_routes(app)

        async def old_auth(request):
            account, _ = await auth_helpers.get_auth_user(request)
            return web.json_response({"ok": bool(account)}, status=200 if account else 401)

        async def cookie_write(request):
            account = await portal.get_portal_session_user(request)
            return web.json_response({"ok": bool(account)}, status=200 if account else 401)

        app.router.add_get("/legacy-test", old_auth)
        app.router.add_post("/portal-write-test", cookie_write)
        async with TestClient(TestServer(app)) as client:
            credentials = {"login": "EMP01", "password": "test password"}
            # Origin errors never consume login quota. A different host cannot opt in via a proxy header.
            for headers in [
                {"Host": portal.PORTAL_HOST},
                _headers(Origin="https://example.test"),
                _headers(Origin="null"),
                _headers(Origin="https://foo.wokkeruser.ru"),
                _headers(Host="internal.example", **{"X-Forwarded-Host": portal.PORTAL_HOST}),
                _headers(**{"Sec-Fetch-Site": "same-site"}),
                [("Host", portal.PORTAL_HOST), ("Origin", portal.PORTAL_ORIGIN), ("Origin", portal.PORTAL_ORIGIN)],
            ]:
                response = await client.post("/api/portal/login", headers=headers, json=credentials)
                assert response.status == 403
            assert not attempts

            response = await client.post("/api/portal/login", headers=_headers(), json={**credentials, "password": "bad"})
            assert response.status == 401
            assert not response.cookies
            assert (await client.get("/api/portal/session", headers=_headers())).status == 401
            assert (await client.get("/api/portal/session", headers=_headers("malformed"))).status == 401
            assert (await client.get(
                "/api/portal/session?token=native-session", headers=_headers(Authorization="Bearer native-session"),
            )).status == 401
            assert not lookup_calls

            response = await client.post("/api/portal/login", headers=_headers(), json=credentials)
            assert response.status == 200 and await response.json() == {"ok": True}
            assert response.headers["Cache-Control"] == "no-store"
            cookie = response.cookies[portal.PORTAL_COOKIE_NAME]
            raw = cookie.value
            assert cookie["httponly"] and cookie["secure"] and cookie["samesite"] == "Lax"
            assert cookie["path"] == "/" and cookie["domain"] == "" and int(cookie["max-age"]) > 0
            assert raw not in sessions
            assert (await client.get("/legacy-test", headers=_headers(Authorization="Bearer " + raw))).status == 401
            assert (await client.get("/legacy-test", headers=_headers(raw))).status == 401
            assert (await client.get("/legacy-test", headers=_headers(Authorization="Bearer native-session"))).status == 200
            assert (await client.get("/api/portal/session", headers=_headers(raw, Host="foo.wokkeruser.ru"))).status == 401
            response = await client.get("/api/portal/session", headers=_headers(raw))
            assert response.status == 200 and await response.json() == {"ok": True}
            assert response.headers["Cache-Control"] == "no-store"

            assert (await client.post("/portal-write-test", headers=_headers(raw, Origin="null"))).status == 401
            assert (await client.post("/portal-write-test", headers=_headers(raw))).status == 200
            assert (await client.post("/api/portal/logout", headers=_headers(raw, Origin="null"))).status == 403
            assert (await client.get("/api/portal/session", headers=_headers(raw))).status == 200

            # Eligibility is read again after login, not burned into the cookie.
            user["position"] = " Тайный гость "
            assert (await client.get("/api/portal/session", headers=_headers(raw))).status == 401
            assert (await client.post("/api/portal/login", headers=_headers(raw), json=credentials)).status == 403
            user["position"] = "Управляющий"
            user["is_fired"] = True
            assert (await client.get("/api/portal/session", headers=_headers(raw))).status == 401
            assert (await client.post("/api/portal/login", headers=_headers(raw), json=credentials)).status == 403
            user["is_fired"] = False

            second = await client.post("/api/portal/login", headers=_headers(raw), json=credentials)
            assert second.status == 200
            second_raw = second.cookies[portal.PORTAL_COOKIE_NAME].value
            assert raw != second_raw
            assert (await client.get("/api/portal/session", headers=_headers(raw))).status == 401
            assert (await client.get("/api/portal/session", headers=_headers(second_raw))).status == 200

            response = await client.post("/api/portal/logout", headers=_headers(second_raw))
            assert response.status == 200
            cleared = response.cookies[portal.PORTAL_COOKIE_NAME]
            assert cleared["httponly"] and cleared["secure"] and cleared["path"] == "/"
            assert int(cleared["max-age"]) == 0
            assert (await client.get("/api/portal/session", headers=_headers(second_raw))).status == 401
            assert sessions == {"native-session": 41}

    asyncio.run(scenario())


def test_unconfigured_portal_fails_closed(monkeypatch):
    monkeypatch.delenv("WOKKER_PORTAL_SESSION_SECRET", raising=False)

    def no_database(*args):
        raise AssertionError("unconfigured portal must never query the database")

    monkeypatch.setattr(portal, "_run", no_database)

    async def scenario():
        app = web.Application()
        portal.register_portal_session_routes(app)
        async with TestClient(TestServer(app)) as client:
            response = await client.post("/api/portal/login", headers=_headers(), json={})
            assert response.status == 503
            assert await response.json() == {"error": "portal_unavailable"}
            response = await client.get("/api/portal/session", headers=_headers("a" * 43))
            assert response.status == 401

    asyncio.run(scenario())
