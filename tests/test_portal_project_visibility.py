"""Exact role/card entry contract: no changes to the underlying ACL."""
import pytest
from aiohttp.test_utils import make_mocked_request

from routes import portal_pilot, portal_original, portal_sales, portal_control, portal_control_mobile
from routes.control import portal_control_desktop_allowed
from routes.control_mobile_archive import policy as archive_policy
from routes.wokker_native_control import control_access as native_control_access
from routes.wokker_native_home import home_access
from routes.wokker_native_team import team_allowed
from utils.auth_helpers import portal_admin_allowed, operations_delegate
from utils.portal_policy import Role, Scope, action_scope


def actor(position, *, admin=True, owner=False, permissions=None, fired=False):
    return {"user_id": 101, "login": "fixture-only", "position": position,
            "is_admin": admin, "is_super_admin": owner, "is_fired": fired,
            "control_client_kind": "mobile", "permissions": permissions or {}}


READ_FLAGS = {"sales_access": True, "control_access": True}


def test_project_missing_card_flags_and_exact_minimal_entry_recovery():
    missing = actor("Руководитель проекта")
    assert operations_delegate(missing)
    assert not portal_sales.sales_allowed(missing)
    assert portal_control.control_scope(missing) is Scope.NONE
    assert portal_control_mobile.executor_kind(missing) == "network"
    assert archive_policy(missing) == ("network", "all")
    granted = actor("Руководитель проекта", permissions=READ_FLAGS)
    assert portal_sales.sales_allowed(granted)
    assert portal_control.control_scope(granted) is Scope.NETWORK
    _, connected = portal_pilot.connected_for(granted, primary=True)
    links = portal_original.original_links(granted, connected)
    assert links == {"academy": "/academy", "staff": "/employer", "sales": "/sales",
                     "schedule": "/schedule", "time": "/timesheet"}
    assert archive_policy(granted) == ("network", "all")
    assert not portal_admin_allowed(granted)
    assert not portal_control_desktop_allowed(granted)
    assert action_scope(Role.PROJECT, "time.approve") is Scope.NONE
    assert action_scope(Role.PROJECT, "time.payroll") is Scope.NONE


@pytest.mark.parametrize("role,admin,owner,sales,scope,archive", [
    ("Руководитель проекта", True, False, True, Scope.NETWORK, ("network", "all")),
    ("HR", True, False, True, Scope.NETWORK, ("network", "all")),
    ("Администратор", True, True, True, Scope.NETWORK, ("network", "all")),
    ("Территориальный управляющий", True, False, True, Scope.TERRITORY, ("network", "none")),
    ("Сотрудник", False, False, False, Scope.NONE, None),
])
def test_equal_read_entry_without_new_role_alias_or_admin_grants(role, admin, owner, sales, scope, archive):
    account = actor(role, admin=admin, owner=owner, permissions=READ_FLAGS)
    assert portal_sales.sales_allowed(account) is sales
    assert portal_control.control_scope(account) is scope
    assert archive_policy(account) == archive
    assert not portal_sales.sales_allowed(dict(account, is_fired=True))
    assert portal_control.control_scope(dict(account, is_fired=True)) is Scope.NONE
    assert archive_policy(dict(account, is_fired=True)) is None


def test_native_existing_pilot_only_exposes_actual_adapters(monkeypatch):
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    req = make_mocked_request("GET", "/", headers={"Host": "wokkeruser.ru"})
    for position in ("HR", "Руководитель проекта"):
        account = actor(position, permissions=READ_FLAGS)
        assert portal_sales.sales_allowed(account)
        # Native Control and Team currently have their own narrower gates. Do
        # not render a working native grant from a desktop/module card flag.
        assert not native_control_access(req, account)
        assert not team_allowed(account, home_access(account))
    owner = actor("Администратор", owner=True)
    tu = actor("Территориальный управляющий", permissions=READ_FLAGS)
    assert native_control_access(req, owner) and native_control_access(req, tu)
    assert team_allowed(owner, home_access(owner)) and team_allowed(tu, home_access(tu))
    employee = actor("Сотрудник", admin=False, permissions=READ_FLAGS)
    assert not native_control_access(req, employee) and not team_allowed(employee, home_access(employee))
