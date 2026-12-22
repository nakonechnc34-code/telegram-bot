"""Role/HTTP gates; optional real PostgreSQL synthetic writes and scope."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from routes import mobile_medbooks as mod
from tests.test_workspace_postgres import workspace_db


def user(position="Специалист по стандартам", **more):
    return {"user_id":42, "position":position, "login":"abc42",
            "permissions":{"mobile_medbooks_network": True}, **more}


@pytest.mark.parametrize("role,admin,perms,expected",[
    ("Специалист по стандартам",True,{"mobile_medbooks_network":True},"network_edit"),
    ("Специалист по стандартам",False,{"control_view_all":True,"medbook_edit":True},None),
    ("Специалист по стандартам",False,{"mobile_medbooks_network":"true"},None),
    ("Территориальный управляющий",True,{},"territory_read"),
    ("HR",False,{},"network_read"),
    ("Руководитель проекта",False,{},"network_read"),
    ("Администратор",True,{"medbook_edit":True},None),
    ("Администратор",True,{"admin_access":True},None),
    ("Территориальный помощник",False,{},None),
    ("Аудитор",True,{"medbook_edit":True},None),
    ("Тайный гость",True,{"medbook_edit":True},None),
    ("Сотрудник",True,{"medbook_edit":True},None),
    ("Управляющий сменой",True,{"medbook_edit":True},None),
])
def test_role(monkeypatch,role,admin,perms,expected):
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED","1")
    assert mod.capability(user(role,is_admin=admin,permissions=perms))==expected
    assert mod.capability(user(role,is_admin=admin,permissions=perms,is_fired=True)) is None


def req(body,op="get",length=30):
    return SimpleNamespace(content_type="application/json",content_length=length,
        json=AsyncMock(return_value=body),match_info={"operation":op})


def test_api_gate_does_not_query_book_when_closed(monkeypatch):
    monkeypatch.delenv("WOKKER_MOBILE_MEDBOOKS_ENABLED",raising=False)
    never=AsyncMock(side_effect=AssertionError("Must not query"))
    monkeypatch.setattr(mod,"_run",never)
    denied=asyncio.run(mod.serve(req({"id":4}), user()))
    assert denied.status==404 and "no-store" in denied.headers["Cache-Control"]
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED","1")
    assert asyncio.run(mod.serve(req({"id":4}),user("Сотрудник"))).status==403
    assert asyncio.run(mod.serve(req({},length=1025),user())).status==400
    assert never.await_count==0


def test_service_writes_only_one_key_and_logs_metadata(workspace_db,monkeypatch):
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED","1")
    monkeypatch.setattr(mod,"get_conn",workspace_db)
    monkeypatch.setattr(mod,"_read_medbook_refs",lambda cur: ([{"id":10,"name":"Демо осмотр","validity_months":12}],[],[]))
    with workspace_db() as db, db.cursor() as cur:
        sql = (Path(__file__).parents[1] / "database/063_mobile_medbooks_audit.sql").read_text()
        cur.execute(sql)
        cur.execute(sql)   # controlled replay
        cur.execute("CREATE TABLE medbook_doctors (id integer PRIMARY KEY); INSERT INTO medbook_doctors VALUES (10)")
        cur.execute("""ALTER TABLE restaurants ADD COLUMN IF NOT EXISTS force_status text;
            INSERT INTO restaurants(key,name,territory_manager_id,force_status) VALUES('closed','Demo C',42,'closed');
            INSERT INTO users(user_id,full_name,position,restaurant_key,login,is_admin,is_super_admin,
              is_fired,permissions,medbook,citizenship_id) VALUES
              (42,'CI TU','Территориальный управляющий','a','aaa42',true,false,false,'{}','{}',NULL),
              (43,'CI Specialist','Специалист по стандартам','a','aaa43',true,false,false,
                '{"mobile_medbooks_network":true}','{}',NULL),
              (44,'CI HR','HR',NULL,'aaa44',false,false,false,'{}','{}',NULL),
              (46,'CI Project','Руководитель проекта',NULL,'aaa46',false,false,false,'{}','{}',NULL),
              (47,'CI Title Admin','Администратор',NULL,'aaa47',true,false,false,'{"medbook_edit":true}','{}',NULL),
              (45,'CI closed worker','Повар','closed','aaa45',false,false,false,'{}','{}',NULL);
            UPDATE users SET medbook='{"doctors":{"10":"07.06.2026","86":"08.06.2026"},"vaccines":{"2":"09.06.2026"}}'
            WHERE user_id=5;""")
    assert [i["id"] for i in mod.execute(42,"list",{})[1]["items"]]==[4]
    network=mod.execute(43,"list",{})[1]["items"]
    assert [i["id"] for i in network]==[4,5]
    assert all(set(row)=={"id","name","restaurant","status"} for row in network)
    assert [i["id"] for i in mod.execute(44,"list",{})[1]["items"]]==[4,5]
    for uid in (6,7,45,999):
        assert mod.execute(43,"get",{"id":uid})[0]==404
    assert mod.execute(42,"get",{"id":5})[0]==404
    for uid in (1,44,46):
        assert [i["id"] for i in mod.execute(uid,"list",{})[1]["items"]]==[4,5]
        assert mod.execute(uid,"get",{"id":5})[1]["editable"] is False
    assert mod.execute(47,"list",{})[0]==403
    assert mod.execute(43,"get",{"id":5})[1]["entries"][0]["date"]=="2026-06-07"
    change={"id":5,"section":"doctors","reference":10,"expected":"2026-06-07","date":"2026-06-08"}
    for uid in (1,42,44,46,47):
        assert mod.execute(uid,"date",change)[0]==403
    for extra,code in [({"reference":86},404),({"section":"files"},400),({"expected":"2026-06-06"},409),({"date":"2026-02-31"},400)]:
        assert mod.execute(43,"date",{**change,**extra})[0]==code
    assert mod.execute(43,"date",change)[0]==200
    assert mod.execute(43,"date",change)[0]==200
    with workspace_db() as db,db.cursor() as cur:
        cur.execute("SELECT medbook FROM users WHERE user_id=5")
        assert cur.fetchone()[0]=={"doctors":{"10":"08.06.2026","86":"08.06.2026"},"vaccines":{"2":"09.06.2026"}}
        cur.execute("SELECT actor_user_id,target_user_id FROM mobile_medbook_audit")
        assert cur.fetchall()==[(43,5)]
        cur.execute("SELECT count(*) FROM admin_audit")
        assert cur.fetchone()[0]==0
        cur.execute("UPDATE users SET permissions='{}' WHERE user_id=43")
        cur.execute("UPDATE users SET position='Повар' WHERE user_id=44")
        cur.execute("UPDATE users SET is_fired=true WHERE user_id=46")
    assert mod.execute(43,"date",change)[0]==403
    assert mod.execute(44,"list",{})[0]==403
    assert mod.execute(46,"get",{"id":5})[0]==403


def test_http_entry_points_reject_wrong_credentials_origin_and_host(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import portal_session, wokker_native
    from utils import wokker_native_token
    import time

    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED","1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET","ab"*32)
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_SESSION_SECRET","cd"*32)
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ENABLED","1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ALL_STAFF","1")
    actor = user()
    monkeypatch.setattr(portal_session,"_sync_get_session_user",lambda key: actor["user_id"] if key else None)
    monkeypatch.setattr(portal_session,"_sync_get_user",lambda uid: actor)
    monkeypatch.setattr(wokker_native,"_sync_get_session_user",lambda key: actor["user_id"] if key else None)
    monkeypatch.setattr(wokker_native,"_sync_get_user",lambda uid: actor)
    seen=[]
    def execute(uid,op,body):
        seen.append((uid,op,body))
        return 200,{"items":[]}
    monkeypatch.setattr(mod,"execute",execute)
    app=web.Application()
    mod.register_pwa_medbooks(app,Path(__file__).parents[1]/"frontend",portal_session.is_portal_host)
    wokker_native.register_wokker_native(app)
    site={"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN}
    marked = portal_session.PORTAL_COOKIE_NAME+"=m."+"a"*43
    plain = portal_session.PORTAL_COOKIE_NAME+"="+"a"*43
    token = wokker_native_token.issue(int(time.time()))
    pwa="/api/portal/employee/mobile/medbooks/list"
    native="/api/wokker/native/v1/medbooks/list"
    async def visit():
        async with TestClient(TestServer(app)) as client:
            for uri,h,status in [
                (pwa,{**site,"Cookie":marked},200),
                (pwa,{**site,"Cookie":plain},401),
                (pwa,{**site,"Cookie":marked,"Origin":"https://external.invalid"},401),
                (pwa,{**site,"Cookie":marked,"Sec-Fetch-Site":"cross-site"},401),
                (pwa,{**site,"Authorization":"Bearer "+token},401),
                (pwa,{**site,"Host":"external.invalid","Cookie":marked},401),
                (native,{**site,"Authorization":"Bearer "+token},200),
                (native,{**site,"Cookie":marked},401),
                (native,{**site,"Host":"external.invalid","Authorization":"Bearer "+token},404),
            ]:
                async with client.post(uri,json={},headers=h) as r:
                    assert r.status==status
                    assert "no-store" in r.headers["Cache-Control"]
            # No file operation is wired even with a valid privileged session.
            for path, headers in ((pwa, {**site, "Cookie": marked}),
                                  (native, {**site, "Authorization": "Bearer " + token})):
                for operation in ("upload", "download", "delete", "attachments"):
                    file_path = path.removesuffix("list") + operation
                    async with client.post(file_path, data=b"synthetic-file", headers=headers) as r:
                        assert r.status == 404
                    async with client.get(file_path + "/1", headers=headers) as r:
                        assert r.status == 404
    asyncio.run(visit())
    assert seen==[(42,"list",{}),(42,"list",{})]


def test_admin_and_mobile_reject_each_others_stale_dates(workspace_db, monkeypatch):
    from routes import medbooks as admin

    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED","1")
    monkeypatch.setattr(mod,"get_conn",workspace_db)
    monkeypatch.setattr(admin,"get_admin_user",AsyncMock(return_value=(
        {"user_id":1,"position":"HR","is_admin":True,"is_super_admin":True},None,
    )))
    fixture = ([{"id":10,"name":"Синтетический осмотр","validity_months":12}],[],[])
    monkeypatch.setattr(mod,"_read_medbook_refs",lambda cur: fixture)
    monkeypatch.setattr(admin,"_sync_get_medbook_refs",lambda: fixture)
    with workspace_db() as db,db.cursor() as cur:
        cur.execute((Path(__file__).parents[1]/"database/063_mobile_medbooks_audit.sql").read_text())
        cur.execute("""ALTER TABLE restaurants ADD COLUMN IF NOT EXISTS force_status text;
            CREATE TABLE medbook_doctors (id integer PRIMARY KEY);
            INSERT INTO medbook_doctors VALUES (10);
            INSERT INTO users(user_id,full_name,position,restaurant_key,login,is_admin,is_super_admin,
               is_fired,permissions,medbook,citizenship_id) VALUES
               (43,'CI Specialist','Специалист по стандартам','a','aaa43',true,false,false,
                '{"mobile_medbooks_network":true}','{}',NULL);
            UPDATE users SET medbook='{"doctors":{"10":"07.06.2026","86":"08.06.2026"},"vaccines":{"2":"09.06.2026"}}'
            WHERE user_id=5;""")
    def admin_read(uid=5):
        response = asyncio.run(admin.handle_admin_medbook_get(req({"user_id":uid})))
        assert response.status==200
        import json
        return json.loads(response.text)
    def admin_save(book, revision=None, uid=5):
        payload={"user_id":uid,"medbook":book}
        if revision is not None:
            payload["revision"]=revision
        return asyncio.run(admin.handle_admin_medbook_save(req(payload)))

    initially = admin_read()
    # While an Admin editor is open, mobile edits the same and only that date.
    assert mod.execute(43,"date",{"id":5,"section":"doctors","reference":10,
                                 "expected":"2026-06-07","date":"2026-06-08"})[0]==200
    initially["medbook"]["doctors"]["10"]="10.06.2026"
    stale = admin_save(initially["medbook"],initially["revision"])
    assert stale.status==409 and "medbook_reload_required" in stale.text
    assert admin_save(initially["medbook"]).status==409
    current = admin_read()
    assert current["medbook"]["doctors"]["10"]=="08.06.2026"
    old_mobile = mod.execute(43,"get",{"id":5})[1]["entries"][0]["date"]
    # Now reverse: mobile editor is open while a freshly reopened Admin saves.
    current["medbook"]["doctors"]["10"]="10.06.2026"
    assert admin_save(current["medbook"],current["revision"]).status==200
    assert mod.execute(43,"date",{"id":5,"section":"doctors","reference":10,
                                 "expected":old_mobile,"date":"2026-06-11"})[0]==409
    assert admin_read()["medbook"]=={"doctors":{"10":"10.06.2026","86":"08.06.2026"},"vaccines":{"2":"09.06.2026"}}
    assert admin_save(current["medbook"],current["revision"],uid=99999).status==404
    with workspace_db() as db,db.cursor() as cur:
        cur.execute("SELECT actor_user_id,target_user_id FROM mobile_medbook_audit")
        assert cur.fetchall()==[(43,5)]
    # Old standalone Admin still works in the dark rollout mode.
    monkeypatch.delenv("WOKKER_MOBILE_MEDBOOKS_ENABLED")
    assert admin_save(current["medbook"]).status==200


def test_search_precedes_pagination_and_filter_obeys_scope(workspace_db, monkeypatch):
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED","1")
    monkeypatch.setattr(mod,"get_conn",workspace_db)
    monkeypatch.setattr(mod,"_read_medbook_refs",lambda cur: ([],[],[]))
    with workspace_db() as db,db.cursor() as cur:
        cur.execute("""ALTER TABLE restaurants ADD COLUMN IF NOT EXISTS force_status text;
            INSERT INTO restaurants(key,name,territory_manager_id,force_status) VALUES('closed','Do not reveal',42,'closed');
            INSERT INTO users(user_id,full_name,position,restaurant_key,login,is_admin,is_super_admin,
               is_fired,permissions,medbook,citizenship_id) VALUES
               (42,'CI TU','Территориальный управляющий','a','aaa42',true,false,false,'{}','{}',NULL),
               (43,'CI Specialist','Специалист по стандартам','a','aaa43',true,false,false,
                '{"mobile_medbooks_network":true}','{}',NULL),
               (44,'ZZ Целевая запись А','Cook','a','aaa44',false,false,false,'{}','{}',NULL),
               (45,'ZZ Целевая запись Б','Cook','b','aaa45',false,false,false,'{}','{}',NULL),
               (46,'ZZ Целевая запись закрытая','Cook','closed','aaa46',false,false,false,'{}','{}',NULL);
            INSERT INTO users(user_id,full_name,position,restaurant_key,login,is_admin,is_super_admin,
               is_fired,permissions,medbook) SELECT 100+i,'A filler '||i,'Cook','a','x'||i,
               false,false,false,'{}','{}' FROM generate_series(1,35) AS i;""")
    first = mod.execute(43,"list",{})[1]
    assert len(first["items"])==30 and first["next_offset"]==30
    assert {44,45}.isdisjoint(row["id"] for row in first["items"])
    both = mod.execute(43,"list",{"query":"Целевая"})[1]
    assert {row["id"] for row in both["items"]}=={44,45}
    assert [r["key"] for r in both["restaurants"]]==["a","b"]
    in_b = mod.execute(43,"list",{"query":"Целевая","restaurant":"b"})[1]
    assert [row["id"] for row in in_b["items"]]==[45] and in_b["next_offset"] is None
    limited = mod.execute(42,"list",{"query":"Целевая"})[1]
    assert [row["id"] for row in limited["items"]]==[44]
    assert [r["key"] for r in limited["restaurants"]]==["a"]
    narrowed = mod.execute(42,"list",{"query":"Целевая","restaurant":"b"})[1]
    assert narrowed["items"]==[] and [r["key"] for r in narrowed["restaurants"]]==["a"]
    assert mod.execute(43,"list",{"restaurant":"closed"})[1]["items"]==[]
    assert mod.execute(43,"list",{"query":"%"})[1]["items"]==[]  # literal substring, not wildcard
    for patch in ({"query":[]},{"query":"x"*81},{"restaurant":23},{"query":"A\nB"}):
        assert mod.execute(43,"list",patch)[0]==400


def test_desktop_portal_button_read_only_and_no_admin_grant(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import portal_pilot, portal_session

    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "ab" * 32)
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED", "1")
    actor = user("Территориальный управляющий", is_admin=False, permissions={})
    monkeypatch.setattr(portal_session, "_sync_get_session_user", lambda key: actor["user_id"] if key else None)
    monkeypatch.setattr(portal_session, "_sync_get_user", lambda uid: actor)
    seen = []

    def execute(uid, op, body):
        seen.append((uid, op, body))
        return 200, {"editable": True} if op == "get" else {"items": []}

    monkeypatch.setattr(mod, "execute", execute)
    app = web.Application()
    assert portal_pilot.register_portal_pilot(app)
    site = {"Host": portal_session.PORTAL_HOST, "Origin": portal_session.PORTAL_ORIGIN}
    desktop = dict(site, Cookie=portal_session.PORTAL_COOKIE_NAME + "=" + "a" * 43)
    mobile = dict(site, Cookie=portal_session.PORTAL_COOKIE_NAME + "=m." + "a" * 43)
    prefix = "/api/portal/employee/medbooks/"

    async def visit():
        async with TestClient(TestServer(app)) as client:
            for role in ("Территориальный управляющий", "HR специалист", "Руководитель проекта"):
                actor["position"] = role
                async with client.get("/api/portal/workspace", headers=desktop) as r:
                    modules = (await r.json())["connected_modules"]
                    assert modules["medbooks"] == "/medbooks"
                    assert "admin" not in modules
                async with client.get("/medbooks", headers=desktop) as r:
                    assert r.status == 200 and 'href="/"' in await r.text()
                    assert "no-store" in r.headers["Cache-Control"]
            actor["position"] = "Специалист по стандартам"
            actor["permissions"] = {"mobile_medbooks_network": True}
            async with client.post(prefix + "get", json={"id": 5}, headers=desktop) as r:
                assert r.status == 200
                assert (await r.json())["editable"] is True
            async with client.post(prefix + "date", json={}, headers=desktop) as r:
                assert r.status == 200
            async with client.post(prefix + "date", json={}, headers={**desktop, "Origin":"https://external.invalid"}) as r:
                assert r.status == 401
            actor["permissions"] = {}
            async with client.post(prefix + "date", json={}, headers=desktop) as r:
                assert r.status == 403
            actor["position"] = "HR"
            async with client.post(prefix + "date", json={}, headers=desktop) as r:
                assert r.status == 403
            actor["position"] = "Специалист по стандартам"
            actor["permissions"] = {"mobile_medbooks_network": True}
            for op in ("upload", "download", "attachments"):
                async with client.post(prefix + op, json={}, headers=desktop) as r:
                    assert r.status == 404
            for headers in (mobile, {**desktop, "Origin": "https://external.invalid"}, site):
                async with client.post(prefix + "list", json={}, headers=headers) as r:
                    assert r.status == 401
            for headers in (site, mobile):
                async with client.get("/medbooks", headers=headers) as r:
                    assert r.status == 404
            async with client.get("/mobile/medbooks", headers=desktop) as r:
                assert r.status == 404
            async with client.get("/mobile/medbooks", headers=mobile) as r:
                assert r.status == 200 and 'href="/mobile"' in await r.text()
            actor["position"] = "Тайный гость"
            async with client.get("/medbooks", headers=desktop) as r:
                assert r.status == 404
            async with client.post(prefix + "list", json={}, headers=desktop) as r:
                assert r.status == 401
            actor["position"] = "Сотрудник"
            async with client.get("/api/portal/workspace", headers=desktop) as r:
                assert "medbooks" not in (await r.json())["connected_modules"]
            async with client.post(prefix + "list", json={}, headers=desktop) as r:
                assert r.status == 403
            actor["position"] = "Территориальный управляющий"
            monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED", "0")
            async with client.get("/api/portal/workspace", headers=desktop) as r:
                assert "medbooks" not in (await r.json())["connected_modules"]
            async with client.get("/medbooks", headers=desktop) as r:
                assert r.status == 404
            async with client.post(prefix + "list", json={}, headers=desktop) as r:
                assert r.status == 404

    asyncio.run(visit())
    assert seen == [(42, "get", {"id": 5}), (42, "date", {})]
