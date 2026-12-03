"""Regression tests for streamed general-purpose uploads."""
import asyncio
import json
import stat
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from routes import core


@pytest.fixture
def upload(monkeypatch, tmp_path):
    root = tmp_path / "uploads"
    monkeypatch.setattr(core, "upload_directory", lambda: root)
    monkeypatch.setattr(core, "get_admin_user", AsyncMock(return_value=({"user_id": 41}, None)))
    register = AsyncMock()
    monkeypatch.setattr(core, "_run", register)

    def request(chunks):
        field = SimpleNamespace(name="file", filename="fixture.pdf",
                                read_chunk=AsyncMock(side_effect=chunks))
        reader = SimpleNamespace(next=AsyncMock(return_value=field))
        return SimpleNamespace(multipart=AsyncMock(return_value=reader))

    return root, register, request


def test_upload_is_private_and_registers_authenticated_owner(upload):
    root, register, request = upload
    payload = b"%PDF-1.7 synthetic"
    response = asyncio.run(core.handle_admin_upload(request([payload, b""])))
    assert response.status == 200
    files = list(root.iterdir())
    assert len(files) == 1
    assert files[0].read_bytes() == payload
    assert stat.S_IMODE(files[0].stat().st_mode) == 0o600
    assert json.loads(response.body)["url"] == "/uploads/" + files[0].name
    register.assert_awaited_once_with(core.register_upload_owner, files[0].name, 41)


def test_stream_limit_cannot_be_bypassed_without_content_length(upload):
    root, register, request = upload
    chunk = b"x" * (1024 * 1024)
    response = asyncio.run(core.handle_admin_upload(request([chunk] * 21 + [b""])))
    assert response.status == 413
    assert json.loads(response.body)["error"] == "file_too_large"
    assert list(root.iterdir()) == []
    register.assert_not_awaited()


def test_empty_upload_is_removed(upload):
    root, register, request = upload
    response = asyncio.run(core.handle_admin_upload(request([b""])))
    assert response.status == 400
    assert list(root.iterdir()) == []
    register.assert_not_awaited()


def test_interrupted_upload_is_removed(upload):
    root, register, request = upload
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(core.handle_admin_upload(request([b"partial", asyncio.CancelledError()])))
    assert list(root.iterdir()) == []
    register.assert_not_awaited()


def test_registration_failure_removes_file(upload):
    root, register, request = upload
    register.side_effect = RuntimeError("synthetic database failure")
    response = asyncio.run(core.handle_admin_upload(request([b"fixture", b""])))
    assert response.status == 500
    assert list(root.iterdir()) == []
