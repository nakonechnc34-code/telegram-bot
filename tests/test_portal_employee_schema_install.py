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
