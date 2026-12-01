import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from routes import control


@pytest.mark.parametrize("kind,path,allowed", [
    ("desktop", "/api/control/checks/complete", False),
    ("desktop", "/api/control/checks/photo", False),
    ("desktop", "/api/control/checks/draft", False),
    ("desktop", "/api/control/checks/draft/save", False),
    ("desktop", "/api/control/checks/report", True),
    ("desktop", "/api/control/templates/save", True),
    ("mobile", "/api/control/checks/complete", True),
    ("mobile", "/api/control/checks/draft/save", True),
    ("mobile", "/api/control/checks/report/photo", True),
    ("mobile", "/api/control/templates/save", False),
    ("mobile", "/api/control/analytics/corrections", False),
    ("mobile", "/api/control/tasks/assignees", False),
])
def test_explicit_session_boundary(monkeypatch, kind, path, allowed):
    user = {"user_id": 1, "is_super_admin": True, "control_client_kind": kind}
    pool = MagicMock()
    pool.acquire.return_value.__aenter__.return_value.fetchrow = AsyncMock(return_value=user)
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    req = SimpleNamespace(app={}, path=path, headers={"Authorization": "Bearer " + "x"*64})
    assert (asyncio.run(control.control_user(req)) is not None) == allowed


@pytest.mark.parametrize("kind,action", [
    ("desktop", "start"), ("desktop", "submit"),
    ("mobile", "approve"), ("mobile", "return"), ("mobile", "assign")
])
def test_correction_actions_are_client_scoped(monkeypatch, kind, action):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value={
        "user_id": 1, "is_super_admin": True, "control_client_kind": kind}))
    pool = MagicMock()
    monkeypatch.setattr(control.db, "get_pool", pool)
    request = SimpleNamespace(app={}, json=AsyncMock(return_value={"id": 1, "action": action}))
    assert asyncio.run(control.change_task(request)).status == 403
    pool.assert_not_called()


@pytest.mark.parametrize("kind,guest", [("desktop", False), ("mobile", False), ("mobile", True)])
def test_login_uses_locked_current_user(monkeypatch, kind, guest):
    user = {"user_id": 42, "login": "test", "password_hash": "hash",
            "position": "Тайный гость" if guest else "УС", "permissions": {"control_access": True}}
    monkeypatch.setattr(control, "validate_login_data", lambda body: (body, None))
    monkeypatch.setattr(control, "get_client_ip", lambda request: "127.0.0.1")
    monkeypatch.setattr(control, "_check_rate_limit", lambda ip: True)
    monkeypatch.setattr(control, "_reset_rate_limit", lambda ip: None)
    monkeypatch.setattr(control, "verify_password", lambda password, hashed: True)
    monkeypatch.setattr(control.db, "_run", AsyncMock(return_value=user))
    pool = MagicMock()
    conn = pool.acquire.return_value.__aenter__.return_value
    conn.transaction = MagicMock()
    conn.fetchrow = AsyncMock(return_value=user)
    conn.execute = AsyncMock()
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    path = "/api/control/login" if guest or kind == "desktop" else "/api/control/mobile/login"
    req = SimpleNamespace(app={}, path=path, headers={}, json=AsyncMock(return_value={"login":"test", "password":"test"}))
    assert asyncio.run(control.login(req)).status == 200
    assert "FOR UPDATE" in conn.fetchrow.call_args.args[0]
    assert conn.execute.call_args.args[-1] == kind
    conn.execute.reset_mock()
    conn.fetchrow.return_value = {**user, "password_hash": "new-hash"}
    assert asyncio.run(control.login(req)).status == 401
    conn.execute.assert_not_called()
