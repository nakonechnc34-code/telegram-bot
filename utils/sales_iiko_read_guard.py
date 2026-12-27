"""DRAFT durable coordination primitive, deliberately unwired and disabled.

Call each function inside a short, committed transaction. No provider request,
app connection, runtime flag or scheduler integration exists in this module.
A deadline is a classification boundary, never proof that a thread stopped.
"""
from uuid import UUID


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


def claim(cur, scope, permit_id, owner_instance, kind, *, enabled=False):
    """Return (status, deadline), only usable after the caller commits."""
    if enabled is not True:
        return "disabled",None
    if not _valid(scope,permit_id,owner_instance) or kind not in ("background","preview"):
        return "unavailable",None
    tick = _tick(cur,scope)
    if tick is None:
        return "unavailable",None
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
            WHERE scope=%s AND kind='preview' AND state='active')
    """, (str(scope),str(permit_id),str(scope),str(scope),str(scope)))
    used,uncertain,background,preview = cur.fetchone()
    if used:
        return "consumed",None
    if uncertain:
        return "uncertain",None
    if preview or (kind=="preview" and background) or (kind=="background" and background>=2):
        return "busy",None
    if kind=="preview":
        # Conservative transition check: a pre-existing, unguarded 'running'
        # row (even expired) is not evidence that the actual HTTP stopped.
        # It is an extra blocker, not a substitute for wiring all callers.
        cur.execute("SELECT EXISTS(SELECT 1 FROM sales_iiko_schedule WHERE state='running')")
        if cur.fetchone()[0]:
            return "busy",None
    cur.execute("""
        INSERT INTO wokker_sales_iiko_read_permit
            (scope,permit_id,owner_instance,kind,state,admitted_at,deadline)
        VALUES (%s,%s,%s,%s,'active',%s,%s+interval '58 seconds')
        RETURNING deadline
    """, (str(scope),str(permit_id),str(owner_instance),kind,tick,tick))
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


def finish_proven(cur, scope, permit_id, owner_instance, *, proof):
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
    cur.execute("""
        UPDATE wokker_sales_iiko_read_permit
        SET state='terminal',terminal_at=%s,terminal_proof=%s
        WHERE scope=%s AND permit_id=%s AND owner_instance=%s
          AND state IN ('active','uncertain')
          AND (%s<>'owner_retired' OR state='uncertain')
        RETURNING 1
    """, (tick,proof,str(scope),str(permit_id),str(owner_instance),proof))
    return cur.fetchone() is not None
