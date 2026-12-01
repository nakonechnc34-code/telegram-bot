"""Compare the Workspace summary with actual platform predicates."""
import pytest
from config import PERM_KEYS
from routes.control import control_allowed, control_network_view, task_manager, receipt_viewer
from routes.sales import _sales_allowed
from routes.timesheet import _timesheet_role_allowed
from utils.auth_helpers import _sync_user_has_perm
from utils.workspace_permissions import workspace_permission_summary


@pytest.mark.parametrize("role,admin,superadmin,fired", [
    ("HR", True, True, False), ("HR", True, False, False),
    ("Территориальный управляющий", True, False, False),
    ("Управляющий сменой", True, False, False),
    ("Управляющий сменой", False, False, False),
    ("Менеджер", True, False, False), ("Повар", False, False, False),
    ("Тайный гость", False, False, False), ("Тайный гость", True, False, False),
    ("HR", True, False, True),
])
@pytest.mark.parametrize("grants", [{}, dict.fromkeys(PERM_KEYS, True), {"sales_access":"true","control_access":1,"timesheet_access":"1"}])
def test_workspace_permission_summary_matches_platforms(role, admin, superadmin, fired, grants):
    user = {"position": role, "is_admin": admin, "is_super_admin": superadmin, "is_fired": fired, "permissions": grants}
    summary = workspace_permission_summary(user)
    assert len(summary) == 28 and set(summary) == set(PERM_KEYS)
    assert (summary["sales_access"] != "none") == bool(_sales_allowed(user))
    assert (summary["timesheet_access"] != "none") == bool(_timesheet_role_allowed(user) and _sync_user_has_perm(user, "timesheet_access"))
    assert (summary["control_access"] != "none") == bool(control_allowed(user))
    assert (summary["control_view_all"] != "none") == bool(control_network_view(user))
    assert (summary["control_manage"] != "none") == bool(task_manager(user))
    assert summary["control_receipts_view"] == (("role" if superadmin else "direct") if receipt_viewer({**user,"control_client_kind":"desktop"}) else "none")
    platform = {"sales_access", "timesheet_access", "control_access", "control_view_all", "control_manage", "control_receipts_view"}
    for key in set(PERM_KEYS) - platform:
        assert (summary[key] != "none") == bool(not fired and role != "Тайный гость" and (admin or superadmin) and _sync_user_has_perm(user, key))


def test_workspace_control_does_not_inherit_hr_or_shift_network_access():
    hr = {"position":"HR","is_admin":True,"permissions":{}}
    assert workspace_permission_summary(hr)["sales_access"] == "none"
    assert workspace_permission_summary(hr)["control_access"] == "none"
    assert workspace_permission_summary(hr)["timesheet_access"] == "role"
    shift = {"position":"Управляющий сменой","is_admin":True,"permissions":{"control_access":True,"control_view_all":True}}
    assert workspace_permission_summary(shift)["control_access"] == "direct"
    assert workspace_permission_summary(shift)["control_view_all"] == "none"


@pytest.mark.parametrize("role,admin,superadmin,fired,kind,grants,expected", [
    ("Администратор",True,True,False,"desktop",{},True),
    ("Администратор",True,True,False,"desktop",{"control_receipts_view":False},True),
    ("Администратор",True,True,False,"mobile",{},False),
    ("Администратор",True,True,True,"desktop",{},False),
    ("Администратор",True,False,False,"desktop",{"control_access":True},False),
    ("Администратор",True,False,False,"desktop",{"control_access":True,"control_receipts_view":True},True),
    ("HR",True,False,False,"desktop",{"control_access":True},False),
    ("Тайный гость",False,False,False,"desktop",{"control_access":True,"control_receipts_view":True},False),
])
def test_receipt_permissions_superadmin_inherits_only_in_desktop_session(role,admin,superadmin,fired,kind,grants,expected):
    user={"position":role,"is_admin":admin,"is_super_admin":superadmin,"is_fired":fired,"permissions":grants,"control_client_kind":kind}
    assert receipt_viewer(user) is expected
