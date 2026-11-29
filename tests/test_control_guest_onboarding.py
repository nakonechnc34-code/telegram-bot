import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from routes import control, users


@pytest.mark.parametrize("position,expected", [
    ("Тайный гость", {"control_access": True}),
    ("  ТАЙНЫЙ ГОСТЬ  ", {"control_access": True}),
    ("Кассир", {}),
])
def test_create_employee_provisions_only_guest_control_access(monkeypatch, position, expected):
    connection = MagicMock()
    cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = {"user_id": 42}
    monkeypatch.setattr(users, "get_conn", lambda: connection)
    monkeypatch.setattr(users, "hash_password", lambda _: "hashed")
    monkeypatch.setattr(users, "generate_login_for", lambda *_: "test")
    employee, error = users._sync_create_user(
        {"full_name":"Test", "password":"password", "position":position}, set(), 1)
    assert error is None and employee["user_id"] == 42
    query, parameters = cursor.execute.call_args_list[0].args
    assert "permissions" in query
    assert parameters[-1].adapted == expected
    assert "is_admin" not in query
    candidate = {"position": position, "permissions": expected}
    assert control.control_allowed(candidate) is bool(expected)
    assert not control.task_manager(candidate)
    assert not control.control_template_edit(candidate)


@pytest.mark.parametrize("enabled", [True, False])
def test_guest_access_can_be_changed_without_admin_role(monkeypatch, enabled):
    connection = MagicMock()
    cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = ("Тайный гость", False, False)
    monkeypatch.setattr(users, "get_conn", lambda: connection)
    assert users._sync_update_user(42, {"guest_control_access": enabled}) is None
    queries = [c.args[0] for c in cursor.execute.call_args_list]
    assert "FOR UPDATE" in queries[0]
    assert ("jsonb_set" if enabled else "- 'control_access'") in queries[-1]
    assert not any("SET is_admin" in q for q in queries)


@pytest.mark.parametrize("target", [
    ("Кассир", False, False),
    ("Тайный гость", True, False),
    ("Тайный гость", False, True),
])
def test_guest_access_update_rejects_ineligible_employee(monkeypatch, target):
    connection = MagicMock()
    cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = target
    monkeypatch.setattr(users, "get_conn", lambda: connection)
    assert users._sync_update_user(42, {"guest_control_access": True}) == "invalid_guest_control_access"
    assert cursor.execute.call_count == 1


def test_removing_guest_position_removes_guest_access(monkeypatch):
    connection = MagicMock()
    cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = ("Тайный гость", False, False)
    monkeypatch.setattr(users, "get_conn", lambda: connection)
    assert users._sync_update_user(42, {"position":"Кассир"}) is None
    assert "- 'control_access'" in cursor.execute.call_args_list[1].args[0]


def test_non_hr_cannot_grant_guest_access(monkeypatch):
    admin = {"user_id":1, "is_admin":True, "is_super_admin":False,
             "position":"Администратор", "permissions":{"users_edit":True}}
    monkeypatch.setattr(users, "get_admin_user", AsyncMock(return_value=(admin, None)))
    monkeypatch.setattr(users, "_check_admin_can_manage_user", AsyncMock(return_value=True))
    run = AsyncMock()
    monkeypatch.setattr(users, "_run", run)
    req = SimpleNamespace(json=AsyncMock(return_value={
        "user_id":42, "updates":{"guest_control_access":True}}))
    assert asyncio.run(users.handle_admin_user_update(req)).status == 403
    run.assert_not_awaited()
