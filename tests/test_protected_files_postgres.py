import os
import secrets
from contextlib import contextmanager
from pathlib import Path

import psycopg2
from psycopg2 import sql
import pytest

from utils import protected_files as files


@pytest.fixture
def file_db(monkeypatch):
    dsn = os.getenv("WEB_SESSION_TEST_DSN")
    if not dsn:
        pytest.skip("WEB_SESSION_TEST_DSN is not configured")
    schema = "file_acl_test_" + secrets.token_hex(8)
    conn = psycopg2.connect(dsn)
    migrations = Path(__file__).resolve().parents[1] / "database"
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
                cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                cur.execute((migrations / "000_create_core_tables.sql").read_text())
                cur.execute("ALTER TABLE news ADD COLUMN IF NOT EXISTS author_id BIGINT REFERENCES users(user_id)")
                cur.execute("ALTER TABLE standards ADD COLUMN IF NOT EXISTS author_id BIGINT REFERENCES users(user_id)")
                cur.execute("ALTER TABLE standards ADD COLUMN IF NOT EXISTS image_url TEXT")
                for _ in range(2):
                    for name in ("029_protected_upload_owners.sql", "030_legacy_upload_grants.sql"):
                        cur.execute((migrations / name).read_text())
                cur.execute("INSERT INTO users(user_id, full_name) VALUES (1,'Owner'),(2,'Reader'),(3,'Reviewer'),(4,'Other')")
                cur.execute("INSERT INTO restaurants(key,name,territory_manager_id) VALUES ('a','A',3),('b','B',4)")

        @contextmanager
        def get_conn():
            with conn:
                yield conn

        monkeypatch.setattr(files, "get_conn", get_conn)
        yield conn
    finally:
        conn.rollback()
        with conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        conn.close()


def execute(conn, statement, params=()):
    with conn:
        with conn.cursor() as cur:
            cur.execute(statement, params)


def test_registered_file_owner_and_live_material_status(file_db):
    name = "a" * 32 + ".pdf"
    path = "/uploads/" + name
    owner = {"user_id": 1}
    reader = {"user_id": 2}
    files.register_upload_owner(name, 1)
    assert files.can_read_upload(owner, name)
    assert not files.can_read_upload(reader, name)
    execute(file_db, "INSERT INTO standards(id,title,file_url,status,author_id,restaurant_key) VALUES (10,'Fixture',%s,'published',4,'a')", (path,))
    assert not files.can_read_upload(reader, name)
    execute(file_db, "UPDATE standards SET author_id=1,status='pending' WHERE id=10")
    assert not files.can_read_upload(reader, name)
    reviewer = {"user_id": 3, "is_admin": True, "position": "Территориальный управляющий",
                "permissions": {"standards_edit": True}}
    assert files.can_read_upload(reviewer, name)
    execute(file_db, "UPDATE standards SET restaurant_key='b' WHERE id=10")
    assert not files.can_read_upload(reviewer, name)
    execute(file_db, "UPDATE standards SET status='published' WHERE id=10")
    assert files.can_read_upload(reader, name)
    execute(file_db, "UPDATE standards SET status='draft' WHERE id=10")
    assert not files.can_read_upload(reader, name)
    execute(file_db, "UPDATE standards SET author_id=NULL WHERE id=10")
    execute(file_db, "DELETE FROM users WHERE user_id=1")
    assert not files.can_read_upload(reader, name)
    assert not files.can_read_upload({"user_id": 3, "is_super_admin": True}, name)


def test_legacy_file_requires_exact_approved_live_reference(file_db):
    name = "legacy.pdf"
    path = "/uploads/" + name
    reader = {"user_id": 2}
    execute(file_db, "INSERT INTO standards(id,title,file_url,status,author_id) VALUES (11,'Fixture',%s,'published',4)", (path,))
    assert not files.can_read_upload(reader, name)
    execute(file_db, "INSERT INTO protected_legacy_upload_grants(filename,material_kind,material_id,approved_by) VALUES (%s,'standard',12,3)", (name,))
    assert not files.can_read_upload(reader, name)
    execute(file_db, "UPDATE protected_legacy_upload_grants SET material_id=11 WHERE filename=%s", (name,))
    assert files.can_read_upload(reader, name)
    execute(file_db, "UPDATE standards SET file_url=%s WHERE id=11", (path + '.other',))
    assert not files.can_read_upload(reader, name)
    execute(file_db, "UPDATE standards SET file_url=%s,status='draft' WHERE id=11", (path,))
    assert not files.can_read_upload(reader, name)
    execute(file_db, "UPDATE standards SET status='published' WHERE id=11")
    execute(file_db, "DELETE FROM protected_legacy_upload_grants WHERE filename=%s", (name,))
    assert not files.can_read_upload(reader, name)


def test_legacy_academy_grant_requires_published_course_and_exact_file(file_db):
    name = "lesson.pdf"
    path = "/uploads/" + name
    reader = {"user_id": 2}
    execute(file_db, "INSERT INTO academy_courses(id,title,is_published) VALUES (20,'Fixture',TRUE)")
    execute(file_db, "INSERT INTO academy_lessons(id,course_id,title,content) VALUES (21,20,'Fixture',%s)", ("Read " + path,))
    assert not files.can_read_upload(reader, name)
    execute(file_db, "INSERT INTO protected_legacy_upload_grants(filename,material_kind,material_id,approved_by) VALUES (%s,'academy',21,3)", (name,))
    assert files.can_read_upload(reader, name)
    execute(file_db, "UPDATE academy_courses SET is_published=FALSE WHERE id=20")
    assert not files.can_read_upload(reader, name)
