"""Non-routed design prototype. Inputs must come from the server and locked scope rows."""
from dataclasses import dataclass

SPECIALIST = "специалист по стандартам"
SECTIONS = frozenset({"list", "read", "edit_dates", "upload"})
OFFICES = frozenset({"office", "офис"})


@dataclass(frozen=True)
class Subject:
    user_id: int
    position: str
    active: bool
    administrator: bool = False


@dataclass(frozen=True)
class Assignment:
    restaurant_keys: frozenset[str]
    actions: frozenset[str]


@dataclass(frozen=True)
class StaffTarget:
    user_id: int
    position: str
    restaurant_key: str
    active: bool
    administrator: bool = False


def allowed_restaurants(actor, assignment, active_restaurants, action, *, feature_enabled=False):
    """No wildcard and no decision based on legacy Admin/Control rights."""
    if (feature_enabled is not True or not actor or actor.active is not True
            or actor.administrator is not False
            or " ".join(actor.position.casefold().split()) != SPECIALIST or not assignment
            or action not in SECTIONS or action not in assignment.actions
            or "list" not in assignment.actions
            or (action in {"edit_dates", "upload"} and "read" not in assignment.actions)):
        return frozenset()
    return frozenset(key for key in assignment.restaurant_keys & active_restaurants
                     if key.strip() and key.strip().casefold() not in OFFICES)


def permitted(actor, assignment, active_restaurants, action, target, *, feature_enabled=False):
    scope = allowed_restaurants(actor, assignment, active_restaurants, action,
                                feature_enabled=feature_enabled)
    if action == "list":
        # No unfiltered lists: callers build the predicate over this exact non-empty scope.
        return target is None and bool(scope)
    return bool(scope and target and target.user_id != actor.user_id
                and target.active is True and target.administrator is False
                and " ".join(target.position.casefold().split()) != "тайный гость"
                and target.restaurant_key in scope)
