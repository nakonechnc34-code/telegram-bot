"""Real PostgreSQL regression tests for Workspace. Local disposable service only."""
import asyncio
import json
import os
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, closing
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psycopg2
from psycopg2 import sql
import pytest

from config import PERM_KEYS
from routes import content, core, medbooks, users


@pytest.fixture
def workspace_db(monkeypatch):
    dsn = os.getenv("WORKSPACE_TEST_DSN")
    if not dsn:
        pytest.skip("WORKSPACE_TEST_DSN not configured")
    params = psycopg2.extensions.parse_dsn(dsn)
    if params.get("host") not in ("127.0.0.1", "localhost", "::1") or params.get("dbname") != "attendance_test":
        pytest.fail("Workspace tests require the local disposable attendance_test database")
    schema = "workspace_" + uuid.uuid4().hex

    @contextmanager
    def connect():
        with closing(psycopg2.connect(dsn, connect_timeout=5)) as conn:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(schema)))
                    cur.execute("SET LOCAL lock_timeout = '8s'")
                    cur.execute("SET LOCAL statement_timeout = '15s'")
                yield conn

    with closing(psycopg2.connect(dsn)) as setup, setup, setup.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("""CREATE TABLE news(id bigint PRIMARY KEY,status text);
                CREATE TABLE standards(id bigint PRIMARY KEY,status text);
                CREATE TABLE admin_audit(admin_id bigint,action text,target_type text,target_id text,details text);
                CREATE TABLE restaurants(key text PRIMARY KEY,name text,territory_manager_id bigint);
                CREATE TABLE users(user_id bigint PRIMARY KEY,full_name text,position text,restaurant_key text,
                  login text,is_admin boolean,is_super_admin boolean,is_fired boolean,permissions jsonb,medbook jsonb);
                INSERT INTO news VALUES(1,'pending'),(2,'pending'),(3,'published');
                INSERT INTO standards SELECT * FROM news;
                INSERT INTO restaurants VALUES('a','A',42),('b','B',43);
                INSERT INTO users VALUES
                  (1,'Super','HR','a','aaa01',true,true,false,'{}','{}'),
                  (2,'Manager','Manager','a','aaa02',true,false,false,'{}','{}'),
                  (3,'Former','Manager','a','aaa03',true,false,true,'{}','{}'),
                  (4,'Staff A','Cook','a','aaa04',false,false,false,'{}','{}'),
                  (5,'Staff B','Cook','b','aaa05',false,false,false,'{}','{}'),
                  (6,'Guest','Тайный гость','a','aaa06',false,false,false,'{}','{}'),
                  (7,'Former staff','Cook','a','aaa07',false,false,true,'{}','{}');
                ALTER TABLE users ADD COLUMN citizenship_id integer;
                """)
            cur.execute((Path(__file__).parents[1] / "database/052_admin_office_employee.sql").read_text())
            cur.execute((Path(__file__).parents[1] / "database/058_mobile_staff_assignment.sql").read_text())
        for module in (content, core, medbooks):
            monkeypatch.setattr(module, "get_conn", connect)
        monkeypatch.setattr(medbooks, "_sync_get_medbook_refs", lambda: ([], [], []))
        yield connect
    finally:
        with closing(psycopg2.connect(dsn)) as cleanup, cleanup, cleanup.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def req(body):
    return SimpleNamespace(json=AsyncMock(return_value=body))


def read(connect, statement):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(statement)
        return cur.fetchall()


def superadmin(monkeypatch, module):
    monkeypatch.setattr(module, "get_admin_user", AsyncMock(return_value=({"user_id": 1, "is_super_admin": True}, None)))


@pytest.mark.parametrize("kind", ["news", "standards"])
def test_workspace_concurrent_moderation(workspace_db, monkeypatch, kind):
    superadmin(monkeypatch, content)
    barrier = Barrier(2)

    def submit(action, ids):
        barrier.wait(timeout=5)
        return asyncio.run(content.handle_admin_content_moderate_batch(req({"kind":kind,"action":action,"ids":ids}))).status

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(submit,"approve",[1,2])
        b = pool.submit(submit,"reject",[2,1])
        assert sorted([a.result(timeout=25),b.result(timeout=25)]) == [200,409]
    rows = read(workspace_db, f"SELECT id,status FROM {kind} ORDER BY id")
    assert rows[0][1] == rows[1][1] in ("published","rejected")
    assert rows[2] == (3,"published")
    assert len(read(workspace_db,"SELECT * FROM admin_audit")) == 2


def test_workspace_batch_rollback_on_audit_failure(workspace_db, monkeypatch):
    superadmin(monkeypatch, content)
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("ALTER TABLE admin_audit ADD CHECK (target_id <> '2')")
    with pytest.raises(psycopg2.errors.CheckViolation):
        asyncio.run(content.handle_admin_content_moderate_batch(req({"kind":"news","action":"approve","ids":[1,2]})))
    assert read(workspace_db,"SELECT id,status FROM news ORDER BY id") == [(1,"pending"),(2,"pending"),(3,"published")]
    assert read(workspace_db,"SELECT * FROM admin_audit") == []


@pytest.mark.parametrize("handler,kind", [(content.handle_admin_news_approve,"news"),(content.handle_admin_standard_reject,"standards"),(content.handle_admin_news_reject,"news"),(content.handle_admin_standard_approve,"standards")])
def test_workspace_single_moderation_replay(workspace_db, monkeypatch, handler, kind):
    superadmin(monkeypatch, content)
    assert asyncio.run(handler(req({"id":1}))).status == 200
    assert asyncio.run(handler(req({"id":1}))).status == 409
    assert asyncio.run(handler(req({"id":3}))).status == 409
    assert len(read(workspace_db,"SELECT * FROM admin_audit")) == 1
    assert read(workspace_db,f"SELECT status FROM {kind} WHERE id=3") == [("published",)]


def test_workspace_all_permissions_postgres(workspace_db, monkeypatch):
    superadmin(monkeypatch, core)
    grants = dict.fromkeys(PERM_KEYS, True)
    assert len(grants) == 30 and grants["control_receipts_view"] is True
    assert asyncio.run(core.handle_admin_set_permissions(req({"user_id":2,"permissions":grants}))).status == 200
    assert read(workspace_db,"SELECT permissions FROM users WHERE user_id=2") == [(grants,)]
    for target in (1,3,4,999):
        assert asyncio.run(core.handle_admin_set_permissions(req({"user_id":target,"permissions":grants}))).status == 404
    assert len(read(workspace_db,"SELECT * FROM admin_audit")) == 1
    assert asyncio.run(core.handle_admin_set_permissions(req({"user_id":2,"permissions":{}}))).status == 200
    assert read(workspace_db,"SELECT permissions FROM users WHERE user_id=2") == [({},)]


def test_workspace_medbook_scope_postgres(workspace_db, monkeypatch):
    admin = {"user_id":42,"position":"Территориальный управляющий","is_admin":True,"permissions":{"medbook_edit":True}}
    monkeypatch.setattr(medbooks,"get_admin_user",AsyncMock(return_value=(admin,None)))
    payload = {"doctors":{"1":"01.11.2026"}}
    for uid in (1,2,3,5,6,7,999):
        assert asyncio.run(medbooks.handle_admin_medbook_get(req({"user_id":uid}))).status == 404
        assert asyncio.run(medbooks.handle_admin_medbook_save(req({"user_id":uid,"medbook":payload}))).status == 404
    assert asyncio.run(medbooks.handle_admin_medbook_save(req({"user_id":4,"medbook":payload}))).status == 200
    response = asyncio.run(medbooks.handle_admin_medbook_get(req({"user_id":4})))
    assert json.loads(response.body)["medbook"] == payload
    assert read(workspace_db,"SELECT user_id FROM users WHERE medbook <> '{}'::jsonb") == [(4,)]
    admin.update({"is_super_admin":True})
    assert asyncio.run(medbooks.handle_admin_medbook_get(req({"user_id":6}))).status == 200


def test_public_content_excludes_closed_restaurants_and_office(workspace_db, monkeypatch):
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("""ALTER TABLE restaurants ADD COLUMN force_status text DEFAULT 'open';
            UPDATE restaurants SET force_status='closed' WHERE key='b';
            INSERT INTO restaurants(key,name,territory_manager_id) VALUES('hq','Офис',42);
            ALTER TABLE news ADD COLUMN title text, ADD COLUMN body text,
                ADD COLUMN image_url text, ADD COLUMN created_at text,
                ADD COLUMN restaurant_key text, ADD COLUMN author_id bigint;
            ALTER TABLE standards ADD COLUMN title text, ADD COLUMN body text,
                ADD COLUMN category text, ADD COLUMN file_url text,
                ADD COLUMN created_at text, ADD COLUMN restaurant_key text,
                ADD COLUMN author_id bigint;
            INSERT INTO news(id,status,restaurant_key) VALUES
                (10,'published','a'),(11,'published','b'),(12,'published','hq');
            INSERT INTO standards(id,status,restaurant_key) VALUES
                (10,'published','a'),(11,'published','b'),(12,'published','hq');
            """)
    monkeypatch.setattr(content, "get_auth_user", AsyncMock(return_value=({"user_id": 1}, None)))
    for handler, key in [(content.handle_news, "news"), (content.handle_standards, "standards")]:
        result = asyncio.run(handler(req({})))
        assert result.status == 200
        assert {item["id"] for item in json.loads(result.text)[key]} == {3, 10}
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("UPDATE restaurants SET force_status='open' WHERE key='b'")
    for handler, key in [(content.handle_news, "news"), (content.handle_standards, "standards")]:
        result = asyncio.run(handler(req({})))
        assert {item["id"] for item in json.loads(result.text)[key]} == {3, 10, 11}


def test_closed_restaurant_rejects_new_staff_assignment(workspace_db, monkeypatch):
    monkeypatch.setattr(users, "get_conn", workspace_db)
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("""ALTER TABLE restaurants ADD COLUMN force_status text DEFAULT 'open';
            UPDATE restaurants SET force_status='closed' WHERE key='b'""")
    assert users._sync_update_user(4, {"restaurant_key": "b"}) == "invalid_restaurant"
    assert users._sync_update_user(5, {"restaurant_key": "b"}) is None
    assert users._sync_update_user(5, {"restaurant_key": "a"}) is None
    assert read(workspace_db, "SELECT restaurant_key FROM users WHERE user_id IN (4,5) ORDER BY user_id") == [("a",), ("a",)]
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("UPDATE restaurants SET force_status='open' WHERE key='b'")
    assert users._sync_update_user(4, {"restaurant_key": "b"}) is None


def test_platform_backfill_preserves_legacy_access_once(workspace_db):
    from pathlib import Path

    migration = (Path(__file__).resolve().parents[1] / "database/033_admin_platform_grants.sql").read_text()
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO users VALUES
            (8,'HR',' hr ','a','aaa08',true,false,false,'{"control_access":true,"sales_access":true}','{}');
            UPDATE users SET permissions='{"control_access":true}' WHERE user_id=2;""")
        cur.execute(migration)
    assert read(workspace_db, "SELECT user_id, permissions FROM users ORDER BY user_id") == [
        (1, {}), (2, {"admin_access": True, "academy_access": True, "control_access": True}),
        (3, {}), (4, {}), (5, {}), (6, {}), (7, {}),
        (8, {"admin_access": True, "academy_access": True, "academy_edit": True,
             "timesheet_access": True, "control_access": True, "sales_access": True}),
    ]
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE users SET permissions=permissions-'admin_access'-'timesheet_access' WHERE user_id=8;
            UPDATE users SET is_admin=true WHERE user_id=4;""")
        cur.execute(migration)
    assert read(workspace_db, "SELECT user_id, permissions FROM users WHERE user_id IN (4,8) ORDER BY user_id") == [
        (4, {}), (8, {"academy_access": True, "academy_edit": True, "control_access": True, "sales_access": True}),
    ]


def test_medbook_citizenship_rules_postgres(workspace_db, monkeypatch):
    from pathlib import Path
    from psycopg2.extras import RealDictCursor

    migration = (Path(__file__).resolve().parents[1] / "database/034_medbook_test_rules.sql").read_text()
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE citizenships(id serial PRIMARY KEY, name text NOT NULL);
            CREATE TABLE medbook_tests(id serial PRIMARY KEY, name text NOT NULL,
                required boolean NOT NULL DEFAULT FALSE, validity_months integer NOT NULL DEFAULT 12,
                sort integer NOT NULL DEFAULT 0);
            CREATE TABLE medbook_doctors (LIKE medbook_tests);
            CREATE TABLE medbook_vaccines (LIKE medbook_tests);
            INSERT INTO citizenships(name) VALUES ('Тест А'), ('Тест Б');
            ALTER TABLE users ADD FOREIGN KEY (citizenship_id) REFERENCES citizenships(id);
            UPDATE users SET citizenship_id = 1 WHERE user_id = 4;
            UPDATE users SET citizenship_id = 2 WHERE user_id = 5;
            INSERT INTO medbook_tests(name, validity_months) VALUES ('Прежнее правило', 24);
            UPDATE users SET medbook = '{"tests":{"1":"01.01.2099"}}' WHERE user_id IN (4,5);
        """)
        cur.execute(migration)
    assert read(workspace_db, "SELECT requirement_scope, validity_months FROM medbook_tests") == [("legacy", 24)]

    def refs():
        with workspace_db() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            return medbooks._read_medbook_refs(cur)

    monkeypatch.setattr(medbooks, "_sync_get_medbook_refs", refs)
    superadmin(monkeypatch, medbooks)
    rule = {"type": "test", "name": "Проверочный анализ", "validity_months": None,
            "requirement_scope": "selected", "citizenship_ids": [1]}
    assert asyncio.run(medbooks.handle_admin_medbook_ref_add(req(rule))).status == 200
    assert asyncio.run(medbooks.handle_admin_medbook_ref_update(req({
        **rule, "id": 2, "citizenship_ids": [999],
    }))).status == 400
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute(migration)
    assert read(workspace_db, "SELECT validity_months, no_expiry FROM medbook_tests WHERE id = 2") == [(12, True)]
    assert read(workspace_db, "SELECT * FROM medbook_test_citizenships") == [(2, 1)]

    def card(uid):
        response = asyncio.run(medbooks.handle_admin_medbook_get(req({"user_id": uid})))
        assert response.status == 200
        return next(t for t in json.loads(response.body)["tests"] if t["id"] == 2)

    assert card(4)["required"] and card(4)["status"] == "missing"
    assert not card(5)["required"]
    _, _, _, staff = medbooks._sync_medbooks_full(1, False)
    statuses = {u["user_id"]: u["medbook_status"] for u in staff}
    assert [statuses[uid] for uid in (4, 5)] == ["invalid", "ok"]
    assert asyncio.run(medbooks.handle_admin_medbook_save(req({
        "user_id": 4, "medbook": {"tests": {"1": "01.01.2099", "2": "01.01.2000"}},
    }))).status == 200
    assert card(4)["status"] == "ok" and card(4)["validity_months"] is None


def test_office_assignment_is_admin_only_and_preserves_legacy(workspace_db, monkeypatch):
    monkeypatch.setattr(users, "get_conn", workspace_db)
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("""ALTER TABLE restaurants ADD COLUMN force_status text DEFAULT 'open';
            INSERT INTO restaurants(key,name) VALUES ('hq','Офис');
            CREATE TABLE citizenships(id serial PRIMARY KEY,name text);
            CREATE SEQUENCE user_id_seq START 10;
            ALTER TABLE users ALTER COLUMN user_id SET DEFAULT nextval('user_id_seq');
            ALTER TABLE users ADD COLUMN password_hash text, ADD COLUMN personnel_number text,
                ADD COLUMN phone text, ADD COLUMN birth_date text, ADD COLUMN is_certified boolean,
                ADD COLUMN created_at text, ADD COLUMN last_seen_at text, ADD COLUMN fired_at text,
                ADD COLUMN fired_by text, ADD COLUMN hire_date text, ADD COLUMN payment_type text;
            UPDATE users SET restaurant_key = 'hq' WHERE user_id = 5;""")
        migration = (Path(__file__).parents[1] / "database/052_admin_office_employee.sql").read_text()
        cur.execute(migration)  # Idempotent on an already migrated database, including legacy Office.
    superadmin(monkeypatch, users)
    payload = {"full_name":"Работник Офиса Тестовый","password":"fixture-password","office_employee":True}
    created = asyncio.run(users.handle_admin_user_create(req(payload)))
    assert created.status == 200
    user = json.loads(created.text)["user"]
    uid = user["user_id"]
    assert user["office_employee"] is True and user["restaurant_key"] == ""
    assert asyncio.run(users.handle_admin_user_create(req({**payload,"restaurant_key":"a"}))).status == 400
    assert asyncio.run(users.handle_admin_user_create(req({**payload,"office_employee":"true"}))).status == 400
    assert asyncio.run(users.handle_admin_user_create(req({**payload,"office_employee":False,"restaurant_key":"hq"}))).status == 400
    record = asyncio.run(users.handle_admin_user_get(req({"user_id":uid})))
    data = json.loads(record.text)["user"]
    assert data["office_employee"] is True and data["restaurant_name"] is None
    assert users._sync_get_user_by_id(5)["office_employee"] is True
    assert users._sync_update_user(5, {"full_name":"Тестовый сотрудник"}) is None
    assert read(workspace_db, "SELECT restaurant_key FROM users WHERE user_id=5") == [("hq",)]
    assert users._sync_update_user(uid, {"restaurant_key":"a"}) == "office_employee_requires_no_restaurant"
    # Invalid role change must not leave the location half-applied.
    assert users._sync_update_user(uid, {"office_employee":False,"restaurant_key":"a","guest_control_access":True}) == "invalid_guest_control_access"
    assert read(workspace_db, f"SELECT office_employee,restaurant_key FROM users WHERE user_id={uid}") == [(True,"")]
    assert users._sync_update_user(uid, {"office_employee":False,"restaurant_key":"a"}) is None
    assert users._sync_get_user_by_id(uid)["restaurant_key"] == "a"
    assert users._sync_update_user(uid, {"office_employee":True}) is None
    assert users._sync_get_user_by_id(uid)["restaurant_key"] == ""
    assert read(workspace_db, "SELECT key FROM restaurants ORDER BY key") == [("a",),("b",),("hq",)]

    actor = {"user_id":42,"position":"Территориальный управляющий","is_admin":True,
             "is_super_admin":False,"permissions":{"users_create":True,"users_edit":True}}
    monkeypatch.setattr(users, "get_admin_user", AsyncMock(return_value=(actor,None)))
    monkeypatch.setattr(users, "_sync_get_tu_rests", lambda uid: ["a"])
    denied_create = asyncio.run(users.handle_admin_user_create(req(payload)))
    assert denied_create.status == 403
    denied_update = asyncio.run(users.handle_admin_user_update(req({"user_id":4,"updates":{"office_employee":True}})))
    assert denied_update.status == 403
    assert users._sync_get_user_by_id(4)["restaurant_key"] == "a"

def test_mobile_workplaces_remain_in_one_territory_without_new_access(workspace_db, monkeypatch):
    monkeypatch.setattr(users, "get_conn", workspace_db)
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("""ALTER TABLE restaurants ADD COLUMN force_status text DEFAULT 'open';
            INSERT INTO restaurants(key,name,territory_manager_id,force_status) VALUES
                ('same','Другая точка',42,'open'),('temp','Не работает',42,'temporarily_closed'),
                ('hq','Офис',42,'open'),('unset','Без территории',NULL,'open');
            INSERT INTO users(user_id,full_name,position,is_admin,permissions) VALUES
                (42,'TU fixture','Территориальный управляющий',TRUE,'{"admin_access":true,"users_edit":true}'),
                (43,'Other TU fixture','Территориальный управляющий',TRUE,'{"admin_access":true,"users_edit":true}')""")
        cur.execute((Path(__file__).parents[1]/"database/058_mobile_staff_assignment.sql").read_text())
    actor={"user_id":42,"position":"Территориальный управляющий","is_admin":True,"is_super_admin":False}
    assert users._sync_update_user(4, {"additional_restaurant_keys":["same"]}, actor) is None
    data = read(workspace_db,"SELECT position,restaurant_key,additional_restaurant_keys,permissions,office_employee FROM users WHERE user_id=4")
    assert data == [("Cook","a",["same"],{},False)]
    for keys in (["b"],["hq"],["unset"],["missing"]):
        assert users._sync_update_user(4, {"additional_restaurant_keys":keys},actor) == "forbidden"
    assert users._sync_update_user(4, {"additional_restaurant_keys":["temp"]},actor) == "mobile_restaurants_require_same_territory"
    for keys in (["a"],["same","same"],"same",[123],[" same"]):
        assert users._sync_update_user(4, {"additional_restaurant_keys":keys},actor) == "invalid_mobile_restaurants"
    assert users._sync_update_user(4, {"restaurant_key":"b"},actor)=="forbidden"
    assert users._sync_update_user(4, {"additional_restaurant_keys":["same"]},{**actor,"user_id":43}) == "forbidden"
    assert users._sync_update_user(4, {"additional_restaurant_keys":["b"]},{**actor,"user_id":43})=="forbidden"
    assert users._sync_update_user(4, {"office_employee":True}) is None
    assert read(workspace_db,"SELECT restaurant_key,additional_restaurant_keys,office_employee FROM users WHERE user_id=4")==[("",[],True)]
    assert len(read(workspace_db,"SELECT * FROM admin_audit WHERE action='user_mobile_restaurants'"))==1


def test_create_mobile_employee_validates_and_persists_workplaces(workspace_db, monkeypatch):
    monkeypatch.setattr(users, "get_conn", workspace_db)
    from utils import auth_helpers
    monkeypatch.setattr(auth_helpers, "get_conn", workspace_db)
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("""ALTER TABLE restaurants ADD COLUMN force_status text DEFAULT 'open';
            INSERT INTO restaurants(key,name,territory_manager_id,force_status) VALUES
                ('same','Другая точка',42,'open'),('third','Третья точка',42,'open'),
                ('closed','Закрытая точка',42,'temporarily_closed');
            INSERT INTO users(user_id,full_name,position,is_admin,permissions) VALUES
                (42,'TU fixture','Территориальный управляющий',TRUE,'{"admin_access":true,"users_create":true}');
            CREATE SEQUENCE user_id_seq START 10;
            ALTER TABLE users ALTER COLUMN user_id SET DEFAULT nextval('user_id_seq');
            ALTER TABLE users ADD COLUMN password_hash text, ADD COLUMN personnel_number text,
                ADD COLUMN phone text, ADD COLUMN birth_date text, ADD COLUMN is_certified boolean,
                ADD COLUMN hire_date text, ADD COLUMN payment_type text;""")
    superadmin(monkeypatch, users)
    payload = {"full_name":"Мобильный сотрудник Тестовый","password":"fixture-password",
               "restaurant_key":"a","position":"Повар","payment_type":"fixed",
               "additional_restaurant_keys":["same","third"]}
    response = asyncio.run(users.handle_admin_user_create(req(payload)))
    assert response.status == 200
    user = json.loads(response.text)["user"]
    assert user["position"] == "Повар" and user["restaurant_key"] == "a"
    assert user["additional_restaurant_keys"] == ["same","third"]
    assert user["payment_type"] == "fixed" and user["permissions"] == {}
    assert "password_hash" not in user

    for keys in (["b"],["closed"],["missing"]):
        response = asyncio.run(users.handle_admin_user_create(req({**payload,"additional_restaurant_keys":keys})))
        assert response.status == 400
        assert json.loads(response.text)["error"] == "mobile_restaurants_require_same_territory"

    actor = {"user_id":42,"position":"Территориальный управляющий","is_super_admin":False,
             "is_admin":True,"permissions":{"users_create":True}}
    monkeypatch.setattr(users, "get_admin_user", AsyncMock(return_value=(actor,None)))
    response = asyncio.run(users.handle_admin_user_create(req({**payload,"full_name":"Повар Территориальный Тестовый"})))
    assert response.status == 200
    assert json.loads(response.text)["user"]["additional_restaurant_keys"] == ["same","third"]
    assert read(workspace_db,"SELECT restaurant_key, additional_restaurant_keys, position FROM users WHERE user_id>=10 AND user_id<42 ORDER BY user_id") == [
        ("a",["same","third"],"Повар"),("a",["same","third"],"Повар")]
    assert len(read(workspace_db,"SELECT * FROM admin_audit WHERE action='user_create'")) == 2


def test_generic_admin_rights_preserve_independent_medbook_grants(workspace_db, monkeypatch):
    superadmin(monkeypatch, core)
    with workspace_db() as db, db.cursor() as cur:
        cur.execute("""UPDATE users SET position='Специалист по стандартам',permissions=
                    '{"mobile_medbooks_network":true,"mobile_medbooks_network_flagged":true,"control_access":true}'::jsonb
                    WHERE user_id=2""")
    for key in ('mobile_medbooks_network','mobile_medbooks_network_flagged'):
        assert asyncio.run(core.handle_admin_set_permissions(req({"user_id":2,"permissions":{key:True}}))).status == 400
    assert asyncio.run(core.handle_admin_set_permissions(req({"user_id":2,"permissions":{"sales_access":True}}))).status == 200
    assert read(workspace_db,"SELECT permissions FROM users WHERE user_id=2") == [({
        "sales_access":True,"mobile_medbooks_network":True,"mobile_medbooks_network_flagged":True},)]
    assert len(read(workspace_db,"SELECT * FROM admin_audit")) == 1


def test_desktop_permission_snapshot_serializes_two_saves(workspace_db, monkeypatch):
    superadmin(monkeypatch, core)
    initial = {"control_access": True, "mobile_medbooks_network": True,
               "mobile_medbooks_network_flagged": False}
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET permissions=%s::jsonb WHERE user_id=2", (json.dumps(initial),))
    barrier = Barrier(2)

    def submit(grants):
        barrier.wait(timeout=5)
        response = asyncio.run(core.handle_admin_set_permissions(req({
            "user_id": 2, "permissions": grants, "expected_permissions": initial,
        })))
        return response.status, json.loads(response.body), grants

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(submit, {"sales_access": True})
        b = pool.submit(submit, {"control_manage": True})
        results = [a.result(timeout=25), b.result(timeout=25)]
    assert sorted(result[0] for result in results) == [200, 409]
    winner = next(result[2] for result in results if result[0] == 200)
    assert next(result[1] for result in results if result[0] == 409) == {"error": "permissions_changed"}
    assert read(workspace_db, "SELECT permissions FROM users WHERE user_id=2") == [({
        **winner, "mobile_medbooks_network": True, "mobile_medbooks_network_flagged": False,
    },)]
    assert read(workspace_db, "SELECT action,target_id FROM admin_audit") == [("set_permissions", "2")]


def test_desktop_permissions_reject_stale_medbooks_and_legacy_scalar_snapshot(workspace_db, monkeypatch):
    superadmin(monkeypatch, core)
    before = {"control_access": True, "users_edit": "1", "mobile_medbooks_network": False}
    after = {**before, "mobile_medbooks_network": True, "mobile_medbooks_network_flagged": True}
    with workspace_db() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET permissions=%s::jsonb WHERE user_id=2", (json.dumps(after),))
        cur.execute("UPDATE users SET is_admin=TRUE WHERE user_id=6")

    def save(snapshot, target=2, grants=None):
        return asyncio.run(core.handle_admin_set_permissions(req({
            "user_id": target, "permissions": grants if grants is not None else {"sales_access": True},
            "expected_permissions": snapshot,
        })))

    for snapshot in (before, {**after, "control_access": 1}, {**after, "users_edit": True}):
        response = save(snapshot)
        assert response.status == 409 and json.loads(response.body) == {"error": "permissions_changed"}
    for bad in (None, [], {"unknown": True}, {"sales_access": {"v": True}}, {"users_edit": "\x00"}):
        assert save(bad).status == 400
    for target in (1, 3, 4, 6, 999):
        assert save({}, target=target).status == 404
    assert save(after, grants={"mobile_medbooks_network": False}).status == 400
    assert read(workspace_db, "SELECT permissions FROM users WHERE user_id=2") == [(after,)]
    assert read(workspace_db, "SELECT * FROM admin_audit") == []
    assert save(after).status == 200
    assert read(workspace_db, "SELECT permissions FROM users WHERE user_id=2") == [({
        "sales_access": True, "mobile_medbooks_network": True, "mobile_medbooks_network_flagged": True,
    },)]
    assert len(read(workspace_db, "SELECT * FROM admin_audit")) == 1
