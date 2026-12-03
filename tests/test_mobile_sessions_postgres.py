"""Full router and PostgreSQL exercise on the disposable mobile CI database."""
import asyncio
import base64
import hashlib
import io
import json
import os
import secrets
import string

from aiohttp.test_utils import TestClient, TestServer
from openpyxl import load_workbook
from PIL import Image
import pytest


DSN = "postgresql://mobile_ci:mobile_ci_fixture@127.0.0.1:54329/wokker_mobile_test"
PREFIX = "/api/mobile/v1"
PERIOD = {"date_from": "2026-01-01", "date_to": "2026-01-31"}
pytestmark = pytest.mark.skipif(os.getenv("MOBILE_TEST_DSN") != DSN, reason="isolated mobile DB required")


async def fixture(conn):
    from utils.security import hash_password

    segment = secrets.token_hex(4)
    restaurants = {name: f"mobile-{segment}-{name}" for name in ("own", "foreign", "closed")}
    for label, key in restaurants.items():
        await conn.execute("""
            INSERT INTO restaurants(key,name,force_status) VALUES($1,$2,$3)
        """, key, label, "closed" if label == "closed" else "open")
    await conn.execute("INSERT INTO restaurants(key,name) VALUES('office','Офис') ON CONFLICT DO NOTHING")

    prefix = "".join(secrets.choice(string.ascii_lowercase) for _ in range(3))
    password = secrets.token_hex(14)
    roles = {
        "super_admin": ("Директор", True, True, {}),
        "hr": ("HR", True, False, {"control_access": True}),
        "territory": ("Территориальный управляющий", True, False,
                      {"sales_access": True, "timesheet_access": True, "control_access": True, "control_view_all": True}),
        "shift": ("Управляющий сменой", True, False, {"control_access": True, "control_view_all": True, "sales_access": True}),
        "employee": ("Сотрудник", False, False, {}),
        "guest": ("Тайный гость", False, False, {"control_access": True, "sales_access": True}),
        "other": ("Сотрудник", False, False, {}),
    }
    users = {}
    for number, (role, (position, admin, super_admin, perms)) in enumerate(roles.items(), 1):
        login = prefix + f"{number:02}"
        name = f"Синтетический {segment} {role}"
        # The guest shifts are on one site, but access is based on check assignment.
        restaurant = restaurants["foreign" if role == "other" else "own"]
        uid = await conn.fetchval("""
            INSERT INTO users(login,password_hash,full_name,position,restaurant_key,is_admin,is_super_admin,permissions)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8) RETURNING user_id
        """, login, hash_password(password), name, position, restaurant, admin, super_admin, json.dumps(perms))
        users[role] = {"id": uid, "login": login, "password": password, "name": name}
    await conn.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key=ANY($2::text[])",
                       users["territory"]["id"], [restaurants["own"], restaurants["closed"]])

    for category in ("audit", "mystery_guest"):
        title = f"Проверка {segment} {category}"
        template = await conn.fetchval("INSERT INTO control_templates(title,created_by) VALUES($1,$2) RETURNING id",
                                      title, users["super_admin"]["id"])
        definition = {"title": title, "category": category, "sections": [
            {"title": "Секция", "questions": [{"type": "yes_no_na", "text": "Вопрос", "weight": 1}]}
        ]}
        restaurants[category + "_version"] = await conn.fetchval("""
            INSERT INTO control_template_versions(template_id,version,definition)
            VALUES($1,1,$2) RETURNING id
        """, template, json.dumps(definition))
    checks = {}
    for case in ("own", "foreign", "closed", "guest"):
        checks[case] = await conn.fetchval("""
            INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at,completed_at,score,answers,guest_id)
            VALUES($1,$2,$3,now()+interval '1 day',now(),100,'{}',$4) RETURNING id
        """, restaurants["own" if case == "guest" else case],
             restaurants["mystery_guest_version" if case == "guest" else "audit_version"],
             users["super_admin"]["id"], users["guest"]["id"] if case == "guest" else None)

    import_id = await conn.fetchval("""
        INSERT INTO sales_imports(restaurant_key,filename,file_path,status)
        VALUES($1,'synthetic.xlsx','fixture','completed') RETURNING id
    """, restaurants["closed"])
    await conn.execute("""
        INSERT INTO sales_records(import_id,restaurant_key,sale_date,product_name,quantity,total_amount)
        VALUES($1,$2,'2026-01-15','Синтетическая выручка',1,27)
    """, import_id, restaurants["closed"])
    for role, location in (("employee", "own"), ("other", "foreign")):
        key, uid, name = restaurants[location], users[role]["id"], users[role]["name"]
        await conn.execute("""
            INSERT INTO timesheet_approvals(restaurant_key,month_start,status,revision)
            VALUES($1,'2026-01-01','approved',1)
        """, key)
        await conn.execute("""
            INSERT INTO timesheet_approval_history(restaurant_key,month_start,revision,previous_status,new_status)
            VALUES($1,'2026-01-01',1,'pending','approved')
        """, key)
        await conn.execute("""
            INSERT INTO timesheet_accrual_snapshots(
                restaurant_key,month_start,revision,user_id,full_name,position,restaurant_name,rate,worked_minutes,total_salary)
            VALUES($1,'2026-01-01',1,$2,$3,'Сотрудник',$1,300,480,2400)
        """, key, uid, name)
    return users, restaurants, checks


def auth(token):
    return {"Authorization": "Bearer " + token}


async def request(client, method, path, status, *, token=None, **options):
    async with client.request(method, path, headers=auth(token) if token else {}, **options) as response:
        payload = await (response.json() if response.content_type == "application/json" else response.read())
        assert response.status == status, (path, response.status, payload if response.status >= 400 else "")
        if path.startswith(PREFIX) or token and len(token) == 47 and token.startswith("wma_"):
            assert response.headers["Cache-Control"] == "no-store"
        return payload


async def login(client, user, status=200, path=PREFIX + "/session/login"):
    return await request(client, "POST", path, status,
                         json={key: user[key] for key in ("login", "password")})


async def control_audit(client, pool, users, restaurants, checks):
    tokens = {role: (await login(client, users[role]))["access_token"]
              for role in ("super_admin", "hr", "territory", "shift", "employee", "guest")}

    async def control(path, body=None, *, status=200, role="territory"):
        return await request(client, "POST", "/api/control/" + path, status, token=tokens[role], json=body or {})

    template = await pool.fetchval("INSERT INTO control_templates(title,created_by) VALUES($1,$2) RETURNING id",
                                   "Мобильный аудит с чеком", users["super_admin"]["id"])
    definition = {"title": "Мобильный аудит с чеком", "category": "audit", "receipt_required": True, "sections": [
        {"title": "Зал", "questions": [{"type": "yes_no_na", "text": "Чистый стол", "weight": 1,
          "required": True, "comment_required": True, "photo_required": True, "create_task": True}]}
    ]}
    await pool.execute("INSERT INTO control_template_versions(template_id,version,definition) VALUES($1,1,$2)",
                       template, json.dumps(definition))
    catalog = await control("checks/self-catalog")
    assert {row["key"] for row in catalog["restaurants"]} == {restaurants["own"]}
    assert any(row["id"] == template for row in catalog["templates"])
    assert not any(row["id"] == template for row in (await control("checks/self-catalog", role="guest"))["templates"])
    await control("checks/self-catalog", role="employee", status=403)
    payload = {"restaurant_key": restaurants["foreign"], "template_id": template, "version": 1}
    await control("checks/self-start", payload, status=404)
    await control("checks/self-start", dict(payload, restaurant_key=restaurants["closed"]), status=404, role="super_admin")
    await control("checks/self-start", dict(payload, restaurant_key="office"), status=404, role="super_admin")
    await control("checks/self-start", dict(payload, restaurant_key=restaurants["own"]), status=404, role="guest")
    payload["restaurant_key"] = restaurants["own"]
    cid = (await control("checks/self-start", payload, status=201))["check"]["id"]
    assert (await control("checks/self-start", payload))["check"]["id"] == cid
    case = {"id": cid}
    for role in ("super_admin", "hr", "shift", "guest"):
        await control("checks/draft", case, role=role, status=404)
    initial = await control("checks/draft", case)
    assert initial["draft"] is None
    answer = {"value": "no", "comment": "Синтетическое замечание"}
    draft = {"answers": {"0:0": answer}, "comments": {"0:0": answer["comment"]}, "index": 0}
    saved = await control("checks/draft/save", dict(case, revision=initial["revision"], draft=draft))
    await control("checks/draft/save", dict(case, revision=initial["revision"], draft=draft), status=409)
    assert (await control("checks/draft", case))["draft"] == draft

    photo = io.BytesIO()
    Image.new("RGB", (480, 320), "tan").save(photo, "PNG")
    upload = dict(case, question_key="0:0", gallery_slot=5, revision=saved["revision"],
                  request_id=secrets.token_hex(16), photo=base64.b64encode(photo.getvalue()).decode())
    photo_headers = {**auth(tokens["territory"]), "Content-Type": "application/octet-stream",
                     "X-Control-Check-Id": str(cid), "X-Control-Question-Key": "0:0",
                     "X-Control-Gallery-Slot": "5", "X-Control-Revision": str(saved["revision"]),
                     "X-Control-Request-Id": upload["request_id"]}
    async with client.post("/api/control/checks/photo", data=photo.getvalue(), headers=photo_headers) as response:
        assert response.status == 200
        result = await response.json()
    assert await control("checks/photo", upload) == result
    original = await control("checks/draft/photo", dict(case, photo_id=str(result["id"])))
    thumbnail = await control("checks/draft/photo", dict(case, photo_id=str(result["id"]), thumbnail=True))
    assert Image.open(io.BytesIO(original)).size == (480, 320)
    assert Image.open(io.BytesIO(thumbnail)).size == (240, 160)
    await control("checks/draft/photo", dict(case, photo_id=str(result["id"])), role="guest", status=404)

    receipt = io.BytesIO()
    Image.frombytes("RGB", (600, 400), os.urandom(600 * 400 * 3)).save(receipt, "PNG")
    content = receipt.getvalue()
    assert len(content) > 512 * 1024
    receipt_key = secrets.token_hex(16)
    headers = {**auth(tokens["territory"]), "Content-Type": "application/octet-stream",
               "X-Control-Check-Id": str(cid), "X-Control-Upload-Length": str(len(content)), "X-Control-Receipt-Key": receipt_key}
    async def chunk(offset):
        chunk_headers = {**headers, "X-Control-Chunk-Offset": str(offset)}
        if offset:
            chunk_headers["X-Control-Finalize-Upload"] = "1"
        async with client.post("/api/control/checks/draft/receipt", data=content[offset:offset + 512 * 1024],
                               headers=chunk_headers) as response:
            assert response.status == 200
            return await response.json()
    assert await chunk(0) == await chunk(0) == {"offset": 512 * 1024}
    assert await chunk(512 * 1024) == await chunk(512 * 1024) == {"offset": len(content), "receipt_key": receipt_key}
    staged = dict(case, expected_key=None, receipt_key=receipt_key, upload_length=len(content))
    assert await control("checks/draft/receipt", staged) == await control("checks/draft/receipt", staged)
    assert (await control("checks/draft", case))["receipt_key"] == receipt_key
    finish = dict(case, revision=result["revision"], answers=draft["answers"], receipt_key=receipt_key)
    assert await control("checks/complete", finish) == {"score": 0.0, "violations": 1}
    await control("checks/complete", finish, status=409)
    assert await pool.fetchval("SELECT count(*) FROM control_tasks WHERE check_id=$1", cid) == 1
    stored_receipt = await pool.fetchval("SELECT content FROM control_check_receipts WHERE check_id=$1", cid)
    assert Image.open(io.BytesIO(stored_receipt)).size == (600, 400)
    report = (await control("checks/operational", case))["report"]
    assert report["violations"][0]["comment"] == answer["comment"] and report["auditor_identity"] == "hidden"
    assert (await control("checks/operational/pdf", case)).startswith(b"%PDF-")
    await control("checks/report/photo", {"id": checks["own"], "photo_id": str(result["id"])}, status=404)
    await control("checks/operational/pdf", case, status=404, role="guest")
    task = await pool.fetchval("UPDATE control_tasks SET assignee_id=$1 WHERE check_id=$2 RETURNING id", users["territory"]["id"], cid)
    assert task in {item["id"] for item in (await control("tasks"))["tasks"]}
    await control("tasks/evidence", {"id": task}, status=404, role="shift")
    assert (await control("tasks/change", {"id": task, "action": "start"}))["status"] == "in_progress"
    submitted = {"id": task, "action": "submit", "comment": "Синтетическое устранение", "photo": upload["photo"]}
    assert (await control("tasks/change", submitted))["status"] == "review"
    await control("tasks/change", submitted, status=409)
    evidence = (await control("tasks/evidence", {"id": task}))["after"]
    assert len(evidence) == 1
    await control("tasks/evidence/photo", {"id": task, "kind": "after", "photo_id": evidence[0]["id"]}, status=404, role="shift")
    assert (await control("tasks/evidence/photo", {"id": task, "kind": "after", "photo_id": evidence[0]["id"]}))[:4] == b"\x89PNG"


async def authorization(client, pool, users, restaurants, checks):
    tokens = {role: (await login(client, user))["access_token"] for role, user in users.items()}
    for role, token in tokens.items():
        profile = await request(client, "GET", PREFIX + "/me", 200, token=token)
        assert profile["role"] == ("employee" if role == "other" else role)
        modules = profile["modules"]
        assert modules["control"] is (role not in ("employee", "other"))
        assert modules["sales"] is (role in ("super_admin", "territory", "shift"))
        assert modules["timesheet"] is (role in ("super_admin", "hr", "territory"))
        assert modules["workspace"] is (role != "guest")
        assert modules["personal_timesheet"] is (role != "guest")
        for module, rows in profile["restaurants"].items():
            keys = {row["key"] for row in rows}
            assert restaurants["closed"] not in keys
            if module != "timesheet":
                assert "office" not in keys
            if module == "timesheet" and role in ("super_admin", "hr"):
                assert "office" in keys
            if role in ("territory", "shift") and modules[module]:
                assert keys == {restaurants["own"]}
        if role == "guest":
            assert profile["profile"] == {"display_name": "Тайный гость"}
            assert all(not rows for rows in profile["restaurants"].values())
    for role in ("super_admin", "hr", "territory", "shift", "guest"):
        visible = await request(client, "POST", "/api/control/checks", 200, token=tokens[role], json={})
        ids = {row["id"] for row in visible["checks"]}
        assert checks["closed"] not in ids
        assert (checks["foreign"] in ids) is (role in ("super_admin", "hr"))
        assert (checks["own"] in ids) is (role != "guest")
        if role == "guest":
            assert ids == {checks["guest"]}
    for role in ("territory", "shift", "guest"):
        await request(client, "POST", "/api/control/checks/operational/pdf", 404,
                      token=tokens[role], json={"id": checks["foreign"]})
    await request(client, "POST", "/api/control/settings", 403, token=tokens["super_admin"], json={})
    await request(client, "POST", "/api/admin/users", 401, token=tokens["super_admin"], json={})
    await request(client, "POST", "/api/sales/export", 403, token=tokens["shift"],
                  json={"restaurant_key": restaurants["foreign"]})
    current = await request(client, "POST", "/api/sales/restaurants", 200, token=tokens["territory"], json={})
    assert [row["key"] for row in current["data"]] == [restaurants["own"]]
    historical = await request(client, "POST", "/api/sales/restaurants", 200, token=tokens["territory"], json=PERIOD)
    assert [row["key"] for row in historical["data"]] == [restaurants["closed"]]
    export = "/api/timesheet/export_excel"
    await request(client, "GET", export, 403, token=tokens["employee"], params=PERIOD)
    await request(client, "GET", export, 403, token=tokens["guest"], params={**PERIOD, "only_me": "true"})
    data = await request(client, "GET", export, 200, token=tokens["employee"],
                         params={**PERIOD, "only_me": "true", "user_id": users["other"]["id"]})
    workbook = load_workbook(io.BytesIO(data), read_only=True)
    try:
        assert [row[0] for row in list(workbook.active.values)[1:]] == [users["employee"]["name"]]
    finally:
        workbook.close()
    await request(client, "POST", "/api/timesheet/save_cell", 403, token=tokens["super_admin"], json={})
    legacy = "wma_" + secrets.token_urlsafe(45)
    await pool.execute("INSERT INTO sales_sessions(token_hash,user_id) VALUES($1,$2)",
                       hashlib.sha256(legacy.encode()).hexdigest(), users["super_admin"]["id"])
    await request(client, "POST", "/api/sales/me", 200, token=legacy, json={})
    await request(client, "GET", PREFIX + "/me", 401, token=legacy)
    web = await login(client, users["super_admin"], path="/api/admin/login")
    await request(client, "GET", PREFIX + "/me", 401, token=web["token"])
    await request(client, "POST", "/api/admin/me", 200, token=web["token"], json={})
    await request(client, "POST", "/api/admin/mobile-access", 401, token=tokens["super_admin"],
                  json={"user_id": users["employee"]["id"], "blocked": True})
    await request(client, "POST", "/api/admin/mobile-access", 200, token=web["token"],
                  json={"user_id": users["employee"]["id"], "blocked": True})
    await request(client, "GET", PREFIX + "/me", 401, token=tokens["employee"])
    await login(client, users["employee"], 401)
    await request(client, "POST", "/api/admin/mobile-access", 200, token=web["token"],
                  json={"user_id": users["employee"]["id"], "blocked": False})
    await request(client, "GET", PREFIX + "/me", 401, token=tokens["employee"])
    await pool.execute("UPDATE restaurants SET territory_manager_id=NULL WHERE key=$1", restaurants["own"])
    await request(client, "GET", PREFIX + "/me", 401, token=tokens["territory"])



async def workspace_access(client, pool, users, restaurants, checks):
    labels = {"own": "Свой материал", "foreign": "Чужой материал", "closed": "Скрытый материал"}
    for kind in ("news", "standards"):
        async with pool.acquire() as conn:
            for fixture, title in labels.items():
                await conn.execute(f"""
                    INSERT INTO {kind}(title,body,restaurant_key,status) VALUES($1,'<p>Памятка</p>',$2,'published')
                """, title, restaurants[fixture])
            await conn.execute(f"INSERT INTO {kind}(title,body,status) VALUES('Публикация компании','Материал','published')")
            await conn.execute(f"INSERT INTO {kind}(title,body,status) VALUES('Черновик','Материал','pending')")
            await conn.execute(f"""
                INSERT INTO {kind}(title,body,restaurant_key,status) VALUES('Материал офиса','Материал','office','published')
            """)

    task_id = await pool.fetchval("""
        INSERT INTO control_tasks(check_id,question_key,description,assignee_id)
        VALUES($1,'0:0','Служебная задача',$2) RETURNING id
    """, checks["own"], users["shift"]["id"])
    await pool.execute("""
        INSERT INTO control_notifications(recipient_id,restaurant_key,event_kind,source_id)
        VALUES($1,$2,'task_assigned',$3)
    """, users["shift"]["id"], restaurants["own"], task_id)
    await pool.execute("""
        INSERT INTO control_notifications(recipient_id,restaurant_key,event_kind,source_id)
        VALUES($1,$2,'check_assigned',$3),($1,$4,'check_assigned',$5)
    """, users["shift"]["id"], restaurants["own"], checks["guest"], restaurants["foreign"], checks["foreign"])

    path = PREFIX + "/workspace/"
    for role, user in users.items():
        token = (await login(client, user))["access_token"]
        me = await request(client, "GET", PREFIX + "/me", 200, token=token)
        sees_team = role in ("super_admin", "hr", "territory", "shift")
        assert me["sections"]["people"] is sees_team
        if role == "guest":
            for section in ("home", "people", "restaurants", "standards", "sales", "timesheet", "personal_timesheet"):
                await request(client, "GET", path + section, 403, token=token)
            assigned = await request(client, "GET", path + "control", 200, token=token)
            assert len(assigned["checks"]) == 1
            assert set(assigned["checks"][0]) == {"title", "restaurant", "due_at", "complete"}
            continue
        home = await request(client, "GET", path + "home", 200, token=token)
        standards = await request(client, "GET", path + "standards", 200, token=token)
        standard_titles = {item["title"] for item in standards["standards"]}
        assert "Публикация компании" in standard_titles
        assert labels["closed"] not in standard_titles
        assert "Черновик" not in standard_titles
        assert "Материал офиса" not in standard_titles
        assert (labels["foreign"] in standard_titles) is (role in ("super_admin", "hr", "other"))
        assert (labels["own"] in standard_titles) is (role != "other")
        assert ("metrics" in home) is sees_team
        data = await request(client, "GET", path + "people", 200 if sees_team else 403, token=token)
        if sees_team:
            names = {item["name"] for item in data["people"]}
            assert users["guest"]["name"] not in names
            assert set(data["people"][0]) == {"name", "position", "restaurant"}
            assert (users["other"]["name"] in names) is (role in ("super_admin", "hr"))
        if role == "shift":
            assert [item["title"] for item in home["tasks"]] == ["Служебная задача"]
            assert [item["kind"] for item in home["notifications"]] == ["task_assigned"]
        if role == "super_admin":
            current = await request(client, "GET", path + "restaurants", 200, token=token)
            assert {item["name"] for item in current["restaurants"]}.isdisjoint({"closed", "Офис"})
            timesheet = await request(client, "GET", path + "timesheet", 200, token=token)
            assert "Офис" in {item["name"] for item in timesheet["restaurants"]}
        if not me["modules"]["sales"]:
            await request(client, "GET", path + "sales", 403, token=token)
    await request(client, "GET", path + "home", 401)

async def lifecycle(client, pool, users):
    user = users["employee"]
    first = await login(client, user)
    access, refresh = first["access_token"], first["refresh_token"]
    await request(client, "GET", PREFIX + "/me", 401, token=refresh)
    await request(client, "GET", PREFIX + "/me", 401, token=access[:-1] + ("A" if access[-1] != "A" else "B"))
    await request(client, "POST", PREFIX + "/session/refresh", 401, json={"refresh_token": access})
    await request(client, "GET", PREFIX + "/me", 401, params={"token": access})
    rotated = await request(client, "POST", PREFIX + "/session/refresh", 200, json={"refresh_token": refresh})
    await request(client, "GET", PREFIX + "/me", 401, token=access)
    await request(client, "GET", PREFIX + "/me", 200, token=rotated["access_token"])
    await request(client, "POST", PREFIX + "/session/refresh", 401, json={"refresh_token": refresh})
    await request(client, "GET", PREFIX + "/me", 401, token=rotated["access_token"])

    pair = await login(client, user)
    other = await login(client, users["other"])
    async def concurrent_refresh():
        async with client.post(PREFIX + "/session/refresh", json={"refresh_token": pair["refresh_token"]}) as response:
            return response.status, await response.json()
    results = await asyncio.gather(concurrent_refresh(), concurrent_refresh())
    assert sorted(status for status, _ in results) == [200, 401]
    winner = next(body for status, body in results if status == 200)
    await request(client, "GET", PREFIX + "/me", 401, token=winner["access_token"])
    await request(client, "GET", PREFIX + "/me", 200, token=other["access_token"])
    await request(client, "POST", PREFIX + "/session/logout", 200, json={"refresh_token": other["refresh_token"]})
    await request(client, "GET", PREFIX + "/me", 401, token=other["access_token"])

    fresh = await login(client, user)
    await pool.execute("UPDATE mobile_sessions SET access_expires_at=now()-interval '1 second' WHERE user_id=$1",
                       user["id"])
    await request(client, "GET", PREFIX + "/me", 401, token=fresh["access_token"])
    await request(client, "POST", PREFIX + "/session/refresh", 200, json={"refresh_token": fresh["refresh_token"]})
    for field in ("permissions", "password_hash", "is_fired"):
        fresh = await login(client, user)
        changes = {
            "permissions": """UPDATE users SET permissions='{"control_access":true}' WHERE user_id=$1""",
            "password_hash": """UPDATE users SET password_hash='replaced' WHERE user_id=$1""",
            "is_fired": """UPDATE users SET is_fired=true WHERE user_id=$1""",
        }
        original = await pool.fetchval("SELECT password_hash FROM users WHERE user_id=$1", user["id"])
        await pool.execute(changes[field], user["id"])
        await request(client, "GET", PREFIX + "/me", 401, token=fresh["access_token"])
        await request(client, "POST", PREFIX + "/session/refresh", 401, json={"refresh_token": fresh["refresh_token"]})
        if field == "password_hash":
            await pool.execute("UPDATE users SET password_hash=$2 WHERE user_id=$1", user["id"], original)
    await login(client, user, 401)


def test_native_authentication_and_module_isolation(monkeypatch):
    from app import app, run_migrations
    import config
    import db

    # Refuse to run destructive test fixtures if the application's DSN differs.
    assert db.DB_URL == DSN
    monkeypatch.setattr(config, "ENABLE_MOBILE_SESSIONS", True)
    run_migrations()
    run_migrations()

    async def run():
        await db.init_async_pool()
        pool = db.get_pool()
        try:
            async with pool.acquire() as conn:
                users, restaurants, checks = await fixture(conn)
            async with TestClient(TestServer(app)) as client:
                await control_audit(client, pool, users, restaurants, checks)
                await workspace_access(client, pool, users, restaurants, checks)
                await authorization(client, pool, users, restaurants, checks)
                await lifecycle(client, pool, users)
        finally:
            await db.close_async_pool()
    asyncio.run(run())
