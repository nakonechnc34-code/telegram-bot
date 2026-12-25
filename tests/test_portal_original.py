"""Contract for the single entry's canonical links and existing workspace shells."""
import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_original, portal_pilot, portal_session


def test_primary_original_routes_and_distinct_legacy_supplier(monkeypatch):
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    owner = {"user_id": 1, "full_name":"Owner", "position":"Администратор",
             "is_super_admin":True, "is_admin":True, "permissions":{}}
    worker = {"user_id": 2, "full_name":"Worker", "position":"Сотрудник"}
    territory = {"user_id": 3, "full_name":"Территория", "position":"Территориальный управляющий",
                 "permissions":{"control_access":True}}
    account = [owner]

    async def current(request):
        return account[0] if portal_session.is_portal_host(request) else None

    monkeypatch.setattr(portal_pilot,"get_portal_session_user",current)
    monkeypatch.setattr(portal_original,"get_portal_session_user",current)

    async def scenario():
        app = web.Application(middlewares=[portal_original.retire_pilot_documents])
        assert portal_pilot.register_portal_pilot(app)
        for key,(path,_,_) in portal_original.DOCUMENTS.items():
            async def document(request, section=key):
                response = await portal_original.original_document(request,section)
                if response is not None:
                    return response
                return web.Response(text="legacy " + section)
            app.router.add_get(path,document)
        headers = {"Host":portal_session.PORTAL_HOST}
        async with TestClient(TestServer(app)) as client:
            response = await client.get("/api/portal/workspace",headers=headers)
            assert response.status == 200
            workspace = await response.json()
            assert workspace["workdesk_role"] == "owner"
            assert workspace["control_mobile"] == "/control/mobile"
            assert workspace["connected_modules"] == {
                key: item[0] for key,item in portal_original.DOCUMENTS.items()}
            for key,(path,_,old) in portal_original.DOCUMENTS.items():
                view = await client.get(path,headers=headers)
                assert view.status==200 and view.headers["Cache-Control"]=="no-store"
                html = await view.text()
                mode = "timesheet" if key=="time" else key
                assert f'<meta name="wokker-portal" content="{mode}">' in html
                if key=="control":
                    assert html.index('content="control"') < html.index("<script>")
                if old:
                    moved=await client.get(old+"?next=https://untrusted.invalid",headers=headers,allow_redirects=False)
                    assert moved.status==303 and moved.headers["Location"]==path
            for screen in ("profile", "directory", "restaurants", "news", "standards"):
                joined = await client.get("/employer?view=" + screen, headers=headers)
                assert joined.status == 200 and joined.headers["Cache-Control"] == "no-store"
                assert "/employee-workspace.js?v=1" in await joined.text()
            legacy_team = await client.get("/employer?view=team", headers=headers)
            assert "team-person-dialog" in await legacy_team.text()
            account[0] = worker
            worker_view = await client.get("/api/portal/workspace",headers=headers)
            ordinary = await worker_view.json()
            assert ordinary["connected_modules"] == {"staff":"/employer","academy":"/academy"}
            assert "control_mobile" not in ordinary
            account[0] = territory
            territory_view = await (await client.get("/api/portal/workspace",headers=headers)).json()
            assert "control" not in territory_view["connected_modules"]
            assert territory_view["control_mobile"] == "/control/mobile"
            assert "admin" not in territory_view["connected_modules"]
            account[0] = {**territory, "is_admin":True, "permissions":{"admin_access":True}}
            granted_view = await (await client.get("/api/portal/workspace",headers=headers)).json()
            assert granted_view["connected_modules"]["admin"] == "/admin"
            granted_page = await client.get("/admin",headers=headers)
            assert '<meta name="wokker-portal" content="admin">' in await granted_page.text()
            account[0] = {**territory, "is_admin":True, "permissions":{}}
            revoked_view = await (await client.get("/api/portal/workspace",headers=headers)).json()
            assert "control_mobile" not in revoked_view
            assert "admin" not in revoked_view["connected_modules"]
            assert '<meta name="wokker-portal" content="admin">' not in await (await client.get("/admin",headers=headers)).text()
            account[0] = {"user_id": 4, "position":"HR", "is_admin":True, "permissions":{}}
            without_control = await (await client.get("/api/portal/workspace",headers=headers)).json()
            assert "control_mobile" not in without_control
            account[0] = None
            supplier = await client.get("/orders",headers=headers)
            assert await supplier.text() == "legacy orders"
            monkeypatch.setenv("WOKKER_PORTAL_PRIMARY","0")
            account[0] = owner
            fallback = await client.get("/sales",headers=headers)
            assert await fallback.text() == "legacy sales"
    asyncio.run(scenario())


def test_mobile_orders_entry_keeps_role_and_cookie_boundaries(monkeypatch):
    from routes import portal_orders

    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    account = [{}]
    calls = []

    async def current(request):
        return account[0] if portal_session.is_mobile_portal_session(request) else None

    async def procurement(request, *, portal_user):
        assert request.match_info["action"] == "setup"
        assert await request.json() == {}
        calls.append(portal_user["user_id"])
        return web.json_response({"data": {"opened": True}})

    for mod in (portal_pilot, portal_original, portal_orders):
        monkeypatch.setattr(mod, "get_portal_session_user", current)
    monkeypatch.setattr(portal_orders, "handle_order", procurement)

    async def scenario():
        app = web.Application(middlewares=[portal_original.retire_pilot_documents])
        assert portal_pilot.register_portal_pilot(app)

        async def orders_page(request):
            original = await portal_original.original_document(request, "orders")
            return original if original is not None else web.Response(text="legacy supplier")

        async def admin_page(request):
            raise AssertionError("Mobile may not render the administration document")

        app.router.add_get("/orders", orders_page)
        app.router.add_get("/admin", admin_page)
        headers = {"Host": portal_session.PORTAL_HOST,
                   "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)",
                   "Cookie": f"{portal_session.PORTAL_COOKIE_NAME}=m." + "a" * 43}
        async with TestClient(TestServer(app)) as client:
            for uid, position, superadmin, allowed in [
                (1, "Администратор", True, True),
                (2, "Территориальный управляющий", False, True),
                (3, "Управляющий сменой", False, True),
                (4, "HR", False, False),
                (5, "Тайный гость", False, False),
                (6, "Администратор", False, False),
            ]:
                account[0] = {"user_id": uid, "position": position, "is_super_admin": superadmin,
                              "is_admin": superadmin or position in {"HR", "Администратор"}}
                response = await client.get("/api/portal/mobile/workspace", headers=headers)
                assert response.status == 200
                modules = (await response.json())["connected_modules"]
                assert modules.get("orders") == ("/orders" if allowed else None)
                assert "admin" not in modules
                assert (await client.get("/admin", headers=headers)).status == 403
                page = await client.get("/orders", headers=headers)
                shell = await page.text()
                assert ('<meta name="wokker-portal" content="orders">' in shell) is allowed
                if allowed:
                    assert '<section id="login" class="card entry" hidden>' in shell
                response = await client.post("/api/portal/orders/setup", headers=headers, json={})
                assert response.status == (200 if allowed else 403)
            no_cookie = {k: v for k, v in headers.items() if k != "Cookie"}
            assert (await client.get("/api/portal/mobile/workspace", headers=no_cookie)).status == 401
            assert (await client.post("/api/portal/orders/setup", headers=no_cookie, json={})).status == 401
            assert calls == [1, 2, 3]

    asyncio.run(scenario())
