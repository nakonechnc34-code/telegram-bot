"""Mobile scope intersected with the existing module grants."""
from utils.auth_helpers import _is_hr_or_super, _is_tu, _sync_user_has_perm


def role_for(user):
    from routes.control import control_is_us
    if (user.get("position") or "").strip().casefold() == "тайный гость":
        return "guest"
    if user.get("is_super_admin"):
        return "super_admin"
    if _is_hr_or_super(user):
        return "hr"
    if _is_tu(user):
        return "territory"
    return "shift" if control_is_us(user) else "employee"


def capabilities(user):
    from routes.control import control_allowed
    from routes.sales import _sales_allowed
    from routes.timesheet import _timesheet_role_allowed
    role = role_for(user)
    guest = role == "guest"
    return {
        "workspace": not guest,
        "control": role != "employee" and not (guest and user.get("is_super_admin")) and control_allowed(user),
        "sales": role != "employee" and _sales_allowed(user),
        "timesheet": not guest and _timesheet_role_allowed(user) and _sync_user_has_perm(user, "timesheet_access"),
        "personal_timesheet": not guest,
    }


def restaurant_rows(rows, user, *, include_office=False):
    role = role_for(user)
    return [
        row for row in rows
        if (include_office or (row["key"].strip().casefold() != "office"
                               and (row["name"] or "").strip().casefold() != "офис"))
        and (role in ("super_admin", "hr")
             or (role == "territory" and row["territory_manager_id"] == user["user_id"])
             or (role == "shift" and row["key"] == user.get("restaurant_key")))
    ]


def workspace_sections(user, modules):
    role = role_for(user)
    # Retain the portal's team visibility rule for shift managers.
    sees_team = role in ("super_admin", "hr", "territory") or (
        role == "shift" and "управляющий сменой" in (user.get("position") or "").lower()
    )
    return {
        "home": modules["workspace"],
        "people": sees_team,
        "restaurants": modules["workspace"] and any(modules[key] for key in ("control", "sales", "timesheet")),
        "standards": modules["workspace"],
    }
