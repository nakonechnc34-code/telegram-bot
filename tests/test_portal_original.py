"""Contract for the single entry's canonical links and existing workspace shells."""
import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import control, portal_control, portal_original, portal_pilot, portal_session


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
            account[0] = {**territory, "permissions":{}}
            revoked_view = await (await client.get("/api/portal/workspace",headers=headers)).json()
            assert "control_mobile" not in revoked_view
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


def test_control_mobile_portal_opt_in_and_strict_staff_scope(monkeypatch):
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    monkeypatch.delenv("WOKKER_PORTAL_CONTROL_MOBILE", raising=False)
    owner = {"user_id": 1, "position": "Администратор", "is_admin": True, "is_super_admin": True}
    guest = {"user_id": 2, "position": "Тайный гость", "permissions": {"control_access": True}}
    territory = {"user_id": 3, "position": "Территориальный управляющий",
                 "permissions": {"control_access": True}}
    account = [owner]

    async def current(request):
        if request.method == "POST" and not portal_session.is_portal_same_origin(request):
            return None
        return account[0] if portal_session.is_portal_host(request) else None

    monkeypatch.setattr(portal_pilot, "get_portal_session_user", current)
    monkeypatch.setattr(portal_control, "get_portal_session_user", current)
    monkeypatch.setattr(portal_session, "get_portal_session_user", current)

    async def scenario():
        app = web.Application()
        assert portal_pilot.register_portal_pilot(app)

        async def principal(request):
            user = await control.control_user(request)
            if user is None:
                return web.Response(status=403)
            return web.json_response({"id": user["user_id"], "kind": user["control_client_kind"]})

        app.router.add_post("/api/control/checks/draft/save", principal)
        app.router.add_post("/api/control/checks/operational", principal)
        app.router.add_post("/api/control/templates", principal)
        canonical = {"Host": portal_session.PORTAL_HOST}
        marked = {**canonical, "Origin": portal_session.PORTAL_ORIGIN, "X-Wokker-Portal": "control-mobile"}

        async with TestClient(TestServer(app)) as client:
            response = await client.get(control.PORTAL_CONTROL_MOBILE, headers=canonical)
            assert response.status == 404
            workspace = await (await client.get("/api/portal/workspace", headers=canonical)).json()
            assert workspace["control_mobile"] == "/control/mobile"
            assert (await client.post("/api/control/checks/draft/save", headers=marked)).status == 403

            monkeypatch.setenv("WOKKER_PORTAL_CONTROL_MOBILE", "1")
            response = await client.get(control.PORTAL_CONTROL_MOBILE, headers=canonical)
            assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
            document = await response.text()
            assert 'content="control-mobile"' in document and '<section id="login" hidden>' in document
            assert 'Вернуться на портал' in document
            assert "control-mobile.webmanifest" not in document and "control-mobile-pwa.js" not in document
            workspace = await (await client.get("/api/portal/workspace", headers=canonical)).json()
            assert workspace["control_mobile"] == control.PORTAL_CONTROL_MOBILE

            response = await client.post("/api/control/checks/draft/save", headers=marked)
            assert await response.json() == {"id": 1, "kind": "mobile"}
            assert (await client.post("/api/control/checks/operational", headers=marked)).status == 200
            assert (await client.post("/api/control/templates", headers=marked)).status == 403
            assert (await client.post("/api/control/checks/draft/save", headers={
                **marked, "X-Wokker-Portal": "control"})).status == 403
            assert (await client.post("/api/control/checks/draft/save", headers={
                **marked, "Origin": "https://not-wokker.invalid"})).status == 403
            assert (await client.get(control.PORTAL_CONTROL_MOBILE, headers={"Host": "not-wokker.invalid"})).status == 404

            for denied in (guest, territory, {**owner, "is_fired": True}, None):
                account[0] = denied
                response = await client.get(control.PORTAL_CONTROL_MOBILE + "?next=https://not-wokker.invalid",
                                            headers=canonical, allow_redirects=False)
                assert response.status == 303 and response.headers["Location"] == "/"
                response = await client.post("/api/control/checks/draft/save", headers=marked)
                assert response.status == 403
            account[0] = territory
            workspace = await (await client.get("/api/portal/workspace", headers=canonical)).json()
            assert workspace["control_mobile"] == "/control/mobile"

    asyncio.run(scenario())
