import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from routes import control


@pytest.mark.parametrize(("path", "allowed"), [
    ("/api/control/templates/save", False),
    ("/api/control/schedules/save", False),
    ("/api/control/haccp/equipment/save", False),
    ("/api/control/analytics", False),
    ("/api/control/documents", False),
    ("/api/control/assignment-catalog", True),
    ("/api/control/checks/complete", True),
    ("/api/control/checks/report", True),
    ("/api/control/tasks/change", True),
])
def test_mobile_session_allowlist(monkeypatch, path, allowed):
    user = {"user_id": 1, "is_super_admin": True, "control_client_kind": "mobile"}
    pool = MagicMock()
    pool.acquire.return_value.__aenter__.return_value.fetchrow = AsyncMock(return_value=user)
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    req = SimpleNamespace(app={}, path=path, headers={"Authorization": "Bearer " + "x"*64})
    assert (asyncio.run(control.control_user(req)) is not None) == allowed


@pytest.mark.parametrize("action", ["assign", "approve", "return"])
def test_mobile_cannot_manage_corrections(monkeypatch, action):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value={
        "user_id": 1, "is_super_admin": True, "control_client_kind": "mobile"}))
    pool = MagicMock()
    monkeypatch.setattr(control.db, "get_pool", pool)
    request = SimpleNamespace(app={}, json=AsyncMock(return_value={"id": 1, "action": action}))
    assert asyncio.run(control.change_task(request)).status == 403
    pool.assert_not_called()


def test_guest_report_is_scoped_to_own_completed_check(monkeypatch):
    guest = {"user_id": 123, "position": "Тайный гость", "permissions": {"control_access": True}}
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value=guest))
    pool = MagicMock()
    conn = pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow = AsyncMock(return_value=None)
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    assert asyncio.run(control.check_report(SimpleNamespace(app={}, json=AsyncMock(return_value={"id": 42})))).status == 404
    sql, *args = conn.fetchrow.call_args.args
    assert "c.completed_at IS NOT NULL" in sql and "c.guest_id=$3" in sql
    assert args == [42, [], 123]
