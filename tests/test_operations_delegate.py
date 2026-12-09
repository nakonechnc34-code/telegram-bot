"""Authorization boundaries of the explicitly delegated network operations profile."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from routes import control, core, sales, schedule, timesheet, users
from utils import auth_helpers as auth


def actor(position, *, admin=True, fired=False, **extra):
    return {"user_id": 25, "is_admin": admin, "is_super_admin": False, "is_fired": fired,
            "position": position, "permissions": {}, **extra}


@pytest.mark.parametrize("position", ["Руководитель проекта", " HR-специалист ", "HR"])
def test_operational_profile_needs_activated_administrator(position):
    u = actor(position)
    assert auth.operations_delegate(u) and not u["is_super_admin"]
    assert auth.admin_panel_allowed(u) and auth.academy_manage_allowed(u)
    assert sales._sales_allowed(u) and timesheet.timesheet_allowed(u)
    assert control.task_manager(u) and asyncio.run(control.restaurant_scope(u)) is None
    assert auth.can_enter_sales_turnover(u)
    assert auth._sync_user_has_perm(u, "users_edit") is True
    assert not auth._sync_user_has_perm({**u, "permissions": {"positions_edit": True}}, "positions_edit")
    assert not auth._sync_user_has_perm(u, "restaurant_edit")
    for disabled in [{**u, "is_admin": False}, {**u, "is_fired": True}]:
        assert not auth.operations_delegate(disabled)
        assert not auth.can_enter_sales_turnover(disabled)
        assert not sales._sales_allowed(disabled)
        assert not control.control_allowed(disabled)
        assert not timesheet.timesheet_allowed(disabled)


@pytest.mark.parametrize("position", ["Руководитель проекта", "HR-специалист"])
def test_owner_only_calls_fail_before_data_access(monkeypatch, position):
    u = actor(position)
    for mod, getter in ((core, "get_admin_user"), (schedule, "get_auth_user"), (timesheet, "_timesheet_user")):
        monkeypatch.setattr(mod, getter, AsyncMock(return_value=(u, None)))
        monkeypatch.setattr(mod, "_run", AsyncMock(side_effect=AssertionError("denied action reached storage")))
    req = SimpleNamespace(method="POST", headers={"Authorization": "Bearer synthetic"},
                          content_length=10,
                          json=AsyncMock(return_value={"action": "save_iiko", "key": "other"}))
    assert asyncio.run(core.handle_admin_restaurant_integrations(req)).status == 403
    assert asyncio.run(core.handle_admin_set_permissions(req)).status == 403
    assert asyncio.run(schedule.save_company_settings(req)).status == 403
    assert asyncio.run(timesheet.handle_timesheet_rounding(req)).status == 403
    for handler in (sales.sales_iiko_check, sales.sales_order_type_settings, sales.sales_plans):
        func = handler.__wrapped__
        body = {"action": "save", "channel": "all", "date_from": "2026-12-01", "date_to": "2026-12-01"}
        class SalesReq(dict):
            async def json(self):
                return body
        request = SalesReq(user=u, admin=u)
        assert asyncio.run(func(request)).status == 403


@pytest.mark.parametrize("position", ["HR-специалист", "Руководитель проекта"])
def test_delegate_cannot_assign_elevated_title_or_admin_flag(monkeypatch, position):
    u = actor(position)
    other = actor("Повар", admin=False)
    monkeypatch.setattr(users, "get_admin_user", AsyncMock(return_value=(u, None)))
    monkeypatch.setattr(users, "_run", AsyncMock(return_value=other))
    for changes in ({"position": "Руководитель проекта"}, {"position": "HR-специалист"}, {"is_admin": True}):
        req = SimpleNamespace(json=AsyncMock(return_value={"user_id": 30, "updates": changes}))
        assert asyncio.run(users.handle_admin_user_update(req)).status == 403
    assert all(call.args[0] is users._sync_get_user_by_id for call in users._run.await_args_list)
