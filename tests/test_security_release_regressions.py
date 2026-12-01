import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from scripts import seed_attendance_staging as seed


def test_staging_credentials_require_private_directory(tmp_path):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    assert seed.private_credentials_path(str(private / "credentials.tsv")) == private / "credentials.tsv"
    public = tmp_path / "public"
    public.mkdir(mode=0o755)
    with pytest.raises(ValueError):
        seed.private_credentials_path(str(public / "credentials.tsv"))
    with pytest.raises(ValueError):
        seed.private_credentials_path(str(Path(seed.__file__).resolve().parents[1] / "credentials.tsv"))


@pytest.mark.parametrize("path", [
    "/api/admin/medbook/documents/123",
    "/api/admin/security/incidents",
    "/api/admin/protected-files/inspect",
])
def test_restricted_api_errors_do_not_expose_details(path, caplog):
    from app import error_middleware
    request = SimpleNamespace(path=path, method="POST")
    handler = AsyncMock(side_effect=RuntimeError("synthetic private row contents"))
    result = asyncio.run(error_middleware(request, handler))
    assert result.status == 500
    assert result.headers["Cache-Control"] == "private, no-store"
    assert b"synthetic private row contents" not in result.body
    assert "synthetic private row contents" not in caplog.text
    assert path not in caplog.text
