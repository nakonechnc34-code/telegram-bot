import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import psycopg2
from psycopg2 import sql
import pytest

from utils import login_rate_limits as limits


@pytest.fixture
def login_db(monkeypatch):
    dsn = os.getenv("WEB_SESSION_TEST_DSN")
    if not dsn:
        pytest.skip("WEB_SESSION_TEST_DSN is not configured")
    schema = "login_limit_test_" + secrets.token_hex(8)
    conn = psycopg2.connect(dsn)
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
                cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                migration = (Path(__file__).resolve().parents[1] / "database/027_login_rate_limits.sql").read_text()
                pair_migration = (Path(__file__).resolve().parents[1] / "database/028_login_rate_limit_pair.sql").read_text()
                for _ in range(2):
                    cur.execute(migration)
                    cur.execute(pair_migration)

        @contextmanager
        def get_conn():
            worker = psycopg2.connect(dsn)
            try:
                with worker:
                    with worker.cursor() as cur:
                        cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                    yield worker
            finally:
                worker.close()

        monkeypatch.setattr(limits, "get_conn", get_conn)
        yield conn
    finally:
        conn.rollback()
        with conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        conn.close()


def test_concurrent_ip_account_limit(login_db):
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda i: limits.consume_login_attempt("192.0.2.1", "abc01"), range(12)))
    assert sum(results) == 5


def test_account_limit_across_ips_and_expiration(login_db):
    for i in range(15):
        assert limits.consume_login_attempt(f"192.0.2.{i+1}", "abc01")
    assert not limits.consume_login_attempt("192.0.2.20", "ABC01")
    assert limits.consume_login_attempt("192.0.2.20", "def02")
    with login_db:
        with login_db.cursor() as cur:
            cur.execute("UPDATE login_rate_limits SET window_start = NOW() - INTERVAL '61 seconds'")
    assert limits.consume_login_attempt("192.0.2.1", "abc01")
    with login_db:
        with login_db.cursor() as cur:
            cur.execute("UPDATE login_rate_limits SET window_start = NOW() - INTERVAL '2 days'")
    assert limits.prune_login_attempts() > 0
    assert limits.consume_login_attempt("192.0.2.1", "abc01")


def test_shared_restaurant_network(login_db):
    for i in range(30):
        assert limits.consume_login_attempt("192.0.2.100", f"abc{i:02d}")
    assert not limits.consume_login_attempt("192.0.2.100", "abc30")
    assert limits.consume_login_attempt("192.0.2.101", "abc30")


def test_blocked_pair_does_not_consume_global_account_budget(login_db):
    for _ in range(5):
        assert limits.consume_login_attempt("192.0.2.1", "abc01")
    for _ in range(10):
        assert not limits.consume_login_attempt("192.0.2.1", "abc01")
    for i in range(10):
        assert limits.consume_login_attempt(f"198.51.100.{i+1}", "abc01")
    assert not limits.consume_login_attempt("198.51.100.11", "abc01")
