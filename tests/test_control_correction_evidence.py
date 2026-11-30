import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from routes import control


@pytest.mark.parametrize("kind", ["before", "after"])
def test_mobile_manager_evidence_remains_assignee_scoped(monkeypatch, kind):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value={
        "user_id": 17, "is_super_admin": True, "control_client_kind": "mobile"}))
    pool = MagicMock()
    conn = pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow = AsyncMock(return_value=None)
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    req = SimpleNamespace(app={}, json=AsyncMock(return_value={"id": 42, "kind": kind, "photo_id": "51"}))
    assert asyncio.run(control.task_evidence_photo(req)).status == 404
    sql, *args = conn.fetchrow.call_args.args
    assert "t.id=$1 AND p.id=$2" in sql
    assert "t.assignee_id=$5" in sql
    assert args == [42, 51, None, False, 17, True]
    assert 'control_guest_evidence_public(c)' in sql


def test_mobile_cannot_open_assignee_catalog(monkeypatch):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value={
        "user_id": 17, "is_super_admin": True, "control_client_kind": "mobile"}))
    pool = MagicMock()
    monkeypatch.setattr(control.db, "get_pool", pool)
    assert asyncio.run(control.task_assignees(SimpleNamespace(app={}))).status == 403
    pool.assert_not_called()


def test_catalog_scopes_task_before_listing_staff(monkeypatch):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value={
        "user_id": 17, "position": "УС", "restaurant_key": "a",
        "permissions": {"control_access": True, "control_manage": True}}))
    pool = MagicMock()
    conn = pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow = AsyncMock(return_value=None)
    conn.fetch = AsyncMock()
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    req = SimpleNamespace(app={}, json=AsyncMock(return_value={"id": 42}))
    assert asyncio.run(control.task_assignees(req)).status == 404
    assert conn.fetchrow.call_args.args[1:] == (42, ["a"])
    conn.fetch.assert_not_awaited()


def test_guest_cannot_read_correction_evidence(monkeypatch):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value={
        "user_id": 17, "position": "Тайный гость", "permissions": {"control_access": True}}))
    assert asyncio.run(control.task_evidence(SimpleNamespace(app={}))).status == 403
