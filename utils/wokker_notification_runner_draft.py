"""Disposable PostgreSQL dry-run only: no production connection or provider implementation."""
from contextlib import contextmanager
import os
import re

from utils import wokker_notification_delivery as durable

_CI_DSN = "postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci"


@contextmanager
def _fixture_connection(schema):
    # Reject every deployment DSN and use a per-test, non-public schema. No
    # credentials or database URLs are accepted from the caller.
    if os.getenv("WOKKER_WORK_CI_DSN") != _CI_DSN:
        raise RuntimeError("dry_run_requires_disposable_postgres")
    if not isinstance(schema,str) or not re.fullmatch(r"runner_[a-f0-9]{32}",schema):
        raise ValueError("Invalid fixture schema")
    import psycopg2
    from psycopg2 import sql
    db=psycopg2.connect(_CI_DSN)
    try:
        with db:
            with db.cursor() as cur:
                cur.execute("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname=%s)",(schema,))
                if not cur.fetchone()[0]:
                    raise RuntimeError("dry_run_requires_disposable_schema")
                # Some draft SQL fixtures explicitly COMMIT. Preserve the path
                # across those transactions, and always close the connection.
                cur.execute(sql.SQL("SET search_path TO {}, pg_catalog").format(sql.Identifier(schema)))
            yield db
    finally:
        db.close()


def _live_authorized(cur, lease):
    """No provider token selected. This fixture deliberately permits exactly one device."""
    from routes import wokker_work_notifications as policy
    if not policy.enabled():
        return False
    cur.execute("""SELECT o.id,o.kind,o.occurrence,o.restaurant_key
                     FROM wokker_notification_outbox o
                     JOIN wokker_notification_recipient_claims c ON c.outbox_id=o.id
                     WHERE o.id=%s AND c.user_id=%s AND o.created_at>now()-interval '2 days'
                     FOR SHARE OF o,c""",(lease.outbox_id,lease.user_id))
    row=cur.fetchone()
    if not row:
        return False
    event=policy._event(row)
    if event is None:
        return False
    cur.execute("""SELECT u.*,d.token_digest AS exact_device
                     FROM users u JOIN web_sessions s ON s.user_id=u.user_id
                     JOIN wokker_native_push_devices d ON d.session_key=s.token
                     WHERE u.user_id=%s AND d.work_consent AND d.expires_at>now()
                     ORDER BY d.token_digest LIMIT 2 FOR SHARE OF d,s,u""",(lease.user_id,))
    devices=cur.fetchall()
    return len(devices)==1 and policy.authorize(cur,event,devices[0])


def simulate_page(schema, sink, *, after=None, limit=10, scan_limit=80):
    """Commit grant and close every DB lock before invoking a mock, then commit outcome.

    The mock receives only a generic event kind. This module has no network
    provider, no real destination and no way to choose a deployment database.
    """
    from psycopg2.extras import RealDictCursor
    from routes import wokker_work_notifications as policy
    if not callable(sink):
        raise TypeError("Synthetic sink is required")

    def connection():
        return _fixture_connection(schema)
    # Check before policy queries: a no-op due to all flags being off must not
    # let some other environment appear as an authorized disposable test.
    if os.getenv("WOKKER_WORK_CI_DSN") != _CI_DSN:
        raise RuntimeError("dry_run_requires_disposable_postgres")
    claims,cursor=policy.claim_delivery_page(after, limit=limit, scan_limit=scan_limit,
                                             stage_durable=True, connection=connection)
    with connection() as db, db.cursor() as state:
        recovered=durable.recover_expired(state,limit)
        leases=durable.acquire(state,limit)
    outcomes=[]
    for lease in leases:
        with connection() as db, db.cursor() as state, db.cursor(cursor_factory=RealDictCursor) as check:
            proceed=durable.authorize_send(state,lease,live_authorized=_live_authorized(check,lease))
        if not proceed:
            continue
        try:
            outcome=sink({"kind":policy.WORK_HINT})
            if not isinstance(outcome,durable.ProviderOutcome):
                outcome=durable.ProviderOutcome.UNCERTAIN
        except Exception:
            outcome=durable.ProviderOutcome.UNCERTAIN
        with connection() as db, db.cursor() as state:
            outcomes.append(durable.finish(state,lease,outcome))
    return {"staged":len(claims),"recovered":recovered,"outcomes":tuple(outcomes),"cursor":cursor}
