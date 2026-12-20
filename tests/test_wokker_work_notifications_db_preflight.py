import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from utils import wokker_notification_db_preflight as p
from utils.wokker_notification_aiohttp_lifecycle_draft import _GATES


def _env(**extra):
    return {p._FLAG: "1", p._DATABASE: "postgres", p._DSN:
            "postgresql://wokker_push_news_sender.abcdefghijklmnopqrst:secret%25"
            "@aws-0-test.pooler.supabase.com:5432/postgres?sslmode=verify-full", **extra}


async def _run(env, connect, logged, warning):
    async with asynccontextmanager(p.news_db_preflight_context(env=env, connect=connect))(None):
        for _ in range(500):
            if logged.called or warning.called:
                return
            await asyncio.sleep(.001)


@pytest.mark.parametrize("env", [
    {},
    _env(**{p._FLAG: "0"}),
    _env(**{_GATES[0]: "1"}),
    _env(**{"WOKKER_NOTIFICATION_OUTBOX_NEWS": "1"}),
    _env(**{"WOKKER_WORK_PUSH_STAFF_DELIVERY": "1"}),
])
def test_off_or_sender_enabled_never_connects(env, monkeypatch):
    connect, logged, warning = AsyncMock(), Mock(), Mock()
    monkeypatch.setattr(p, "_LOG", SimpleNamespace(info=logged, warning=warning))
    async def run():
        async with asynccontextmanager(p.news_db_preflight_context(env=env, connect=connect))(None):
            await asyncio.sleep(0)
    asyncio.run(run())
    connect.assert_not_awaited()
    logged.assert_not_called()
    warning.assert_not_called()


@pytest.mark.parametrize("transform", [
    lambda dsn: dsn.replace("wokker_push_news_sender", "postgres"),
    lambda dsn: dsn.replace("pooler.supabase.com", "unexpected.example"),
    lambda dsn: dsn.replace(":5432", ":6543"),
    lambda dsn: dsn + "&user=postgres",
    lambda dsn: dsn.replace("verify-full", "disable"),
])
def test_rejects_bad_dsn_before_connecting(transform, monkeypatch):
    env = _env()
    env[p._DSN] = transform(env[p._DSN])
    connect, logged, warning = AsyncMock(), Mock(), Mock()
    monkeypatch.setattr(p, "_LOG", SimpleNamespace(info=logged, warning=warning))
    asyncio.run(_run(env, connect, logged, warning))
    connect.assert_not_awaited()
    warning.assert_called_once_with("WOKKER news DB preflight: invalid configuration")


@pytest.mark.parametrize("grants_ok,contract_ok", [(True, True), (True, False), (False, True)])
@pytest.mark.parametrize("short_flag", [True, False])
def test_audit_uses_only_readonly_catalog_queries(grants_ok, contract_ok, short_flag, monkeypatch):
    in_readonly = False

    @asynccontextmanager
    async def txn(*, readonly, isolation):
        nonlocal in_readonly
        assert readonly and isolation == "read_committed"
        in_readonly = True
        try:
            yield
        finally:
            in_readonly = False

    async def check(_conn, *, expected_role, expected_database):
        assert in_readonly and (expected_role, expected_database) == (p._ROLE, "postgres")
        return {"role": grants_ok}

    async def query(sql, owner, *, timeout):
        assert in_readonly and sql == p._CONTRACT and owner == p._OWNER and timeout == 3
        return contract_ok

    conn = SimpleNamespace(transaction=txn, fetchval=AsyncMock(side_effect=query), close=AsyncMock())
    connect, logged, warning = AsyncMock(return_value=conn), Mock(), Mock()
    monkeypatch.setattr(p, "_LOG", SimpleNamespace(info=logged, warning=warning))
    monkeypatch.setattr(p, "audit_notification_role", check)
    env = _env()
    if short_flag:
        env[p._FLAG_SHORT] = env.pop(p._FLAG)
    asyncio.run(_run(env, connect, logged, warning))
    params = connect.await_args.kwargs
    assert params["password"] == "secret%" and params["ssl"].check_hostname
    assert conn.fetchval.await_count == int(grants_ok)
    conn.close.assert_awaited_once_with(timeout=2)
    if grants_ok and contract_ok:
        logged.assert_called_once_with("WOKKER news DB preflight: role verified; nothing sent")
    else:
        warning.assert_called_once_with("WOKKER news DB preflight: role or schema rejected")


def test_error_cannot_echo_connection_secret(monkeypatch):
    connect = AsyncMock(side_effect=RuntimeError("postgresql://fixture-secret"))
    logged, warning = Mock(), Mock()
    monkeypatch.setattr(p, "_LOG", SimpleNamespace(info=logged, warning=warning))
    asyncio.run(_run(_env(), connect, logged, warning))
    warning.assert_called_once_with("WOKKER news DB preflight: connection or audit failed")
    logged.assert_not_called()
