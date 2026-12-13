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
    desktop, mobile, stranger, specialist = "a" * 43, "m." + "b" * 43, "c" * 43, "m."+"d"*43
    user = {"user_id": 41, "position": "Администратор", "is_super_admin": True}
    no_sales = {"user_id": 43, "position": "Повар", "is_super_admin": False}

    limited = {"user_id": 44, "position": "Специалист по стандартам", "is_super_admin": False}

    async def current_user(request):
        return {desktop: user, mobile: user, stranger: no_sales, specialist: limited}.get(request.cookies.get(session.PORTAL_COOKIE_NAME))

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
            turnover = "/sales/network-turnover"
            assert (await open_(turnover, stranger)).headers["Location"] == "/"
            assert (await open_("/sales/mobile", specialist)).headers["Location"] == "/"
            opened = await open_(turnover, specialist)
            assert opened.headers["Location"] == turnover
            limited["position"] = "Аудитор"
            assert (await get(turnover, specialist, opened.cookies[launch._COOKIE].value)).headers["Location"] == "/"
            limited["position"] = "Специалист по стандартам"
            opened = await open_(turnover, specialist)
            assert (await get(turnover, specialist, opened.cookies[launch._COOKIE].value)).status == 200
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
