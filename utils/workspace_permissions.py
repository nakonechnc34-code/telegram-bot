"""Read-only Workspace permission summary. Authorization remains in each API."""
from config import PERM_KEYS
from utils.auth_helpers import (
    _is_hr_or_super, _is_tu, _sync_user_has_perm, operations_admin, admin_panel_allowed, academy_allowed, academy_manage_allowed,
)


def workspace_permission_summary(user):
    # Local imports avoid the auth -> control -> auth import cycle.
    from routes.control import control_allowed, control_network_view, task_manager, receipt_viewer
    from routes.sales import _sales_allowed
    from routes.timesheet import timesheet_allowed

    result = dict.fromkeys(PERM_KEYS, "none")
    if not user or user.get("is_fired"):
        return result

    superadmin = bool(user.get("is_super_admin"))
    guest = (user.get("position") or "").strip().casefold() == "тайный гость"
    admin = not guest and bool(user.get("is_admin") or superadmin)
    inherited = operations_admin(user)
    if admin_panel_allowed(user):
        for key in PERM_KEYS:
            if _sync_user_has_perm(user, key):
                result[key] = "role" if inherited else "direct"

    result["sales_access"] = ("role" if inherited else "direct") if _sales_allowed(user) else "none"
    result["timesheet_access"] = ("role" if inherited else "direct") if timesheet_allowed(user) else "none"
    result["admin_access"] = ("role" if inherited else "direct") if admin_panel_allowed(user) else "none"
    result["academy_access"] = ("role" if inherited or not admin else "direct") if academy_allowed(user) else "none"
    result["academy_edit"] = ("role" if inherited else "direct") if academy_manage_allowed(user) else "none"
    result["control_access"] = ("role" if inherited else "direct") if control_allowed(user) else "none"
    result["control_view_all"] = ("role" if inherited or _is_tu(user) else "direct") if control_network_view(user) else "none"
    result["control_manage"] = ("role" if inherited or _is_tu(user) else "direct") if task_manager(user) else "none"
    result["control_receipts_view"] = ("role" if inherited else "direct") if receipt_viewer({**user,"control_client_kind":"desktop"}) else "none"
    return result
