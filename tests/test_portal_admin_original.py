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
            scoped = await client.post("/api/admin/me", headers=principal("tu"), json={})
            assert scoped.status == 200 and (await scoped.json())["profile"]["territory_admin_limited"] is True
            for name in ("project", "guest", "fired"):
                assert (await client.post("/api/admin/me", headers=principal(name), json={})).status == 403
            for path in ("/api/admin/audit","/api/admin/dashboard","/api/admin/faq","/api/admin/restaurant/status"):
                for headers in (principal("tu"), {"Authorization":"Bearer legacy"}):
                    assert (await client.post(path, headers=headers, json={})).status == 403
            tu["permissions"] = {}
            assert (await client.post("/api/admin/me", headers=principal("tu"), json={})).status == 403
            tu["permissions"] = {"admin_access": True}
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


def test_territory_admin_real_postgres(monkeypatch):
    """Both auth transports use the live territorial boundary, never fixture data from production."""
    import os
    from contextlib import contextmanager
    from pathlib import Path
    from uuid import uuid4
    import psycopg2
    import pytest
    from psycopg2.extras import Json
    from utils import employee_first_login

    dsn = os.getenv("PORTAL_TEST_DSN")
    if not dsn:
        pytest.skip("isolated PostgreSQL required")
    root = Path(__file__).resolve().parents[1]
    schema = "territory_admin_" + uuid4().hex
    db_admin = psycopg2.connect(dsn)
    db_admin.autocommit = True
    with db_admin.cursor() as cur:
        cur.execute(f"CREATE SCHEMA {schema}")

    @contextmanager
    def connect():
        db = psycopg2.connect(dsn, options=f"-c search_path={schema}")
        try:
            with db:
                yield db
        finally:
            db.close()

    try:
        with connect() as db, db.cursor() as cur:
            for migration in ("000_create_core_tables.sql","052_admin_office_employee.sql",
                              "058_mobile_staff_assignment.sql"):
                cur.execute((root/"database"/migration).read_text())
            cur.execute("ALTER TABLE users ADD COLUMN personnel_number TEXT")
            cur.execute("CREATE TABLE procurement_receiving (restaurant_key TEXT, window_text TEXT)")
            cur.execute("""INSERT INTO users(user_id,full_name,login,position,is_admin,permissions)
                VALUES (10,'Test TU','tst10','Территориальный управляющий',TRUE,%s),
                       (20,'Test Other TU','tst20','Территориальный управляющий',TRUE,%s)""",
                        (Json({"admin_access":True,"users_edit":True,"users_create":True,"users_fire":True,"restaurant_edit":True}),
                         Json({"admin_access":True})))
            cur.execute("""INSERT INTO restaurants(key,name,territory_manager_id)
                VALUES ('a','Own A',10),('b','Own B',10),('c','Foreign C',20),
                       ('office','Office',10);
                INSERT INTO users(user_id,full_name,login,position,restaurant_key,additional_restaurant_keys)
                VALUES (101,'Own staff','tst11','Сотрудник','a',ARRAY['b']),
                       (102,'Other staff','tst12','Сотрудник','c',ARRAY[]::text[]),
                       (103,'Mixed staff','tst13','Сотрудник','a',ARRAY['c']),
                       (104,'Own staff B','tst14','Сотрудник','b',ARRAY[]::text[]);
                INSERT INTO web_sessions(token,user_id) VALUES ('fixture-tu',10)""")
        for module in (auth_helpers, users, core, auth):
            monkeypatch.setattr(module, "get_conn", connect)
        monkeypatch.setattr(employee_first_login, "enabled", lambda:False)
        monkeypatch.setenv("WOKKER_PORTAL_PILOT","1")
        monkeypatch.setenv("WOKKER_PORTAL_PRIMARY","1")
        monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET","8f"*32)

        async def current(request):
            token = request.cookies.get(portal_session.PORTAL_COOKIE_NAME)
            uid = auth_helpers._sync_get_session_user(token) if token else None
            return auth_helpers._sync_get_user(uid) if uid else None

        monkeypatch.setattr(portal_session,"get_portal_session_user",current)
        async def scenario():
            app=web.Application()
            app.add_routes(auth.routes)
            app.add_routes(core.routes)
            app.add_routes(users.routes)
            portal = {"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN,
                      "Sec-Fetch-Site":"same-origin","X-Wokker-Portal":"admin",
                      "Cookie":f"{portal_session.PORTAL_COOKIE_NAME}=fixture-tu"}
            bearer = {"Authorization":"Bearer fixture-tu"}
            async with TestClient(TestServer(app)) as client:
                for headers in (portal,bearer):
                    async def call(path, body=None):
                        return await client.post("/api/admin/"+path,headers=headers,json=body or {})
                    assert (await call("me")).status==200
                    response=await call("users")
                    assert response.status==200
                    staff=(await response.json())["users"]
                    assert {row["user_id"] for row in staff}=={101,104}
                    assert next(row for row in staff if row["user_id"]==101)["additional_restaurant_keys"]==["b"]
                    response=await call("restaurants")
                    info=await response.json()
                    assert {r["key"] for r in info["restaurants"]}=={"a","b"}
                    assert info["tu_candidates"]==[]
                    assert (await call("user/get",{"user_id":101})).status==200
                    for uid in (102,103):
                        assert (await call("user/get",{"user_id":uid})).status==403
                        assert (await call("user/update",{"user_id":uid,"updates":{"phone":"123"}})).status==403
                    assert (await call("user/update",{"user_id":101,"updates":{"phone":"123"}})).status==200
                    assert (await call("user/update",{"user_id":101,"updates":{"additional_restaurant_keys":["c"]}})).status==403
                    assert (await call("user/update",{"user_id":101,"updates":{"password":"a-password"}})).status==403
                    for path in ("audit","dashboard/summary","user/fire","user/restore","restaurant/status","restaurant/update"):
                        assert (await call(path,{"user_id":101,"key":"c"})).status==403
                    # Reassignment invalidates current scope on the next request.
                create = {"full_name":"Тестовый Работник","password":"fixture-password",
                          "position":"Сотрудник","restaurant_key":"a","additional_restaurant_keys":["b"]}
                assert (await client.post("/api/admin/user/create",headers=portal,json={**create,"restaurant_key":"c"})).status==403
                created = await client.post("/api/admin/user/create",headers=portal,json=create)
                assert created.status==200, await created.text()
                assert "password_hash" not in (await created.json())["user"]
                with connect() as db, db.cursor() as cur:
                    cur.execute("UPDATE restaurants SET territory_manager_id=20 WHERE key='b'")
                assert (await client.post("/api/admin/user/get",headers=portal,json={"user_id":101})).status==403
                assert (await client.post("/api/admin/user/update",headers=bearer,json={"user_id":104,"updates":{"phone":"no"}})).status==403
                with connect() as db, db.cursor() as cur:
                    cur.execute("""UPDATE users SET permissions='{"admin_access":true}' WHERE user_id=10""")
                assert (await client.post("/api/admin/users",headers=portal,json={})).status==200
                assert (await client.post("/api/admin/user/create",headers=bearer,json=create)).status==403
                with connect() as db, db.cursor() as cur:
                    cur.execute("UPDATE users SET permissions='{}' WHERE user_id=10")
                for headers in (portal,bearer):
                    assert (await client.post("/api/admin/me",headers=headers,json={})).status==403
                    assert (await client.post("/api/admin/users",headers=headers,json={})).status==403
                with connect() as db, db.cursor() as cur:
                    cur.execute("SELECT phone FROM users WHERE user_id=102")
                    assert cur.fetchone()[0] is None
                    cur.execute("SELECT additional_restaurant_keys FROM users WHERE user_id=101")
                    assert cur.fetchone()[0]==["b"]
                    cur.execute("DELETE FROM web_sessions WHERE token='fixture-tu'")
                for headers in (portal,bearer):
                    assert (await client.post("/api/admin/me",headers=headers,json={})).status==401
        asyncio.run(scenario())
    finally:
        with db_admin.cursor() as cur:
            cur.execute(f"DROP SCHEMA {schema} CASCADE")
        db_admin.close()
