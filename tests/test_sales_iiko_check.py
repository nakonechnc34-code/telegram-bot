import asyncio
import json
from unittest.mock import AsyncMock, Mock

from routes import sales


def test_superadmin_runs_only_configured_manual_check(monkeypatch):
    values = {"appId": "fixture-app", "clientSecret": "fixture-private", "apiKey": "fixture-key"}
    read_credentials = Mock(return_value=values)
    check_access = Mock(return_value=(1, 21))
    verify_session = AsyncMock(side_effect=[
        None, {"is_super_admin": False}, {"is_super_admin": True}, {"is_super_admin": True},
    ])
    monkeypatch.setattr(sales, "_sales_user", verify_session)
    monkeypatch.setattr(sales.iiko_probe, "credentials", read_credentials)
    monkeypatch.setattr(sales.iiko_probe, "check_access", check_access)
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)

    async def run():
        for _ in range(2):
            assert (await sales.sales_iiko_check({})).status == 403
        read_credentials.assert_not_called()
        result = await sales.sales_iiko_check({})
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text) == {"success": True, "organizations": 1, "fields": 21}
        assert (await sales.sales_iiko_check({})).status == 429

    asyncio.run(run())
    read_credentials.assert_called_once_with(interactive=False)
    check_access.assert_called_once_with(values, timeout=8)


def test_missing_secrets_prevent_network_calls(monkeypatch):
    monkeypatch.setattr(sales, "_sales_user", AsyncMock(return_value={"is_super_admin": True}))
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)
    monkeypatch.setattr(sales.iiko_probe, "credentials", Mock(side_effect=sales.iiko_probe.ProbeError("fixture")))
    check_access = Mock()
    monkeypatch.setattr(sales.iiko_probe, "check_access", check_access)
    result = asyncio.run(sales.sales_iiko_check({}))
    assert result.status == 503
    check_access.assert_not_called()
