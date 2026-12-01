import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from routes import control


ADMIN = {"user_id": 42, "is_super_admin": True, "control_client_kind": "desktop"}


def setup(monkeypatch, user=ADMIN, body=None, archived_at=None, version=3):
    request = SimpleNamespace(app={}, json=AsyncMock(return_value=body if body is not None else {"id": 7, "version": 3}))
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value=user))
    conn = SimpleNamespace(
        fetchrow=AsyncMock(return_value={"id": 7, "archived_at": archived_at}),
        fetchval=AsyncMock(return_value=version),
        execute=AsyncMock(),
    )

    @asynccontextmanager
    async def transaction():
        yield conn

    conn.transaction = transaction
    monkeypatch.setattr(control.db, "get_pool", lambda app: SimpleNamespace(acquire=transaction))
    return request, conn


def test_archive_keeps_versions_and_checks(monkeypatch):
    request, conn = setup(monkeypatch)
    response = asyncio.run(control.delete_template(request))
    assert response.status == 200 and json.loads(response.body)["ok"]
    calls = conn.execute.await_args_list
    assert len(calls) == 2
    assert "UPDATE control_templates SET archived_at" in calls[0].args[0]
    assert calls[0].args[1:] == (7, 42)
    assert "UPDATE control_schedules SET active=FALSE" in calls[1].args[0]
    assert calls[1].args[1:] == (7,)


@pytest.mark.parametrize("user", [
    None,
    dict(ADMIN, control_client_kind="mobile"),
    {"user_id": 4, "is_admin": True, "position": "Территориальный управляющий",
     "permissions": {"control_access": True}, "control_client_kind": "desktop"},
    {"user_id": 4, "position": "Тайный гость", "permissions": {"control_access": True},
     "control_client_kind": "desktop"},
])
def test_archive_denied(monkeypatch, user):
    request, conn = setup(monkeypatch, user=user)
    assert asyncio.run(control.delete_template(request)).status == 403
    conn.execute.assert_not_awaited()


def test_archive_hr(monkeypatch):
    request, conn = setup(monkeypatch, user={"user_id": 42, "position": "HR", "is_admin": True,
        "permissions": {"control_access": True}, "control_client_kind": "desktop"})
    assert asyncio.run(control.delete_template(request)).status == 200


def test_archive_version_conflict(monkeypatch):
    request, conn = setup(monkeypatch, version=4)
    assert asyncio.run(control.delete_template(request)).status == 409
    conn.execute.assert_not_awaited()


def test_archive_idempotent(monkeypatch):
    request, conn = setup(monkeypatch, archived_at="archived")
    assert asyncio.run(control.delete_template(request)).status == 200
    conn.execute.assert_not_awaited()


@pytest.mark.parametrize("body", [{"id": True, "version": 3}, {"id": 7}, {"id": 7, "version": -1}])
def test_archive_invalid(monkeypatch, body):
    request, conn = setup(monkeypatch, body=body)
    assert asyncio.run(control.delete_template(request)).status == 400
    conn.execute.assert_not_awaited()


def test_archived_template_cannot_be_assigned(monkeypatch):
    request, conn = setup(monkeypatch, body={"restaurant_key": "test", "template_id": 7,
        "version": 3, "due_at": "2030-01-01T10:00:00+03:00"})
    conn.fetchval.return_value = None
    monkeypatch.setattr(control, "restaurant_scope", AsyncMock(return_value=None))
    assert asyncio.run(control.assign_check(request)).status == 404
    assert "archived_at IS NULL" in conn.fetchval.await_args.args[0]
    conn.execute.assert_not_awaited()
    conn.fetchrow.assert_not_awaited()
