"""DRAFT durable coordination primitive, deliberately unwired and disabled.

Call each function inside a short, committed transaction. No provider request,
app connection, runtime flag or scheduler integration exists in this module.
A deadline is a classification boundary, never proof that a thread stopped.
"""
from hashlib import sha256
from math import isfinite
from uuid import UUID

# Versioned non-secret binding for the first provable serial account policy.
# A missing or unfamiliar binding must not open another admission lane.
FAST_ALL_PACE_POLICY = sha256(
    b'wokker-sales-account-pace-v1:serial-1:exclusive:completion-10:'
    b'recovery-25-16:transient-3:backoff-90:hold-min-1800'
).hexdigest()


def _pacing(cur, scope, pace_policy):
    # The caller already holds the existing scope row lock via _tick.
    cur.execute('''SELECT pace_policy_sha,pace_next_start_after,pace_recovery,pace_transient
        FROM wokker_sales_iiko_read_scope WHERE scope=%s''', (str(scope),))
    row = cur.fetchone()
    if row is None:
        return None
    stored, not_before, recovery, transient = row
    if stored is None and pace_policy is None:
        return (False, not_before, recovery, transient)
    if (type(pace_policy) is not str or pace_policy != FAST_ALL_PACE_POLICY
            or stored != FAST_ALL_PACE_POLICY):
        return None
    return (True, not_before, recovery, transient)


def _valid_outcome(outcome, retry_after):
    if outcome in ('success', 'transient', 'provider_error'):
        return retry_after is None
    if outcome != 'rate_limited':
        return False
    return (retry_after is None or (type(retry_after) is int and retry_after >= 0)
        or (type(retry_after) is float and retry_after >= 0 and isfinite(retry_after)))


def _store_paced_completion(cur, scope, tick, recovery, transient, outcome, retry_after):
    # Only called for an exact live permit after trusted complete response + join.
    # Next admission is paced from proven completion, not a reservation timestamp
    # that an actual transport invocation could have missed.
    gap = 10
    if outcome == 'rate_limited':
        # Use the existing shared account hold, not a second 429 gate. Avoid a
        # blocking lock and never swallow persistence errors as a local-only hold.
        cur.execute('SELECT 1 FROM wokker_iiko_account_hold WHERE scope=%s FOR UPDATE SKIP LOCKED',
                    (str(scope),))
        if cur.fetchone() is None:
            return False
        from utils import iiko_account_hold as account
        account.record(cur,scope,max(1800,retry_after or 0))
        recovery = transient = 0
    elif outcome == 'success':
        transient = 0
        if recovery < 2:
            gap = (25,16)[recovery]
            recovery += 1
    else:
        transient = transient + 1 if outcome == 'transient' else 0
        if recovery < 2 or transient >= 3:
            gap = 90
            recovery = transient = 0
    cur.execute('''UPDATE wokker_sales_iiko_read_scope
        SET pace_next_start_after=greatest(pace_next_start_after,%s::timestamptz+make_interval(secs=>%s)),
            pace_recovery=%s,pace_transient=%s
        WHERE scope=%s''', (tick,gap,recovery,transient,str(scope)))
    return True


def _valid(scope, permit_id, owner_instance):
    return all(type(value) is UUID for value in (scope, permit_id, owner_instance))


def _tick(cur, scope):
    # This one row serializes grants, completions and uncertainty transitions.
    # SKIP LOCKED makes admission/settlement fail closed rather than wait.
    cur.execute("""
        SELECT greatest(clock_timestamp(),observed_at)
        FROM wokker_sales_iiko_read_scope
        WHERE scope=%s FOR UPDATE SKIP LOCKED
    """, (str(scope),))
    row = cur.fetchone()
    if row is None:
        return None
    tick = row[0]
    cur.execute("UPDATE wokker_sales_iiko_read_scope SET observed_at=%s WHERE scope=%s",
                (tick,str(scope)))
    # An expired claim might still own an uncancellable thread. Never steal
    # or delete it on expiry; an uncertain permit denies every new claim.
    cur.execute("""
        UPDATE wokker_sales_iiko_read_permit SET state='uncertain'
        WHERE scope=%s AND state='active' AND deadline<=%s
    """, (str(scope),tick))
    return tick


def claim(cur, scope, permit_id, owner_instance, kind, *, enabled=False, pace_policy=None):
    """Return (status, deadline), only usable after the caller commits."""
    if enabled is not True:
        return "disabled",None
    if not _valid(scope,permit_id,owner_instance) or kind not in ("background","preview"):
        return "unavailable",None
    tick = _tick(cur,scope)
    if tick is None:
        return "unavailable",None
    pacing = _pacing(cur,scope,pace_policy)
    if pacing is None:
        return "unavailable",None
    paced, next_start, _, _ = pacing
    # A missing or concurrently updated account scope is not permission.
    # Existing rate pauses are checked against the real DB clock, not the
    # monotonic observation used for classification of our own leases.
    cur.execute("""
        SELECT not_before<=clock_timestamp()
        FROM wokker_iiko_account_hold WHERE scope=%s FOR SHARE SKIP LOCKED
    """, (str(scope),))
    account = cur.fetchone()
    if account is None:
        return "unavailable",None
    if account[0] is not True:
        return "paused",None
    cur.execute("""
        SELECT EXISTS(SELECT 1 FROM sales_iiko_schedule
            WHERE state='rate_limited' AND next_attempt>clock_timestamp())
    """)
    if cur.fetchone()[0]:
        return "paused",None
    cur.execute("""
        SELECT EXISTS(SELECT 1 FROM wokker_sales_iiko_read_permit
            WHERE scope=%s AND permit_id=%s),
            EXISTS(SELECT 1 FROM wokker_sales_iiko_read_permit
            WHERE scope=%s AND state='uncertain'),
            (SELECT COUNT(*) FROM wokker_sales_iiko_read_permit
              WHERE scope=%s AND kind='background' AND state='active'),
            EXISTS(SELECT 1 FROM wokker_sales_iiko_read_permit
            WHERE scope=%s AND kind='preview' AND state='active'),
            EXISTS(SELECT 1 FROM wokker_sales_iiko_read_permit
              WHERE scope=%s AND state IN ('active','uncertain')
              AND pace_policy_sha IS DISTINCT FROM %s)
    """, (str(scope),str(permit_id),str(scope),str(scope),str(scope),str(scope),pace_policy))
    used,uncertain,background,preview,mixed = cur.fetchone()
    if mixed:
        return "unavailable",None
    if used:
        return "consumed",None
    if uncertain:
        return "uncertain",None
    # Serial paced mode always excludes every in-flight operation; even a
    # lost uncertainty-persistence acknowledgement cannot open a second slot.
    cap = 1 if paced else 2
    if preview or (kind=="preview" and background) or (kind=="background" and background>=cap):
        return "busy",None
    if paced and next_start > tick:
        return "paused",None
    if kind=="preview":
        # Conservative transition check: a pre-existing, unguarded 'running'
        # row (even expired) is not evidence that the actual HTTP stopped.
        # It is an extra blocker, not a substitute for wiring all callers.
        cur.execute("SELECT EXISTS(SELECT 1 FROM sales_iiko_schedule WHERE state='running')")
        if cur.fetchone()[0]:
            return "busy",None
    cur.execute("""
        INSERT INTO wokker_sales_iiko_read_permit
            (scope,permit_id,owner_instance,kind,state,admitted_at,deadline,pace_policy_sha)
        VALUES (%s,%s,%s,%s,'active',%s,%s::timestamptz+interval '58 seconds',%s)
        RETURNING deadline
    """, (str(scope),str(permit_id),str(owner_instance),kind,tick,tick,pace_policy))
    return "granted",cur.fetchone()[0]


def mark_uncertain(cur, scope, permit_id, owner_instance):
    """A lost/ambiguous result must not release the durable exclusion."""
    if not _valid(scope,permit_id,owner_instance) or _tick(cur,scope) is None:
        return False
    cur.execute("""
        UPDATE wokker_sales_iiko_read_permit SET state='uncertain'
        WHERE scope=%s AND permit_id=%s AND owner_instance=%s
          AND state IN ('active','uncertain') RETURNING 1
    """, (str(scope),str(permit_id),str(owner_instance)))
    return cur.fetchone() is not None


def finish_proven(cur, scope, permit_id, owner_instance, *, proof, pace_policy=None,
                  paced_outcome=None, retry_after=None):
    """Trusted internal settlement only; no HTTP/operator endpoint is wired.

    'joined' means the actual provider execution has terminated, not merely
    an asyncio timeout, and requires complete provider outcome proof;
    'not_started' means the caller proved no invocation.
    'owner_retired' additionally requires independent proof that the exact
    owning process/transport are stopped AND no provider processing remains,
    plus separate operator
    approval. Never infer that proof from a lease deadline, restart request,
    HTTP timeout, connection loss, or an app health check.
    """
    if not _valid(scope,permit_id,owner_instance) or proof not in ("joined","not_started","owner_retired"):
        return False
    tick = _tick(cur,scope)
    if tick is None:
        return False
    pacing = _pacing(cur,scope,pace_policy)
    if pacing is None:
        return False
    paced, _, recovery, transient = pacing
    if not paced:
        if paced_outcome is not None or retry_after is not None:
            return False
    else:
        # A paced operation cannot use a late completion or the legacy
        # retirement path to release uncertainty. Exact independently verified
        # retirement/account recovery is a separate operator protocol, not wired.
        if proof == "owner_retired":
            return False
        cur.execute("""SELECT state FROM wokker_sales_iiko_read_permit
            WHERE scope=%s AND permit_id=%s AND owner_instance=%s
            AND state IN ('active','uncertain') AND pace_policy_sha=%s""",
            (str(scope),str(permit_id),str(owner_instance),pace_policy))
        permit = cur.fetchone()
        if permit is None:
            return False
        if proof == "joined":
            if permit[0] != "active" or not _valid_outcome(paced_outcome,retry_after):
                return False
            if not _store_paced_completion(cur,scope,tick,recovery,transient,paced_outcome,retry_after):
                # Missing or locked durable hold after a proven rate limit.
                # Do not settle the permit; classify the exact attempt unknown.
                cur.execute("""UPDATE wokker_sales_iiko_read_permit SET state='uncertain'
                    WHERE scope=%s AND permit_id=%s AND owner_instance=%s AND state='active'""",
                    (str(scope),str(permit_id),str(owner_instance)))
                return False
        elif paced_outcome is not None or retry_after is not None:
            return False
    cur.execute("""
        UPDATE wokker_sales_iiko_read_permit
        SET state='terminal',terminal_at=%s,terminal_proof=%s
        WHERE scope=%s AND permit_id=%s AND owner_instance=%s
          AND state IN ('active','uncertain')
          AND (%s<>'owner_retired' OR state='uncertain')
          AND pace_policy_sha IS NOT DISTINCT FROM %s
        RETURNING 1
    """, (tick,proof,str(scope),str(permit_id),str(owner_instance),proof,pace_policy))
    return cur.fetchone() is not None
