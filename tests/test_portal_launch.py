"""Portal document navigation uses one bound, short-lived opening permission."""
import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_launch as launch, portal_session as session
from routes import portal_original as originals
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
        return {desktop: user, mobile: user, stranger: no_sales}.get(request.cookies.get(session.PORTAL_COOKIE_NAME)) or None

    monkeypatch.setattr(launch, "get_portal_session_user", current_user)
    monkeypatch.setattr(originals, "get_portal_session_user", current_user)

    def headers(cookie=None, ticket=None, *, lease=None, host=session.PORTAL_HOST, origin=session.PORTAL_ORIGIN, mode="navigate"):
        out = {"Host": host, "Origin": origin, "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": mode}
        pairs = []
        if cookie:
            pairs.append(f"{session.PORTAL_COOKIE_NAME}={cookie}")
        if ticket:
            pairs.append(f"{launch._COOKIE}={ticket}")
        if lease:
            pairs.append(f"{launch._SALES_LEASE_COOKIE}={lease}")
        if pairs:
            out["Cookie"] = "; ".join(pairs)
        return out

    async def scenario():
        app = web.Application(middlewares=[launch.browser_portal_gate, retire_pilot_documents])
        app.router.add_post("/api/portal/launch", launch.launch_module)
        app.router.add_post(originals.SALES_WORKSPACE_RETURN, launch.return_from_sales)

        async def original(request):
            return web.Response(text="original launch" if request.get("portal_module_launch") else "unchanged")

        for path in [*launch.DESTINATIONS, "/", "/control", "/api/sales/me"]:
            app.router.add_get(path, original)

        async def sales_workspace(request):
            return await originals.original_document(request, "sales")
        app.router.add_get(originals.SALES_WORKSPACE, sales_workspace, allow_head=False)

        async def logout(request):
            return web.Response()
        app.router.add_post("/api/portal/logout", logout)
        async with TestClient(TestServer(app)) as client:
            async def get(path, cookie=None, ticket=None, **kw):
                return await client.get(path, headers=headers(cookie, ticket, **kw), allow_redirects=False)

            async def open_(destination, cookie=desktop, **kw):
                return await client.post("/api/portal/launch", headers=headers(cookie, **kw),
                                         data={"destination": destination}, allow_redirects=False)

            for route in [*launch.DESTINATIONS, *launch._ALIASES, "/sales/", "/sales/mobile/", originals.SALES_WORKSPACE]:
                assert (await get(route)).headers["Location"] == "/"
                response = await get(route, desktop)
                assert response.status == 303 and response.headers["Location"] == "/"
                response = await get(route, desktop, host="old-app.example")
                assert response.headers["Location"] == session.PORTAL_ORIGIN + "/"

            for path in launch.DESTINATIONS:
                opened = await open_(path, mobile if path == "/mobile/control" else desktop)
                assert opened.status == 303 and opened.headers["Location"] == path
                ticket = opened.cookies[launch._COOKIE]
                assert ticket["secure"] and ticket["httponly"] and ticket["samesite"] == "Strict"
                assert ticket["path"] == "/" and ticket["max-age"] == str(launch._TICKET_TTL)
                result = await get(path, mobile if path == "/mobile/control" else desktop, ticket.value)
                if path == "/sales":
                    assert result.status == 303 and result.headers["Location"] == originals.SALES_WORKSPACE
                else:
                    assert result.status == 200 and await result.text() == "original launch"
                    assert launch._SALES_LEASE_COOKIE not in result.cookies
                assert result.cookies[launch._COOKIE]["max-age"] == "0"
                assert session.PORTAL_COOKIE_NAME not in result.cookies
                assert (await get(path, desktop)).headers["Location"] == "/"

            opened = await open_("/sales")
            t = opened.cookies[launch._COOKIE].value
            grant = (await get("/sales", desktop, t)).cookies[launch._SALES_LEASE_COOKIE]
            lease = grant.value
            assert grant["secure"] and grant["httponly"] and grant["samesite"] == "Strict"
            assert grant["path"] == "/" and int(grant["max-age"]) == session._COOKIE_MAX_AGE
            workspace = originals.SALES_WORKSPACE
            issued = clock[0]
            for minutes in (0, 29, 31):  # Still valid after a long break with live portal credentials.
                clock[0] = issued + minutes * 60
                doc = await get(workspace, desktop, lease=lease)
                assert doc.status == 200 and doc.headers["Cache-Control"] == "no-store"
                assert doc.headers["Referrer-Policy"] == "same-origin"
                html = await doc.text()
                assert '<meta name="wokker-portal" content="sales">' in html and "portal-module.js" in html
                assert originals.SALES_WORKSPACE_RETURN in html
            clock[0] = issued
            for forbidden in ("/sales", "/sales/", "/schedule", "/admin", workspace+"/", workspace+"?state=unsafe"):
                assert (await get(forbidden, desktop, lease=lease)).headers["Location"] == "/"
            for cookie, proof in ((None, lease), (mobile, lease), (stranger, lease),
                                  (desktop, lease[:-1]+("0" if lease[-1]!="0" else "1")), ("z"*43, lease)):
                assert (await get(workspace, cookie, lease=proof)).headers["Location"] == "/"
            assert (await get(workspace, desktop, lease=lease,host="old-app.example")).headers["Location"] == session.PORTAL_ORIGIN+"/"
            r = await get("/",desktop,lease=lease)
            assert launch._SALES_LEASE_COOKIE not in r.cookies
            assert (await get(workspace,desktop,lease=lease)).status == 200
            other_origin = await client.post(originals.SALES_WORKSPACE_RETURN,
                headers=headers(desktop,lease=lease,origin="https://outside.example"),allow_redirects=False)
            assert other_origin.status == 403 and launch._SALES_LEASE_COOKIE not in other_origin.cookies
            r = await client.post(originals.SALES_WORKSPACE_RETURN,headers=headers(desktop,lease=lease),allow_redirects=False)
            assert r.headers["Location"] == "/" and r.cookies[launch._SALES_LEASE_COOKIE]["max-age"] == "0"
            assert (await get(workspace,desktop)).headers["Location"] == "/"
            r = await client.post("/api/portal/logout",headers=headers(desktop,lease=lease),allow_redirects=False)
            assert r.cookies[launch._SALES_LEASE_COOKIE]["max-age"] == "0"
            previous = user.copy()
            user.clear()
            assert (await get(workspace,desktop,lease=lease)).headers["Location"] == "/"
            user.update(no_sales)
            assert (await get(workspace,desktop,lease=lease)).headers["Location"] == "/"
            user.clear(); user.update(previous)
            assert (await get("/schedule", desktop, t)).headers["Location"] == "/"
            assert (await get("/sales", mobile, t)).headers["Location"] == "/"
            assert (await get("/sales?next=https://example.test", desktop, t)).headers["Location"] == "/"
            clock[0] += launch._TICKET_TTL
            assert (await get("/sales", desktop, t)).headers["Location"] == "/"
            clock[0] += launch._SALES_LEASE_TTL
            assert (await get(workspace, desktop, lease=lease)).headers["Location"] == "/"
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
            assert (await get(workspace, desktop, lease=lease)).headers["Location"] == "/"
            assert (await open_("/sales")).status == 404

    asyncio.run(scenario())
