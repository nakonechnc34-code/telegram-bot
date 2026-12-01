import os
import secrets
from contextlib import contextmanager
from pathlib import Path

import pytest
import psycopg2
from psycopg2 import sql

from utils import auth_helpers as auth


@pytest.fixture
def session_db(monkeypatch):
    dsn = os.getenv("WEB_SESSION_TEST_DSN")
    if not dsn:
        pytest.skip("WEB_SESSION_TEST_DSN is not configured")
    schema = "web_session_test_" + secrets.token_hex(8)
    conn = psycopg2.connect(dsn)
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
                cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                cur.execute("CREATE TABLE web_sessions (token TEXT PRIMARY KEY, user_id BIGINT NOT NULL, last_used_at TIMESTAMPTZ NOT NULL DEFAULT NOW())")

        @contextmanager
        def get_conn():
            with conn:
                yield conn

        monkeypatch.setattr(auth, "get_conn", get_conn)
        yield conn
    finally:
        conn.rollback()
        with conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        conn.close()


def test_migration_and_session_lifecycle(session_db):
    conn = session_db
    legacy = secrets.token_urlsafe(32)
    expired = secrets.token_urlsafe(32)
    migration = (Path(__file__).resolve().parents[1] / "database/026_web_session_hash.sql").read_text()
    with conn:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO web_sessions VALUES (%s, 1, NOW()), (%s, 2, NOW() - INTERVAL '31 days')", (legacy, expired))
            cur.execute("SELECT user_id, last_used_at FROM web_sessions ORDER BY user_id")
            before = cur.fetchall()
            cur.execute(migration)
            cur.execute(migration)
            cur.execute("SELECT user_id, last_used_at FROM web_sessions ORDER BY user_id")
            assert cur.fetchall() == before
            cur.execute("SELECT token FROM web_sessions ORDER BY user_id")
            assert cur.fetchall() == [(auth._web_session_hash(legacy),), (auth._web_session_hash(expired),)]
    assert auth._sync_get_session_user(legacy) == 1
    assert auth._sync_get_session_user(expired) is None
    assert auth._sync_get_session_user(auth._web_session_hash(legacy)) is None
    assert auth._sync_get_session_user(secrets.token_urlsafe(32)) is None
    new = auth._sync_create_session(3)
    with conn:
        with conn.cursor() as cur:
            cur.execute("SELECT token FROM web_sessions WHERE user_id = 3")
            assert cur.fetchone()[0] == auth._web_session_hash(new)
    assert auth._sync_get_session_user(new) == 3
    assert auth._sync_delete_session(new)
    assert auth._sync_get_session_user(new) is None
    assert not auth._sync_delete_session(new)
    assert auth._sync_delete_session(legacy)
    assert auth._sync_get_session_user(legacy) is None
