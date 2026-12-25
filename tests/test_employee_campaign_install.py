"""Isolated PG role rehearsal of additive first-login schema creation and rollback."""
import os
from pathlib import Path
import uuid

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
import pytest


@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"), reason="isolated PostgreSQL required")
def test_first_login_schema_atomic_rollback():
    dsn = os.environ["PORTAL_TEST_DSN"]
    spec = parse_dsn(dsn)
    if spec.get("host") not in {"127.0.0.1", "localhost", "::1"} or spec.get("dbname") != "portal_test":
        pytest.skip("isolated loopback portal_test only")
    suffix = uuid.uuid4().hex
    schema, owner, reader = ("rollback_schema_" + suffix, "rollback_owner_" + suffix,
                             "rollback_reader_" + suffix)
    names = ("wokker_employee_first_login", "wokker_employee_password_campaign",
             "wokker_employee_password_campaign_members")
    root = Path(__file__).resolve().parents[1]
    bodies = []
    for path in ("database/065_employee_first_login.sql", "database/067_employee_password_campaign.sql"):
        lines = [line.strip() for line in (root / path).read_text().splitlines()
                 if line.strip() and not line.lstrip().startswith("--")]
        assert lines[0] == "BEGIN;" and lines[-1] == "COMMIT;"
        assert not any(line.startswith(("BEGIN", "COMMIT", "ROLLBACK")) for line in lines[1:-1])
        bodies.append("\n".join(lines[1:-1]))
    conn = psycopg2.connect(dsn)
    conn.autocommit = True
    created_roles = []
    schema_created = False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), rolsuper FROM pg_roles WHERE rolname=current_user")
            assert cur.fetchone() == ("portal_test", True)
            for role in (owner, reader):
                cur.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(sql.Identifier(role)))
                created_roles.append(role)
            cur.execute(sql.SQL("CREATE SCHEMA {} AUTHORIZATION {}").format(sql.Identifier(schema), sql.Identifier(owner)))
            schema_created = True
            cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(owner)))
            cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            cur.execute("SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user")
            assert cur.fetchone() == (False, False)
            cur.execute("""CREATE TABLE users(user_id bigint PRIMARY KEY, login text UNIQUE,
                       password_hash text NOT NULL, is_fired boolean NOT NULL,
                       is_super_admin boolean NOT NULL);
                       INSERT INTO users VALUES (1,'synthetic-a','not-a-real-hash',false,false),
                                                (2,'synthetic-b','synthetic-super',false,true);""")
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(reader)))
            cur.execute(sql.SQL("GRANT SELECT ON users TO {}").format(sql.Identifier(reader)))

            def installed():
                cur.execute("SELECT to_regclass(n)::text FROM unnest(%s::text[]) AS t(n)", (list(names),))
                return [row[0] for row in cur.fetchall()]

            def existing_state():
                cur.execute("SELECT * FROM users ORDER BY user_id")
                rows = cur.fetchall()
                cur.execute("SELECT relowner,relacl::text,relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='users'::regclass")
                acl = cur.fetchone()
                cur.execute("SELECT nspowner,nspacl::text FROM pg_namespace WHERE nspname=current_schema()")
                namespace_acl = cur.fetchone()
                cur.execute("SELECT conname,pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='users'::regclass ORDER BY conname")
                constraints = cur.fetchall()
                cur.execute("SELECT tgname,tgisinternal FROM pg_trigger WHERE tgrelid='users'::regclass ORDER BY tgname")
                triggers = cur.fetchall()
                return rows, acl, namespace_acl, constraints, triggers

            before = existing_state()
            assert installed() == [None] * 3

            def create_in_transaction():
                cur.execute("BEGIN")
                cur.execute("SET LOCAL lock_timeout='1s'; SET LOCAL statement_timeout='5s'")
                cur.execute("SHOW lock_timeout")
                assert cur.fetchone()[0] == "1s"
                assert installed() == [None] * 3
                for body in bodies:
                    cur.execute(body)
                assert all(installed())
                cur.execute("""SELECT count(*) FROM pg_class c
                             WHERE c.oid=ANY(ARRAY[to_regclass(%s),to_regclass(%s),to_regclass(%s)])
                             AND c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user)
                             AND c.relrowsecurity AND NOT c.relforcerowsecurity
                             AND NOT row_security_active(c.oid)
                             AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a WHERE a.grantee=0)""", names)
                assert cur.fetchone()[0] == 3
                cur.execute("""SELECT (SELECT count(*) FROM wokker_employee_first_login),
                                      (SELECT count(*) FROM wokker_employee_password_campaign),
                                      (SELECT count(*) FROM wokker_employee_password_campaign_members)""")
                assert cur.fetchone() == (0, 0, 0)
                during = existing_state()
                assert during[:4] == before[:4]
                assert len(during[4]) == len(before[4]) + 4
                assert all(internal for _, internal in during[4])

            create_in_transaction()
            cur.execute("ROLLBACK")
            assert installed() == [None] * 3 and existing_state() == before

            # Force an error after both original bodies, then confirm transactional DDL
            # never leaves partial table/foreign-key installation behind.
            create_in_transaction()
            with pytest.raises(psycopg2.errors.DivisionByZero):
                cur.execute("SELECT 1/0")
            cur.execute("ROLLBACK")
            assert installed() == [None] * 3 and existing_state() == before
    finally:
        try:
            with conn.cursor() as cur:
                cur.execute("ROLLBACK")
                cur.execute("RESET ROLE")
                cur.execute("RESET search_path")
                if schema_created:
                    cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
                for role in reversed(created_roles):
                    cur.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        finally:
            conn.close()
