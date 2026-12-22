"""Mobile audits are separately authenticated; shared reports remain redacted."""
import asyncio
import re
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_control, portal_control_mobile, portal_launch, portal_session
from routes.control import control_user
from routes.portal_pilot import register_portal_pilot


def test_territorial_mobile_control_limited_grant_and_no_author(monkeypatch):
    for key, value in {"WOKKER_PORTAL_PILOT": "1", "WOKKER_PORTAL_PRIMARY": "1",
                       "WOKKER_PORTAL_SESSION_SECRET": "8f" * 32}.items():
        monkeypatch.setenv(key, value)
    from routes import portal_pilot
    roles = {"a": "Территориальный управляющий", "b": "Управляющий сменой",
             "c": "Сотрудник", "d": "Тайный гость", "e": "Специалист по стандартам"}
    accounts = {letter: {"user_id": 41+i, "position": position, "permissions": {},
                         "is_super_admin": False, "is_admin": False, "login": f"synthetic-{letter}"}
                for i, (letter, position) in enumerate(roles.items())}

    async def current(request):
        token = request.cookies.get(portal_session.PORTAL_COOKIE_NAME, "")
        return accounts.get(token[-1:])

    for owner in (portal_control, portal_control_mobile, portal_launch, portal_pilot):
        monkeypatch.setattr(owner, "get_portal_session_user", current)

    class Conn:
        async def fetch(self, query, *args):
            if "SELECT key FROM restaurants WHERE territory_manager_id" in query:
                assert args == (41,)
                return [{"key":"own-point"}]
            assert args[0] is None, "Network read must not constrain territory_manager_id"
            assert "guest_id IS NULL" in query
            return [{"id": 17, "report_state": "active", "restaurant_name": "Другая территория",
                     "title": "Проверка", "category": "audit", "score": 99,
                     "completed_at": None, "due_at": None, "created_by": "DO NOT EXPOSE"}]

        async def fetchrow(self, query, *args):
            assert args == (None, 17) and "guest_id IS NULL" in query
            return {"id": 17, "report_state": "active", "restaurant_name": "Другая территория",
                    "title": "Проверка", "category": "audit", "score": 99,
                    "completed_at": None, "due_at": None, "created_by": "DO NOT EXPOSE",
                    "definition": {"sections": [{"title": "Зал", "questions": []}]},
                    "answers": {"note": "DO NOT EXPOSE"}, "evidence": []}

    @asynccontextmanager
    async def connection():
        yield Conn()

    monkeypatch.setattr(portal_control.db, "get_pool",
                        lambda _: type("Pool", (), {"acquire": staticmethod(connection)})())

    def headers(letter="a", *, mobile=True, ticket=None):
        token = ("m." if mobile else "") + letter * 43
        cookie = f"{portal_session.PORTAL_COOKIE_NAME}={token}"
        if ticket:
            cookie += f"; {portal_launch._COOKIE}={ticket}"
        return {"Host": portal_session.PORTAL_HOST, "Origin": portal_session.PORTAL_ORIGIN,
                "Sec-Fetch-Site": "same-origin", "Cookie": cookie,
                "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)" if mobile else "Mozilla/5.0"}

    async def scenario():
        app = web.Application(middlewares=[portal_launch.browser_portal_gate])
        app.router.add_post("/api/portal/launch", portal_launch.launch_module)
        assert register_portal_pilot(app, Path("frontend").resolve())

        async def raw(request):
            return web.Response(status=200 if await control_user(request) else 403)

        app.router.add_post("/api/control/checks/self-start", raw)
        app.router.add_post("/api/control/checks/assign", raw)
        app.router.add_post("/api/control/guests", raw)
        async with TestClient(TestServer(app)) as client:
            work = await client.get("/api/portal/mobile/workspace", headers=headers())
            assert work.status == 200
            data = await work.json()
            assert data["control_mobile"] == data["connected_modules"]["control"] == "/mobile/control"
            assert "admin" not in data["connected_modules"]
            boot = await client.get("/mobile", headers=headers())
            assert boot.status == 200 and "/mobile/control" in await boot.text()

            accepted = await client.post("/api/portal/launch", data={"destination": "/mobile/control"},
                                         headers=headers(), allow_redirects=False)
            assert accepted.headers["Location"] == "/mobile/control"
            ticket = accepted.cookies[portal_launch._COOKIE].value
            opened = await client.get("/mobile/control", headers=headers(ticket=ticket), allow_redirects=False)
            body = await opened.text()
            assert opened.status == 200 and 'href="/mobile"' in body
            assert '<section id="login" hidden></section>' in body and 'id="loginForm"' not in body
            assert 'data-portal-control-audit-only' in body and 'control-mobile-v3.css' in body
            assert 'data-portal-control-shared-reports' in body and 'control-report-v3.js' in body
            assert 'data-portal-control-readonly' not in body
            nonce = re.search(r'data-portal-control-context="([a-f0-9]{32})"',body)[1]
            grant = opened.cookies[portal_control_mobile.COOKIE].value
            linked = {**headers(), "Cookie":headers()["Cookie"]+"; "+portal_control_mobile.COOKIE+"="+grant,
                      "X-Wokker-Portal":"control-mobile", "X-Wokker-Control-Context":nonce}
            assert (await client.post("/api/control/checks/self-start",headers=linked,json={})).status == 200
            assert (await client.post("/api/control/checks/assign",headers=linked,json={})).status == 403
            assert (await client.post("/api/control/guests",headers=linked,json={})).status == 403
            accounts["a"]["is_super_admin"] = True
            assert (await client.post("/api/control/checks/self-start",headers=linked,json={})).status == 403
            accounts["a"]["is_super_admin"] = False

            items = await client.post("/api/portal/control/registry", headers=headers(), json={"mode": "completed"})
            assert items.status == 200 and "Другая территория" == (await items.json())["checks"][0]["restaurant"]
            assert "DO NOT EXPOSE" not in await items.text() and "created_by" not in await items.text()
            detail = await client.post("/api/portal/control/report", headers=headers(), json={"id": "17"})
            assert detail.status == 200 and (await detail.json())["sections"][0]["title"] == "Зал"
            assert "DO NOT EXPOSE" not in await detail.text() and "evidence" not in await detail.text()
            denied = await client.post("/api/portal/control/registry", headers=headers(mobile=False), json={})
            assert denied.status == 403
            attempt = {**headers(), "X-Wokker-Portal": "control-mobile", "X-Wokker-Control-Context": "1"*32}
            no_write = await client.post("/api/control/checks/self-start", headers=attempt, json={})
            assert no_write.status == 403
            specialist = headers("e")
            staff = await client.get("/api/portal/mobile/workspace", headers=specialist)
            modules = (await staff.json())["connected_modules"]
            assert modules["control"] == "/mobile/control"
            assert modules["sales"] == "/sales"
            assert not ({"schedule", "team_schedule", "personal_week", "admin"} & modules.keys())
            launch = await client.post("/api/portal/launch", data={"destination": "/mobile/control"},
                                       headers=specialist, allow_redirects=False)
            assert launch.headers["Location"] == "/mobile/control"
            opened = await client.get("/mobile/control",
                                      headers=headers("e", ticket=launch.cookies[portal_launch._COOKIE].value))
            specialist_body = await opened.text()
            assert "data-portal-control-audit-only" in specialist_body
            assert "data-portal-control-shared-reports" in specialist_body
            assert "audit-execution-1" in specialist_body
            assert portal_control_mobile.COOKIE in opened.cookies
            assert (await client.post("/api/portal/control/registry", headers=specialist, json={"mode": "pending"})).status == 403
            read = await client.post("/api/portal/control/registry", headers=specialist, json={})
            assert read.status == 200 and "DO NOT EXPOSE" not in await read.text()
            no_write = await client.post("/api/control/checks/self-start", headers={**specialist, "X-Wokker-Portal":"control-mobile", "X-Wokker-Control-Context":"1"*32}, json={})
            assert no_write.status == 403
            # The independent legacy admin bit cannot change the limited grant to owner.
            accounts["e"]["is_admin"] = True
            flagged_launch = await client.post("/api/portal/launch", data={"destination": "/mobile/control"},
                                              headers=specialist, allow_redirects=False)
            assert flagged_launch.headers["Location"] == "/mobile/control"
            flagged = await client.get("/mobile/control",
                headers=headers("e", ticket=flagged_launch.cookies[portal_launch._COOKIE].value))
            assert "data-portal-control-audit-only" in await flagged.text()
            assert portal_control_mobile.COOKIE in flagged.cookies
            assert (await client.post("/api/portal/control/registry", headers=specialist, json={"mode": "pending"})).status == 403
            desk = await client.get("/control/reports", headers=headers("e", mobile=False))
            assert desk.status == 200 and "data-completed-only" in await desk.text()
            for role in ("b", "c", "d"):
                rejected = await client.post("/api/portal/launch", data={"destination": "/mobile/control"},
                                            headers=headers(role), allow_redirects=False)
                assert rejected.headers["Location"] != "/mobile/control"
                deny_read = await client.post("/api/portal/control/registry", headers=headers(role), json={})
                assert deny_read.status == 403

    asyncio.run(scenario())
