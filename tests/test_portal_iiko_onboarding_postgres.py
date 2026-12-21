"""Race rehearsal for proposed iiko onboarding, not a production migration.

The guarded manual writer is modeled here, not the current application writer.
Synthetic PostgreSQL only. No account data, plaintext credential, or live iiko.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from queue import Queue
from time import monotonic, sleep
from uuid import uuid4

import psycopg2
from psycopg2 import sql
import pytest


@pytest.fixture
def database():
    dsn = os.getenv("PORTAL_TEST_DSN")
    if not dsn:
        pytest.skip("isolated PostgreSQL required")
    schema = "onboard_guard_" + uuid4().hex

    @contextmanager
    def connect():
        conn = psycopg2.connect(dsn, options=f"-c search_path={schema} -c statement_timeout=6000")
        try:
            yield conn
        finally:
            conn.close()

    with connect() as db, db, db.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        cur.execute("""
            CREATE TABLE employee (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                anchor text NOT NULL, fired boolean NOT NULL DEFAULT false);
            CREATE TABLE reserved (anchor text PRIMARY KEY, source_identity text UNIQUE NOT NULL);
            CREATE TABLE invitation (employee_id bigint PRIMARY KEY REFERENCES employee(id));
            CREATE TABLE audit (employee_id bigint PRIMARY KEY REFERENCES employee(id));
        """)
    try:
        yield connect
    finally:
        with connect() as db, db, db.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def normalized(value):
    value = value.strip()
    return (value.lstrip("0") or "0") if value.isascii() and value.isdecimal() else value


def stage(cursor, value, mode, source="synthetic-source"):
    anchor = normalized(value)
    cursor.execute("SELECT pg_advisory_xact_lock(15115, hashtext(%s))", (anchor,))
    cursor.execute("SELECT 1 FROM reserved WHERE anchor=%s OR source_identity=%s", (anchor, source))
    if cursor.fetchone():
        return "conflict"
    if mode == "onboarding":
        cursor.execute("SELECT 1 FROM employee WHERE anchor=%s", (anchor,))
        if cursor.fetchone():
            return "conflict"
        cursor.execute("INSERT INTO reserved VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING anchor",
                       (anchor, source))
        if cursor.fetchone() is None:
            return "conflict"
    cursor.execute("INSERT INTO employee(anchor) VALUES (%s) RETURNING id", (anchor,))
    employee_id = cursor.fetchone()[0]
    if mode == "onboarding":
        for table in ("invitation", "audit"):
            cursor.execute(sql.SQL("INSERT INTO {} VALUES (%s)").format(sql.Identifier(table)), (employee_id,))
    return "created"


def counts(db):
    result = []
    with db.cursor() as cur:
        for table in ("employee", "reserved", "invitation", "audit"):
            cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
            result.append(cur.fetchone()[0])
    return tuple(result)


@pytest.mark.parametrize("first,second,expected", [
    ("manual", "onboarding", (1, 0, 0, 0)),
    ("onboarding", "manual", (1, 1, 1, 1)),
    ("onboarding", "onboarding", (1, 1, 1, 1)),
])
def test_anchor_writers_both_orderings(database, first, second, expected):
    waiting_pid = Queue()

    def later():
        with database() as db, db, db.cursor() as cur:
            waiting_pid.put(db.get_backend_pid())
            return stage(cur, "21", second, source="second-source")

    with ThreadPoolExecutor(1) as pool, database() as leader:
        with leader.cursor() as cur:
            assert stage(cur, " 00021 ", first) == "created"
        job = pool.submit(later)
        try:
            pid = waiting_pid.get(timeout=3)
            limit = monotonic() + 3
            while monotonic() < limit:
                with leader.cursor() as cur:
                    cur.execute("SELECT pg_blocking_pids(%s)", (pid,))
                    if leader.get_backend_pid() in cur.fetchone()[0]:
                        break
                sleep(.01)
            else:
                pytest.fail("second connection did not reach transaction lock")
            leader.commit()
        finally:
            leader.rollback()
        assert job.result(timeout=3) == "conflict"
    with database() as db:
        assert counts(db) == expected


def test_historical_duplicates_fail_closed_and_rollback_cleans_everything(database):
    with database() as db:
        with db.cursor() as cur:
            cur.execute("INSERT INTO employee(anchor,fired) VALUES ('21',true),('21',true)")
            db.commit()
            assert stage(cur, "021", "onboarding") == "conflict"
            assert stage(cur, "22", "onboarding") == "created"
        db.rollback()
        assert counts(db) == (2, 0, 0, 0)
        with db.cursor() as cur:
            assert stage(cur, "22", "onboarding") == "created"
            assert stage(cur, "22", "onboarding") == "conflict"
        db.commit()
        assert counts(db) == (3, 1, 1, 1)
