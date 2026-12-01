"""Public API regressions for the selective rollback of CONTROL 5.2."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from routes import control


ADMIN = {"user_id": 42, "is_super_admin": True, "control_client_kind": "desktop"}


@pytest.mark.parametrize("action", ["edit", "void", "rework"])
@pytest.mark.parametrize("extra", [{}, {"answers": {"0:0": {"value": "yes"}}},
    {"photo_change": {"action": "remove", "question_key": "0:0", "gallery_slot": 0}}])
def test_legacy_mutations_blocked_before_database(monkeypatch, action, extra):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value=ADMIN))
    pool = Mock(side_effect=AssertionError("Disabled mutation accessed the database"))
    monkeypatch.setattr(control.db, "get_pool", pool)
    request = SimpleNamespace(app={}, json=AsyncMock(return_value={
        "id": 7, "revision": 0, "action": action, "reason": "Regression", **extra}))
    response = asyncio.run(control.manage_report_change(request))
    assert response.status == 403
    assert json.loads(response.body)["error"] == "report_action_disabled"
    pool.assert_not_called()


@pytest.mark.parametrize("action", ["trash", "restore"])
@pytest.mark.parametrize("extra", [{"answers": {}}, {"photo_change": None}])
def test_registry_actions_cannot_smuggle_edits(monkeypatch, action, extra):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value=ADMIN))
    pool = Mock(side_effect=AssertionError("Invalid request accessed the database"))
    monkeypatch.setattr(control.db, "get_pool", pool)
    request = SimpleNamespace(app={}, json=AsyncMock(return_value={
        "id": 7, "revision": 0, "action": action, "reason": "Regression", **extra}))
    response = asyncio.run(control.manage_report_change(request))
    assert response.status == 400
    pool.assert_not_called()


@pytest.mark.parametrize("action", ["trash", "restore", "edit", "void", "rework"])
def test_mobile_admin_cannot_mutate_reports(monkeypatch, action):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value=dict(ADMIN, control_client_kind="mobile")))
    pool = Mock(side_effect=AssertionError("Unauthorized request accessed the database"))
    monkeypatch.setattr(control.db, "get_pool", pool)
    request = SimpleNamespace(app={}, json=AsyncMock(return_value={
        "id": 7, "revision": 0, "action": action, "reason": "Regression"}))
    assert asyncio.run(control.manage_report_change(request)).status == 403
    pool.assert_not_called()
