"""Canonical pure role and staff/orders authorization policy; no web/DB imports."""
from utils.portal_policy import ENTRY_ACTION,Role,Scope,action_scope


NAMES = {
    "управляющий сменой": Role.MANAGER,
    "территориальный управляющий": Role.TERRITORY,
    "hr": Role.HR, "hr-специалист": Role.HR, "hr специалист": Role.HR,
    "руководитель проекта": Role.PROJECT, "тайный гость": Role.GUEST,
    "сотрудник": Role.EMPLOYEE,
}


def role_for(position, is_super_admin=False):
    if is_super_admin:
        return Role.OWNER
    text=" ".join((position or "").casefold().split()).replace("‑","-").replace("–","-")
    return NAMES.get(text,Role.OTHER)


def staff_module_allowed(user):
    role=role_for(user.get("position"),user.get("is_super_admin") is True)
    return action_scope(role,ENTRY_ACTION["staff"])!=Scope.NONE


def native_staff_access(user):
    role=role_for(user.get("position"),user.get("is_super_admin") is True)
    auditor=(user.get("position") or "").strip().casefold()=="аудитор"
    return role!=Role.GUEST and not auditor and staff_module_allowed(user)


def queue_reader(account):
    if not account or account.get("is_fired"):
        return None
    role = role_for(account.get("position"), account.get("is_super_admin") is True)
    return role if role in (Role.OWNER, Role.TERRITORY) else None
