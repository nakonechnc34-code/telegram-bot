"""Read-only Workspace permission summary. Authorization remains in each API."""
from config import PERM_KEYS
from utils.auth_helpers import _is_hr_or_super, _is_tu, _sync_user_has_perm


def workspace_permission_summary(user):
    # Local imports avoid the auth -> control -> auth import cycle.
    from routes.control import control_allowed, control_network_view, task_manager, receipt_viewer
    from routes.sales import _sales_allowed
    from routes.timesheet import _timesheet_role_allowed

    result = dict.fromkeys(PERM_KEYS, "none")
    if not user or user.get("is_fired"):
        return result

    superadmin = bool(user.get("is_super_admin"))
    guest = (user.get("position") or "").strip().casefold() == "тайный гость"
    admin = not guest and bool(user.get("is_admin") or superadmin)
    inherited = _is_hr_or_super(user)
    if admin:
        for key in PERM_KEYS:
            if _sync_user_has_perm(user, key):
                result[key] = "role" if inherited else "direct"

    result["sales_access"] = ("role" if superadmin else "direct") if _sales_allowed(user) else "none"
    result["timesheet_access"] = ("role" if inherited else "direct") if (
        _timesheet_role_allowed(user) and _sync_user_has_perm(user, "timesheet_access")
    ) else "none"
    result["control_access"] = ("role" if superadmin else "direct") if control_allowed(user) else "none"
    result["control_view_all"] = ("role" if superadmin or _is_tu(user) else "direct") if control_network_view(user) else "none"
    result["control_manage"] = ("role" if superadmin or _is_tu(user) else "direct") if task_manager(user) else "none"
    result["control_receipts_view"] = ("role" if superadmin else "direct") if receipt_viewer({**user,"control_client_kind":"desktop"}) else "none"
    return result
