"""Disposable stop-list process admission and persisted-plan bridge only.

No production DSN, role, provider or migration. The existing FixtureStore
verifies the isolated database. Existing grant digests are independent of
draft plan JSON and remain required for every operation.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
import os
from uuid import UUID

from utils.stoplists_outbox_fixture import FixtureStore, OutboxError, RecipientGrant

MODE="WOKKER_STOPLIST_EXTERNAL_FIXTURE"
CONTROL="public.stoplists_multi_fixture_worker_control"
PLANS="public.stoplists_multi_fixture_worker_plans"
LOCK=(572440194,4)
ACTIVE=ContextVar("stoplists_multi_worker_lease",default=None)
MAX_CYCLE=timedelta(seconds=90)


def _row(cur):
    cur.execute("SELECT to_regclass(%s)",(CONTROL,))
    if cur.fetchone()[0] is None:
        return None
    cur.execute("SELECT contract_version,owner_user_id,epoch::text,enabled FROM "+CONTROL+" WHERE singleton FOR SHARE")
    row=cur.fetchone()
    if not row or row[0]!=1:
        raise OutboxError("worker_control_unavailable")
    return row


def fence(cur):
    value=_row(cur)
    lease=ACTIVE.get()
    if value is None and lease is None and os.getenv(MODE)!="1":
        # Old fixture integration unchanged, never production.
        return False
    if (value is None or lease is None or os.getenv(MODE)!="1"
            or value!=(1,lease[0],lease[1],True)):
        raise OutboxError("worker_fence_lost")
    cur.execute("""SELECT clock_timestamp()<%s,
        EXISTS(SELECT FROM pg_locks WHERE locktype='advisory'
        AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
        AND classid=%s AND objid=%s AND objsubid=2 AND pid=%s AND granted)""",
        (lease[3],*LOCK,lease[2]))
    if cur.fetchone()!=(True,True):
        raise OutboxError("worker_fence_lost")
    return True


@contextmanager
def admission(store,owner,epoch):
    if (type(store) is not FixtureStore or os.getenv(MODE)!="1"
            or type(owner) is not int or owner<1 or type(epoch) is not str):
        raise OutboxError("worker_fixture_off")
    try:
        if str(UUID(epoch))!=epoch:raise ValueError
    except ValueError:
        raise OutboxError("invalid_worker_epoch") from None
    with store.transaction() as cur:
        db=cur.connection
        cur.execute("SELECT pg_try_advisory_lock(%s,%s),pg_backend_pid(),clock_timestamp()",LOCK)
        acquired,pid,now=cur.fetchone()
        if not acquired:
            raise OutboxError("worker_busy")
        try:
            token=ACTIVE.set((owner,epoch,pid,now+MAX_CYCLE))
            try:
                fence(cur)
                db.commit()
                yield
            finally:
                ACTIVE.reset(token)
        finally:
            db.rollback()
            cur.execute("SELECT pg_advisory_unlock(%s,%s)",LOCK)
            db.commit()


def _plans(cur):
    # Same id/owner/revision/plan shape as production draft admin, but
    # fixture copy only. A draft NEVER constitutes send authorization.
    cur.execute("SELECT id::text,owner_user_id,revision,plan,valid_until FROM "+PLANS+" ORDER BY id FOR SHARE")
    rows=cur.fetchall()
    if not rows or len(rows)>100 or any(r[1]!=ACTIVE.get()[0] for r in rows):
        raise OutboxError("worker_plan_scope")
    return rows


def load_routes(store):
    from utils.stoplists_multi_route_fixture import Route
    if type(store) is not FixtureStore:
        raise OutboxError("fixture_only")
    with store.transaction() as cur:
        if not fence(cur):
            raise OutboxError("worker_fixture_off")
        rows=_plans(cur)
        return tuple(Route(uid,rev,plan,RecipientGrant(plan["chat"],plan["topic"],True,True),expiry)
                     for uid,_owner,rev,plan,expiry in rows)


def verify_plans(cur,routes):
    if not fence(cur):
        return
    actual={uid:(rev,plan,expiry) for uid,_owner,rev,plan,expiry in _plans(cur)}
    expected={route.route_id:(route.revision,route.plan,route.valid_until) for route in routes}
    if actual!=expected:
        raise OutboxError("worker_plan_changed")
