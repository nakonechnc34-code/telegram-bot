"""First login cannot create an application session with a starter password."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
import uuid

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg2
from psycopg2 import sql
import pytest

from routes import employee_first_login as route, portal_session as portal, users
from utils import employee_first_login as setup
from utils.security import hash_password, verify_password

_PERMANENT = "made by test worker only"
_HEADERS = {"Host": portal.PORTAL_HOST, "Origin": portal.PORTAL_ORIGIN}


def test_generated_initial_password_is_per_employee_and_is_not_a_normal_password():
    first, second = setup.issue(), setup.issue()
    assert len(first) == len(second) == 24 and first != second
    assert not verify_password(first, setup.PENDING_PASSWORD)
    assert not verify_password(setup.PENDING_PASSWORD, setup.PENDING_PASSWORD)
    assert verify_password(_PERMANENT, hash_password(_PERMANENT))


def test_http_requires_same_origin_and_never_issues_session_for_temporary(monkeypatch):
    monkeypatch.setenv("WOKKER_EMPLOYEE_FIRST_LOGIN", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    user = {"user_id": 41, "login": "emp01", "password_hash": setup.PENDING_PASSWORD}
    temporary = setup.issue()
    matches = lambda u, pw: u is user and pw == temporary and setup.eligible(u)
    monkeypatch.setattr(portal, "_check_rate_limit", lambda _: True)
    monkeypatch.setattr(route, "_check_rate_limit", lambda _: True)
    monkeypatch.setattr(portal, "_reset_rate_limit", lambda _: None)
    for module in (portal, route):
        monkeypatch.setattr(module, "_sync_get_user_by_login", lambda login: user if login == "emp01" else None)
    monkeypatch.setattr(setup, "matches", matches)

    def complete(u, temp, permanent):
        if not matches(u, temp):
            return False
        user["password_hash"] = hash_password(permanent)
        return True

    monkeypatch.setattr(setup, "activate", complete)
    monkeypatch.setattr(portal, "_sync_rotate_portal_session", lambda *args: "test-session")

    async def scenario():
        app = web.Application()
        portal.register_portal_session_routes(app)
        app.add_routes(route.routes)
        async with TestClient(TestServer(app)) as client:
            credentials = {"login": "emp01", "password": temporary}
            payload = {**credentials, "new_password": _PERMANENT}
            resp = await client.post("/api/portal/first-login", json=payload,
                                     headers={**_HEADERS, "Origin": "https://other.invalid"})
            assert resp.status == 403
            resp = await client.post("/api/portal/login", headers=_HEADERS, json=credentials)
            assert resp.status == 409 and not resp.cookies
            assert await resp.json() == {"error": "first_login_required"}
            assert (await client.post("/api/portal/first-login", headers=_HEADERS,
                                      json={**payload, "new_password": temporary})).status == 400
            resp = await client.post("/api/portal/first-login", headers=_HEADERS, json=payload)
            assert resp.status == 200 and not resp.cookies
            assert resp.headers["Cache-Control"] == "no-store"
            assert (await client.post("/api/portal/first-login", headers=_HEADERS, json=payload)).status == 401
            assert (await client.post("/api/portal/login", headers=_HEADERS, json=credentials)).status == 401
            assert (await client.post("/api/portal/login", headers=_HEADERS,
                                      json={**credentials, "password": _PERMANENT})).status == 200
            monkeypatch.delenv("WOKKER_EMPLOYEE_FIRST_LOGIN")
            assert (await client.get("/first-login", headers=_HEADERS)).status == 404

    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"), reason="isolated PostgreSQL required")
def test_ticket_is_consumed_atomically_and_expiry_and_admin_reset_are_respected(monkeypatch):
    dsn = os.environ["PORTAL_TEST_DSN"]
    schema = "first_login_" + uuid.uuid4().hex

    @contextmanager
    def connect():
        conn = psycopg2.connect(dsn, options=f"-c search_path={schema}")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def read(user_id):
        with connect() as db, db.cursor() as cur:
            cur.execute("SELECT user_id,login,password_hash,is_fired,is_admin,is_super_admin,position FROM users WHERE user_id=%s", (user_id,))
            return dict(zip([x.name for x in cur.description], cur.fetchone()))

    monkeypatch.setattr(setup, "get_conn", connect)
    monkeypatch.setattr(users, "get_conn", connect)
    with connect() as db, db.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        cur.execute("""CREATE TABLE users(user_id bigint PRIMARY KEY, login text UNIQUE, password_hash text,
                   is_fired boolean DEFAULT false, is_admin boolean DEFAULT false,
                   is_super_admin boolean DEFAULT false, position text DEFAULT 'Сотрудник',
                   permissions jsonb DEFAULT '{}', restaurant_key text);
                   CREATE TABLE web_sessions(token text PRIMARY KEY, user_id bigint,last_used_at timestamptz DEFAULT now());
                   CREATE TABLE sales_sessions(token_hash text PRIMARY KEY,user_id bigint);
                   CREATE TABLE timesheet_sessions(token_hash text PRIMARY KEY,user_id bigint);
                   CREATE TABLE control_sessions(token_hash text PRIMARY KEY,user_id bigint);
                   CREATE TABLE admin_audit(admin_id bigint,action text,target_type text,target_id text,details text);""")
        cur.execute((Path(__file__).resolve().parents[1] / "database/065_employee_first_login.sql").read_text())
    try:
        temporary = [setup.issue() for _ in range(3)]
        with connect() as db, db.cursor() as cur:
            for uid, code in enumerate(temporary, 1):
                login=f"emp0{uid}"
                cur.execute("INSERT INTO users(user_id,login,password_hash) VALUES(%s,%s,%s)", (uid,login,setup.PENDING_PASSWORD))
                setup.install(cur, uid, login, code)
            cur.execute("INSERT INTO web_sessions VALUES('synthetic-stale-session',1)")
            cur.execute("UPDATE wokker_employee_first_login SET expires_at=clock_timestamp()-interval '1 second' WHERE user_id=2")
        identity = read(1)
        assert not setup.activate(identity, temporary[1], _PERMANENT)
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(lambda p: setup.activate(identity, temporary[0], p),
                                   [_PERMANENT, "second selected password"]))
        assert sum(result) == 1
        assert verify_password([_PERMANENT, "second selected password"][result.index(True)], read(1)["password_hash"])
        assert not setup.activate(identity, temporary[0], _PERMANENT)
        assert not setup.activate(read(2), temporary[1], _PERMANENT)
        stale = read(3)
        with connect() as db, db.cursor() as cur:
            cur.execute("UPDATE users SET password_hash=%s WHERE user_id=3", (hash_password(_PERMANENT),))
            cur.execute("SELECT count(*) FROM web_sessions WHERE user_id=1")
            assert cur.fetchone()[0] == 0
        assert not setup.activate(stale, temporary[2], "reset should not be replaced")
        assert verify_password(_PERMANENT, read(3)["password_hash"])
        with connect() as db, db.cursor() as cur:
            cur.execute("INSERT INTO users(user_id,login,password_hash,is_super_admin) VALUES(10,'adm10','keeper',true)")
            cur.execute("INSERT INTO web_sessions(token,user_id) VALUES('verified-operator',10)")
            cur.execute("UPDATE users SET is_admin=true, position='HR' WHERE user_id=3")
            for table, field in (("web_sessions","token"),("sales_sessions","token_hash"),
                                 ("timesheet_sessions","token_hash"),("control_sessions","token_hash")):
                cur.execute(sql.SQL("INSERT INTO {} ({},user_id) VALUES('old',3)").format(
                    sql.Identifier(table),sql.Identifier(field)))
        assert users._sync_reset_employee_password(10,10,"verified-operator",setup.issue()) is None
        assert users._sync_reset_employee_password(10,3,"revoked-operator-session",setup.issue()) is None
        replacement = setup.issue()
        assert users._sync_reset_employee_password(10,3,"verified-operator",replacement) == "emp03"
        assert not verify_password(_PERMANENT, read(3)["password_hash"])
        assert not setup.activate(read(3), temporary[2], _PERMANENT)
        with connect() as db, db.cursor() as cur:
            for table in ("web_sessions","sales_sessions","timesheet_sessions","control_sessions"):
                cur.execute(sql.SQL("SELECT count(*) FROM {} WHERE user_id=3").format(sql.Identifier(table)))
                assert cur.fetchone()[0] == 0
            cur.execute("SELECT action,details FROM admin_audit WHERE target_id='3'")
            assert cur.fetchall() == [("employee_password_reset","")]
        assert setup.activate(read(3), replacement, "HR sets a new password")
        assert verify_password("HR sets a new password", read(3)["password_hash"])
    finally:
        with connect() as db, db.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize("enabled, delegated, actor_kind, target_kind, expected_reset, expected_legacy", [
    ("0", "0", "editor", "employee", False, True),
    ("1", "0", "editor", "employee", False, False),
    ("1", "1", "editor", "employee", True, False),
    ("1", "0", "owner", "employee", True, False),
    ("1", "0", "owner", "super", False, True),
    ("0", "0", "editor", "super", False, False),
    ("0", "0", "editor", "admin", False, False),
    ("0", "0", "editor", "operations", False, False),
    ("0", "0", "no_edit", "employee", False, False),
    ("1", "1", "editor", "admin", False, False),
    ("1", "1", "editor", "out_of_scope", None, None),
])
def test_employee_card_advertises_only_existing_password_capabilities(
        monkeypatch, enabled, delegated, actor_kind, target_kind, expected_reset, expected_legacy):
    monkeypatch.setenv("WOKKER_EMPLOYEE_FIRST_LOGIN", enabled)
    monkeypatch.setenv("WOKKER_EMPLOYEE_DELEGATED_RESETS", delegated)
    actor = {"user_id": 41, "login": "adm41", "position": "HR", "is_admin": True,
             "is_super_admin": actor_kind == "owner", "permissions": {}}
    if actor_kind == "no_edit":
        actor["position"] = "Повар"
    target = {"user_id": 11, "login": "emp11", "position": "Повар",
              "is_admin": target_kind == "admin", "is_super_admin": target_kind == "super"}
    if target_kind == "operations":
        target["position"] = "Руководитель проекта"

    async def get_admin(_request):
        return actor, None

    async def can_manage(_actor, uid):
        return uid == 11 and target_kind != "out_of_scope"

    monkeypatch.setattr(users, "get_admin_user", get_admin)
    monkeypatch.setattr(users, "_check_admin_can_manage_user", can_manage)
    monkeypatch.setattr(users, "_sync_get_user_by_id", lambda uid: target if uid == 11 else None)

    async def scenario():
        app = web.Application()
        app.add_routes(users.routes)
        async with TestClient(TestServer(app)) as client:
            response = await client.post("/api/admin/user/get", json={"user_id": 11},
                                         headers={**_HEADERS, "X-Wokker-Portal": "admin"})
            if expected_reset is None:
                assert response.status == 403
                return
            assert response.status == 200
            assert response.headers["Cache-Control"] == "no-store"
            body = await response.json()
            assert body["password_reset_enabled"] is expected_reset
            assert body["legacy_password_edit_allowed"] is expected_legacy
            assert not (expected_reset and expected_legacy)

    asyncio.run(scenario())
