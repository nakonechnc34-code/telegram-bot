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


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize("path", ["/api/sales/private-id", "/api/download/private-id", "/control/report/private-id"])
def test_all_unhandled_errors_are_sanitized(env, path, caplog, monkeypatch):
    import app
    monkeypatch.setattr(app.config, "APP_ENV", env)
    request = SimpleNamespace(path=path, method="GET")
    handler = AsyncMock(side_effect=RuntimeError("synthetic-confidential-value"))
    result = asyncio.run(app.error_middleware(request, handler))
    assert result.status == 500
    assert result.headers["Cache-Control"] == "private, no-store"
    assert result.body == b'{"error": "internal"}'
    assert "synthetic-confidential-value" not in caplog.text
    assert path not in caplog.text
    assert "Traceback" not in caplog.text


def test_health_failure_does_not_expose_database_error(monkeypatch, caplog):
    import json
    from unittest.mock import Mock
    import app

    monkeypatch.setattr(app, "get_conn", Mock(side_effect=RuntimeError("synthetic-db-connection-details")))
    response = asyncio.run(app.handle_health(SimpleNamespace()))
    payload = json.loads(response.body)
    assert payload["status"] == "degraded"
    assert payload["database"] == "error"
    assert b"synthetic-db-connection-details" not in response.body
    assert "synthetic-db-connection-details" not in caplog.text


@pytest.mark.parametrize("status", [200, 403, 404, 500])
def test_request_logs_use_route_templates_not_request_identifiers(status, caplog):
    import logging
    from aiohttp import web
    from middleware.logging_middleware import request_logging_middleware

    async def handler(request):
        if status == 403:
            raise web.HTTPForbidden()
        if status == 404:
            raise web.HTTPNotFound()
        if status == 500:
            raise RuntimeError("synthetic-private-exception")
        return web.Response()

    application = web.Application()
    route = application.router.add_get("/api/download/{document_id}", handler)
    request = SimpleNamespace(
        path="/api/download/synthetic-private-document",
        method="GET",
        remote="192.0.2.7",
        match_info=SimpleNamespace(route=route),
    )
    caplog.set_level(logging.INFO, logger="middleware.logging_middleware")
    if status == 200:
        assert asyncio.run(request_logging_middleware(request, handler)).status == 200
    else:
        with pytest.raises({403: web.HTTPForbidden, 404: web.HTTPNotFound, 500: RuntimeError}[status]):
            asyncio.run(request_logging_middleware(request, handler))
    assert "/api/download/{document_id}" in caplog.text
    assert str(status) in caplog.text
    for private in ("synthetic-private-document", "192.0.2.7", "synthetic-private-exception"):
        assert private not in caplog.text


def test_sentry_event_uses_allowlist_not_redaction(monkeypatch):
    import json
    import app

    monkeypatch.setattr(app.config, "APP_ENV", "staging")
    marker = "synthetic-confidential-value"
    original = {
        "event_id": "a" * 32,
        "message": marker,
        "request": {"url": marker, "headers": {"Authorization": marker}, "data": marker},
        "user": {"id": marker, "ip_address": marker},
        "exception": {"values": [{"value": marker, "stacktrace": {"frames": [{"vars": {"key": marker}}]}}]},
        "breadcrumbs": {"values": [{"message": marker}]},
        "extra": {"secret": marker},
        "contexts": {"private": marker},
        "tags": {"private": marker},
        "unknown_future_field": marker,
    }
    safe = app._sentry_safe_event(original, {"private": marker})
    assert safe == {
        "event_id": "a" * 32,
        "platform": "python",
        "level": "error",
        "environment": "staging",
        "release": "app@1.2.0",
        "message": "WOKKER application error",
        "fingerprint": ["wokker-sanitized-error"],
    }
    assert marker not in json.dumps(safe)
    assert app._sentry_drop(original, {}) is None


def test_sentry_initialization_disables_automatic_collection(monkeypatch):
    import sentry_sdk
    from unittest.mock import Mock
    import app

    init = Mock()
    monkeypatch.setattr(sentry_sdk, "init", init)
    monkeypatch.setattr(app.config, "SENTRY_DSN", None)
    app._init_sentry()
    init.assert_not_called()
    monkeypatch.setattr(app.config, "SENTRY_DSN", "synthetic-dsn")
    app._init_sentry()
    options = init.call_args.kwargs
    for name in ("default_integrations", "auto_enabling_integrations", "send_default_pii",
                 "include_local_variables", "auto_session_tracking"):
        assert options[name] is False
    assert options["max_request_body_size"] == "never"
    assert options["max_breadcrumbs"] == 0
    assert options["traces_sample_rate"] is None
    assert options["profiles_sample_rate"] == 0.0
    assert options["before_send"] is app._sentry_safe_event
    assert options["before_send_transaction"] is app._sentry_drop
    assert options["before_breadcrumb"] is app._sentry_drop


@pytest.mark.parametrize("configured", [False, True])
def test_sentry_capture_only_constant_message_and_failure_is_nonfatal(monkeypatch, configured):
    import sentry_sdk
    from unittest.mock import Mock
    import app

    capture = Mock(side_effect=RuntimeError("synthetic transport error"))
    monkeypatch.setattr(sentry_sdk, "capture_message", capture)
    monkeypatch.setattr(app.config, "SENTRY_DSN", "synthetic-dsn" if configured else None)
    response = asyncio.run(app.error_middleware(
        SimpleNamespace(path="/api/sales/private-id", method="GET"),
        AsyncMock(side_effect=RuntimeError("synthetic private data")),
    ))
    assert response.status == 500
    assert b"synthetic private data" not in response.body
    if configured:
        capture.assert_called_once_with("WOKKER application error", level="error")
    else:
        capture.assert_not_called()
