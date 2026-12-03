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
                    for name in ("029_protected_upload_owners.sql", "030_legacy_upload_grants.sql", "031_legacy_upload_audit.sql", "032_legacy_grant_invalidation.sql"):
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
    assert not files.can_read_upload(reader, name)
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


def test_legacy_grant_lifecycle_with_live_roles_and_audit(file_db, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    root = tmp_path / "uploads"
    root.mkdir()
    name = "legacy.pdf"
    (root / name).write_bytes(b"fixture")
    path = "/uploads/" + name
    execute(file_db, "UPDATE users SET is_admin=TRUE,position='HR' WHERE user_id=3")
    execute(file_db, "UPDATE users SET is_admin=TRUE,position='Территориальный управляющий' WHERE user_id=4")
    execute(file_db, "INSERT INTO standards(id,title,file_url,status,author_id) VALUES (31,'Fixture',%s,'published',4)", (path,))
    change = files.change_legacy_grant
    reader = {"user_id": 2}
    assert change(4,name,"standard",31,"approve") == "forbidden"
    assert change(3,name,"standard",32,"approve") == "not_found"
    assert not files.can_read_upload(reader,name)
    assert change(3,name,"standard",31,"approve") == "changed"
    assert files.can_read_upload(reader,name)
    assert change(3,name,"standard",31,"approve") == "unchanged"
    assert change(4,name,"standard",31,"revoke") == "forbidden"
    execute(file_db, "UPDATE users SET is_fired=TRUE WHERE user_id=3")
    assert change(3,name,"standard",31,"revoke") == "forbidden"
    execute(file_db, "UPDATE users SET is_super_admin=TRUE WHERE user_id=4")
    (root / name).unlink()
    assert change(4,name,"standard",31,"revoke") == "changed"
    assert not files.can_read_upload(reader,name)
    assert change(4,name,"standard",31,"revoke") == "unchanged"
    with file_db:
        with file_db.cursor() as cur:
            cur.execute("SELECT actor_id,action FROM protected_legacy_upload_audit ORDER BY id")
            assert cur.fetchall() == [(3,"approve"),(4,"revoke")]


def test_legacy_grant_cannot_override_registered_file(file_db, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    root = tmp_path / "uploads"
    root.mkdir()
    name = "a" * 32 + ".pdf"
    (root / name).write_bytes(b"fixture")
    execute(file_db, "UPDATE users SET is_super_admin=TRUE WHERE user_id=3")
    files.register_upload_owner(name,1)
    execute(file_db, "INSERT INTO standards(id,title,file_url,status,author_id) VALUES (32,'Fixture',%s,'published',4)", ("/uploads/"+name,))
    assert files.change_legacy_grant(3,name,"standard",32,"approve") == "registered_file"
    assert not files.can_read_upload({"user_id":2},name)


def test_legacy_approval_rolls_back_if_audit_fails(file_db, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    root = tmp_path / "uploads"
    root.mkdir()
    name = "legacy.pdf"
    (root / name).write_bytes(b"fixture")
    execute(file_db, "UPDATE users SET is_admin=TRUE,position='HR' WHERE user_id=3")
    execute(file_db, "INSERT INTO news(id,title,image_url,status,author_id) VALUES (33,'Fixture',%s,'published',4)", ("/uploads/"+name,))
    execute(file_db, "ALTER TABLE protected_legacy_upload_audit ADD CHECK (action <> 'approve')")
    with pytest.raises(psycopg2.Error):
        files.change_legacy_grant(3,name,"news",33,"approve")
    assert not files.can_read_upload({"user_id":2},name)


def test_inspection_requires_current_privileged_role(file_db, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    root = tmp_path / "uploads"
    root.mkdir()
    name = "legacy.pdf"
    (root / name).write_bytes(b"fixture")
    execute(file_db, "UPDATE users SET is_admin=TRUE,position='HR' WHERE user_id=3")
    execute(file_db, "INSERT INTO standards(id,title,file_url,status,author_id) VALUES (41,'Fixture',%s,'published',4)", ("/uploads/"+name,))
    assert files.inspect_legacy_grants(2,name) is None
    data = files.inspect_legacy_grants(3,name)
    assert data["exists"] and not data["registered"]
    assert data["references"][0]["material_id"] == "41"
    assert not data["references"][0]["has_grant"]
    assert files.change_legacy_grant(3,name,"standard",41,"approve") == "changed"
    data = files.inspect_legacy_grants(3,name)
    assert data["references"][0]["approved_by"] == "3"
    assert data["history"][0]["action"] == "approve"
    execute(file_db, "DELETE FROM standards WHERE id=41")
    data = files.inspect_legacy_grants(3,name)
    assert data["references"] == []
    assert data["history"][0]["action"] == "auto_revoke"
    assert data["history"][0]["actor_id"] is None
    execute(file_db, "UPDATE users SET is_admin=FALSE WHERE user_id=3")
    assert files.inspect_legacy_grants(3,name) is None


def test_legacy_grant_does_not_revive_after_reference_restored(file_db, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    root = tmp_path / "uploads"
    root.mkdir()
    name = "legacy.pdf"
    (root / name).write_bytes(b"fixture")
    path = "/uploads/" + name
    execute(file_db, "UPDATE users SET is_admin=TRUE,position='HR' WHERE user_id=3")
    execute(file_db, "INSERT INTO standards(id,title,file_url,status,author_id) VALUES (42,'Fixture',%s,'published',4)", (path,))
    assert files.change_legacy_grant(3,name,"standard",42,"approve") == "changed"
    execute(file_db, "UPDATE standards SET title='Updated' WHERE id=42")
    assert files.can_read_upload({"user_id":2},name)
    execute(file_db, "UPDATE standards SET file_url=NULL WHERE id=42")
    execute(file_db, "UPDATE standards SET file_url=%s WHERE id=42", (path,))
    assert not files.can_read_upload({"user_id":2},name)
    assert files.inspect_legacy_grants(3,name)["history"][0]["action"] == "auto_revoke"
    assert files.change_legacy_grant(3,name,"standard",42,"approve") == "changed"
    assert files.can_read_upload({"user_id":2},name)


@pytest.fixture
def material_api(file_db, tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    import app  # Install the production datetime-aware JSON response serializer.
    from routes import content

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    root = tmp_path / "uploads"
    root.mkdir()
    for name in ("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.pdf", "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.pdf", "legacy.pdf"):
        (root / name).write_bytes(b"synthetic fixture")
    files.register_upload_owner("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.pdf", 1)
    files.register_upload_owner("bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.pdf", 4)
    monkeypatch.setattr(content, "get_conn", files.get_conn)
    monkeypatch.setattr(content, "require_perm", lambda *args: None)

    async def direct(fn, *args):
        return fn(*args)

    monkeypatch.setattr(content, "_run", direct)

    def call(handler, body, actor=1):
        user = {"user_id": actor, "is_admin": True, "is_super_admin": True}
        monkeypatch.setattr(content, "get_auth_user", AsyncMock(return_value=(user, None)))
        monkeypatch.setattr(content, "get_admin_user", AsyncMock(return_value=(user, None)))
        request = SimpleNamespace(json=AsyncMock(return_value=body))
        return asyncio.run(getattr(content, handler)(request))

    return call


@pytest.mark.parametrize("handler,field", [
    ("handle_news_suggest", "image_url"),
    ("handle_admin_news_create", "image_url"),
    ("handle_standards_suggest", "file_url"),
    ("handle_admin_standard_add", "file_url"),
])
def test_material_create_checks_attachment_ownership(material_api, handler, field):
    body = {"title": "Synthetic", "body": "Fixture"}
    for url in ("/uploads/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.pdf", "/api/download/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.pdf", "/uploads/legacy.pdf", "/uploads/missing.pdf"):
        result = material_api(handler, dict(body, **{field: url}))
        assert result.status == 403
        assert b"forbidden_attachment" in result.body
    assert material_api(handler, dict(body, **{field: "/uploads/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.pdf"})).status == 200


@pytest.mark.parametrize("table,handler,field", [
    ("news", "handle_admin_news_update", "image_url"),
    ("standards", "handle_admin_standard_update", "file_url"),
    ("standards", "handle_admin_standard_update", "image_url"),
])
def test_editor_cannot_publish_author_private_file(file_db, material_api, table, handler, field):
    execute(file_db, f"INSERT INTO {table}(id,title,author_id,status) VALUES (91,'Original',1,'draft')")
    result = material_api(handler, {"id": 91, "title": "Must not change", field: "/uploads/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.pdf"}, actor=4)
    assert result.status == 403
    with file_db:
        with file_db.cursor() as cur:
            cur.execute(f"SELECT title,{field} FROM {table} WHERE id=91")
            assert cur.fetchone() == ("Original", None)
    assert material_api(handler, {"id": 91, field: "/uploads/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.pdf"}, actor=1).status == 200
    assert material_api(handler, {"id": 91, "title": "Edited", field: "/uploads/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.pdf"}, actor=4).status == 200
    assert material_api(handler, {"id": 91, field: "/uploads/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.pdf"}, actor=1).status == 403
    assert material_api(handler, {"id": 91, field: ""}, actor=4).status == 200
