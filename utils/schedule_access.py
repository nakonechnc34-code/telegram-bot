from datetime import date
import os

"""Scheduling-only access by assigned job title, independent of admin-panel grants."""
from utils.portal_policy import Role, Scope, action_scope


def schedule_role(user):
    from routes.portal_access import role_for

    if not user or user.get("is_fired"):
        return Role.OTHER
    position = user.get("position") or ""
    if " ".join(position.casefold().split()) == "тайный гость":
        return Role.GUEST
    return role_for(position, user.get("is_super_admin") is True)


def schedule_allowed(user, action="schedule.open"):
    role = schedule_role(user)
    return (
        role in {Role.TERRITORY, Role.HR, Role.PROJECT, Role.OWNER}
        and action_scope(role, action) != Scope.NONE
    )


def schedule_network_scope(user):
    """Callers must first check the action and enforce restaurant ownership for TU."""
    return schedule_role(user) in {Role.HR, Role.PROJECT, Role.OWNER}

def publication_start(env=None):
    """Unset preserves legacy personal reads and disables draft publishing."""
    raw = (os.environ if env is None else env).get("WOKKER_SCHEDULE_PUBLICATION_START", "")
    try:
        start = date.fromisoformat(raw)
    except ValueError:
        return None
    return start if start.isoformat() == raw and 2026 <= start.year <= 2100 else None
