"""Existing role predicates without database or application initialization."""
_HR_POSITIONS = frozenset({"hr", "hr-специалист", "hr специалист"})
_PROJECT_POSITIONS = frozenset({"руководитель проекта"})


def _position_name(position):
    if not isinstance(position, str):
        return ""
    return " ".join(position.casefold().split()).replace("‑", "-").replace("–", "-")


def is_operations_position(position):
    return _position_name(position) in _HR_POSITIONS | _PROJECT_POSITIONS


def operations_delegate(user):
    return bool(user and user.get("is_admin") is True and not user.get("is_fired")
                and user.get("is_super_admin") is not True
                and is_operations_position(user.get("position")))


def operations_admin(user):
    return bool(user and not user.get("is_fired")
                and (user.get("position") or "").strip().casefold() != "тайный гость"
                and (user.get("is_super_admin") is True or operations_delegate(user)))


def _is_hr_position(position):
    return _position_name(position) in _HR_POSITIONS


def _is_hr_or_super(user):
    return bool(user and (
        user.get("is_super_admin") or (user.get("is_admin") and _is_hr_position(user.get("position")))
    ))


def _is_tu(user):
    if not user:
        return False
    if _is_hr_or_super(user):
        return False
    return "территориальный" in (user.get("position") or "").lower()


