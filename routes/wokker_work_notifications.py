"""Protected worker-side work notification policy. No scheduled consumer."""
from dataclasses import dataclass, field
from datetime import date
import os
import re

from psycopg2.extras import RealDictCursor

from db import get_conn
from routes.mobile_week import read_confirmed_cancellation, read_published_day_notice, read_v7_notice_projection
from routes.portal_access import role_for
from routes.mobile_medbooks import capability as medbook_capability
from utils.auth_helpers import _sync_user_has_perm
from routes.portal_session import _staff_account
from routes.wokker_native_home import _RESTAURANT_ACTIVE, home_access
from routes.wokker_native_orders import queue_reader
from utils.portal_policy import Role
from utils import wokker_notification_authorization as work_acl
from utils.schedule_access import publication_start
from utils.wokker_notification_news_runtime import _POSITION_LOCK, position_policy_enabled
from utils.wokker_notification_contract import (
    DESTINATION, Event, Kind, LiveAccess, claim_recipient, eligible, event_enabled, restaurant_ref,
    STAFF_TRANSACTION, v7_point_transaction, V7_POINT_CAPABILITY, v7_point_enabled,
    android_mode_valid, android_pilot_uid, cancellations_enabled, staff_audience,
)

WORK_HINT = "work_event"
_PILOT = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{2,31}")
_SCHEDULE = re.compile(r"pub:([0-9a-f]{64}):([0-9]{4}-[0-9]{2}-[0-9]{2}):([1-9][0-9]{0,9})")
_ORDER = re.compile(r"order:([1-9][0-9]{0,18}):([a-f0-9]{64})")
_NEWS = re.compile(r"news:([1-9][0-9]{0,18})")
_MEDBOOK = re.compile(r"episode:([a-f0-9]{64}):([1-9][0-9]{0,9})")
_ACTIONABLE = {Kind.SCHEDULE_PUBLISHED, Kind.ORDER_SUBMITTED, Kind.NEWS_PUBLISHED, Kind.MEDBOOK_EXPIRED}
_MAX_BIGINT = 9223372036854775807


def enabled():
    # The legacy reader trusts a recipient claim without a current delivery.
    return (android_mode_valid(os.environ) and os.getenv("WOKKER_NOTIFICATION_UNIFIED") != "1"
            and os.getenv("WOKKER_WORK_PUSH_ENABLED") == "1" and bool(pilots()))


def pilots():
    return {value for raw in os.getenv("WOKKER_WORK_PUSH_LOGINS", "").split(",")
            if _PILOT.fullmatch(value := raw.strip())}


def can_subscribe(account):
    return bool(_staff_account(account) and account.get("login") in pilots())


def staff_delivery_enabled():
    return os.getenv("WOKKER_WORK_PUSH_STAFF_DELIVERY") == "1"


def staff_delivery_access(account):
    return bool(_staff_account(account) and (account.get("login") or "").strip()
                and work_acl.native_staff_access(account))


def _load_scope(cur, event, account, *, audience_check=can_subscribe):
    """Re-read only information necessary for authorization of this exact source."""
    if not event_enabled(event.kind) or event.kind not in _ACTIONABLE or not audience_check(account):
        return None
    position = " ".join((account.get("position") or "").casefold().split())
    if position == "аудитор":
        return None
    role = role_for(position, account.get("is_super_admin") is True)
    who, primary, point = account["user_id"], account.get("restaurant_key"), event.restaurant_key
    state = LiveAccess(active_staff=True, role=role.value, primary_restaurant=primary)
    if event.kind in work_acl.KINDS:
        home_key = "news" if event.kind == Kind.NEWS_PUBLISHED else "directory"
        return work_acl.load_scope(cur,event,account,staff_access=lambda row: home_access(row).get(home_key))
    if event.kind == Kind.MEDBOOK_EXPIRED:
        ident = _MEDBOOK.fullmatch(event.occurrence)
        if (not ident or int(ident[2]) >= 2**31 or role is not Role.HR or
                medbook_capability(account) != "network_read" or not _sync_user_has_perm(account,"medbook_edit")):
            return None
        cur.execute("""SELECT u.position,u.medbook,u.citizenship_id
                         FROM wokker_notification_medbook_state m JOIN users u ON u.user_id=m.subject_user_id
                         WHERE m.opaque_ref=%s AND m.generation=%s AND m.expired
                           AND u.login IS NOT NULL AND NOT COALESCE(u.is_fired,FALSE)
                           AND NOT COALESCE(u.is_admin,FALSE) AND NOT COALESCE(u.is_super_admin,FALSE)""",
                    (ident[1],int(ident[2])))
        subject = cur.fetchone()
        if not subject or role_for(subject["position"]) is Role.GUEST:
            return None
        from routes.medbooks import _read_medbook_refs, medbook_issue_reasons
        doctors, tests, vaccines = _read_medbook_refs(cur)
        still_expired = "expired" in medbook_issue_reasons(
            subject["medbook"] or {},doctors,tests,vaccines,subject["citizenship_id"])
        return LiveAccess(active_staff=True,role=role.value,can_read_medbooks=still_expired)
    return None


def authorize(cur, event, account):
    scope = _load_scope(cur, event, account)
    return scope is not None and eligible(event, scope)


def authorized_staff_device_draft(cur, event, user_id, session_key):
    """Unwired production-format candidate; exact session, existing domain ACLs.
    
    No recipient enumeration, mutation, credential selection or live flag changes.
    Caller may use this in a short authorization transaction only after review.
    """
    cur.execute("""SELECT u.* FROM users u
                   JOIN web_sessions s ON s.user_id=u.user_id
                   JOIN wokker_native_push_devices d ON d.session_key=s.token
                   WHERE u.user_id=%s AND d.session_key=%s
                     AND d.work_consent AND d.expires_at>now()
                   FOR SHARE OF d,s,u""", (user_id, session_key))
    account=cur.fetchone()
    if not _staff_account(account):
        return False

    def company_staff(row):
        return bool(_staff_account(row) and isinstance(row.get("login"),str) and row["login"].strip())

    scope=_load_scope(cur,event,account,audience_check=company_staff)
    return scope is not None and eligible(event,scope)


def _event(row):
    try:
        return Event(Kind(row["kind"]), row["occurrence"], row["restaurant_key"])
    except (ValueError, TypeError, KeyError):
        return None


def read_latest(session_key, uid, event_id=None, *, details=False, expected_token=None):
    """Only a currently eligible, claimed work event for this registered session."""
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT u.* FROM wokker_native_push_devices d
                       JOIN web_sessions s ON s.token=d.session_key
                       JOIN users u ON u.user_id=s.user_id
                       WHERE d.session_key=%s AND u.user_id=%s AND d.work_consent AND d.expires_at>now()
                         AND (%s::text IS NULL OR d.provider_token=%s)
                       FOR SHARE OF d,s,u""",
                    (session_key, uid, expected_token, expected_token))
        account = cur.fetchone()
        if not enabled() or not can_subscribe(account):
            return None
        cur.execute("""SELECT o.id,o.kind,o.occurrence,o.restaurant_key
                         FROM wokker_notification_recipient_claims c
                         JOIN wokker_notification_outbox o ON o.id=c.outbox_id
                         WHERE c.user_id=%s AND c.claimed_at>now()-interval '2 days'
                           AND (%s::bigint IS NULL OR o.id=%s::bigint)
                         ORDER BY c.claimed_at DESC,o.id DESC LIMIT 20""", (uid,event_id,event_id))
        for row in cur.fetchall():
            event = _event(row)
            if event and authorize(cur, event, account):
                if not details:
                    return DESTINATION[event.kind]
                if details == 'identity':
                    return {'notice': str(row['id'])}
                return _projection(cur,event,uid,str(row['id']))
    return None


def read_current(session_key, uid, notice_id=None):
    return read_latest(session_key, uid, notice_id, details=True if notice_id is not None else "identity")


def read_staff_delivery(session_key, uid, notice_id=None, capability=None):
    """Read an actual in-flight/accepted delivery, with no pilot fallback."""
    if not staff_delivery_enabled():
        return None
    from config import SESSION_TTL_DAYS

    unified = os.getenv('WOKKER_NOTIFICATION_UNIFIED') == '1'
    staff = staff_audience(os.environ)
    if not android_mode_valid(os.environ) or (unified and not staff and uid != android_pilot_uid(os.environ)):
        return None
    scoped_news = position_policy_enabled()
    cancellations = unified and cancellations_enabled(os.environ)
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        if staff:
            cur.execute(STAFF_TRANSACTION)
            if v7_point_enabled(os.environ):
                cur.execute(v7_point_transaction(os.environ))
        if cancellations:
            cur.execute("SET LOCAL wokker_work.allow_cancellation = 'on'")
        if scoped_news or unified:
            # Separate statement takes policy lock before any account lock and snapshot of rights.
            cur.execute("SELECT pg_catalog.pg_advisory_xact_lock_shared(%s,%s)", _POSITION_LOCK)
        cur.execute("""SELECT u.* FROM web_sessions s
                       JOIN users u ON u.user_id=s.user_id
                       JOIN wokker_native_push_devices d ON d.session_key=s.token
                       WHERE s.token=%s AND u.user_id=%s AND d.work_consent
                         AND d.installed>=12 AND d.expires_at>clock_timestamp()
                         AND s.last_used_at>clock_timestamp()-%s::integer*interval '1 day'
                       FOR SHARE OF d,s,u""", (session_key,uid,SESSION_TTL_DAYS))
        account = cur.fetchone()
        if not staff_delivery_enabled() or not staff_delivery_access(account):
            return None
        cur.execute("""SELECT o.id,o.kind,o.occurrence,o.restaurant_key,o.created_at
                       FROM wokker_notification_deliveries d
                       JOIN wokker_notification_outbox o ON o.id=d.outbox_id
                       WHERE d.user_id=%s AND d.expires_at>clock_timestamp()
                         AND (d.state='accepted' OR
                              (d.state='sending' AND d.lease_until>clock_timestamp()))
                         AND o.kind IN ('news.published','order.submitted','schedule.published')
                         AND (%s::bigint IS NULL OR o.id=%s::bigint)
                       ORDER BY o.id DESC LIMIT 20""", (uid,notice_id,notice_id))
        for row in cur.fetchall():
            event = _event(row)
            if not event or event.kind not in work_acl.KINDS:
                continue
            if staff and event.kind not in (Kind.NEWS_PUBLISHED, Kind.SCHEDULE_PUBLISHED):
                continue
            if (event.kind == Kind.SCHEDULE_PUBLISHED and event_enabled(event.kind) and staff and v7_point_enabled(os.environ)
                    and (notice_id is None or capability == V7_POINT_CAPABILITY)):
                cur.execute("SELECT * FROM wokker_work.v7_android_open(%s,%s,%s)",
                            (row["id"],uid,session_key))
                point = cur.fetchone()
                if point:
                    projection = read_v7_notice_projection(cur,account,session_key,point["work_date"],
                        point["restaurant_key"],point["revision"],capability=V7_POINT_CAPABILITY,
                        cancelled_from=point["cancelled_from"])
                    if not staff_delivery_enabled() or not v7_point_enabled(os.environ):
                        return None
                    if projection:
                        return {"notice":str(row["id"]), **(projection if notice_id is not None else {})}
                    continue
            if unified and event.kind in (Kind.NEWS_PUBLISHED, Kind.SCHEDULE_PUBLISHED):
                if event.kind == Kind.NEWS_PUBLISHED and not scoped_news:
                    continue
                cur.execute("SELECT wokker_work.android_open(%s,%s,%s) AS allowed",
                            (row["id"], uid, session_key))
                match = cur.fetchone()
                if not match or match["allowed"] is not True:
                    continue
            if scoped_news and event.kind == Kind.NEWS_PUBLISHED:
                cur.execute("SELECT wokker_push_policy.news_position_allowed(%s,%s) AS allowed",
                            (account.get("position"),row["created_at"]))
                policy = cur.fetchone()
                if not policy or policy["allowed"] is not True:
                    continue
            if event.kind == Kind.SCHEDULE_PUBLISHED:
                # An empty day is only visible for a verified unified delivery.
                match = _SCHEDULE.fullmatch(event.occurrence)
                point = account.get("restaurant_key")
                if (not event_enabled(event.kind) or not match or point != event.restaurant_key
                        or match[1] != restaurant_ref(point) or int(match[3]) >= 2**31
                        or not home_access(account).get("directory")):
                    continue
                try:
                    day = date.fromisoformat(match[2])
                except ValueError:
                    continue
                shifts = read_published_day_notice(cur, account, session_key, day, int(match[3]))
                if not staff_delivery_enabled():
                    return None
                if not shifts:
                    if not cancellations or not read_confirmed_cancellation(
                            cur, account, session_key, day, int(match[3])):
                        continue
                    shifts = []
                notice = {"notice": str(row["id"])}
                if notice_id is not None:
                    notice.update(target=DESTINATION[event.kind], day=day.isoformat(), shifts=shifts)
                return notice
            scope = _load_scope(cur, event, account, audience_check=staff_delivery_access)
            if not staff_delivery_enabled():
                return None
            if scope is not None and eligible(event,scope):
                if notice_id is None:
                    return {"notice": str(row["id"])}
                return _projection(cur,event,uid,str(row["id"]))
    return None


def _projection(cur, event, uid, handle):
    target = DESTINATION[event.kind]
    result = {"target": target, "notice": handle}
    if event.kind == Kind.SCHEDULE_PUBLISHED:
        matched = _SCHEDULE.fullmatch(event.occurrence)
        cur.execute("""SELECT e.s->'start' AS start, e.s->'end' AS end
                         FROM schedule_day_publications p
                         CROSS JOIN LATERAL jsonb_array_elements(p.shifts) AS e(s)
                         WHERE p.restaurant_key=%s AND p.work_date=%s AND p.revision=%s
                           AND e.s->'employee_id'=to_jsonb(%s::bigint)
                         ORDER BY e.s->'start' LIMIT 16""",
                    (event.restaurant_key,date.fromisoformat(matched[2]),int(matched[3]),uid))
        result["day"] = matched[2]
        result["shifts"] = [[row["start"],row["end"]] for row in cur.fetchall()
            if type(row["start"]) is int and type(row["end"]) is int and 0 <= row["start"] < row["end"] <= 2880]
    elif event.kind == Kind.NEWS_PUBLISHED:
        m = _NEWS.fullmatch(event.occurrence)
        cur.execute("""SELECT left(n.title,240) AS title FROM news n
                       WHERE n.id=%s AND n.status='published'
                         AND NULLIF(n.restaurant_key,'') IS NOT DISTINCT FROM %s""",
                    (int(m[1]),event.restaurant_key))
        row=cur.fetchone()
        if row:
            result["title"]=row["title"] or ""
    return result


@dataclass(frozen=True)
class DeliveryCursor:
    """Private, in-memory sweep cursor. Never log or expose it."""
    outbox_id: int
    token_digest: str = field(repr=False)

    def __post_init__(self):
        if (type(self.outbox_id) is not int or not 1 <= self.outbox_id <= _MAX_BIGINT
                or not isinstance(self.token_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", self.token_digest)):
            raise ValueError("Invalid delivery cursor")


def claim_delivery_page(after=None, *, limit=10, scan_limit=80, stage_durable=False, connection=None):
    """Bound and advance candidate reads even when a page has zero authorized recipients.

    Existing explicit pilot opt-in only. Do not schedule until a durable send/retry
    lifecycle exists; this still reserves only one claim per event/account.
    """
    if type(stage_durable) is not bool:
        raise ValueError("Invalid delivery staging mode")
    if (after is not None and not isinstance(after, DeliveryCursor)) or (
        type(limit) is not int or type(scan_limit) is not int or not 1 <= limit <= 20 or not limit <= scan_limit <= 100
    ):
        raise ValueError("Invalid delivery page")
    kinds = sorted(kind.value for kind in _ACTIONABLE if event_enabled(kind))
    if not enabled() or not kinds:
        return [], None
    claims = []
    position = after
    with (connection or get_conn)() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT o.id,o.kind,o.occurrence,o.restaurant_key,d.session_key,u.user_id,d.token_digest
                         FROM wokker_notification_outbox o CROSS JOIN wokker_native_push_devices d
                         JOIN web_sessions s ON s.token=d.session_key
                         JOIN users u ON u.user_id=s.user_id
                         WHERE o.created_at>now()-interval '2 days' AND d.work_consent AND d.expires_at>now()
                           AND o.kind=ANY(%s) AND u.login=ANY(%s) AND COALESCE(u.is_fired,FALSE)=FALSE
                           AND (o.id,d.token_digest) > (%s::bigint,%s::char(64))
                           AND NOT EXISTS (SELECT 1 FROM wokker_notification_recipient_claims c
                                            WHERE c.outbox_id=o.id AND c.user_id=u.user_id)
                         ORDER BY o.id,d.token_digest LIMIT %s""",
                    (kinds, sorted(pilots()), after.outbox_id if after else 0,
                     after.token_digest if after else "", scan_limit + 1))
        rows = cur.fetchall()
        scanned = 0
        for row in rows[:scan_limit]:
            scanned += 1
            position = DeliveryCursor(row["id"], row["token_digest"].strip())
            event = _event(row)
            if not event:
                continue
            cur.execute("""SELECT u.*,CASE WHEN %s THEN NULL ELSE d.provider_token END AS provider_token
                            FROM users u JOIN web_sessions s ON s.user_id=u.user_id
                            JOIN wokker_native_push_devices d ON d.session_key=s.token
                            WHERE d.session_key=%s AND u.user_id=%s AND d.work_consent AND d.expires_at>now()
                              AND d.token_digest=%s
                            FOR SHARE OF d,s,u""", (stage_durable, row["session_key"], row["user_id"], row["token_digest"]))
            account = cur.fetchone()
            if account and authorize(cur,event,account) and claim_recipient(cur,row["id"],row["user_id"]):
                if stage_durable:
                    from utils import wokker_notification_delivery as durable
                    if not durable.stage(cur,row["id"],row["user_id"]):
                        raise RuntimeError("delivery_staging_did_not_commit")
                    # No session key or provider token returned to the dry-run runner.
                    claims.append((row["id"],row["user_id"]))
                else:
                    claims.append((row["session_key"],row["user_id"],row["id"],account["provider_token"]))
                if len(claims) == limit:
                    break
    return claims, position if scanned < len(rows) else None


def extract_fixture_batch(limit=10):
    """Temporary wrapper for explicit test callers; never a production worker."""
    claims, _ = claim_delivery_page(limit=limit)
    return claims


def dispatch_fixture(send, *, batch=extract_fixture_batch, lookup=None):
    """Only called by an explicit fixture; no scheduled sender."""
    if not enabled():
        return 0
    count = 0
    for session_key, uid, event_id, token in batch():
        target = (read_latest(session_key, uid, event_id, expected_token=token) if lookup is None
                  else lookup(session_key, uid, event_id))
        if target is not None:
            send(token, {"kind": WORK_HINT})
            count += 1
    return count
