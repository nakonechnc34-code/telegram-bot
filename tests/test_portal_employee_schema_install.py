"""Isolated fresh-install ACL rehearsal; never execute against production."""
import os
import re
import uuid
from pathlib import Path

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
import pytest


ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "ops/employee_password_campaign/install_four_tables.sql"
MIGRATIONS = (
    "065_employee_first_login.sql",
    "067_employee_password_campaign.sql",
    "068_employee_browser_challenge.sql",
)
TARGETS = (
    "wokker_employee_first_login",
    "wokker_employee_password_campaign",
    "wokker_employee_password_campaign_members",
    "wokker_employee_browser_challenge",
)
DATA_API = ("anon", "authenticated", "service_role")


def test_atomic_employee_install_keeps_canonical_runtime_ddl():
    """The operator file copies only exact table DDL (no IF NOT EXISTS)."""
    text = INSTALL.read_text()
    for name in MIGRATIONS:
        expected = "\n".join(
            line for line in (ROOT / "database" / name).read_text().splitlines()
            if not re.match(r"^\s*(?:--|BEGIN;|COMMIT;)", line)
        ).strip().replace("CREATE TABLE IF NOT EXISTS ", "CREATE TABLE ")
        assert expected in text
    assert text.count("CREATE TABLE ") == 4
    assert text.count("\nBEGIN;") == text.count("\nCOMMIT;") == 1
    assert "ALTER DEFAULT PRIVILEGES" not in text


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"), reason="isolated PostgreSQL required")
def test_atomic_employee_install_supabase_default_acl_and_rollback():
    dsn = os.environ["PORTAL_TEST_DSN"]
    spec = parse_dsn(dsn)
    if spec.get("host") not in {"127.0.0.1", "localhost", "::1"} or spec.get("dbname") != "portal_test":
        pytest.skip("operator rehearsal requires isolated loopback portal_test")
    suffix = uuid.uuid4().hex
    schema = "employee_install_" + suffix
    owner = "employee_owner_" + suffix
    reader = "employee_other_" + suffix
    created_roles = []
    schema_created = False
    conn = psycopg2.connect(dsn)
    conn.autocommit = True
    install = INSTALL.read_text()

    def targets(cur):
        cur.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname=%s AND c.relname=ANY(%s)",
            (schema, list(TARGETS)),
        )
        return cur.fetchone()[0]

    def defaults(cur):
        cur.execute(
            "SELECT d.defaclobjtype,d.defaclacl::text FROM pg_default_acl d "
            "JOIN pg_namespace n ON n.oid=d.defaclnamespace "
            "WHERE d.defaclrole=(SELECT oid FROM pg_roles WHERE rolname=%s) "
            "AND n.nspname=%s ORDER BY d.defaclobjtype",
            (owner, schema),
        )
        return cur.fetchall()

    def set_runtime(cur, role=owner):
        cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
        cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))

    def expect_abort(cur, message):
        with pytest.raises(psycopg2.Error, match=message):
            cur.execute(install)
        cur.execute("ROLLBACK")

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), rolsuper FROM pg_roles WHERE rolname=current_user")
            if cur.fetchone() != ("portal_test", True):
                pytest.skip("isolated provisioning test role required")
            # A fresh CI database is required; don't alter pre-existing role grants.
            cur.execute("SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)", (list(DATA_API),))
            assert cur.fetchone()[0] == 0, "pre-existing Data API roles in disposable test cluster"
            for role in (owner, reader, *DATA_API):
                clause = sql.SQL("BYPASSRLS") if role == "service_role" else sql.SQL("NOBYPASSRLS")
                cur.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION {}").format(sql.Identifier(role), clause))
                created_roles.append(role)
            cur.execute(sql.SQL("CREATE SCHEMA {} AUTHORIZATION {}").format(sql.Identifier(schema), sql.Identifier(owner)))
            schema_created = True
            set_runtime(cur)
            cur.execute("""CREATE TABLE users(user_id bigint PRIMARY KEY, note text);
                           INSERT INTO users VALUES (1,'synthetic');
                           CREATE TABLE web_sessions(token text PRIMARY KEY);
                           INSERT INTO web_sessions VALUES('synthetic-existing')""")
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                sql.Identifier(schema), sql.SQL(",").join(map(sql.Identifier, (*DATA_API, reader)))))
            # Model actual Supabase default grants, including PG17's MAINTAIN.
            for object_type in ("TABLES", "SEQUENCES"):
                cur.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT ALL ON {} TO {}").format(
                    sql.Identifier(schema), sql.SQL(object_type), sql.SQL(",").join(map(sql.Identifier, DATA_API))))
            before_defaults = defaults(cur)
            assert len(before_defaults) == 2

            # Partial installs are never repaired/silently re-owned or revoked.
            cur.execute("CREATE TABLE wokker_employee_first_login(marker text)")
            cur.execute("INSERT INTO wokker_employee_first_login VALUES('previous')")
            expect_abort(cur, "target already exists")
            assert targets(cur) == 1
            cur.execute("SELECT marker FROM wokker_employee_first_login")
            assert cur.fetchone() == ("previous",)
            cur.execute("DROP TABLE wokker_employee_first_login")
            # Unknown default grantee fails the entire atomic install, even after
            # named API revocation, with default ACLs and existing rows untouched.
            cur.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT SELECT ON TABLES TO {}").format(
                sql.Identifier(schema), sql.Identifier(reader)))
            drift = defaults(cur)
            expect_abort(cur, "unsafe table ACL")
            assert targets(cur) == 0 and defaults(cur) == drift
            cur.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA {} REVOKE SELECT ON TABLES FROM {}").format(
                sql.Identifier(schema), sql.Identifier(reader)))
            before_defaults = defaults(cur)
            # Superuser and non-superuser BYPASSRLS role cannot use this install.
            cur.execute("RESET ROLE")
            expect_abort(cur, "invalid runtime role or schema")
            set_runtime(cur, "service_role")
            expect_abort(cur, "invalid runtime role or schema")
            cur.execute("RESET ROLE")
            # Indirect Data API membership in runtime-owner role also stops;
            # direct ACL revocation alone is insufficient.
            cur.execute(sql.SQL("GRANT {} TO authenticated").format(sql.Identifier(owner)))
            set_runtime(cur)
            expect_abort(cur, "unsafe table ACL")
            assert targets(cur) == 0
            cur.execute("RESET ROLE")
            cur.execute(sql.SQL("REVOKE {} FROM authenticated").format(sql.Identifier(owner)))
            set_runtime(cur)

            cur.execute(install)
            assert targets(cur) == 4 and defaults(cur) == before_defaults
            cur.execute(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                "c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user), "
                "(SELECT count(*) FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a WHERE a.grantee<>c.relowner), "
                "(SELECT count(*) FROM pg_attribute a,LATERAL aclexplode(a.attacl) acl WHERE a.attrelid=c.oid AND acl.grantee<>c.relowner) "
                "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname=%s AND c.relname=ANY(%s)",
                (schema, list(TARGETS)),
            )
            rows = cur.fetchall()
            assert {row[0] for row in rows} == set(TARGETS)
            assert all(row[1:] == (True, False, True, 0, 0) for row in rows)
            cur.execute(
                "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname=%s AND c.relkind='S'", (schema,))
            assert cur.fetchone() == (0,)
            for table in TARGETS:
                cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
                assert cur.fetchone() == (0,)
            cur.execute("SELECT count(*) FROM users")
            assert cur.fetchone() == (1,)
            cur.execute("SELECT count(*) FROM web_sessions")
            assert cur.fetchone() == (1,)
            expect_abort(cur, "target already exists")
            assert targets(cur) == 4
            # Try real SELECT in every Data API role (incl. BYPASSRLS).
            cur.execute("RESET ROLE")
            for role in DATA_API:
                set_runtime(cur, role)
                for table in TARGETS:
                    with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                        cur.execute(sql.SQL("SELECT * FROM {}").format(sql.Identifier(table)))
                cur.execute("RESET ROLE")
    finally:
        with conn.cursor() as cur:
            cur.execute("ROLLBACK")
            cur.execute("RESET ROLE")
            cur.execute("RESET search_path")
            if schema_created:
                cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
            for role in reversed(created_roles):
                cur.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        conn.close()


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"), reason="isolated PostgreSQL required")
def test_campaign_dedicated_role_boundary_without_global_role_switch(monkeypatch):
    """Design rehearsal only: production pool selection is deliberately unchanged.

    Same database/lock namespace, independent role. Grant only the campaign
    paths' columns and session writes, not full users access or legacy ownership.
    """
    import asyncio
    from contextlib import contextmanager
    import asyncpg
    from routes import control, portal_session, timesheet, wokker_native
    from utils import auth_helpers, employee_browser_challenge as challenge
    from utils import employee_first_login as first, employee_password_preflight as preflight
    from utils.security import hash_password, verify_password

    dsn = os.environ["PORTAL_TEST_DSN"]
    spec = parse_dsn(dsn)
    if spec.get("host") not in {"127.0.0.1", "localhost", "::1"} or spec.get("dbname") != "portal_test":
        pytest.skip("dedicated-role rehearsal requires isolated loopback portal_test")
    suffix = uuid.uuid4().hex
    schema, legacy, feature = ("auth_boundary_" + suffix,
                               "auth_legacy_" + suffix, "auth_feature_" + suffix)
    created = []
    schema_created = False
    conn = psycopg2.connect(dsn)
    conn.autocommit = True
    identifiers = {k: sql.Identifier(v) for k, v in
                   (("schema", schema), ("legacy", legacy), ("feature", feature))}
    old = "synthetic-old-password"
    new = "synthetic-new-password"
    secret = bytes(range(32))  # synthetic native session requires a 32-byte key
    old_hash = hash_password(old)

    def set_role(cur, role):
        cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
        cur.execute(sql.SQL("SET search_path TO {}").format(identifiers["schema"]))

    def deny(cur, statement):
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute(statement)

    @contextmanager
    def feature_connection():
        ac = psycopg2.connect(dsn, options=f"-c search_path={schema}")
        try:
            with ac:
                with ac.cursor() as cur:
                    cur.execute(sql.SQL("SET LOCAL ROLE {}").format(identifiers["feature"]))
                yield ac
        finally:
            ac.close()

    async def async_check(uid, expect_pending, *, issue=False):
        ac = await asyncpg.connect(dsn)
        try:
            await ac.execute(f'SET search_path TO "{schema}"')
            await ac.execute(f'SET ROLE "{feature}"')
            async with ac.transaction():
                account = await ac.fetchrow(
                    """SELECT user_id,login,password_hash,is_fired,is_super_admin,
                              is_admin,position,permissions,restaurant_key
                       FROM users WHERE user_id=$1 FOR UPDATE""", uid)
                assert account and control.control_allowed(dict(account))
                assert await first.campaign_pending_async_locked(ac, uid) is expect_pending
                if issue:
                    assert not expect_pending
                    # Exact Sales issuance shape; Control deliberately projects
                    # only its authorization fields above instead of SELECT *.
                    assert await ac.fetchval(
                        """INSERT INTO sales_sessions(token_hash,user_id)
                           SELECT $1,u.user_id FROM users u
                           WHERE u.user_id=$2 AND u.password_hash=$3 AND NOT u.is_fired
                           FOR UPDATE OF u RETURNING user_id""",
                        "synthetic-new-sales", uid, account["password_hash"]) == uid
                    await ac.execute(
                        "INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,$3)",
                        "synthetic-new-control", uid, "desktop")
        finally:
            await ac.close()

    async def existing_preflight_still_requires_refactor():
        ac = await asyncpg.connect(dsn)
        try:
            await ac.execute(f'SET search_path TO "{schema}"')
            await ac.execute(f'SET ROLE "{feature}"')
            # The current preflight asks for table-wide SELECT users. Correctly
            # refuses this narrower ACL; a separate exact-column preflight is
            # needed before changing any runtime connection selection.
            assert await preflight.inspect_connection(ac) == {"status": "blocked_dependency_security"}
        finally:
            await ac.close()

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), rolsuper FROM pg_roles WHERE rolname=current_user")
            if cur.fetchone() != ("portal_test", True):
                pytest.skip("isolated provisioning test role required")
            cur.execute(sql.SQL("CREATE ROLE {legacy} NOLOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION BYPASSRLS").format(**identifiers))
            created.append(legacy)
            cur.execute(sql.SQL("CREATE ROLE {feature} NOLOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS").format(**identifiers))
            created.append(feature)
            cur.execute(sql.SQL("CREATE SCHEMA {schema} AUTHORIZATION {legacy}").format(**identifiers))
            schema_created = True
            set_role(cur, legacy)
            cur.execute("""CREATE TABLE users(user_id bigint PRIMARY KEY, login text UNIQUE,
                         password_hash text, is_fired boolean NOT NULL, is_super_admin boolean NOT NULL,
                         is_admin boolean NOT NULL DEFAULT false, position text,
                         permissions jsonb NOT NULL DEFAULT '{}', restaurant_key text,
                         private_note text);
                         CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                         CREATE TABLE sales_sessions(token_hash text PRIMARY KEY,user_id bigint);
                         CREATE TABLE timesheet_sessions(token_hash text PRIMARY KEY,user_id bigint);
                         CREATE TABLE control_sessions(token_hash text PRIMARY KEY,user_id bigint,client_kind text);
                         CREATE TABLE admin_audit(admin_id bigint,action text,target_type text,target_id text,details text);
                         CREATE TABLE unrelated_business_data(marker text);
                         INSERT INTO unrelated_business_data VALUES('synthetic-existing')""")
            cur.execute((ROOT / "database/022_control_session_revocation.sql").read_text())
            cur.execute("""INSERT INTO users(user_id,login,password_hash,is_fired,is_super_admin,is_admin,position,permissions,private_note)
                         VALUES(1,'emp01',%s,false,false,true,'Управляющий смены','{"control_access":true}','not-for-auth'),
                               (2,'gst02',%s,false,false,false,'Тайный гость','{"control_access":true}','not-for-auth'),
                               (3,'adm03',%s,false,true,true,'HR','{}','not-for-auth'),
                               (4,'emp04',%s,true,false,false,'Сотрудник','{}','not-for-auth')""",
                        (old_hash, old_hash, old_hash, old_hash))
            for uid in (1, 2, 3):
                cur.execute("INSERT INTO web_sessions VALUES(%s,%s,now())", (f"old-{uid}", uid))
                for table in ("sales_sessions", "timesheet_sessions"):
                    cur.execute(sql.SQL("INSERT INTO {} VALUES(%s,%s)").format(sql.Identifier(table)), (f"old-{uid}", uid))
                cur.execute("INSERT INTO control_sessions VALUES(%s,%s,'mobile')", (f"old-{uid}", uid))

            # Temporarily permit fresh setup in this disposable schema only.
            cur.execute(sql.SQL("GRANT USAGE,CREATE ON SCHEMA {schema} TO {feature}").format(**identifiers))
            cur.execute(sql.SQL("""GRANT SELECT(user_id,login,password_hash,is_fired,is_super_admin,is_admin,position,permissions,restaurant_key),
                                 UPDATE(password_hash),REFERENCES(user_id) ON users TO {feature}""").format(**identifiers))
            cur.execute(sql.SQL("GRANT SELECT(token,user_id,last_used_at), INSERT(token,user_id,last_used_at), DELETE ON web_sessions TO {feature}").format(**identifiers))
            cur.execute(sql.SQL("GRANT SELECT(token_hash,user_id), INSERT(token_hash,user_id), DELETE ON sales_sessions,timesheet_sessions TO {feature}").format(**identifiers))
            cur.execute(sql.SQL("GRANT SELECT(token_hash,user_id,client_kind), INSERT(token_hash,user_id,client_kind), DELETE ON control_sessions TO {feature}").format(**identifiers))
            set_role(cur, feature)
            cur.execute(INSTALL.read_text())
            set_role(cur, legacy)
            cur.execute(sql.SQL("REVOKE CREATE ON SCHEMA {schema} FROM {feature}").format(**identifiers))
            cur.execute(sql.SQL("REVOKE REFERENCES(user_id) ON users FROM {feature}").format(**identifiers))

            # Legacy retains its original ownership and privileges; BYPASSRLS
            # alone cannot read new tables without ACL. No membership granted.
            cur.execute("SELECT count(*) FROM users")
            assert cur.fetchone() == (4,)
            cur.execute("SELECT count(*) FROM unrelated_business_data")
            assert cur.fetchone() == (1,)
            cur.execute("SELECT pg_has_role(current_user,%s,'MEMBER')", (feature,))
            assert cur.fetchone() == (False,)
            for table in TARGETS:
                deny(cur, sql.SQL("SELECT * FROM {}").format(sql.Identifier(table)))
            set_role(cur, feature)
            deny(cur, "SELECT private_note FROM users")
            deny(cur, "SELECT * FROM users")
            deny(cur, "UPDATE users SET is_super_admin=true WHERE user_id=1")
            deny(cur, "SELECT * FROM unrelated_business_data")
            deny(cur, "DELETE FROM users WHERE user_id=1")
            deny(cur, "CREATE TABLE unexpected_table(value text)")
            deny(cur, "INSERT INTO admin_audit(admin_id,action) VALUES(1,'not-campaign')")
            # Column UPDATE is enough for users row locks, not broad table lock.
            cur.execute("BEGIN")
            cur.execute("SELECT user_id FROM users WHERE user_id=1 FOR UPDATE")
            assert cur.fetchone() == (1,)
            deny(cur, "LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
            cur.execute("ROLLBACK")
            asyncio.run(existing_preflight_still_requires_refactor())

            # A separate trusted provisioning/operator session must acquire
            # the table lock as legacy owner, then switch to feature owner
            # INSIDE THE SAME transaction. Never GRANT table UPDATE to runtime.
            start = (ROOT / "ops/employee_password_campaign/start.sql").read_text()
            split = "LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE;"
            prefix, sep, body = start.partition(split)
            assert sep and body.count("COMMIT;") == 1
            set_role(cur, legacy)
            cur.execute(prefix + sep)
            cur.execute(sql.SQL("SET LOCAL ROLE {feature}").format(**identifiers))
            cur.execute(body)
            set_role(cur, feature)
            cur.execute("SELECT user_id FROM wokker_employee_password_campaign_members ORDER BY user_id")
            assert cur.fetchall() == [(1,), (2,)]
            # This design rehearsal explicitly supplies its scoped SET ROLE fixture.
            # The direct-login production pool is tested separately without this override.
            from utils import employee_auth_pool
            monkeypatch.setattr(employee_auth_pool, "sync_connection", lambda factory: factory())
            for module in (first, challenge, auth_helpers, portal_session, timesheet, wokker_native):
                monkeypatch.setattr(module, "get_conn", feature_connection)
            monkeypatch.setenv("WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN", "1")
            monkeypatch.setenv("WOKKER_EMPLOYEE_BROWSER_CHALLENGE", "1")
            monkeypatch.delenv("WOKKER_EMPLOYEE_FIRST_LOGIN", raising=False)
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS", "emp01")
            # Existing real sync issuers refuse an enrolled user on the feature
            # connection, and both async paths can share the same row lock.
            assert auth_helpers._sync_create_session(1, old_hash) is None
            assert portal_session._sync_rotate_portal_session(1, old_hash, None, secret) is None
            assert wokker_native._sync_issue_native(1, "emp01", old_hash, secret, None) is None
            assert not timesheet._sync_timesheet_create(1, "synthetic-token", old_hash)
            asyncio.run(async_check(1, True))

            # Withholding the exact control DELETE right causes the real
            # invoker trigger on password update to abort the entire operation.
            guest = {"user_id": 2, "login": "gst02", "password_hash": old_hash,
                     "is_fired": False, "is_super_admin": False, "position": "Тайный гость"}
            set_role(cur, legacy)
            cur.execute(sql.SQL("REVOKE DELETE ON control_sessions FROM {feature}").format(**identifiers))
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                first.activate_campaign(guest, old, new)
            cur.execute("SELECT password_hash FROM users WHERE user_id=2")
            assert cur.fetchone() == (old_hash,)
            cur.execute("SELECT count(*) FROM control_sessions WHERE user_id=2")
            assert cur.fetchone() == (1,)
            cur.execute(sql.SQL("GRANT DELETE ON control_sessions TO {feature}").format(**identifiers))
            assert first.campaign_required(guest)
            assert first.activate_campaign(guest, old, new)

            # Browser-only challenge performs real atomic password change,
            # revocation of all four stores and one new web session.
            cookie = challenge.issue(1, "emp01", old, secret, None)
            assert cookie and challenge.available(cookie, secret)
            assert challenge.complete(cookie, new, secret, "synthetic-new-web") == "ok"
            assert challenge.complete(cookie, new, secret, "not-a-second-session") == "invalid"
            cur.execute("SELECT password_hash FROM users WHERE user_id=1")
            hashed = cur.fetchone()[0]
            assert verify_password(new, hashed)
            for table in ("sales_sessions", "timesheet_sessions", "control_sessions"):
                cur.execute(sql.SQL("SELECT count(*) FROM {} WHERE user_id IN (1,2)").format(sql.Identifier(table)))
                assert cur.fetchone() == (0,)
            cur.execute("SELECT token,user_id FROM web_sessions WHERE user_id IN (1,2)")
            assert cur.fetchall() == [("synthetic-new-web", 1)]
            assert auth_helpers._sync_create_session(1, old_hash) is None
            assert auth_helpers._sync_create_session(1, hashed)
            assert portal_session._sync_rotate_portal_session(1, hashed, None, secret)
            assert wokker_native._sync_issue_native(1, "emp01", hashed, secret, None)
            assert timesheet._sync_timesheet_create(1, "synthetic-new-timesheet", hashed)
            asyncio.run(async_check(1, False, issue=True))
            cur.execute("SELECT count(*) FROM web_sessions WHERE user_id=3 AND token='old-3'")
            assert cur.fetchone() == (1,)
            set_role(cur, feature)
            cur.execute("SELECT count(*) FROM wokker_employee_password_campaign_members WHERE completed_at IS NOT NULL")
            assert cur.fetchone() == (2,)
    finally:
        with conn.cursor() as cur:
            cur.execute("ROLLBACK")
            cur.execute("RESET ROLE")
            cur.execute("RESET search_path")
            if schema_created:
                cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifiers["schema"]))
            for role in reversed(created):
                cur.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        conn.close()
