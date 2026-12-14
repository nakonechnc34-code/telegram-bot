"""Portal document navigation uses one bound, short-lived opening permission."""
import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_launch as launch, portal_session as session
from routes.portal_original import retire_pilot_documents


def test_portal_document_launch_lifecycle(monkeypatch):
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    clock = [1000]
    monkeypatch.setattr(launch, "time", type("Clock", (), {"time": lambda: clock[0]}))
    desktop, mobile, stranger = "a" * 43, "m." + "b" * 43, "c" * 43
    user = {"user_id": 41, "position": "Администратор", "is_super_admin": True}
    no_sales = {"user_id": 43, "position": "Повар", "is_super_admin": False}

    async def current_user(request):
        return {desktop: user, mobile: user, stranger: no_sales}.get(request.cookies.get(session.PORTAL_COOKIE_NAME))

    monkeypatch.setattr(launch, "get_portal_session_user", current_user)

    def headers(cookie=None, ticket=None, *, host=session.PORTAL_HOST, origin=session.PORTAL_ORIGIN, mode="navigate"):
        out = {"Host": host, "Origin": origin, "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": mode}
        pairs = []
        if cookie:
            pairs.append(f"{session.PORTAL_COOKIE_NAME}={cookie}")
        if ticket:
            pairs.append(f"{launch._COOKIE}={ticket}")
        if pairs:
            out["Cookie"] = "; ".join(pairs)
        return out

    async def scenario():
        app = web.Application(middlewares=[launch.browser_portal_gate, retire_pilot_documents])
        app.router.add_post("/api/portal/launch", launch.launch_module)

        async def original(request):
            return web.Response(text="original launch" if request.get("portal_module_launch") else "unchanged")

        for path in [*launch.DESTINATIONS, "/control", "/api/sales/me"]:
            app.router.add_get(path, original)
        async with TestClient(TestServer(app)) as client:
            async def get(path, cookie=None, ticket=None, **kw):
                return await client.get(path, headers=headers(cookie, ticket, **kw), allow_redirects=False)

            async def open_(destination, cookie=desktop, **kw):
                return await client.post("/api/portal/launch", headers=headers(cookie, **kw),
                                         data={"destination": destination}, allow_redirects=False)

            for route in [*launch.DESTINATIONS, *launch._ALIASES, "/sales/", "/sales/mobile/"]:
                assert (await get(route)).headers["Location"] == "/"
                response = await get(route, desktop)
                assert response.status == 303 and response.headers["Location"] == "/"
                response = await get(route, desktop, host="old-app.example")
                assert response.headers["Location"] == session.PORTAL_ORIGIN + "/"

            for path in launch.DESTINATIONS:
                if path == "/mobile/control":
                    assert (await open_(path, mobile)).headers["Location"] == "/"
                    continue  # Disabled unless the isolated reports preview is explicitly enabled.
                opened = await open_(path)
                assert opened.status == 303 and opened.headers["Location"] == path
                ticket = opened.cookies[launch._COOKIE]
                assert ticket["secure"] and ticket["httponly"] and ticket["samesite"] == "Strict"
                assert ticket["path"] == "/" and ticket["max-age"] == str(launch._TICKET_TTL)
                result = await get(path, desktop, ticket.value)
                assert result.status == 200 and await result.text() == "original launch"
                assert result.cookies[launch._COOKIE]["max-age"] == "0"
                assert session.PORTAL_COOKIE_NAME not in result.cookies
                assert (await get(path, desktop)).headers["Location"] == "/"

            opened = await open_("/sales")
            t = opened.cookies[launch._COOKIE].value
            assert (await get("/schedule", desktop, t)).headers["Location"] == "/"
            assert (await get("/sales", mobile, t)).headers["Location"] == "/"
            assert (await get("/sales?next=https://example.test", desktop, t)).headers["Location"] == "/"
            clock[0] += launch._TICKET_TTL
            assert (await get("/sales", desktop, t)).headers["Location"] == "/"
            assert (await open_("/sales", stranger)).headers["Location"] == "/"
            assert (await open_("/sales", None)).headers["Location"] == "/"
            assert (await open_("/admin", mobile)).headers["Location"] == "/"
            assert (await open_("/sales/mobile", mobile)).headers["Location"] == "/sales/mobile"
            assert (await get("/admin", mobile)).status == 403
            assert (await get("/api/sales/me", mobile)).status == 200
            assert (await get("/control", mobile)).status == 200
            assert (await open_("https://outside.example")).headers["Location"] == "/"
            assert (await open_("/sales", origin="https://outside.example")).status == 403
            assert (await open_("/sales", mode="cors")).status == 403
            monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "0")
            assert (await get("/sales", desktop)).status == 200
            assert (await open_("/sales")).status == 404

    asyncio.run(scenario())


def test_mobile_control_reports_from_portal_keep_existing_scope(monkeypatch):
    from contextlib import asynccontextmanager
    from routes import portal_pilot, portal_control
    from utils.portal_policy import Scope

    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_MOBILE_CONTROL_REPORTS_PREVIEW", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    target = "/mobile/control"
    owner = {"user_id": 41, "position": "Администратор", "is_super_admin": True}
    tu = {"user_id": 42, "position": "Территориальный управляющий",
          "permissions": {"control_access": True}}
    no_control = {**tu, "user_id": 43, "permissions": {}}
    guest = {"user_id": 44, "position": "Тайный гость", "permissions": {"control_access": True}}
    worker = {"user_id": 45, "position": "Сотрудник"}
    sessions = {"m." + str(i) * 43: user for i, user in enumerate((owner, tu, no_control, guest, worker), 1)}
    sessions["z" * 43] = owner
    reads = []

    async def current(request):
        return sessions.get(request.cookies.get(session.PORTAL_COOKIE_NAME))

    for mod in (launch, portal_pilot, portal_control):
        monkeypatch.setattr(mod, "get_portal_session_user", current)

    @asynccontextmanager
    async def acquire():
        yield object()

    class Synthetic:
        def acquire(self):
            return acquire()

    monkeypatch.setattr(portal_control.db, "get_pool", lambda _app: Synthetic())

    async def reader(_conn, user, scope, body):
        reads.append((user["user_id"], scope, body))
        return web.json_response({"checks": [], "more": False})

    monkeypatch.setattr(portal_control, "registry", reader)
    monkeypatch.setattr(portal_control, "report", reader)

    def headers(cookie, ticket=None):
        data = {"Host": session.PORTAL_HOST, "Origin": session.PORTAL_ORIGIN,
                "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate"}
        if cookie:
            data["Cookie"] = f"{session.PORTAL_COOKIE_NAME}={cookie}"
        if ticket:
            data["Cookie"] += f"; {launch._COOKIE}={ticket}"
        return data

    async def scenario():
        app = web.Application(middlewares=[launch.browser_portal_gate, retire_pilot_documents])
        app.router.add_post("/api/portal/launch", launch.launch_module)
        assert portal_pilot.register_portal_pilot(app)
        async with TestClient(TestServer(app)) as client:
            for i, scope in enumerate((Scope.NETWORK, Scope.TERRITORY, Scope.NONE, Scope.NONE, Scope.NONE), 1):
                cookie = "m." + str(i) * 43
                allowed = scope is not Scope.NONE
                mobile = await client.get("/api/portal/mobile/workspace", headers=headers(cookie))
                assert (await mobile.json()).get("control_mobile") == (target if allowed else None)
                response = await client.post("/api/portal/launch", headers=headers(cookie),
                                             data={"destination": target}, allow_redirects=False)
                assert response.status == 303
                assert response.headers["Location"] == (target if allowed else "/")
                if allowed:
                    ticket = response.cookies[launch._COOKIE].value
                    page = await client.get(target, headers=headers(cookie, ticket=ticket), allow_redirects=False)
                    assert page.status == 200 and page.headers["Cache-Control"] == "no-store"
                    html = await page.text()
                    assert 'href="/mobile" aria-label="Вернуться на портал"' in html
                    assert 'Начать проверку в этом режиме нельзя.' in html
                    assert 'type="password"' not in html and '/admin' not in html
                    back = await client.get("/mobile", headers=headers(cookie))
                    assert back.status == 200 and "Wokker" in await back.text()
                for operation, body in (("registry", {"mode": "pending"}), ("report", {"id": "42"})):
                    data = await client.post(f"/api/portal/control/{operation}", headers=headers(cookie), json=body)
                    assert data.status == (200 if allowed else 403)
            for cookie in (None, "z" * 43):
                response = await client.post("/api/portal/launch", headers=headers(cookie),
                                             data={"destination": target}, allow_redirects=False)
                assert response.headers["Location"] == "/"
            assert reads == [
                (41, Scope.NETWORK, {"mode": "pending"}), (41, Scope.NETWORK, {"id": "42"}),
                (42, Scope.TERRITORY, {"mode": "pending"}), (42, Scope.TERRITORY, {"id": "42"}),
            ]

    asyncio.run(scenario())
