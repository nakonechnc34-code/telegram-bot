"""Proposed WOKKER web grants. Do not treat this registry as a module's RBAC.

The resolved scope must be enforced by each consuming API against its own
object directory. UI tiles are never evidence of authority.
"""
from dataclasses import dataclass
from enum import Enum


class Scope(str, Enum):
    NONE = "none"
    SELF = "self"
    OWN = "own_restaurant"
    TERRITORY = "territory"
    NETWORK = "network"
    ASSIGNED = "assigned_tasks"


class Role(str, Enum):
    EMPLOYEE = "employee"
    MANAGER = "manager"
    TERRITORY = "territory_manager"
    HR = "hr"
    PROJECT = "project_lead"
    OWNER = "owner"
    GUEST = "secret_guest"
    OTHER = "other"


@dataclass(frozen=True)
class Action:
    title: str
    domain: str
    owner_only: bool = False


ACTIONS = {
    "staff.open": Action("Открывать портал сотрудника", "staff"),
    "academy.open": Action("Открывать Академию", "academy"),
    "academy.learn": Action("Проходить обучение", "academy"),
    "academy.edit": Action("Редактировать учебные материалы", "academy"),
    "orders.open": Action("Открывать Заказы", "orders"),
    "orders.submit": Action("Создавать и передавать заказ", "orders"),
    "orders.consolidate": Action("Править, утверждать и выгружать сводную", "orders"),
    "orders.share": Action("Открывать сводную поставщику", "orders"),
    "orders.configure": Action("Управлять товарами, бланками и ключами", "orders", True),
    "sales.open": Action("Открывать Sales", "sales"),
    "sales.read": Action("Просматривать выручку, план-факт и рейтинг", "sales"),
    "sales.turnover_write": Action("Вносить ручной товарооборот", "sales"),
    "sales.configure": Action("Менять настройки Sales и iiko", "sales", True),
    "time.open": Action("Открывать Табель", "time"),
    "time.write": Action("Заполнять и передавать табель", "time"),
    "time.approve": Action("Утверждать табель", "time"),
    "time.payroll": Action("Просматривать и оформлять выплаты", "time"),
    "time.configure": Action("Настраивать правила Табеля", "time", True),
    "schedule.open": Action("Открывать Расписание", "schedule"),
    "schedule.write": Action("Редактировать смены", "schedule"),
    "schedule.configure": Action("Настраивать правила Расписания", "schedule", True),
    "control.open": Action("Открывать Control", "control"),
    "control.audit": Action("Начинать и проводить обычные проверки", "control"),
    "control.reports": Action("Просматривать отчёты обычных проверок", "control"),
    "control.templates": Action("Управлять шаблонами и настройками", "control", True),
    "control.guest.open": Action("Открывать задания тайного гостя", "control_guest"),
    "control.guest.submit": Action("Заполнять назначенное задание", "control_guest"),
    "admin.open": Action("Открывать рабочую админ-панель", "admin"),
    "admin.people": Action("Работать с карточками сотрудников", "admin"),
    "admin.rights": Action("Управлять ролями и выдавать права", "admin", True),
    "admin.system": Action("Открывать настройки сети", "admin", True),
}
SELF = frozenset({"staff.open", "academy.open", "academy.learn"})
GUEST = frozenset({"control.guest.open", "control.guest.submit"})
SHIFT = SELF | {"orders.open", "orders.submit"}
LOCAL = frozenset({
    "orders.open", "orders.submit", "sales.open", "sales.read", "time.open", "time.write",
    "schedule.open", "schedule.write", "control.open", "control.audit", "control.reports",
})
# These remain personal-role capabilities, never inherited by project leaders.
HR_RESTRICTED = frozenset({"time.approve", "time.payroll"})
WORK = frozenset(ACTIONS) - GUEST - HR_RESTRICTED - {
    key for key, action in ACTIONS.items() if action.owner_only
}
SCOPE_RANK = (Scope.NONE, Scope.SELF, Scope.OWN, Scope.TERRITORY, Scope.NETWORK)


def default_scope(role, action):
    if role == Role.GUEST:
        return Scope.ASSIGNED if action in GUEST else Scope.NONE
    if action in GUEST:
        return Scope.NONE
    if action in SELF:
        return Scope.SELF
    if role == Role.OWNER:
        return Scope.NETWORK
    if role == Role.MANAGER:
        return Scope.OWN if action in SHIFT else Scope.NONE
    if role == Role.TERRITORY:
        return Scope.TERRITORY if action in LOCAL or action in {
            "orders.consolidate", "orders.share", "admin.open", "admin.people"
        } else Scope.NONE
    if role in (Role.HR, Role.PROJECT):
        return Scope.NETWORK if action in WORK or (role == Role.HR and action in HR_RESTRICTED) else Scope.NONE
    return Scope.NONE


def resolve(role, action, by_position=None, for_person=None):
    """Missing/None grant inherits; explicit 'none' denies; personal overrides role."""
    if not isinstance(role, Role) or action not in ACTIONS:
        return Scope.NONE
    if role in (Role.OWNER, Role.GUEST):
        return default_scope(role, action)
    if role == Role.MANAGER and action not in SHIFT:
        return Scope.NONE
    if ACTIONS[action].owner_only or action in GUEST or (action in HR_RESTRICTED and role != Role.HR):
        return Scope.NONE
    requested = default_scope(role, action)
    for layer in (by_position, for_person):
        if layer is not None and not isinstance(layer, dict):
            return Scope.NONE
        if layer is None or layer.get(action) is None:
            continue
        try:
            requested = Scope(layer[action])
        except (ValueError,TypeError):
            return Scope.NONE
    if requested not in SCOPE_RANK:
        return Scope.NONE
    ceiling = {Role.EMPLOYEE:Scope.SELF, Role.MANAGER:Scope.OWN,
               Role.TERRITORY:Scope.TERRITORY}.get(role,Scope.NETWORK)
    if action in SELF:
        ceiling = Scope.SELF
    if action not in SELF and requested == Scope.SELF:
        return Scope.NONE  # object scopes cannot be inferred from 'self'
    return requested if SCOPE_RANK.index(requested) <= SCOPE_RANK.index(ceiling) else Scope.NONE

ENTRY_ACTION = {
    "staff":"staff.open", "academy":"academy.open", "orders":"orders.open",
    "sales":"sales.open", "time":"time.open", "schedule":"schedule.open",
    "control":"control.open", "control_guest":"control.guest.open", "admin":"admin.open",
}


def action_scope(role, action, by_position=None, for_person=None):
    """Enforce the section gate and then the action; deny scopes outside either."""
    if action not in ACTIONS:
        return Scope.NONE
    scope=resolve(role,action,by_position,for_person)
    entry=ENTRY_ACTION[ACTIONS[action].domain]
    if action==entry or scope==Scope.NONE:
        return scope
    ceiling=resolve(role,entry,by_position,for_person)
    if ceiling==Scope.NONE:
        return Scope.NONE
    if scope==Scope.ASSIGNED or ceiling==Scope.ASSIGNED:
        return scope if scope==ceiling else Scope.NONE
    return SCOPE_RANK[min(SCOPE_RANK.index(scope),SCOPE_RANK.index(ceiling))]
