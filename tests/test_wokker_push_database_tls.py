import asyncio
import base64
import ssl
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from utils import wokker_notification_db_preflight as check, wokker_notification_startup as app


def test_configuration_supports_single_line_ca_without_relaxing_tls(monkeypatch):
    make = AsyncMock()
    def factory(*, cadata):
        make.called_with_pem = cadata
        return ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    monkeypatch.setattr(check.ssl, "create_default_context", factory)
    text = "-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----"
    tls = check._verified_tls({"WOKKER_PUSH_DB_CA_B64": base64.b64encode(text.encode()).decode()})
    assert make.called_with_pem == text and tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED
    with pytest.raises(ValueError):
        check._verified_tls({"WOKKER_PUSH_DB_CA_B64": "!!!"})
    with pytest.raises(ValueError):
        check._verified_tls({"WOKKER_PUSH_DB_CA_B64": "YQ==", "WOKKER_WORK_NOTIFICATION_DB_CA_PEM": "fixture"})


def test_runtime_requires_the_restricted_role_and_reuses_verified_tls(monkeypatch):
    call = AsyncMock(return_value=object())
    monkeypatch.setitem(sys.modules, "asyncpg", SimpleNamespace(create_pool=call))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    monkeypatch.setattr(app, "_verified_tls", lambda env: tls)
    host = "@aws-0-eu-west-1.pooler.supabase.com:5432/postgres"
    good = "postgresql://wokker_push_news_sender.abcdefghijklmnopqrst:fixture" + host
    asyncio.run(app._open_pool(good, "postgres", {}))
    args = call.call_args.kwargs
    assert args["ssl"] is tls and args["user"] == "wokker_push_news_sender.abcdefghijklmnopqrst"
    assert args["database"] == "postgres" and args["port"] == 5432
    with pytest.raises(ValueError):
        asyncio.run(app._open_pool("postgresql://postgres:fixture" + host, "postgres", {}))
    assert call.await_count == 1
