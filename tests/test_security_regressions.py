"""Регрессии контроля доступа, входа, сессий и валидации табеля."""
import asyncio
import hashlib
import json
from ipaddress import ip_network
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from multidict import CIMultiDict

from middleware import rate_limit
from routes import auth, core, medbooks, timesheet, users
from utils import auth_helpers


def request(body=None, headers=(), remote="192.0.2.10"):
    return SimpleNamespace(
        json=AsyncMock(return_value=body),
        read=AsyncMock(return_value=json.dumps(body).encode()),
        headers=CIMultiDict(headers),
        query={},
        remote=remote,
        method="POST",
        path="/api/test",
    )


@pytest.mark.parametrize("handler", [auth.handle_auth_login_staff, auth.handle_auth_login_admin])
def test_login_uses_transport_ip(handler, monkeypatch):
    monkeypatch.setattr(rate_limit.config, "TRUSTED_PROXY_NETWORKS", ())
    limit = AsyncMock(return_value=False)
    monkeypatch.setattr(auth, "_run", limit)
    req = request({"login": "abc01", "password": "secret"},
                  [("X-Forwarded-For", "198.51.100.1"), ("X-Real-IP", "198.51.100.2")])
    assert asyncio.run(handler(req)).status == 429
    limit.assert_awaited_once_with(auth.consume_login_attempt, "192.0.2.10", "abc01")


@pytest.mark.parametrize(("headers", "expected"), [
    ([("X-Forwarded-For", "198.51.100.1, 203.0.113.8")], "203.0.113.8"),
    ([("X-Forwarded-For", "198.51.100.1, invalid")], "192.0.2.10"),
    ([("X-Forwarded-For", "198.51.100.1"), ("X-Forwarded-For", "203.0.113.8")], "192.0.2.10"),
])
def test_trusted_proxy_uses_valid_address_from_right(monkeypatch, headers, expected):
    monkeypatch.setattr(rate_limit.config, "TRUSTED_PROXY_NETWORKS", (ip_network("192.0.2.0/24"),))
    assert rate_limit.get_client_ip(request(headers=headers)) == expected


@pytest.mark.parametrize("handler", [medbooks.handle_admin_medbooks, medbooks.handle_admin_medbook_get,
                                     medbooks.handle_admin_medbook_save])
def test_medbooks_require_role_or_permission(handler, monkeypatch):
    admin = {"user_id": 42, "is_admin": True, "permissions": {"users_edit": True}}
    monkeypatch.setattr(medbooks, "get_admin_user", AsyncMock(return_value=(admin, None)))
    run = AsyncMock()
    monkeypatch.setattr(medbooks, "_run", run)
    assert asyncio.run(handler(request({"user_id": 123}))).status == 403
    run.assert_not_called()


@pytest.mark.parametrize("handler", [medbooks.handle_admin_medbook_get, medbooks.handle_admin_medbook_save])
def test_territorial_manager_medbook_operations_scope_the_database_query(handler, monkeypatch):
    admin = {"user_id": 42, "position": "Территориальный управляющий",
             "permissions": {"medbook_edit": True}}
    monkeypatch.setattr(medbooks, "get_admin_user", AsyncMock(return_value=(admin, None)))
    cursor = mock_cursor(medbooks, monkeypatch)
    cursor.fetchone.return_value = None
    cursor.rowcount = 0
    assert asyncio.run(handler(request({"user_id": 123}))).status == 404
    query, params = cursor.execute.call_args.args
    assert "territory_manager_id = %s" in query
    assert "lower(btrim(COALESCE(" in query and "тайный гость" in query
    if handler is medbooks.handle_admin_medbook_get:
        assert params == (123, 42, False)
    else:
        assert params[1:] == (123, False, 42)


def test_employee_list_omits_medbook_for_admin_without_access(monkeypatch):
    monkeypatch.setattr(users, "get_admin_user", AsyncMock(return_value=({"is_admin": True}, None)))
    records = [{"user_id": 123, "medbook": {"doctors": {"1": "01.01.2026"}}}]
    run = AsyncMock(return_value=records)
    monkeypatch.setattr(users, "_run", run)
    employee, = json.loads(asyncio.run(users.handle_admin_users(request({}))).text)["users"]
    assert "medbook" not in employee
    assert employee["medbook_status"] == "—"
    run.assert_awaited_once()


def mock_cursor(module, monkeypatch):
    async def run(fn, *args):
        return fn(*args)

    monkeypatch.setattr(module, "_run", run)
    connection = MagicMock()
    monkeypatch.setattr(module, "get_conn", connection)
    return connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value


@pytest.mark.parametrize(("headers", "body"), [
    ([("Authorization", "Bearer session")], {}),
    ([("Content-Type", "application/json")], {"webToken": "session"}),
])
def test_logout_revokes_header_and_legacy_body_sessions(monkeypatch, headers, body):
    run = AsyncMock()
    monkeypatch.setattr(auth, "_run", run)
    assert asyncio.run(auth.handle_auth_logout(request(body, headers))).status == 200
    run.assert_awaited_once_with(auth._sync_delete_session, "session")


def test_session_lookup_checks_database_after_revocation(monkeypatch):
    cursor = mock_cursor(auth_helpers, monkeypatch)
    cursor.fetchone.side_effect = [(123,), None]
    assert auth_helpers._sync_get_session_user("session") == 123
    assert auth_helpers._sync_get_session_user("session") is None
    assert cursor.execute.call_count == 2
    query, params = cursor.execute.call_args.args
    assert "last_used_at > NOW()" in query
    expected_hash = "sha256:" + hashlib.sha256(b"session").hexdigest()
    assert params == (expected_hash, auth_helpers.SESSION_TTL_DAYS)
    assert params[0] != "session"


@pytest.mark.parametrize("bad_fields", [
    {"user_id": True}, {"user_id": 1.2}, {"work_date": "2026-02-30"},
    {"hours": "garbage"}, {"hours": "NaN"}, {"hours": float("inf")},
    {"hours": -1}, {"hours": 24.1}, {"status": "other"}, {"start_time": "24:01"},
    {"end_time": "15:60"}, {"restaurant_key": ["unit-a"]},
])
def test_save_cell_rejects_invalid_values_before_database(monkeypatch, bad_fields):
    employee = {"user_id": 123, "is_super_admin": True}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(employee, None)))
    run = AsyncMock()
    monkeypatch.setattr(timesheet, "_run", run)
    body = {"user_id": 123, "work_date": "2026-11-20", "hours": 8, **bad_fields}
    assert asyncio.run(timesheet.handle_timesheet_save_cell(request(body))).status == 400
    run.assert_not_called()


def test_save_cell_preserves_zero_hour_removal_and_overnight_shifts(monkeypatch):
    employee = {"user_id": 123, "is_super_admin": True}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(employee, None)))
    cursor = mock_cursor(timesheet, monkeypatch)
    cursor.description = [("user_id",), ("is_super_admin",)]
    cursor.fetchone.side_effect = [(123, True), None, (123, True), None]
    body = {"user_id": "123", "work_date": "2026-11-20", "hours": 0}
    assert asyncio.run(timesheet.handle_timesheet_save_cell(request(body))).status == 200
    assert cursor.execute.call_args.args[0].startswith("DELETE")
    body.update(hours="8,5", start_time="22:30", end_time="07:00")
    assert asyncio.run(timesheet.handle_timesheet_save_cell(request(body))).status == 200
    query, params = cursor.execute.call_args.args
    assert query.startswith("INSERT")
    assert params[2] == 8.5
    assert str(params[-2]) == "22:30:00" and str(params[-1]) == "07:00:00"


def test_attendance_import_only_writes_valid_rows_in_scope(monkeypatch):
    employee = {"user_id": 123, "restaurant_key": "a"}
    cursor = mock_cursor(timesheet, monkeypatch)
    cursor.fetchall.side_effect = [
        [{"user_id": 123, "personnel_number": "123", "restaurant_key": "a"},
         {"user_id": 456, "personnel_number": "456", "restaurant_key": "b"}],
        [{"key": "a", "name": "A", "territory_manager_id": None},
         {"key": "b", "name": "B", "territory_manager_id": None}],
    ]
    rows = [("2026-11-20", "123", "NaN"), ("2026-11-20", "123", "24:99-02:00"),
            ("2026-11-20", "456", "8"), ("2026-11-20", "123", "8", "B"),
            ("2026-11-20", "123", "22:00-06:00")]
    count, errors = timesheet._sync_import_attendance(employee, rows)
    assert (count, len(errors)) == (1, 4)
    assert cursor.execute.call_count == 3
    assert cursor.execute.call_args.args[1][:5] == (123, "2026-11-20", 8, "work", "a")


def test_hr_position_requires_admin_role():
    user = {"position": " HR ", "is_admin": False}
    assert not auth_helpers._is_hr_or_super(user)
    assert not auth_helpers._sync_user_has_perm(user, "timesheet_access")


def test_delegated_admin_cannot_assign_hr(monkeypatch):
    admin = {"user_id": 42, "is_admin": True, "is_super_admin": False,
             "permissions": {"users_edit": True}}
    monkeypatch.setattr(users, "get_admin_user", AsyncMock(return_value=(admin, None)))
    monkeypatch.setattr(users, "_check_admin_can_manage_user", AsyncMock(return_value=True))
    run = AsyncMock(return_value={"user_id": 123, "position": "Работник"})
    monkeypatch.setattr(users, "_run", run)
    response = asyncio.run(users.handle_admin_user_update(request({
        "user_id": 123, "updates": {"position": " hr "}
    })))
    assert response.status == 403
    run.assert_awaited_once_with(users._sync_get_user_by_id, 123)


@pytest.mark.parametrize("handler_name", ["handle_academy_course_detail", "handle_academy_submit_test"])
def test_employee_academy_routes_only_access_published_courses(handler_name, monkeypatch):
    from routes import academy

    monkeypatch.setattr(academy, "get_auth_user", AsyncMock(return_value=({"user_id": 42}, None)))
    cursor = mock_cursor(academy, monkeypatch)
    cursor.fetchone.return_value = None
    response = asyncio.run(getattr(academy, handler_name)(request({"course_id": 10})))
    assert response.status == 404
    cursor.execute.assert_called_once()
    query, params = cursor.execute.call_args.args
    assert "COALESCE(is_published, TRUE)" in query
    assert params == (10,)


def test_api_limiter_uses_same_ip_policy_as_login(monkeypatch):
    monkeypatch.setenv("TRUST_PROXY", "true")
    monkeypatch.setattr(rate_limit.config, "TRUSTED_PROXY_NETWORKS", ())
    check = Mock(return_value=False)
    monkeypatch.setattr(rate_limit, "_check_rate", check)
    req = request(headers=[("X-Forwarded-For", "198.51.100.1")])
    handler = AsyncMock()
    assert asyncio.run(rate_limit.api_rate_middleware(req, handler)).status == 429
    assert check.call_args.args[0] == req.remote
    handler.assert_not_called()


def test_timesheet_rejects_foreign_session(monkeypatch):
    monkeypatch.setattr(timesheet, "_extract_token", AsyncMock(return_value="foreign-token"))
    lookup = AsyncMock(return_value=None)
    monkeypatch.setattr(timesheet, "_run", lookup)
    assert asyncio.run(timesheet._timesheet_user(request({}))) == (None, 401)
    lookup.assert_awaited_once_with(timesheet._sync_timesheet_session, "foreign-token")


def test_timesheet_revoked_permission(monkeypatch):
    monkeypatch.setattr(timesheet, "_extract_token", AsyncMock(return_value="timesheet-token"))
    monkeypatch.setattr(timesheet, "_run", AsyncMock(return_value={"user_id": 123, "permissions": {}}))
    assert asyncio.run(timesheet._timesheet_user(request({}))) == (None, 403)


@pytest.mark.parametrize("role,allowed", [
    ({"position": "Территориальный управляющий"}, True),
    ({"is_admin": True, "position": "HR"}, True),
    ({"is_super_admin": True}, True),
    ({"position": "Управляющий сменой"}, False),
    ({"position": "Повар"}, False),
    ({}, False),
    ({"is_super_admin": True, "is_fired": True}, False),
])
def test_timesheet_valid_session(monkeypatch, role, allowed):
    employee = {"user_id": 123, "permissions": {"timesheet_access": True}, **role}
    monkeypatch.setattr(timesheet, "_extract_token", AsyncMock(return_value="timesheet-token"))
    monkeypatch.setattr(timesheet, "_run", AsyncMock(return_value=employee))
    assert asyncio.run(timesheet._timesheet_user(request({}))) == ((employee, None) if allowed else (None, 403))


def test_imported_day_blocks_manual_write(monkeypatch):
    employee = {"user_id": 123, "is_super_admin": True}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(employee, None)))
    cursor = mock_cursor(timesheet, monkeypatch)
    cursor.description = [("user_id",), ("is_super_admin",)]
    cursor.fetchone.side_effect = [(123, True), (1,)]
    body = {"user_id": 123, "work_date": "2026-11-20", "hours": 8}
    assert asyncio.run(timesheet.handle_timesheet_save_cell(request(body))).status == 409
    assert all(call.args[0].startswith("SELECT") for call in cursor.execute.call_args_list)


def test_legacy_import_endpoint_disabled(monkeypatch):
    employee = {"user_id": 123, "is_super_admin": True}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(employee, None)))
    req = request()
    req.path = "/api/timesheet/import_attendance"
    assert asyncio.run(timesheet.handle_import_attendance(req)).status == 410


def test_shared_timesheet_export_requires_permission(monkeypatch):
    employee = {"user_id": 123}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(employee, None)))
    monkeypatch.setattr(timesheet, "_sync_user_has_perm", Mock(return_value=False))
    from aiohttp import web
    with pytest.raises(web.HTTPForbidden):
        asyncio.run(timesheet.handle_timesheet_export_excel(request()))


def test_personal_export_escapes_formula(monkeypatch):
    import io
    from openpyxl import load_workbook
    employee = {"user_id": 123}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(employee, None)))
    run = AsyncMock(side_effect=[[{"full_name": "=1+1", "position": "Cook",
        "restaurant_name": "A", "total_hours": 8.5, "rate": 350, "total_salary": 2975, "payment_type":"fixed"}], ["2026-11-01"]])
    monkeypatch.setattr(timesheet, "_run", run)
    req = request()
    req.query = {"only_me": "true", "date_from": "2026-11-01", "date_to": "2026-11-15"}
    response = asyncio.run(timesheet.handle_timesheet_export_excel(req))
    assert response.status == 200
    assert run.await_count == 2
    run.assert_any_await(timesheet._sync_approved_reports, 123, "2026-11-01", "2026-11-15", True)
    run.assert_any_await(timesheet._sync_legacy_partial_months, 123, "2026-11-01", "2026-11-15", True)
    book = load_workbook(io.BytesIO(response.body))
    assert book["Предупреждение"]["A3"].value == "2026-11-01"
    sheet = book.active
    assert sheet["E2"].value == 350 and sheet["G2"].value == "Оклад"
    assert sheet["A2"].value == "=1+1" and sheet["A2"].data_type == "s"
    assert sheet["D2"].value == 8.5
    assert sheet["F2"].value == 2975
    assert sheet["E2"].data_type == "n" and sheet["F2"].data_type == "n"


@pytest.mark.parametrize("hours,destination", [(0, None), (8, None), (8, "a")])
def test_save_cell_rejects_existing_foreign_restaurant(monkeypatch, hours, destination):
    cursor = mock_cursor(timesheet, monkeypatch)
    cursor.description = [("user_id",), ("position",), ("restaurant_key",), ("permissions",)]
    cursor.fetchone.side_effect = [(42, "Территориальный управляющий", "a", {"timesheet_access": True}), ("a",), ("b",)]
    cursor.fetchall.return_value = [("a",)]
    assert timesheet._sync_save_cell(42, 123, "2026-11-20", hours, "work", destination) == "forbidden"
    assert not any(call.args[0].lstrip().startswith(("DELETE", "INSERT", "UPDATE")) for call in cursor.execute.call_args_list)


def test_save_cell_allows_existing_local_restaurant(monkeypatch):
    cursor = mock_cursor(timesheet, monkeypatch)
    cursor.description = [("user_id",), ("position",), ("restaurant_key",), ("permissions",)]
    cursor.fetchone.side_effect = [(42, "Территориальный управляющий", "a", {"timesheet_access": True}), ("a",), ("a",), None]
    cursor.fetchall.return_value = [("a",)]
    assert timesheet._sync_save_cell(42, 123, "2026-11-20", 8, "work", "a") is True
    assert cursor.execute.call_args.args[0].startswith("INSERT")


def test_save_cell_denies_shift_manager_even_with_permission(monkeypatch):
    cursor = mock_cursor(timesheet, monkeypatch)
    cursor.description = [("user_id",), ("position",), ("restaurant_key",), ("permissions",)]
    cursor.fetchone.return_value = (42, "Управляющий сменой", "a", {"timesheet_access": True})
    assert timesheet._sync_save_cell(42, 123, "2026-11-20", 8, "work", "a") == "forbidden"
    assert not any(call.args[0].lstrip().startswith(("INSERT", "DELETE", "UPDATE")) for call in cursor.execute.call_args_list)


@pytest.mark.parametrize("position,admin,super_admin,territory,existing,expected", [
    ("HR", True, False, [], "b", True),
    ("", True, True, [], "b", True),
    ("Территориальный управляющий", False, False, [("a",), ("b",)], "b", True),
    ("Территориальный управляющий", False, False, [("a",)], "b", "forbidden"),
])
def test_save_cell_role_scope(monkeypatch, position, admin, super_admin, territory, existing, expected):
    cursor = mock_cursor(timesheet, monkeypatch)
    cursor.description = [(k,) for k in ("user_id", "position", "restaurant_key", "is_admin", "is_super_admin", "permissions")]
    actor = (42, position, "a", admin, super_admin, {"timesheet_access": True})
    cursor.fetchone.side_effect = [actor, None] if admin or super_admin else [actor, ("a",), (existing,), None]
    cursor.fetchall.return_value = territory
    assert timesheet._sync_save_cell(42, 123, "2026-11-20", 8, "work", "a") == expected
    writes = [call for call in cursor.execute.call_args_list if call.args[0].lstrip().startswith(("INSERT", "DELETE", "UPDATE"))]
    assert bool(writes) == (expected is True)


def test_ordinary_employee_cannot_write_timesheet_without_permission(monkeypatch):
    from aiohttp import web
    employee = {"user_id": 123, "position": "Повар", "restaurant_key": "a"}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(employee, None)))
    monkeypatch.setattr(timesheet, "_sync_user_has_perm", Mock(return_value=False))
    run = AsyncMock()
    monkeypatch.setattr(timesheet, "_run", run)
    with pytest.raises(web.HTTPForbidden):
        asyncio.run(timesheet.handle_timesheet_save_cell(request({"user_id": 123, "work_date": "2026-11-20", "hours": 8})))
    run.assert_not_awaited()


def test_save_cell_returns_403_on_transaction_scope_denial(monkeypatch):
    employee = {"user_id": 42, "position": "Управляющий сменой", "restaurant_key": "a"}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(employee, None)))
    monkeypatch.setattr(timesheet, "_sync_user_has_perm", Mock(return_value=True))
    run = AsyncMock(side_effect=[True, "forbidden"])
    monkeypatch.setattr(timesheet, "_run", run)
    response = asyncio.run(timesheet.handle_timesheet_save_cell(request({"user_id": 123, "work_date": "2026-11-20", "hours": 0})))
    assert response.status == 403
    assert json.loads(response.body)["error"] == "forbidden_restaurant"


@pytest.mark.parametrize("position,admin,super_admin,expected_sql,params", [
    ("HR", True, False, "ORDER BY name", ()),
    ("", True, True, "ORDER BY name", ()),
    ("Территориальный управляющий", False, False, "AND territory_manager_id = %s", (42,)),
    ("Управляющий сменой", False, False, "AND key = %s", ("a",)),
    ("Повар", False, False, "AND key = %s", ("a",)),
])
def test_timesheet_restaurant_directory_scope(monkeypatch, position, admin, super_admin, expected_sql, params):
    user = {"user_id": 42, "position": position, "is_admin": admin,
            "is_super_admin": super_admin, "restaurant_key": "a"}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(user, None)))
    monkeypatch.setattr(timesheet, "_sync_user_has_perm", Mock(return_value=True))
    cursor = mock_cursor(timesheet, monkeypatch)
    cursor.fetchall.return_value = [{"key": "a", "name": "A"}]
    response = asyncio.run(timesheet.handle_timesheet_restaurants(request()))
    assert response.status == 200
    args = cursor.execute.call_args.args
    assert expected_sql in args[0]
    assert (args[1] if len(args) > 1 else ()) == params
    assert "COALESCE(force_status, 'open') <> 'closed'" in args[0]
    if not params:
        assert "territory_manager_id = %s" not in args[0]
        assert "key = %s" not in args[0]
    assert json.loads(response.body)["restaurants"] == [{"key": "a", "name": "A"}]


def test_timesheet_restaurant_directory_requires_permission(monkeypatch):
    from aiohttp import web
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=({"user_id": 42}, None)))
    monkeypatch.setattr(timesheet, "_sync_user_has_perm", Mock(return_value=False))
    run = AsyncMock()
    monkeypatch.setattr(timesheet, "_run", run)
    with pytest.raises(web.HTTPForbidden):
        asyncio.run(timesheet.handle_timesheet_restaurants(request()))
    run.assert_not_awaited()


def test_accruals_uses_authenticated_scope(monkeypatch):
    from decimal import Decimal
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=({"user_id": 42}, None)))
    monkeypatch.setattr(timesheet, "_sync_user_has_perm", Mock(return_value=True))
    run = AsyncMock(side_effect=[[{"full_name": "Test", "total_hours": Decimal("8.25"),
                                   "rate": Decimal("360"), "total_salary": Decimal("2970")}], ["2026-11-01"]])
    monkeypatch.setattr(timesheet, "_run", run)
    response = asyncio.run(timesheet.handle_timesheet_accruals(request({
        "date_from": "2026-11-01", "date_to": "2026-11-15", "user_id": 999})))
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert json.loads(response.body)["report"][0]["total_salary"] == 2970
    assert json.loads(response.body)["legacy_partial_months"] == ["2026-11-01"]
    assert run.await_count == 2
    run.assert_any_await(timesheet._sync_approved_reports, 42, "2026-11-01", "2026-11-15", False)
    run.assert_any_await(timesheet._sync_legacy_partial_months, 42, "2026-11-01", "2026-11-15", False)


def test_accruals_denies_without_permission(monkeypatch):
    from aiohttp import web
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=({"user_id": 42}, None)))
    monkeypatch.setattr(timesheet, "_sync_user_has_perm", Mock(return_value=False))
    run = AsyncMock()
    monkeypatch.setattr(timesheet, "_run", run)
    with pytest.raises(web.HTTPForbidden):
        asyncio.run(timesheet.handle_timesheet_accruals(request({})))
    run.assert_not_awaited()


def test_accruals_invalid_dates(monkeypatch):
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=({"user_id": 42}, None)))
    monkeypatch.setattr(timesheet, "_sync_user_has_perm", Mock(return_value=True))
    run = AsyncMock()
    monkeypatch.setattr(timesheet, "_run", run)
    response = asyncio.run(timesheet.handle_timesheet_accruals(request({"date_from": "invalid"})))
    assert response.status == 400
    run.assert_not_awaited()


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("role", [
    {"position": "HR", "is_admin": False},
    {"position": "Территориальный управляющий", "is_admin": True},
    {"position": "Повар"},
])
def test_rounding_settings_denies_non_hr(monkeypatch, method, role):
    user = {"user_id": 42, **role}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(user, None)))
    run = AsyncMock()
    monkeypatch.setattr(timesheet, "_run", run)
    req = request({"step_minutes": 15, "revision": 0})
    req.method = method
    assert asyncio.run(timesheet.handle_timesheet_rounding(req)).status == 403
    run.assert_not_awaited()


@pytest.mark.parametrize("body", [
    None, [], {}, {"step_minutes": True, "revision": 0},
    {"step_minutes": 7, "revision": 0}, {"step_minutes": 5.0, "revision": 0},
    {"step_minutes": 5, "revision": True}, {"step_minutes": 5, "revision": -1},
    {"step_minutes": 5, "revision": 2147483647},
])
def test_rounding_settings_rejects_invalid_payload(monkeypatch, body):
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(
        {"user_id": 42, "is_super_admin": True}, None)))
    run = AsyncMock()
    monkeypatch.setattr(timesheet, "_run", run)
    assert asyncio.run(timesheet.handle_timesheet_rounding(request(body))).status == 400
    run.assert_not_awaited()


@pytest.mark.parametrize("role", [{"is_super_admin": True}, {"is_admin": True, "position": "HR"}])
def test_rounding_settings_read_write_and_conflict(monkeypatch, role):
    user = {"user_id": 42, **role}
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(user, None)))
    current = {"step_minutes": 5, "revision": 0, "history": []}
    changed = {"step_minutes": 15, "revision": 1, "history": [
        {"revision": 1, "previous_step": 5, "new_step": 15, "actor_id": 42}]}
    run = AsyncMock(side_effect=[current, changed, None])
    monkeypatch.setattr(timesheet, "_run", run)
    req = request()
    req.method = "GET"
    response = asyncio.run(timesheet.handle_timesheet_rounding(req))
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert json.loads(response.body) == current
    run.assert_awaited_with(timesheet._sync_rounding_settings, user, None)
    body = {"step_minutes": 15, "revision": 0}
    response = asyncio.run(timesheet.handle_timesheet_rounding(request(body)))
    assert response.status == 200
    assert json.loads(response.body) == changed
    run.assert_awaited_with(timesheet._sync_rounding_settings, user, body)
    assert asyncio.run(timesheet.handle_timesheet_rounding(request(body))).status == 409


@pytest.mark.parametrize("role", [
    {"position":"HR","is_admin":False},
    {"position":"Территориальный управляющий","is_admin":True},
    {"position":"Повар"},
    {"is_super_admin":True,"is_fired":True},
])
def test_individual_rate_denies_unauthorized(monkeypatch, role):
    monkeypatch.setattr(timesheet,"_timesheet_user",AsyncMock(return_value=({"user_id":42,**role},None)))
    run=AsyncMock()
    monkeypatch.setattr(timesheet,"_run",run)
    assert asyncio.run(timesheet.handle_individual_rate(request({"user_id":99,"hourly_rate":"400"}))).status==403
    run.assert_not_awaited()


@pytest.mark.parametrize("raw", [True, -1, "NaN", "Infinity", "400.001", "10000000000", None, []])
def test_individual_rate_invalid_values(monkeypatch, raw):
    monkeypatch.setattr(timesheet,"_timesheet_user",AsyncMock(return_value=({"user_id":42,"is_super_admin":True},None)))
    run=AsyncMock()
    monkeypatch.setattr(timesheet,"_run",run)
    assert asyncio.run(timesheet.handle_individual_rate(request({"user_id":99,"hourly_rate":raw}))).status==400
    run.assert_not_awaited()


@pytest.mark.parametrize("role", [{"is_super_admin":True},{"is_admin":True,"position":"HR"}])
def test_individual_rate_authorized(monkeypatch, role):
    from decimal import Decimal
    monkeypatch.setattr(timesheet,"_timesheet_user",AsyncMock(return_value=({"user_id":42,**role},None)))
    run=AsyncMock(return_value=200)
    monkeypatch.setattr(timesheet,"_run",run)
    response=asyncio.run(timesheet.handle_individual_rate(request({"user_id":99,"hourly_rate":"400.25","actor_id":999})))
    assert response.status==200
    run.assert_awaited_once_with(timesheet._sync_set_individual_rate,42,99,Decimal("400.25"))

@pytest.mark.parametrize(("admin", "allowed"), [
    ({"is_admin": True, "position": "HR"}, True),
    ({"is_super_admin": True}, True),
    ({"is_admin": True, "position": "Администратор", "restaurant_key": "a"}, False),
])
def test_medbook_guest_visibility_query(admin, allowed, monkeypatch):
    admin = {"user_id": 42, "permissions": {"medbook_edit": True}, **admin}
    monkeypatch.setattr(medbooks, "get_admin_user", AsyncMock(return_value=(admin, None)))
    cursor = mock_cursor(medbooks, monkeypatch)
    cursor.fetchone.return_value = None
    assert asyncio.run(medbooks.handle_admin_medbook_get(request({"user_id": 123}))).status == 404
    query, params = cursor.execute.call_args.args
    assert "тайный гость" in query
    assert params == ((123, allowed) if allowed else (123, allowed, "a"))


def test_mystery_guest_cannot_reuse_timesheet_session(monkeypatch):
    monkeypatch.setattr(timesheet, "_extract_token", AsyncMock(return_value="timesheet-token"))
    monkeypatch.setattr(timesheet, "_run", AsyncMock(return_value={
        "user_id": 123, "position": " Тайный гость ", "permissions": {"timesheet_access": True}
    }))
    assert asyncio.run(timesheet._timesheet_user(request({}))) == (None, 403)


def test_mystery_guest_hidden_from_territorial_manager(monkeypatch):
    monkeypatch.setattr(users, "_run", AsyncMock(return_value={
        "user_id": 123, "position": "Тайный гость", "restaurant_key": "a"
    }))
    admin = {"user_id": 42, "position": "Территориальный управляющий"}
    assert not asyncio.run(users._check_admin_can_manage_user(admin, 123))


@pytest.mark.parametrize("handler_name", [
    "handle_academy_courses", "handle_academy_course_detail", "handle_academy_submit_test",
    "handle_admin_academy_courses", "handle_admin_academy_course_save",
    "handle_admin_academy_course_delete", "handle_admin_academy_lesson_save",
    "handle_admin_academy_lesson_delete", "handle_admin_academy_question_save",
    "handle_admin_academy_question_delete",
])
def test_mystery_guest_denied_all_academy_routes(handler_name, monkeypatch):
    from routes import academy

    monkeypatch.setattr(auth_helpers, "_extract_token", AsyncMock(return_value="old-session"))
    monkeypatch.setattr(auth_helpers, "_run", AsyncMock(side_effect=[123, {
        "user_id": 123, "position": " Тайный гость ", "is_admin": True,
        "permissions": {"academy_edit": True},
    }]))
    run = AsyncMock()
    monkeypatch.setattr(academy, "_run", run)
    response = asyncio.run(getattr(academy, handler_name)(request({})))
    assert response.status == 403
    run.assert_not_called()


@pytest.mark.parametrize("body", [
    [], {"user_id": 12}, {"user_id": 12, "permissions": []},
    {"user_id": True, "permissions": {}}, {"user_id": 12.5, "permissions": {}},
    {"user_id": 12, "permissions": {"users_edit": "false"}},
    {"user_id": 12, "permissions": {"unknown": True}},
])
def test_workspace_permission_payload_validation(monkeypatch, body):
    monkeypatch.setattr(core, "get_admin_user", AsyncMock(return_value=({"user_id": 1, "is_super_admin": True}, None)))
    run = AsyncMock()
    monkeypatch.setattr(core, "_run", run)
    assert asyncio.run(core.handle_admin_set_permissions(request(body))).status == 400
    run.assert_not_called()


def test_workspace_permission_change_requires_superadmin(monkeypatch):
    monkeypatch.setattr(core, "get_admin_user", AsyncMock(return_value=({"user_id": 1, "is_super_admin": False, "is_admin": True, "position": "HR"}, None)))
    run = AsyncMock()
    monkeypatch.setattr(core, "_run", run)
    assert asyncio.run(core.handle_admin_set_permissions(request({"user_id": 2, "permissions": {}}))).status == 403
    run.assert_not_called()


@pytest.mark.parametrize("rowcount", [0, 1])
def test_workspace_permission_target_predicate_and_audit(monkeypatch, rowcount):
    monkeypatch.setattr(core, "get_admin_user", AsyncMock(return_value=({"user_id": 1, "is_super_admin": True}, None)))
    cursor = mock_cursor(core, monkeypatch)
    cursor.rowcount = rowcount
    response = asyncio.run(core.handle_admin_set_permissions(request({"user_id": 2, "permissions": {"users_edit": True, "sales_access": False}})))
    assert response.status == (200 if rowcount else 404)
    query, params = cursor.execute.call_args_list[0].args
    assert "COALESCE(is_admin, FALSE) = TRUE" in query
    assert "COALESCE(is_super_admin, FALSE) = FALSE" in query
    assert "COALESCE(is_fired, FALSE) = FALSE" in query
    assert params[0].adapted == {"users_edit": True}
    assert params[1] == 2
    assert cursor.execute.call_count == (2 if rowcount else 1)
    if rowcount:
        assert "INSERT INTO admin_audit" in cursor.execute.call_args.args[0]


@pytest.mark.parametrize("handler", [medbooks.handle_admin_medbook_get, medbooks.handle_admin_medbook_save])
def test_workspace_medbook_direct_target_matches_active_staff(monkeypatch, handler):
    monkeypatch.setattr(medbooks, "get_admin_user", AsyncMock(return_value=({"user_id": 1, "is_super_admin": True}, None)))
    cursor = mock_cursor(medbooks, monkeypatch)
    cursor.fetchone.return_value = None
    cursor.rowcount = 0
    response = asyncio.run(handler(request({"user_id": 2, "medbook": {}})))
    assert response.status == 404
    query = cursor.execute.call_args.args[0]
    for field in ("is_admin", "is_super_admin", "is_fired"):
        assert field in query
    assert "login IS NOT NULL" in query


@pytest.mark.parametrize("authorized,territorial", [(False, False), (True, False), (True, True)])
def test_workspace_dashboard_medbook_breakdown_uses_authorized_population(monkeypatch, authorized, territorial):
    admin = {"user_id": 42, "is_super_admin": authorized and not territorial, "is_admin": True,
             "position": "Территориальный управляющий" if territorial else "Менеджер"}
    monkeypatch.setattr(users, "get_admin_user", AsyncMock(return_value=(admin, None)))
    cursor = mock_cursor(users, monkeypatch)
    cursor.fetchone.side_effect = [{"active": 100}, {"cnt": 0}, {"cnt": 0}, {"cnt": 0}]
    employees = [{"user_id": 11, "full_name": "A", "medbook": None}, {"user_id": 12, "full_name": "B", "medbook": {}},
                 {"user_id": 13, "full_name": "C", "medbook": {}}]
    cursor.fetchall.side_effect = [[], [], []] + ([employees] if authorized else [])
    refs = Mock(return_value=([], [], []))
    statuses = Mock(side_effect=["invalid", "expiring", "ok"])
    monkeypatch.setattr(users, "_sync_get_medbook_refs", refs)
    monkeypatch.setattr(users, "compute_medbook_status", statuses)
    response = asyncio.run(users.handle_admin_dashboard_summary(request({})))
    assert response.status == 200
    data = json.loads(response.body)
    if not authorized:
        assert data["medbook_breakdown"] is None
        refs.assert_not_called()
        statuses.assert_not_called()
        return
    assert data["medbook_breakdown"] == {"ok": 1, "expiring": 1, "invalid": 1}
    assert data["stats"]["medbooks_alert"] == 2
    assert data["medbook_alerts"] == [{"user_id": 11, "full_name": "A", "status": "invalid"}, {"user_id": 12, "full_name": "B", "status": "expiring"}]
    assert statuses.call_args_list[0].args[0] == {}
    query, params = cursor.execute.call_args.args
    assert "medbook IS NOT NULL" not in query
    assert "is_super_admin" in query
    assert ("тайный гость" in query) == territorial
    assert ("territory_manager_id" in query) == territorial
    assert params == ((42,) if territorial else ())


@pytest.mark.parametrize("body", [
    None, [], {}, {"kind": "users", "action": "approve", "ids": [1]},
    {"kind": "news", "action": "delete", "ids": [1]},
    {"kind": "news", "action": "approve", "ids": [True]},
    {"kind": "news", "action": "approve", "ids": [1, 1]},
    {"kind": "news", "action": "approve", "ids": []},
])
def test_workspace_batch_invalid(monkeypatch, body):
    from routes import content
    monkeypatch.setattr(content, "get_admin_user", AsyncMock(return_value=({"user_id": 1, "is_super_admin": True}, None)))
    run = AsyncMock()
    monkeypatch.setattr(content, "_run", run)
    assert asyncio.run(content.handle_admin_content_moderate_batch(request(body))).status == 400
    run.assert_not_called()


def test_workspace_batch_requires_moderation_role(monkeypatch):
    from routes import content
    monkeypatch.setattr(content, "get_admin_user", AsyncMock(return_value=({"user_id": 1, "is_admin": True, "permissions": {"news_edit": True}}, None)))
    run = AsyncMock()
    monkeypatch.setattr(content, "_run", run)
    assert asyncio.run(content.handle_admin_content_moderate_batch(request({"kind": "news", "action": "approve", "ids": [1]}))).status == 403
    run.assert_not_called()


@pytest.mark.parametrize("kind", ["news", "standards"])
@pytest.mark.parametrize("rows,expected", [([(1,"pending"), (2,"pending")],200), ([(1,"pending"), (2,"published")],409), ([(1,"pending")],409)])
def test_workspace_batch_lock_and_audit(monkeypatch, kind, rows, expected):
    from routes import content
    monkeypatch.setattr(content, "get_admin_user", AsyncMock(return_value=({"user_id": 1, "is_super_admin": True}, None)))
    cursor = mock_cursor(content, monkeypatch)
    cursor.fetchall.return_value = rows
    cursor.rowcount = 2
    response = asyncio.run(content.handle_admin_content_moderate_batch(request({"kind": kind, "action": "approve", "ids": [2,1]})))
    assert response.status == expected
    assert "FOR UPDATE" in cursor.execute.call_args_list[0].args[0]
    assert cursor.execute.call_count == (4 if expected == 200 else 1)
    if expected == 200:
        assert "status = 'pending'" in cursor.execute.call_args_list[1].args[0]
        assert "admin_audit" in cursor.execute.call_args_list[2].args[0]


def test_workspace_dashboard_new_users_are_territorially_scoped(monkeypatch):
    admin = {"user_id": 42, "is_admin": True, "position": "Территориальный управляющий"}
    monkeypatch.setattr(users, "get_admin_user", AsyncMock(return_value=(admin, None)))
    cursor = mock_cursor(users, monkeypatch)
    cursor.fetchone.side_effect = [{"active": 100}, {"cnt": 0}, {"cnt": 0}, {"cnt": 0}]
    cursor.fetchall.side_effect = [[], [], [], []]
    monkeypatch.setattr(users, "_sync_get_medbook_refs", Mock(return_value=([], [], [])))
    assert asyncio.run(users.handle_admin_dashboard_summary(request({}))).status == 200
    calls = [c.args for c in cursor.execute.call_args_list if "SELECT user_id, full_name, position, created_at FROM users" in c.args[0]]
    assert len(calls) == 1
    query, params = calls[0]
    assert "территориальный" not in query
    assert "territory_manager_id = %s" in query
    assert "тайный гость" in query
    assert params == (42,)


@pytest.mark.parametrize("user,error,expected", [
    (None, 401, 401),
    ({"is_admin": True, "position": "Территориальный управляющий"}, None, 403),
    ({"is_admin": True, "position": "Управляющий смены", "permissions": {"timesheet_access": True}}, None, 403),
    ({"position": "Повар", "permissions": {"timesheet_access": True}}, None, 403),
    ({"is_super_admin": True}, None, 200),
    ({"is_admin": True, "position": "HR"}, None, 200),
])
def test_payment_account_history_api_role_gate(user, error, expected, monkeypatch):
    from routes import timesheet_payments
    from datetime import date

    monkeypatch.setattr(timesheet_payments, "_timesheet_user", AsyncMock(return_value=(user, error)))
    run = AsyncMock(return_value={"entries": []})
    monkeypatch.setattr(timesheet_payments, "_run", run)
    req = request()
    req.query = {"user_id": "7", "restaurant": "a", "month": "2026-11-01"}
    response = asyncio.run(timesheet_payments.account_history(req))
    assert response.status == expected
    if expected == 200:
        run.assert_awaited_once_with(timesheet_payments.store.account_payment_history, "a", date(2026, 11, 1), 7)
        assert response.headers["Cache-Control"] == "no-store"
    else:
        run.assert_not_called()


@pytest.mark.parametrize("handler_name", ["registers", "preview_register", "create_register", "register_details", "register_transition"])
@pytest.mark.parametrize("user,error,expected", [
    (None, 401, 401),
    ({"is_admin": True, "position": "Территориальный управляющий"}, None, 403),
    ({"is_admin": True, "position": "Управляющий смены", "permissions": {"timesheet_access": True}}, None, 403),
    ({"position": "Повар", "permissions": {"timesheet_access": True}}, None, 403),
])
def test_payment_register_api_denies_unauthorized_roles(handler_name, user, error, expected, monkeypatch):
    from routes import timesheet_payments

    monkeypatch.setattr(timesheet_payments, "_timesheet_user", AsyncMock(return_value=(user, error)))
    run = AsyncMock()
    monkeypatch.setattr(timesheet_payments, "_run", run)
    req = request()
    response = asyncio.run(getattr(timesheet_payments, handler_name)(req))
    assert response.status == expected
    run.assert_not_called()
    req.json.assert_not_called()


@pytest.mark.parametrize("action", ["approve", "confirm"])
def test_payment_register_super_admin_without_hr_cannot_approve(action, monkeypatch):
    from routes import timesheet_payments

    monkeypatch.setattr(timesheet_payments, "_timesheet_user", AsyncMock(return_value=({"is_super_admin": True}, None)))
    run = AsyncMock()
    monkeypatch.setattr(timesheet_payments, "_run", run)
    response = asyncio.run(timesheet_payments.register_transition(request({"action": action})))
    assert response.status == 403
    run.assert_not_called()


@pytest.mark.parametrize("handler", [timesheet.handle_decide_rate_request, timesheet.handle_accrual_approve, timesheet.handle_accrual_reject])
@pytest.mark.parametrize("user,error,expected", [
    (None, 401, 401),
    ({"is_admin": True, "position": "Территориальный управляющий"}, None, 403),
    ({"is_admin": True, "position": "Управляющий смены", "permissions": {"timesheet_access": True}}, None, 403),
    ({"position": "Повар", "permissions": {"timesheet_access": True}}, None, 403),
])
def test_financial_decisions_deny_unauthorized_roles(handler, user, error, expected, monkeypatch):
    monkeypatch.setattr(timesheet, "_timesheet_user", AsyncMock(return_value=(user, error)))
    run = AsyncMock()
    monkeypatch.setattr(timesheet, "_run", run)
    req = request()
    assert asyncio.run(handler(req)).status == expected
    run.assert_not_called()
    req.json.assert_not_called()


@pytest.mark.parametrize("user,territory,action", [
    ({"user_id": 42, "position": "Территориальный управляющий"}, 99, "tu_confirm"),
    ({"user_id": 42, "position": "Территориальный управляющий"}, 99, "submit"),
    ({"user_id": 42, "position": "Территориальный управляющий"}, 42, "approve"),
    ({"user_id": 42, "position": "Территориальный управляющий"}, 42, "reopen"),
    ({"user_id": 42, "position": "Управляющий смены", "permissions": {"timesheet_access": True}}, 42, "submit"),
    ({"user_id": 42, "is_super_admin": True}, 42, "approve"),
    ({"user_id": 42, "is_admin": True, "position": "HR", "is_fired": True}, 42, "approve"),
])
def test_approval_transition_denies_before_mutation(user, territory, action, monkeypatch):
    from datetime import date

    cursor = mock_cursor(timesheet, monkeypatch)
    cursor.fetchone.return_value = {"territory_manager_id": territory}
    status, result = timesheet._sync_approval_transition(user, "a", date(2026, 11, 1), action, "reason", 0)
    assert status == 403
    assert result["error"] == "forbidden"
    assert cursor.execute.call_count == 2
    assert all("INSERT" not in call.args[0].upper() and "UPDATE" not in call.args[0].upper()
               for call in cursor.execute.call_args_list)


def test_change_password_preserves_current_hashed_session(monkeypatch):
    admin = {"user_id": 42, "password_hash": "unused"}
    monkeypatch.setattr(core, "get_admin_user", AsyncMock(return_value=(admin, None)))
    monkeypatch.setattr(core, "verify_password", Mock(return_value=True))
    monkeypatch.setattr(core, "hash_password", Mock(return_value="new-hash"))
    cursor = mock_cursor(core, monkeypatch)
    req = request({"old_password": "old", "new_password": "new-password"},
                  [("Authorization", "Bearer current-session")])
    assert asyncio.run(core.handle_admin_change_password(req)).status == 200
    query, params = cursor.execute.call_args_list[1].args
    assert "token != %s" in query
    assert params == (42, "sha256:" + hashlib.sha256(b"current-session").hexdigest())


@pytest.mark.parametrize("key", ["token", "webToken"])
def test_query_only_credentials_are_rejected(monkeypatch, key):
    req = request()
    req.method = "GET"
    req.query = {key: "fixture-session"}
    run = AsyncMock()
    monkeypatch.setattr(auth_helpers, "_run", run)
    assert asyncio.run(auth_helpers._extract_token(req)) is None
    assert asyncio.run(auth_helpers._extract_token(req, allow_query=True)) is None
    assert asyncio.run(auth_helpers.get_auth_user(req)) == (None, 401)
    run.assert_not_called()


@pytest.mark.parametrize("headers", [
    [("Authorization", "Bearer fixture-session")],
    [("X-Token", "fixture-session")],
])
def test_header_credentials_remain_supported(headers):
    req = request(headers=headers)
    req.method = "GET"
    req.query = {"token": "ignored-value"}
    assert asyncio.run(auth_helpers._extract_token(req)) == "fixture-session"


def test_upload_rejects_query_only_credentials(monkeypatch):
    req = request()
    req.query = {"webToken": "fixture-session"}
    req.multipart = AsyncMock()
    run = AsyncMock()
    monkeypatch.setattr(auth_helpers, "_run", run)
    assert asyncio.run(core.handle_admin_upload(req)).status == 401
    req.multipart.assert_not_called()
    run.assert_not_called()


@pytest.mark.parametrize("handler", [medbooks.handle_admin_medbooks, medbooks.handle_admin_medbook_get,
                                     medbooks.handle_admin_medbook_save])
def test_delegated_medbook_permission_without_restaurant_is_denied(handler, monkeypatch):
    admin = {"user_id": 42, "is_admin": True, "permissions": {"medbook_edit": True}}
    monkeypatch.setattr(medbooks, "get_admin_user", AsyncMock(return_value=(admin, None)))
    run = AsyncMock()
    monkeypatch.setattr(medbooks, "_run", run)
    assert asyncio.run(handler(request({"user_id": 123}))).status == 403
    run.assert_not_called()


@pytest.mark.parametrize("handler", [medbooks.handle_admin_medbook_get, medbooks.handle_admin_medbook_save])
def test_delegated_medbook_access_is_scoped_to_restaurant(handler, monkeypatch):
    admin = {"user_id": 42, "is_admin": True, "restaurant_key": "a",
             "permissions": {"medbook_edit": True}}
    monkeypatch.setattr(medbooks, "get_admin_user", AsyncMock(return_value=(admin, None)))
    cursor = mock_cursor(medbooks, monkeypatch)
    cursor.fetchone.return_value = None
    cursor.rowcount = 0
    assert asyncio.run(handler(request({"user_id": 123}))).status == 404
    query, params = cursor.execute.call_args.args
    assert "restaurant_key = %s" in query
    assert params[-1] == "a"
