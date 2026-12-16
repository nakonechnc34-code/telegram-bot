"""Internal contracts for future Wokker notifications; does not start a worker."""
from dataclasses import dataclass
from enum import Enum
import re


class Kind(str, Enum):
    ANDROID_RELEASE = "android.release"
    SCHEDULE_PUBLISHED = "schedule.published"
    ORDER_SUBMITTED = "order.submitted"
    NEWS_PUBLISHED = "news.published"
    MEDBOOK_EXPIRED = "medbook.expired"


# Local app destinations only, never URL, credentials, personal data or identity.
DESTINATION = {
    Kind.ANDROID_RELEASE: "release_check",
    Kind.SCHEDULE_PUBLISHED: "personal_schedule",
    Kind.ORDER_SUBMITTED: "orders",
    Kind.NEWS_PUBLISHED: "news",
    Kind.MEDBOOK_EXPIRED: "medbooks",
}


@dataclass(frozen=True)
class Event:
    kind: Kind
    occurrence: str
    restaurant_id: int | None = None

    def __post_init__(self):
        if not isinstance(self.kind, Kind) or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,120}", self.occurrence):
            raise ValueError("Invalid event identity")
        if self.restaurant_id is not None and (type(self.restaurant_id) is not int or self.restaurant_id <= 0):
            raise ValueError("Invalid restaurant identity")
        if self.kind in (Kind.SCHEDULE_PUBLISHED, Kind.ORDER_SUBMITTED) and self.restaurant_id is None:
            raise ValueError("Restaurant approval required")
        if self.kind in (Kind.ANDROID_RELEASE, Kind.MEDBOOK_EXPIRED) and self.restaurant_id is not None:
            raise ValueError("Unexpected restaurant routing")


@dataclass(frozen=True)
class LiveAccess:
    active_staff: bool = False
    role: str = ""
    primary_restaurant: int | None = None
    manages_source_order_restaurant: bool = False
    assigned_shift_manager: bool = False
    can_read_personal_schedule: bool = False
    can_read_current_news: bool = False
    can_read_medbooks: bool = False
    can_install_release: bool = False


def eligible(event: Event, live: LiveAccess) -> bool:
    """Only call with current server DB authorization for the exact event."""
    if not live.active_staff or live.role in ("", "guest", "secret_guest", "mystery_guest"):
        return False
    if event.kind == Kind.ANDROID_RELEASE:
        return live.can_install_release
    if event.kind == Kind.SCHEDULE_PUBLISHED:
        if live.primary_restaurant != event.restaurant_id:
            return False
        return (live.assigned_shift_manager if live.role == "manager"
                else live.role in ("employee", "other") and live.can_read_personal_schedule)
    if event.kind == Kind.ORDER_SUBMITTED:
        return live.role == "territory_manager" and live.manages_source_order_restaurant
    if event.kind == Kind.NEWS_PUBLISHED:
        return live.can_read_current_news and (
            event.restaurant_id is None or live.primary_restaurant == event.restaurant_id
        )
    if event.kind == Kind.MEDBOOK_EXPIRED:
        return live.role == "hr" and live.can_read_medbooks
    return False


def enqueue(cur, event: Event):
    """Call in the already-open transaction that commits the domain event."""
    cur.execute(
        """INSERT INTO wokker_notification_outbox (kind, occurrence, restaurant_id)
           VALUES (%s, %s, %s)
           ON CONFLICT (kind, occurrence) DO NOTHING RETURNING id""",
        (event.kind.value, event.occurrence, event.restaurant_id),
    )
    row = cur.fetchone()
    return row[0] if row is not None else None


def claim_recipient(cur, event_id: int, user_id: int):
    """One durable claim per event + account. No network sender wired."""
    cur.execute(
        """INSERT INTO wokker_notification_recipient_claims (outbox_id, user_id)
           VALUES (%s, %s)
           ON CONFLICT (outbox_id, user_id) DO NOTHING RETURNING outbox_id""",
        (event_id, user_id),
    )
    return cur.fetchone() is not None
