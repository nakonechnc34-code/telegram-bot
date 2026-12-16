"""Portal access to the established admin, without legacy browser tokens."""
import asyncio

from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer
from multidict import CIMultiDict

from routes import auth, content, core, portal_session, users
from utils import auth_helpers


def test_original_admin_portal_gates_and_preserves_legacy(monkeypatch, tmp_path):
    owner = {"user_id": 1, "position": "Владелец", "is_super_admin": True}
    hr = {"user_id": 2, "position": "HR", "is_admin": True, "is_super_admin": False}
    tu = {"user_id": 3, "position": "Территориальный управляющий", "is_admin": True,
          "permissions": {"admin_access": True}}
    project = {"user_id": 4, "position": "Руководитель проекта", "is_admin": True}
    guest = {"user_id": 5, "position": "Тайный гость", "is_admin": True}
    fired = {**owner, "is_fired": True}
    principals = {"owner": owner, "hr": hr, "tu": tu, "project": project,
                  "guest": guest, "fired": fired}
    assert [auth_helpers.portal_admin_allowed(user) for user in principals.values()] == [
        True, True, False, False, False, False,
    ]

    async def current(request):
        return principals.get(request.cookies.get(portal_session.PORTAL_COOKIE_NAME))

    async def legacy(request):
        return (tu, None) if request.headers.get("Authorization") == "Bearer legacy" else (None, 401)

    monkeypatch.setattr(portal_session, "get_portal_session_user", current)
    monkeypatch.setattr(auth_helpers, "get_auth_user", legacy)
    async def content_work(fn, *args):
        if fn is content._admin_content_image_exists:
            return args == ("story.png",)
        return [{"question": "Вопрос"}]

    monkeypatch.setattr(content, "_run", content_work)

    async def user_work(fn, *args):
        assert fn is users._sync_get_user_by_id and args == (1,)
        return owner

    monkeypatch.setattr(users, "_run", user_work)
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    async def scenario():
        app = web.Application()
        app.add_routes(auth.routes)
        app.add_routes(content.routes)
        app.add_routes(core.routes)
        app.add_routes(users.routes)
        good = {"Host": portal_session.PORTAL_HOST, "Origin": portal_session.PORTAL_ORIGIN,
                "Sec-Fetch-Site": "same-origin", "X-Wokker-Portal": "admin"}
        def principal(name):
            return {**good, "Cookie": f"{portal_session.PORTAL_COOKIE_NAME}={name}"}
        async with TestClient(TestServer(app)) as client:
            response = await client.post("/api/admin/me", headers=principal("owner"), json={})
            assert response.status == 200 and (await response.json())["profile"]["user_id"] == 1
            response = await client.post("/api/admin/faq", headers=principal("hr"), json={})
            assert response.status == 200 and (await response.json())["faq"]
            for name in ("tu", "project", "guest", "fired"):
                assert (await client.post("/api/admin/me", headers=principal(name), json={})).status == 403
            assert (await client.post("/api/admin/me", headers=good, json={})).status == 401
            denial_cases = (
                ("Host", "other.invalid"), ("Origin", "https://other.invalid"),
                ("Sec-Fetch-Site", "cross-site"), ("X-Wokker-Portal", "sales"),
            )
            for field, value in denial_cases:
                headers = {**principal("owner"), field: value, "Authorization": "Bearer legacy"}
                assert (await client.post("/api/admin/me", headers=headers, json={})).status == 403
            duplicate = CIMultiDict(principal("owner"))
            duplicate.add("X-Wokker-Portal", "admin")
            assert (await client.post("/api/admin/me", headers=duplicate, json={})).status == 403
            # The marker is not a bearer token accepted by employee APIs.
            assert (await client.post("/api/faq", headers=principal("owner"), json={})).status == 401
            # Network readers still cannot enter owner-only operations.
            response = await client.post("/api/admin/set-permissions", headers=principal("hr"),
                                         json={"user_id": 1, "permissions": {"control_access": True}})
            assert response.status == 403
            # The sole active owner is not a valid target for the existing dismissal action.
            response = await client.post("/api/admin/user/fire", headers=principal("owner"), json={"user_id": 1})
            assert response.status == 403
            assert (await response.json())["error"] == "cannot_fire_super"
            form = FormData()
            form.add_field("file", b"fixture", filename="report.png", content_type="image/png")
            saved = await client.post("/api/admin/upload", headers=principal("owner"), data=form)
            assert saved.status == 200
            assert (tmp_path / (await saved.json())["url"].lstrip("/")).read_bytes() == b"fixture"
            images = tmp_path / "uploads"
            (images / "story.png").write_bytes(b"synthetic-image")
            (images / "medbook.png").write_bytes(b"private-medical-file")
            for name in ("medbook.png", "absent.png"):
                result = await client.post("/api/admin/content-image", headers=principal("owner"), json={"name": name})
                assert result.status == 404
            result = await client.post("/api/admin/content-image", headers=principal("owner"), json={"name": "story.png"})
            assert result.status == 200 and result.headers["Content-Type"] == "image/png"
            assert result.headers["Cache-Control"] == "no-store" and await result.read() == b"synthetic-image"
            (images / "story.png").unlink()
            (images / "story.png").symlink_to(images / "medbook.png")
            assert (await client.post("/api/admin/content-image", headers=principal("owner"),
                                      json={"name": "story.png"})).status == 404
            assert (await client.post("/api/admin/content-image", headers=principal("tu"),
                                      json={"name": "story.png"})).status == 403
            assert (await client.post("/api/admin/content-image", headers=principal("owner"),
                                      json={"name": "../medbook.png"})).status == 400
            assert (await client.post("/api/admin/content-image", headers={"Authorization":"Bearer legacy"},
                                      json={"name": "story.png"})).status == 404
            legacy_response = await client.post("/api/admin/me", headers={"Authorization":"Bearer legacy"}, json={})
            assert legacy_response.status == 200 and (await legacy_response.json())["profile"]["user_id"] == 3
            monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "0")
            assert (await client.post("/api/admin/me", headers=principal("owner"), json={})).status == 403
    asyncio.run(scenario())
