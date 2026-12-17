"""Draft DB-only send state machine: no dispatcher, networking, credentials, or startup hooks."""
from dataclasses import dataclass
from enum import Enum


class ProviderOutcome(str, Enum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPLICIT_RETRYABLE_REJECTION = "explicit_retryable_rejection"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True, repr=False)
class Lease:
    outbox_id: int
    user_id: int
    generation: int


def _limit(limit):
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("Invalid notification batch limit")


def stage(cur, outbox_id, user_id):
    """Call in the same internal transaction as authorized recipient claim creation."""
    cur.execute("""INSERT INTO wokker_notification_deliveries(outbox_id,user_id,expires_at)
                   SELECT c.outbox_id,c.user_id,o.created_at+interval '2 days'
                   FROM wokker_notification_recipient_claims c
                   JOIN wokker_notification_outbox o ON o.id=c.outbox_id
                   WHERE c.outbox_id=%s AND c.user_id=%s AND o.created_at>now()-interval '2 days'
                   ON CONFLICT(outbox_id,user_id) DO NOTHING RETURNING 1""", (outbox_id,user_id))
    return cur.fetchone() is not None


def acquire(cur, limit=10, *, event_id=None):
    """Acquire only ready work. Commit and release the cursor before caller work."""
    _limit(limit)
    cur.execute("""WITH candidates AS (
                       SELECT outbox_id,user_id FROM wokker_notification_deliveries
                       WHERE state='ready' AND eligible_at<=now() AND expires_at>now()+interval '12 seconds'
                         AND attempts<3 AND (%s::bigint IS NULL OR outbox_id=%s)
                       ORDER BY eligible_at,outbox_id,user_id LIMIT %s FOR UPDATE SKIP LOCKED
                   )
                   UPDATE wokker_notification_deliveries d
                   SET state='leased',generation=d.generation+1,
                       lease_until=least(now()+interval '30 seconds',d.expires_at)
                   FROM candidates c WHERE (d.outbox_id,d.user_id)=(c.outbox_id,c.user_id)
                   RETURNING d.outbox_id,d.user_id,d.generation""", (event_id,event_id,limit,))
    return [Lease(*row) for row in cur.fetchall()]


def recover_expired(cur, limit=10, *, event_id=None):
    """Reclaim only before network boundary; expired sending remains terminal uncertain."""
    _limit(limit)
    cur.execute("""WITH candidates AS (
                       SELECT outbox_id,user_id FROM wokker_notification_deliveries
                       WHERE ((state='ready' AND expires_at<=now())
                          OR (state IN ('leased','sending') AND lease_until<=now()))
                         AND (%s::bigint IS NULL OR outbox_id=%s)
                       ORDER BY coalesce(lease_until,expires_at),outbox_id,user_id
                       LIMIT %s FOR UPDATE SKIP LOCKED
                   )
                   UPDATE wokker_notification_deliveries d
                   SET state=CASE WHEN d.state='sending' THEN 'uncertain'
                                  WHEN d.expires_at<=now() THEN 'suppressed'
                                  ELSE 'ready' END, lease_until=NULL
                   FROM candidates c WHERE (d.outbox_id,d.user_id)=(c.outbox_id,c.user_id)""", (event_id,event_id,limit,))
    return cur.rowcount


def authorize_send(cur, lease, *, live_authorized):
    """Commit this transaction before network I/O; no I/O if the update returns false.

    Caller must compute live_authorized in this same short transaction by
    rechecking event, role and consent for the exact currently registered token.
    A later concurrent revocation is still possible; push payload stays generic
    and in-app opening must reauthorize. No token is stored in this state table.
    """
    if type(live_authorized) is not bool:
        raise ValueError("Authorization must be explicit")
    if not live_authorized:
        cur.execute("""UPDATE wokker_notification_deliveries
                       SET state='suppressed',lease_until=NULL
                       WHERE (outbox_id,user_id,generation)=(%s,%s,%s)
                         AND state='leased' AND lease_until>now()""",
                    (lease.outbox_id,lease.user_id,lease.generation))
        return False
    cur.execute("""UPDATE wokker_notification_deliveries
                   SET state='sending',attempts=attempts+1,
                       lease_until=least(now()+interval '30 seconds',expires_at)
                   WHERE (outbox_id,user_id,generation)=(%s,%s,%s)
                     AND state='leased' AND lease_until>now() AND attempts<3
                     AND expires_at>now()+interval '12 seconds' RETURNING 1""",
                (lease.outbox_id,lease.user_id,lease.generation))
    return cur.fetchone() is not None


def finish(cur, lease, outcome, *, retry_after_seconds=60):
    """Record result in a new transaction; stale fences cannot schedule another send."""
    if not isinstance(outcome, ProviderOutcome):
        raise ValueError("Invalid typed provider outcome")
    if outcome is ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION:
        if type(retry_after_seconds) is not int or not 60 <= retry_after_seconds <= 86400:
            raise ValueError("Invalid retry delay")
        cur.execute("""UPDATE wokker_notification_deliveries
                       SET state=CASE WHEN attempts<3 AND now()+make_interval(secs=>greatest(%s,60*(1 << (attempts-1))))+interval '12 seconds'<expires_at
                                      THEN 'ready' ELSE 'rejected' END,
                           eligible_at=CASE WHEN attempts<3 AND now()+make_interval(secs=>greatest(%s,60*(1 << (attempts-1))))+interval '12 seconds'<expires_at
                                            THEN now()+make_interval(secs=>greatest(%s,60*(1 << (attempts-1)))) ELSE eligible_at END,
                           lease_until=NULL
                       WHERE (outbox_id,user_id,generation)=(%s,%s,%s)
                         AND state='sending' AND lease_until>now() RETURNING state""",
                    (retry_after_seconds,retry_after_seconds,retry_after_seconds,
                     lease.outbox_id,lease.user_id,lease.generation))
    else:
        cur.execute("""UPDATE wokker_notification_deliveries SET state=%s,lease_until=NULL
                       WHERE (outbox_id,user_id,generation)=(%s,%s,%s)
                         AND state='sending' AND lease_until>now() RETURNING state""",
                    (outcome.value,lease.outbox_id,lease.user_id,lease.generation))
    result=cur.fetchone()
    return result[0] if result else None


def classify_provider_reply(status=None, rpc_status=None, *, validated_accepted=False, validated_fcm_error=False):
    """Unknown/timeout/redirect/5xx are ambiguous, not retry candidates.

    Future transport must authenticate the endpoint and strictly parse a bounded
    structured FCM error before setting validated_fcm_error. HTTP status alone,
    even 429, proves nothing about the exact request. No raw response is kept.
    """
    if type(status) is not int or (rpc_status is not None and not isinstance(rpc_status,str)):
        return ProviderOutcome.UNCERTAIN
    if status == 200 and validated_accepted is True and validated_fcm_error is False:
        return ProviderOutcome.ACCEPTED
    if validated_fcm_error is True and validated_accepted is False:
        if status == 429 and rpc_status == "RESOURCE_EXHAUSTED":
            return ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION
        if (status,rpc_status) in {(400,"INVALID_ARGUMENT"), (401,"UNAUTHENTICATED"),
                                   (403,"PERMISSION_DENIED"), (404,"NOT_FOUND")}:
            return ProviderOutcome.REJECTED
    return ProviderOutcome.UNCERTAIN
