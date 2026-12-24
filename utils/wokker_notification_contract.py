"""Internal contracts for future Wokker notifications; does not start a worker."""
from dataclasses import dataclass
from enum import Enum
from collections.abc import Mapping
import hashlib
import os
import re


ANDROID_PILOT_UID = "WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID"


AUDIENCE = "WOKKER_NOTIFICATION_AUDIENCE"
IOS_PILOT = "WOKKER_IOS_NEWS_PILOT_LOGIN"
STAFF_TRANSACTION = "SET LOCAL wokker_work.staff = 'on'"


def staff_audience(env):
    """Explicit release mode. A missing pilot selector never enables a wider audience."""
    return (env.get(AUDIENCE) == "staff" and env.get("WOKKER_NOTIFICATION_UNIFIED") == "1"
            and not any(k in env for k in (ANDROID_PILOT_UID, IOS_PILOT, "WOKKER_WORK_PUSH_LOGINS"))
            and env.get("WOKKER_WORK_PUSH_ENABLED") != "1")


V7_POINT_CAPABILITY = "personal_schedule_point_v7"
V7_POINT_TRANSACTION = "SET LOCAL wokker_work.v7_points = 'on'"


def v7_point_enabled(env):
    raw = env.get("WOKKER_NOTIFICATION_V7_ANDROID_VERSION", "")
    return (staff_audience(env) and env.get("WOKKER_NOTIFICATION_V7_POINT_PROJECTION") == "1"
            and env.get("WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED") == "1"
            and isinstance(raw, str) and bool(re.fullmatch(r"[1-9][0-9]{0,9}",raw))
            and 18 < int(raw) <= 2100000000)


def v7_point_transaction(env):
    if not v7_point_enabled(env):
        raise ValueError("V7 point mode unavailable")
    # Integer input is pinned and validated above; no user-controlled SQL.
    return V7_POINT_TRANSACTION + "; SET LOCAL wokker_work.v7_version = '" + env["WOKKER_NOTIFICATION_V7_ANDROID_VERSION"] + "'"


def v7_android_registration(env, version, capability):
    raw = env.get("WOKKER_NOTIFICATION_V7_ANDROID_VERSION", "")
    return (v7_point_enabled(env) and capability == V7_POINT_CAPABILITY
            and isinstance(raw, str) and bool(re.fullmatch(r"[1-9][0-9]{0,9}", raw))
            and type(version) is int and 18 < version <= 2100000000 and str(version) == raw)


def valid_target(unified, pilot_uid, staff):
    if staff is True:
        return unified is True and pilot_uid is None
    if staff is not False:
        return False
    if unified:
        return type(pilot_uid) is int and 0 < pilot_uid < 2**63
    return pilot_uid is None


def android_pilot_uid(env):
    """One exact database ID. No whitespace, lists, signs, Unicode digits or fallback."""
    raw = env.get(ANDROID_PILOT_UID)
    if not isinstance(raw, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", raw):
        return None
    uid = int(raw)
    return uid if uid <= 2**63 - 1 else None


def android_mode_valid(env):
    if AUDIENCE in env:
        return staff_audience(env)
    if env.get("WOKKER_NOTIFICATION_UNIFIED") == "1":
        return android_pilot_uid(env) is not None
    # A configured pilot must never fall back to the legacy broad sender.
    return env.get("WOKKER_NOTIFICATION_UNIFIED") in (None, "0") and ANDROID_PILOT_UID not in env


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
    restaurant_key: str | None = None

    def __post_init__(self):
        if not isinstance(self.kind, Kind) or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,120}", self.occurrence):
            raise ValueError("Invalid event identity")
        if self.restaurant_key is not None and (not isinstance(self.restaurant_key, str) or not 1 <= len(self.restaurant_key) <= 200 or "\x00" in self.restaurant_key):
            raise ValueError("Invalid restaurant identity")
        if self.kind in (Kind.SCHEDULE_PUBLISHED, Kind.ORDER_SUBMITTED) and self.restaurant_key is None:
            raise ValueError("Restaurant approval required")
        if self.kind in (Kind.ANDROID_RELEASE, Kind.MEDBOOK_EXPIRED) and self.restaurant_key is not None:
            raise ValueError("Unexpected restaurant routing")


@dataclass(frozen=True)
class LiveAccess:
    active_staff: bool = False
    role: str = ""
    primary_restaurant: str | None = None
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
        if live.primary_restaurant != event.restaurant_key:
            return False
        return (live.assigned_shift_manager if live.role == "manager"
                else live.role in ("employee", "other") and live.can_read_personal_schedule)
    if event.kind == Kind.ORDER_SUBMITTED:
        return live.role == "territory_manager" and live.manages_source_order_restaurant
    if event.kind == Kind.NEWS_PUBLISHED:
        return live.can_read_current_news and (
            event.restaurant_key is None or live.primary_restaurant == event.restaurant_key
        )
    if event.kind == Kind.MEDBOOK_EXPIRED:
        return live.role == "hr" and live.can_read_medbooks
    return False


_EVENT_FLAGS = {
    Kind.ANDROID_RELEASE: "WOKKER_NOTIFICATION_OUTBOX_RELEASE",
    Kind.SCHEDULE_PUBLISHED: "WOKKER_NOTIFICATION_OUTBOX_SCHEDULE",
    Kind.ORDER_SUBMITTED: "WOKKER_NOTIFICATION_OUTBOX_ORDERS",
    Kind.NEWS_PUBLISHED: "WOKKER_NOTIFICATION_OUTBOX_NEWS",
    Kind.MEDBOOK_EXPIRED: "WOKKER_NOTIFICATION_OUTBOX_MEDBOOKS",
}


SCHEDULE_ENQUEUE_FLAG = "WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE"


def cancellations_enabled(env):
    return (env.get("WOKKER_NOTIFICATION_UNIFIED") == "1"
            and env.get(SCHEDULE_ENQUEUE_FLAG) == "1"
            and env.get("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE") != "1"
            and env.get("WOKKER_NOTIFICATION_SCHEDULE_CANCELLATIONS") == "1")


def event_enabled(kind):
    if kind == Kind.SCHEDULE_PUBLISHED and os.getenv(SCHEDULE_ENQUEUE_FLAG) == "1":
        return True
    return kind in _EVENT_FLAGS and os.getenv(_EVENT_FLAGS[kind]) == "1"


def restaurant_ref(key):
    """Stable non-channel key; never send this to the transport."""
    if not isinstance(key, str) or not key or len(key) > 200 or "\\x00" in key:
        raise ValueError("Invalid restaurant identity")
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def enqueue_if_enabled(cur, event):
    if event_enabled(event.kind):
        return enqueue(cur, event)
    return None


async def enqueue_async_if_enabled(conn, event):
    if not event_enabled(event.kind):
        return None
    if staff_audience(os.environ) and event.kind in (Kind.SCHEDULE_PUBLISHED, Kind.NEWS_PUBLISHED):
        await conn.execute(STAFF_TRANSACTION)
    if event.kind == Kind.SCHEDULE_PUBLISHED and v7_point_enabled(os.environ):
        await conn.execute(v7_point_transaction(os.environ))
    if event.kind == Kind.SCHEDULE_PUBLISHED and cancellations_enabled(os.environ):
        await conn.execute("SET LOCAL wokker_work.capture_cancellation = 'on'")
    return await conn.fetchval(
        """INSERT INTO wokker_notification_outbox (kind, occurrence, restaurant_key)
           VALUES ($1, $2, $3)
           ON CONFLICT (kind, occurrence) DO NOTHING RETURNING id""",
        event.kind.value, event.occurrence, event.restaurant_key,
    )


def enqueue(cur, event: Event):
    """Call in the already-open transaction that commits the domain event."""
    if staff_audience(os.environ) and event.kind in (Kind.SCHEDULE_PUBLISHED, Kind.NEWS_PUBLISHED):
        cur.execute(STAFF_TRANSACTION)
    if event.kind == Kind.SCHEDULE_PUBLISHED and v7_point_enabled(os.environ):
        cur.execute(v7_point_transaction(os.environ))
    if event.kind == Kind.SCHEDULE_PUBLISHED and cancellations_enabled(os.environ):
        cur.execute("SET LOCAL wokker_work.capture_cancellation = 'on'")
    cur.execute(
        """INSERT INTO wokker_notification_outbox (kind, occurrence, restaurant_key)
           VALUES (%s, %s, %s)
           ON CONFLICT (kind, occurrence) DO NOTHING RETURNING id""",
        (event.kind.value, event.occurrence, event.restaurant_key),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return row['id'] if isinstance(row, Mapping) else row[0]


def claim_recipient(cur, event_id: int, user_id: int):
    """One durable claim per event + account. No network sender wired."""
    cur.execute(
        """INSERT INTO wokker_notification_recipient_claims (outbox_id, user_id)
           VALUES (%s, %s)
           ON CONFLICT (outbox_id, user_id) DO NOTHING RETURNING outbox_id""",
        (event_id, user_id),
    )
    return cur.fetchone() is not None

def observe_medbook_expiry(cur, opaque_ref, expired, subject_user_id=None):
    """Record aggregate transition; an already expired initial baseline stays silent."""
    if not event_enabled(Kind.MEDBOOK_EXPIRED):
        return None
    if not isinstance(opaque_ref, str) or not re.fullmatch(r"[a-f0-9]{64}", opaque_ref) or type(expired) is not bool:
        raise ValueError("Invalid opaque medical episode")
    if subject_user_id is not None and (type(subject_user_id) is not int or not 0 < subject_user_id < 2**63):
        raise ValueError("Invalid internal medical subject")
    # The row is seeded before locking to serialize concurrent first observations.
    cur.execute(
        """INSERT INTO wokker_notification_medbook_state (opaque_ref, expired, subject_user_id)
           VALUES (%s, %s, %s) ON CONFLICT (opaque_ref) DO NOTHING""", (opaque_ref, expired, subject_user_id))
    cur.execute(
        """SELECT expired, generation FROM wokker_notification_medbook_state
           WHERE opaque_ref = %s FOR UPDATE""", (opaque_ref,))
    row = cur.fetchone()
    previous, generation = ((row["expired"], row["generation"]) if isinstance(row, Mapping) else row)
    if previous == expired:
        return None
    generation += int(expired)
    cur.execute(
        """UPDATE wokker_notification_medbook_state SET expired=%s, generation=%s
           WHERE opaque_ref=%s""", (expired, generation, opaque_ref))
    if not expired:
        return None
    return enqueue_if_enabled(cur, Event(Kind.MEDBOOK_EXPIRED, f"episode:{opaque_ref}:{generation}"))
