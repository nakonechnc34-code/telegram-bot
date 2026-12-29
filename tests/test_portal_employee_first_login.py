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

@pytest.fixture(autouse=True)
def _isolated_behavior_connections(monkeypatch):
    # These pre-existing behavior tests supply disposable/fake legacy factories.
    # Dedicated production routing/role assertions live in the separate
    # test_portal_employee_auth_pool.py contract; no runtime bypass is present.
    from utils import employee_auth_pool
    from contextlib import asynccontextmanager

    monkeypatch.setattr(employee_auth_pool, "sync_connection", lambda factory: factory())

    @asynccontextmanager
    async def supplied_connection(pool):
        async with pool.acquire() as conn:
            yield conn

    monkeypatch.setattr(employee_auth_pool, "async_connection", supplied_connection)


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
        with connect() as db, db.cursor() as cur:
            cur.execute("""CREATE TABLE restaurants(key text PRIMARY KEY, territory_manager_id bigint);
                INSERT INTO restaurants VALUES ('own',12),('other',99);
                INSERT INTO users(user_id,login,is_admin,position,permissions)
                VALUES (11,'adm11',true,'HR','{}'),
                       (12,'adm12',true,'Территориальный управляющий','{"admin_access":true,"users_edit":true}');
                UPDATE users SET restaurant_key=CASE WHEN user_id=1 THEN 'own' ELSE 'other' END WHERE user_id IN (1,2);
                INSERT INTO web_sessions(token,user_id) VALUES ('hr-session',11),('tu-session',12)""")
        with monkeypatch.context() as flags:
            flags.setenv("WOKKER_EMPLOYEE_DELEGATED_RESETS", "0")
            assert users._sync_reset_employee_password(11,1,"hr-session",setup.issue()) is None
            flags.setenv("WOKKER_EMPLOYEE_DELEGATED_RESETS", "1")
            for target in (1,2):
                assert users._sync_reset_employee_password(12,target,"tu-session",setup.issue()) is None
            for target in (3,10):
                assert users._sync_reset_employee_password(11,target,"hr-session",setup.issue()) is None
            previous, current = setup.issue(), setup.issue()
            for ticket in (previous,current):
                assert users._sync_reset_employee_password(11,1,"hr-session",ticket) == "emp01"
            assert not setup.activate(read(1), previous, _PERMANENT)
            assert setup.activate(read(1), current, _PERMANENT)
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


def _read_campaign_preflight(cur):
    """Run the actual operator SQL, collecting only its aggregate result sets."""
    root = Path(__file__).resolve().parents[1]
    sql_text = (root / "ops/employee_password_campaign/preflight.sql").read_text()
    statements = "\n".join(line for line in sql_text.splitlines()
                           if not line.lstrip().startswith("--")).split(";")
    reports = []
    try:
        for statement in statements:
            if statement.strip():
                cur.execute(statement)
                if cur.description:
                    reports.append(cur.fetchall())
        return reports
    finally:
        # A filtered or inaccessible table aborts the transaction, never
        # leaking that connection's transaction settings into the next test.
        cur.execute("ROLLBACK")


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"), reason="isolated PostgreSQL required")
def test_first_login_migration_works_for_non_superuser_owner_and_rls_denies_other_role(monkeypatch):
    """Rehearse both migrations and guard against invisible campaign membership."""
    from psycopg2.extensions import parse_dsn, TRANSACTION_STATUS_IDLE
    import asyncpg

    monkeypatch.setenv("WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN", "1")

    dsn = os.environ["PORTAL_TEST_DSN"]
    spec = parse_dsn(dsn)
    if spec.get("host") not in {"127.0.0.1", "localhost", "::1"} or spec.get("dbname") != "portal_test":
        pytest.skip("role rehearsal requires the isolated loopback portal_test database")
    suffix = uuid.uuid4().hex
    schema, owner, reader = ("first_login_role_" + suffix,
                             "first_login_owner_" + suffix,
                             "first_login_reader_" + suffix)
    conn = psycopg2.connect(dsn)
    conn.autocommit = True
    created_roles = []
    schema_created = False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), rolsuper FROM pg_roles WHERE rolname=current_user")
            name, is_provisioning_superuser = cur.fetchone()
            if name != "portal_test" or not is_provisioning_superuser:
                pytest.skip("role rehearsal needs the isolated test provisioning connection")
            for role in (owner, reader):
                cur.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(
                    sql.Identifier(role)))
                created_roles.append(role)
            cur.execute(sql.SQL("CREATE SCHEMA {} AUTHORIZATION {}").format(sql.Identifier(schema), sql.Identifier(owner)))
            schema_created = True
            cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(owner)))
            cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            cur.execute("SELECT current_user, rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user")
            assert cur.fetchone() == (owner, False)
            cur.execute("""CREATE TABLE users(user_id bigint PRIMARY KEY, login text UNIQUE, password_hash text,
                           is_fired boolean NOT NULL DEFAULT false,
                           is_super_admin boolean NOT NULL DEFAULT false);
                           CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                           CREATE TABLE sales_sessions(token_hash text PRIMARY KEY,user_id bigint);
                           CREATE TABLE timesheet_sessions(token_hash text PRIMARY KEY,user_id bigint);
                           CREATE TABLE control_sessions(token_hash text PRIMARY KEY,user_id bigint);
                           CREATE TABLE admin_audit(admin_id bigint,action text,target_type text,target_id text,details text)""")
            root = Path(__file__).resolve().parents[1]
            async def missing_runtime_schema(role=owner, *, schema_ready=True, dependency_ready=True):
                from utils import employee_password_preflight as runtime
                ac = await asyncpg.connect(dsn)
                try:
                    await ac.execute(f'SET search_path TO "{schema}"')
                    await ac.execute(f'SET ROLE "{role}"')
                    assert await runtime.inspect_connection(ac) == {
                        "status": "missing_schema", "installed": 0,
                        "fresh_install_schema_ready": schema_ready,
                        "existing_dependencies_ready": dependency_ready,
                    }
                    assert not ac.is_in_transaction()
                finally:
                    await ac.close()

            asyncio.run(missing_runtime_schema())
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(reader)))
            asyncio.run(missing_runtime_schema(reader, schema_ready=False, dependency_ready=False))
            cur.execute(sql.SQL("GRANT CREATE ON SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(reader)))
            asyncio.run(missing_runtime_schema(reader, schema_ready=False, dependency_ready=False))
            cur.execute(sql.SQL("GRANT REFERENCES(user_id) ON users TO {}").format(sql.Identifier(reader)))
            asyncio.run(missing_runtime_schema(reader, schema_ready=True, dependency_ready=False))
            cur.execute(sql.SQL("REVOKE REFERENCES(user_id) ON users FROM {}").format(sql.Identifier(reader)))
            cur.execute(sql.SQL("REVOKE CREATE ON SCHEMA {} FROM {}").format(sql.Identifier(schema), sql.Identifier(reader)))
            cur.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
            cur.execute("ALTER TABLE users FORCE ROW LEVEL SECURITY")
            asyncio.run(missing_runtime_schema(dependency_ready=False))
            cur.execute("ALTER TABLE users NO FORCE ROW LEVEL SECURITY")
            cur.execute("ALTER TABLE users DISABLE ROW LEVEL SECURITY")
            asyncio.run(missing_runtime_schema())
            for migration in ("065_employee_first_login.sql", "067_employee_password_campaign.sql", "068_employee_browser_challenge.sql"):
                cur.execute((root / "database" / migration).read_text())
            cur.execute("""SELECT c.relrowsecurity,c.relforcerowsecurity,pg_get_userbyid(c.relowner),
                           row_security_active(c.oid),
                           has_table_privilege(c.oid,'SELECT'),
                           has_table_privilege(c.oid,'INSERT'),
                           has_table_privilege(c.oid,'DELETE'),
                           NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a WHERE a.grantee=0)
                       FROM pg_class c WHERE c.oid=to_regclass('wokker_employee_first_login')""")
            assert cur.fetchone() == (True, False, owner, False, True, True, True, True)

            cur.execute("INSERT INTO users(user_id,login,is_super_admin) VALUES(11,'emp11',false),(12,'adm12',true)")
            before = _read_campaign_preflight(cur)
            assert before[0] == [(owner, False, False)]
            assert len(before[1]) == 3
            # installed, owner, RLS enabled, not forced, no effective RLS,
            # PUBLIC revoked, no policies, required write/read privileges.
            assert all(row[1:] == (True, True, True, False, False, True, 0,
                                    True, True, True, True) for row in before[1])
            assert before[2:] == [[(False, True)], [(1, 1, 0)],
                                  [(False, 0, 0, 0, 0, 0, 0)], [(1,)], [(0,)]]
            async def runtime_before():
                from utils import employee_password_preflight as runtime
                ac = await asyncpg.connect(dsn)
                try:
                    await ac.execute(f'SET search_path TO "{schema}"')
                    await ac.execute(f'SET ROLE "{owner}"')
                    result = await runtime.inspect_connection(ac)
                    assert result["status"] == "database_preflight_ready"
                    assert result["eligible"] == result["eligible_not_enrolled"] == 1
                    assert result["excluded_superadmins"] == 1
                    assert result["enrolled"] == result["open_individual_first_logins"] == 0
                    assert result["challenge_rows"] == result["live_challenges"] == 0
                    assert result["invalid_eligible_logins"] == result["eligible_login_collision_groups"] == 0
                    assert "runtime_role" not in result
                    assert not ac.is_in_transaction()
                    assert await ac.fetchval("SELECT count(*) FROM wokker_employee_password_campaign") == 0
                    await ac.execute("RESET ROLE")
                    assert await runtime.inspect_connection(ac) == {"status": "blocked_role"}
                finally:
                    await ac.close()

            asyncio.run(runtime_before())
            start_sql = (root / "ops/employee_password_campaign/start.sql").read_text()
            # Visibility may change after a successful, separate preflight.
            # A filtered users scan must not consume the one-shot start marker.
            cur.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
            cur.execute("ALTER TABLE users FORCE ROW LEVEL SECURITY")
            try:
                with pytest.raises(psycopg2.errors.InsufficientPrivilege, match="row-level security"):
                    cur.execute(start_sql)
            finally:
                cur.execute("ROLLBACK")
                cur.execute("ALTER TABLE users NO FORCE ROW LEVEL SECURITY")
                cur.execute("ALTER TABLE users DISABLE ROW LEVEL SECURITY")
            assert _read_campaign_preflight(cur) == before
            cur.execute(start_sql)
            started = _read_campaign_preflight(cur)
            assert started[2:] == [[(False, True)], [(1, 1, 0)],
                                   [(True, 1, 1, 0, 0, 0, 0)], [(0,)], [(0,)]]
            # Deliberately corrupt a synthetic cohort, verify a non-zero
            # admin count is reported without exposing any employee identifiers.
            cur.execute("INSERT INTO wokker_employee_password_campaign_members(user_id) VALUES(12)")
            assert _read_campaign_preflight(cur)[4] == [(True, 2, 2, 0, 1, 0, 0)]
            cur.execute("DELETE FROM wokker_employee_password_campaign_members WHERE user_id=12")
            cur.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
            cur.execute("ALTER TABLE users FORCE ROW LEVEL SECURITY")
            try:
                with pytest.raises(psycopg2.errors.InsufficientPrivilege, match="row-level security"):
                    _read_campaign_preflight(cur)
            finally:
                cur.execute("ALTER TABLE users NO FORCE ROW LEVEL SECURITY")
                cur.execute("ALTER TABLE users DISABLE ROW LEVEL SECURITY")
            assert setup.campaign_pending_locked(cur, 11)
            assert not setup.campaign_pending_locked(cur, 12)
            temporary = setup.issue()
            setup.install(cur, 11, "emp11", temporary)
            cur.execute("SELECT temporary_hash FROM wokker_employee_first_login WHERE user_id=11")
            assert verify_password(temporary, cur.fetchone()[0])
            assert _read_campaign_preflight(cur)[6] == [(1,)]

            # A separate ordinary role with table SELECT still cannot see rows,
            # since the existing migration deliberately has no RLS policies.
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(reader)))
            cur.execute(sql.SQL("GRANT SELECT ON wokker_employee_first_login, users, wokker_employee_password_campaign, wokker_employee_password_campaign_members TO {}").format(sql.Identifier(reader)))
            cur.execute("RESET ROLE")
            cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(reader)))
            cur.execute("SELECT current_user,row_security_active('wokker_employee_first_login'::regclass)")
            assert cur.fetchone() == (reader, True)
            cur.execute("SELECT count(*) FROM wokker_employee_first_login")
            assert cur.fetchone()[0] == 0
            cur.execute("SELECT count(*) FROM wokker_employee_password_campaign_members")
            assert cur.fetchone()[0] == 0
            with pytest.raises(psycopg2.errors.InsufficientPrivilege, match="row-level security"):
                _read_campaign_preflight(cur)
            # A filtered SELECT must not turn a pending account into "not enrolled".
            with pytest.raises(psycopg2.OperationalError, match="membership visibility unavailable"):
                setup.campaign_pending_locked(cur, 11)
            assert not setup.campaign_pending_locked(cur, 12)

            async def async_check():
                # Roles and schema use UUID-derived names; the connection is the
                # same isolated provisioning fixture, not a production DSN.
                ac = await asyncpg.connect(dsn)
                try:
                    await ac.execute(f'SET search_path TO "{schema}"')
                    await ac.execute(f'SET ROLE "{owner}"')
                    from utils import employee_password_preflight as runtime
                    report = await runtime.inspect_connection(ac)
                    # The stricter four-table report refuses the explicit reader ACL.
                    assert report == {"status": "blocked_table_security"}
                    assert not ac.is_in_transaction()
                    assert await setup.campaign_pending_async_locked(ac, 11)
                    assert not await setup.campaign_pending_async_locked(ac, 12)
                    await ac.execute("RESET ROLE")
                    await ac.execute(f'SET ROLE "{reader}"')
                    assert await runtime.inspect_connection(ac) == {"status": "blocked_table_security"}
                    assert not ac.is_in_transaction()
                    with pytest.raises(psycopg2.OperationalError, match="membership visibility unavailable"):
                        await setup.campaign_pending_async_locked(ac, 11)
                    assert not await setup.campaign_pending_async_locked(ac, 12)
                finally:
                    await ac.close()

            asyncio.run(async_check())
            cur.execute("RESET ROLE")
            cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(owner)))
            cur.execute("DELETE FROM wokker_employee_first_login WHERE user_id=11")
            assert cur.rowcount == 1
            cur.execute("SELECT count(*) FROM wokker_employee_first_login")
            assert cur.fetchone()[0] == 0
    finally:
        try:
            with conn.cursor() as cur:
                # The migration contains an explicit BEGIN; leave no aborted
                # transaction or test role even when a rehearsal assertion fails.
                if conn.get_transaction_status() != TRANSACTION_STATUS_IDLE:
                    cur.execute("ROLLBACK")
                cur.execute("RESET ROLE")
                cur.execute("RESET search_path")
                if schema_created:
                    cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
                for role in reversed(created_roles):
                    cur.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        finally:
            conn.close()


def test_campaign_http_requires_current_password_and_no_session(monkeypatch):
    monkeypatch.setenv("WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN", "1")
    monkeypatch.setenv("WOKKER_EMPLOYEE_FIRST_LOGIN", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    user = {"user_id": 41, "login": "emp01", "password_hash": hash_password("old pass"),
            "is_fired": False, "is_super_admin": False, "position": "Повар"}
    pending = {"value": True}
    for module in (portal, route):
        monkeypatch.setattr(module, "_sync_get_user_by_login", lambda login: user if login == "emp01" else None)
        monkeypatch.setattr(module, "_check_rate_limit", lambda _: True)
    monkeypatch.setattr(portal, "_reset_rate_limit", lambda _: None)
    monkeypatch.setattr(setup, "campaign_required", lambda account: pending["value"] and account is user)

    def complete(u, current, permanent):
        if not pending["value"] or u is not user or not verify_password(current, user["password_hash"]):
            return False
        user["password_hash"] = hash_password(permanent)
        pending["value"] = False
        return True

    monkeypatch.setattr(setup, "activate_campaign", complete)
    monkeypatch.setattr(portal, "_sync_rotate_portal_session", lambda *args: "test-session")

    async def scenario():
        app = web.Application()
        portal.register_portal_session_routes(app)
        app.add_routes(route.routes)
        async with TestClient(TestServer(app)) as client:
            credentials = {"login": "emp01", "password": "old pass"}
            assert (await client.post("/api/portal/login", headers=_HEADERS,
                                      json={**credentials, "password": "wrong"})).status == 401
            resp = await client.post("/api/portal/login", headers=_HEADERS, json=credentials)
            assert resp.status == 409 and not resp.cookies
            assert await resp.json() == {"error": "first_login_required"}
            payload = {**credentials, "new_password": _PERMANENT}
            resp = await client.post("/api/portal/first-login", headers={**_HEADERS, "Origin":"https://other.invalid"}, json=payload)
            assert resp.status == 403
            resp = await client.post("/api/portal/first-login", headers=_HEADERS, json=payload)
            assert resp.status == 200 and not resp.cookies
            assert (await client.post("/api/portal/first-login", headers=_HEADERS, json=payload)).status == 401
            assert (await client.post("/api/portal/login", headers=_HEADERS, json=credentials)).status == 401
            assert (await client.post("/api/portal/login", headers=_HEADERS,
                                      json={**credentials, "password": _PERMANENT})).status == 200

    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"), reason="isolated PostgreSQL required")
def test_campaign_enrollment_and_concurrent_completion(monkeypatch):
    from routes import wokker_native
    from utils import auth_helpers
    dsn = os.environ["PORTAL_TEST_DSN"]
    schema = "campaign_" + uuid.uuid4().hex

    @contextmanager
    def connect():
        conn = psycopg2.connect(dsn, options=f"-c search_path={schema}")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    root = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(setup, "get_conn", connect)
    monkeypatch.setattr(auth_helpers, "get_conn", connect)
    monkeypatch.setenv("WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN", "1")
    monkeypatch.setattr(portal, "get_conn", connect)
    monkeypatch.setattr(wokker_native, "get_conn", connect)
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS", "emp01")

    def issue_sessions(stored):
        secret = os.urandom(32)
        return [wokker_native._sync_issue_native(1, "emp01", stored, secret, None),
                portal._sync_rotate_portal_session(1, stored, None, secret, mobile=True),
                portal._sync_rotate_portal_session(1, stored, None, secret)]

    old = "old employee password"
    old_hash = hash_password(old)
    with connect() as db, db.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        cur.execute("""CREATE TABLE users(user_id bigint PRIMARY KEY, login text UNIQUE, password_hash text,
                   is_fired boolean DEFAULT false, is_super_admin boolean DEFAULT false, position text DEFAULT 'Сотрудник');
                   CREATE TABLE web_sessions(token text PRIMARY KEY, user_id bigint,last_used_at timestamptz DEFAULT now());
                   CREATE TABLE sales_sessions(token_hash text PRIMARY KEY,user_id bigint);
                   CREATE TABLE timesheet_sessions(token_hash text PRIMARY KEY,user_id bigint);
                   CREATE TABLE control_sessions(token_hash text PRIMARY KEY,user_id bigint);""")
        cur.execute((root / "database/067_employee_password_campaign.sql").read_text())
    try:
        with connect() as db, db.cursor() as cur:
            cur.execute("INSERT INTO users VALUES (1,'emp01',%s,false,false),(2,'adm02',%s,false,true),(3,'emp03',%s,true,false)",
                        (old_hash, old_hash, old_hash))
            cur.execute("INSERT INTO web_sessions VALUES('existing',1,now())")
            for table in ("sales_sessions", "timesheet_sessions", "control_sessions"):
                cur.execute(sql.SQL("INSERT INTO {} VALUES('existing',1)").format(sql.Identifier(table)))
            cur.execute((root / "ops/employee_password_campaign/start.sql").read_text())
        worker = {"user_id":1, "login":"emp01", "password_hash":old_hash, "is_fired":False, "is_super_admin":False}
        assert setup.campaign_required(worker)
        assert not setup.campaign_required({**worker, "user_id":2, "is_super_admin":True})
        assert issue_sessions(old_hash) == [None, None, None]
        assert auth_helpers._sync_create_session(1, old_hash) is None
        assert auth_helpers._sync_create_session(2, old_hash)
        with connect() as db, db.cursor() as cur:
            cur.execute("SELECT user_id,password_hash FROM users ORDER BY user_id")
            assert cur.fetchall() == [(1,old_hash),(2,old_hash),(3,old_hash)]
            cur.execute("SELECT count(*) FROM web_sessions WHERE user_id=1")
            assert cur.fetchone()[0] == 1
            cur.execute("INSERT INTO users VALUES (4,'emp04',%s,false,false)", (old_hash,))
            cur.execute((root / "ops/employee_password_campaign/start.sql").read_text())
            cur.execute("SELECT user_id FROM wokker_employee_password_campaign_members")
            assert cur.fetchall() == [(1,)]
        assert not setup.activate_campaign(worker, "wrong", _PERMANENT)
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(lambda p: setup.activate_campaign(worker, old, p),
                                   [_PERMANENT, "second selected password"]))
        assert sum(result) == 1
        with connect() as db, db.cursor() as cur:
            cur.execute("SELECT password_hash FROM users WHERE user_id=1")
            new_hash = cur.fetchone()[0]
            assert verify_password([_PERMANENT,"second selected password"][result.index(True)], new_hash)
            for table in ("web_sessions","sales_sessions","timesheet_sessions","control_sessions"):
                cur.execute(sql.SQL("SELECT count(*) FROM {} WHERE user_id=1").format(sql.Identifier(table)))
                assert cur.fetchone()[0] == 0
            cur.execute((root / "ops/employee_password_campaign/start.sql").read_text())
        assert not setup.campaign_required(worker)
        assert not setup.activate_campaign(worker,old,_PERMANENT)
        assert issue_sessions(old_hash) == [None, None, None]
        assert all(issue_sessions(new_hash))
        assert auth_helpers._sync_create_session(1,new_hash)
    finally:
        with connect() as db, db.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))



def test_campaign_challenges_all_independent_password_entry_points(monkeypatch):
    from routes import auth, sales, control, timesheet, wokker_native
    monkeypatch.setenv("WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN", "1")
    monkeypatch.delenv("WOKKER_EMPLOYEE_FIRST_LOGIN", raising=False)
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    worker = {"user_id": 41, "login": "emp01", "password_hash": hash_password("old pass"),
              "position": "HR", "is_admin": True, "is_super_admin": False, "is_fired": False}
    for module in (auth, portal, sales, control, timesheet, wokker_native):
        monkeypatch.setattr(module, "_sync_get_user_by_login", lambda login: worker if login == "emp01" else None)
        monkeypatch.setattr(module, "_check_rate_limit", lambda _: True)
        monkeypatch.setattr(module, "_reset_rate_limit", lambda _: None)
    monkeypatch.setattr(auth, "admin_panel_allowed", lambda _: True)
    monkeypatch.setattr(sales, "_sales_allowed", lambda _: True)
    monkeypatch.setattr(control, "control_allowed", lambda _: True)
    monkeypatch.setattr(timesheet, "timesheet_allowed", lambda _: True)
    monkeypatch.setattr(wokker_native, "_secret", lambda _: b"x"*32)
    monkeypatch.setattr(wokker_native, "_pilot_login_allowed", lambda _: True)
    monkeypatch.setattr(setup, "campaign_required", lambda account: account is worker)

    async def scenario():
        app = web.Application()
        for path, handler in (
            ("/staff", auth.handle_auth_login_staff), ("/admin", auth.handle_auth_login_admin),
            ("/portal", portal.handle_portal_login),
            ("/sales", sales.sales_login), ("/control", control.login),
            ("/timesheet", timesheet.timesheet_login), ("/native", wokker_native.login),
        ):
            app.router.add_post(path,handler)
        async with TestClient(TestServer(app)) as client:
            for path in ("/staff","/admin","/portal","/sales","/control","/timesheet","/native"):
                bad = await client.post(path, headers=_HEADERS, json={"login":"emp01","password":"wrong"})
                assert bad.status == 401, path
                good = await client.post(path, headers=_HEADERS, json={"login":"emp01","password":"old pass"})
                assert good.status == 409 and not good.cookies, path
                assert await good.json() == {"error":"first_login_required"}, path

    asyncio.run(scenario())


def test_runtime_employee_preflight_is_default_off_and_once(monkeypatch, tmp_path, caplog):
    from utils import employee_password_preflight as runtime

    class Pool:
        calls = 0

        @contextmanager
        def sync_unused(self):
            raise AssertionError("not a sync pool")

        def acquire(self, timeout):
            assert timeout == 3
            self.calls += 1
            class Lease:
                async def __aenter__(self):
                    return object()
                async def __aexit__(self, *exc):
                    pass
            return Lease()

    async def report(_conn):
        return {"status": "blocked_role"}

    monkeypatch.setattr(runtime, "inspect_connection", report)
    monkeypatch.setattr(runtime, "MARKERS", tmp_path / "markers")
    monkeypatch.delenv(runtime.ENABLE, raising=False)
    monkeypatch.delenv(runtime.RUN_ID, raising=False)
    pool = Pool()
    asyncio.run(runtime.run(pool))
    assert pool.calls == 0
    monkeypatch.setenv(runtime.ENABLE, "1")
    monkeypatch.setenv(runtime.RUN_ID, "../invalid")
    asyncio.run(runtime.run(pool))
    assert pool.calls == 0
    monkeypatch.setenv(runtime.RUN_ID, str(uuid.uuid4()))
    with caplog.at_level("INFO"):
        asyncio.run(runtime.run(pool))
        asyncio.run(runtime.run(pool))
    assert pool.calls == 1
    assert "blocked_role" in caplog.text
    assert "already_attempted_or_invalid_marker" in caplog.text


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"), reason="isolated PostgreSQL required")
def test_legacy_admin_password_fire_restore_revoke_all_bearers_atomically(monkeypatch):
    """Existing admin mutation endpoints; no new password schema or production data."""
    import hashlib
    from types import SimpleNamespace
    from psycopg2.extensions import parse_dsn
    import asyncpg
    from routes import sales, timesheet

    dsn = os.environ["PORTAL_TEST_DSN"]
    spec = parse_dsn(dsn)
    if spec.get("host") not in {"127.0.0.1", "localhost", "::1"} or spec.get("dbname") != "portal_test":
        pytest.skip("isolated loopback portal_test required")
    root = Path(__file__).resolve().parents[1]
    schema = "legacy_revoke_" + uuid.uuid4().hex
    original = "synthetic-old-password"
    next_password = "synthetic-new-password"
    old_hash = hash_password(original)
    actor = {"user_id": 9, "login": "adm09", "position": "HR",
             "is_admin": True, "is_super_admin": True, "is_fired": False, "permissions": {}}
    stores = ("web_sessions", "sales_sessions", "timesheet_sessions", "control_sessions")

    @contextmanager
    def connect():
        conn = psycopg2.connect(dsn, options=f"-c search_path={schema}")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def bearer(uid):
        return "synthetic-legacy-bearer-" + ("x" * 24) + str(uid)

    def digest(uid):
        return hashlib.sha256(bearer(uid).encode()).hexdigest()

    def user(uid, *_):
        # Authentication and directory lookup are separate from the actual
        # mutation transaction. Return only synthetic authorization fields.
        with connect() as db, db.cursor() as cur:
            cur.execute("SELECT user_id,login,position,is_admin,is_super_admin,is_fired,permissions FROM users WHERE user_id=%s", (uid,))
            row = cur.fetchone()
            return dict(zip([x.name for x in cur.description], row)) if row else None

    def state(uid):
        with connect() as db, db.cursor() as cur:
            cur.execute("SELECT password_hash,is_fired,is_admin,permissions FROM users WHERE user_id=%s", (uid,))
            return cur.fetchone()

    def sessions(uid):
        with connect() as db, db.cursor() as cur:
            result = []
            for table in stores:
                cur.execute(sql.SQL("SELECT count(*) FROM {} WHERE user_id=%s").format(sql.Identifier(table)), (uid,))
                result.append(cur.fetchone()[0])
            return result

    def audit_count(uid, action):
        with connect() as db, db.cursor() as cur:
            cur.execute("SELECT count(*) FROM admin_audit WHERE target_id=%s AND action=%s", (str(uid), action))
            return cur.fetchone()[0]

    for flag in ("WOKKER_EMPLOYEE_FIRST_LOGIN", "WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN",
                 "WOKKER_EMPLOYEE_BROWSER_CHALLENGE", "WOKKER_EMPLOYEE_DELEGATED_RESETS"):
        monkeypatch.delenv(flag, raising=False)
    monkeypatch.setattr(users, "get_conn", connect)
    monkeypatch.setattr(timesheet, "get_conn", connect)
    monkeypatch.setattr(users, "_sync_get_user_by_id", user)

    async def get_admin(_request):
        return actor, None

    async def manage(_actor, _uid):
        return True

    async def run(fn, *args):
        return fn(*args)

    monkeypatch.setattr(users, "get_admin_user", get_admin)
    monkeypatch.setattr(users, "_check_admin_can_manage_user", manage)
    monkeypatch.setattr(users, "_run", run)

    with connect() as db, db.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        cur.execute("""CREATE TABLE users(user_id bigint PRIMARY KEY, login text UNIQUE, password_hash text,
                       position text, is_admin boolean NOT NULL, is_super_admin boolean NOT NULL,
                       is_fired boolean NOT NULL, permissions jsonb NOT NULL DEFAULT '{}',
                       restaurant_key text, fired_at timestamptz, fired_by text);
                       CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                       CREATE TABLE admin_audit(admin_id bigint,action text,target_type text,target_id text,details text);""")
        for filename in ("005_sales_sessions.sql","006_timesheet_sessions.sql","007_control_sessions.sql",
                         "020_control_mobile_sessions.sql","022_control_session_revocation.sql"):
            cur.execute((root / "database" / filename).read_text())
        for uid in (1, 2, 3, 4, 5, 9):
            cur.execute("""INSERT INTO users(user_id,login,password_hash,position,is_admin,is_super_admin,is_fired,permissions)
                           VALUES(%s,%s,%s,'Управляющий смены',true,%s,%s,'{"sales_access":true,"timesheet_access":true}')""",
                        (uid, f"emp0{uid}", old_hash, uid==9, uid==3))
            cur.execute("INSERT INTO web_sessions VALUES(%s,%s,now())", (bearer(uid),uid))
            for table in stores[1:]:
                cur.execute(sql.SQL("INSERT INTO {}(token_hash,user_id) VALUES(%s,%s)").format(sql.Identifier(table)),(digest(uid),uid))
        cur.execute("""SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                       WHERE n.nspname=%s AND c.relname IN ('wokker_employee_first_login','wokker_employee_password_campaign',
                       'wokker_employee_password_campaign_members','wokker_employee_browser_challenge')""", (schema,))
        assert cur.fetchone()==(0,)

    async def scenario():
        ap = await asyncpg.create_pool(dsn=dsn, server_settings={"search_path":schema},min_size=1,max_size=2)
        monkeypatch.setattr(sales.db,"get_pool",lambda app:ap)
        def sales_request(uid):
            return SimpleNamespace(headers={"Authorization":"Bearer "+bearer(uid)},app={})
        async def old_bearers(uid):
            return (bool(await sales._sales_user(sales_request(uid))),
                    timesheet.timesheet_allowed(timesheet._sync_timesheet_session(bearer(uid))))
        app = web.Application()
        for path,fn in (("/edit",users.handle_admin_user_update),("/fire",users.handle_admin_user_fire),
                        ("/restore",users.handle_admin_user_restore)):
            app.router.add_post(path,fn)
        try:
            async with TestClient(TestServer(app)) as client:
                # The actual independent legacy auth readers accept these
                # synthetic tokens before the operator changes anything.
                for uid in (1,2,4,5):
                    assert await old_bearers(uid)==(True,True)
                    assert sessions(uid)==[1,1,1,1]
                # Card legacy edit (the path used while FIRST_LOGIN is OFF).
                r=await client.post("/edit",json={"user_id":1,"updates":{"password":next_password}})
                assert r.status==200
                assert verify_password(next_password,state(1)[0])
                assert not verify_password(original,state(1)[0])
                assert sessions(1)==[0,0,0,0]
                assert await old_bearers(1)==(False,False)

                # Firing must revoke the real independent bearer stores;
                # restoration and re-granting rights cannot revive old tokens.
                assert (await client.post("/fire",json={"user_id":2})).status==200
                assert state(2)[1] is True and sessions(2)==[0,0,0,0]
                assert await old_bearers(2)==(False,False)
                assert audit_count(2,"user_fire")==1
                assert (await client.post("/restore",json={"user_id":2})).status==200
                with connect() as db,db.cursor() as cur:
                    cur.execute("""UPDATE users SET is_admin=true,permissions='{"sales_access":true,"timesheet_access":true}' WHERE user_id=2""")
                assert state(2)[1] is False and sessions(2)==[0,0,0,0]
                assert await old_bearers(2)==(False,False)
                assert audit_count(2,"user_restore")==1

                # Pre-existing fired employees may still have old bearer rows
                # from before this change. Restoration must revoke those too.
                assert state(3)[1] is True and sessions(3)==[1,1,1,1]
                assert await old_bearers(3)==(False,False)

                # Force a failure in one of the four revocation stores.
                # Password/fire/restore changes and earlier deletes must roll
                # back together rather than report success with some old tokens.
                with connect() as db,db.cursor() as cur:
                    cur.execute("""CREATE FUNCTION reject_synthetic_revocation() RETURNS trigger LANGUAGE plpgsql
                        AS $$BEGIN IF OLD.user_id IN (3,4) THEN RAISE EXCEPTION 'synthetic rollback'; END IF; RETURN OLD; END$$;
                        CREATE TRIGGER reject_synthetic_revocation BEFORE DELETE ON timesheet_sessions FOR EACH ROW
                        EXECUTE FUNCTION reject_synthetic_revocation();""")
                before4=state(4)
                assert (await client.post("/edit",json={"user_id":4,"updates":{"password":next_password}})).status==500
                assert state(4)==before4 and sessions(4)==[1,1,1,1]
                assert (await client.post("/fire",json={"user_id":4})).status==500
                assert state(4)==before4 and sessions(4)==[1,1,1,1] and audit_count(4,"user_fire")==0
                before3=state(3)
                assert (await client.post("/restore",json={"user_id":3})).status==500
                assert state(3)==before3 and sessions(3)==[1,1,1,1] and audit_count(3,"user_restore")==0
                with connect() as db,db.cursor() as cur:
                    cur.execute("DROP TRIGGER reject_synthetic_revocation ON timesheet_sessions")
                assert (await client.post("/restore",json={"user_id":3})).status==200
                assert state(3)[1] is False and sessions(3)==[0,0,0,0]
                assert await old_bearers(3)==(False,False)

                # Idempotent restore of an already active account does not
                # revoke its legitimate sessions. Superadmin fire is forbidden.
                assert (await client.post("/restore",json={"user_id":5})).status==200
                assert sessions(5)==[1,1,1,1] and await old_bearers(5)==(True,True)
                assert (await client.post("/fire",json={"user_id":9})).status==403
                assert state(9)[1] is False and sessions(9)==[1,1,1,1]
        finally:
            await ap.close()

    try:
        asyncio.run(scenario())
    finally:
        with connect() as db,db.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
