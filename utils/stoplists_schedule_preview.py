"""Pure slot/mode decisions; no scheduler, claims, transport or external IO."""
from dataclasses import dataclass
from datetime import datetime,time
from uuid import UUID
from zoneinfo import ZoneInfo
from routes.stoplists_draft import validate_plan

MOSCOW=ZoneInfo("Europe/Moscow")


@dataclass(frozen=True)
class PlannedSlot:
    route_id: str
    local_date: str
    planned_time: str

    @property
    def key(self):
        # One daily slot per route. Config revision/time edits must not repeat
        # a summary already claimed for the same Moscow calendar date.
        return (self.route_id,self.local_date)


def _route(value):
    if type(value) is not str or len(value)!=36:
        raise ValueError("invalid_route")
    ident=UUID(value)
    if not ident.int or str(ident)!=value:
        raise ValueError("invalid_route")
    return value


def planned_summary_slot(route_id,plan,points,now,claimed_slots=()):
    """Return one due slot for current Moscow day, or None.

    Caller must independently authorize activation and atomically claim the key.
    Same-day catch-up is possible; no previous-day or automatic send here.
    """
    validate_plan(plan,points)
    route_id=_route(route_id)
    if not isinstance(now,datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("invalid_time")
    local=now.astimezone(MOSCOW)
    if not plan["report"] or local.isoweekday() not in plan["days"]:
        return None
    target=time.fromisoformat(plan["time"])
    if local.time()<target:
        return None
    slot=PlannedSlot(route_id,local.date().isoformat(),plan["time"])
    return None if slot.key in claimed_slots else slot


def immediate_preview_allowed(plan,points,restaurant_key):
    """Report checkbox does not affect the independent immediate plan mode."""
    validate_plan(plan,points)
    return plan["monitor"] and restaurant_key in plan["restaurants"]
