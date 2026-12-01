import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from utils import protected_files as files


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    root = tmp_path / "uploads"
    root.mkdir()
    (root / "image.png").write_bytes(b"fixture")
    (root / "document.pdf").write_bytes(b"fixture")
    (root / "private.env").write_bytes(b"fixture")
    (tmp_path / "outside.pdf").write_bytes(b"fixture")
    (root / "link.pdf").symlink_to(tmp_path / "outside.pdf")
    (root / "directory.pdf").mkdir()
    return root


@pytest.mark.parametrize("filename", ["../outside.pdf", "sub/image.png", "sub\\image.png",
                                      "bad\n.pdf", "private.env", "link.pdf",
                                      "directory.pdf", "missing.pdf", "", None])
def test_reject_unsafe_paths(uploads, filename):
    assert files.resolve_upload_file(filename) is None


def test_accept_regular_allowed_files(uploads):
    assert files.resolve_upload_file("image.png") == uploads / "image.png"
    assert files.resolve_upload_file("document.pdf") == uploads / "document.pdf"


def test_reject_unauthenticated_download_before_filesystem(monkeypatch):
    monkeypatch.setattr(files, "get_auth_user", AsyncMock(return_value=(None, 401)))
    req = SimpleNamespace(match_info={"filename": "image.png"})
    response = asyncio.run(files.serve_protected_upload(req))
    assert response.status == 401


@pytest.mark.parametrize("filename,mime", [("image.png", "image/png"),
                                           ("document.pdf", "application/octet-stream")])
def test_protected_response_headers(uploads, monkeypatch, filename, mime):
    monkeypatch.setattr(files, "get_auth_user", AsyncMock(return_value=({"user_id": 1}, None)))
    req = SimpleNamespace(match_info={"filename": filename}, query={"name": "untrusted"})
    response = asyncio.run(files.serve_protected_upload(req))
    assert response.headers["Content-Type"] == mime
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    if filename.endswith(".pdf"):
        assert response.headers["Content-Disposition"].startswith("attachment;")
        assert "untrusted" not in response.headers["Content-Disposition"]


def test_register_upload_owner_uses_parameterized_insert(monkeypatch):
    from unittest.mock import MagicMock
    connection = MagicMock()
    monkeypatch.setattr(files, "get_conn", connection)
    filename = "a" * 32 + ".pdf"
    files.register_upload_owner(filename, 42)
    cursor = connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.execute.assert_called_once_with(
        "INSERT INTO protected_uploads (filename, owner_id) VALUES (%s, %s)",
        (filename, 42),
    )
