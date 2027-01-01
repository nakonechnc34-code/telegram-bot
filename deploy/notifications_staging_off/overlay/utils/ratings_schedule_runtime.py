"""Exclusive runtime for existing scheduled rating and aggregate cards.

Independent from ordinary Vendor intake and immediate review alerts. No new claims,
no resend, no startup DDL. Existing inline is preserved until control installed.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
import os
from uuid import UUID

from psycopg2.extras import RealDictCursor

MODE = "WOKKER_RATINGS_SCHEDULE_WORKER_MODE"
EPOCH = "WOKKER_RATINGS_SCHEDULE_WORKER_EPOCH"
TABLE = "wokker_yandex_ratings.schedule_worker_control"
LOCK = (572440194, 3)
ACTIVE = ContextVar("ratings_schedule_lease", default=None)
RESULTS = frozenset({"cycle_complete", "not_ready", "off"})
MAX_CYCLE = timedelta(seconds=90)


class Denied(RuntimeError):
    pass


def mode():
    value = os.getenv(MODE, "inline")
    return value if value in ("inline", "external", "off") else "off"


def epoch():
    try:
        value = os.environ[EPOCH]
        if str(UUID(value)) != value:
            raise ValueError
        return value
    except (ValueError, KeyError):
        raise Denied("ratings_epoch_required") from None


def row(cur):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS installed", (TABLE,))
    if not cur.fetchone()["installed"]:
        return None
    cur.execute("SELECT contract_version,owner_id,mode,epoch FROM " + TABLE +
                " WHERE singleton FOR SHARE")
    result = cur.fetchone()
    if not result or result["contract_version"] != 1:
        raise Denied("ratings_control_unavailable")
    return result


def check(cur, lease):
    selected, owner, expected, pid, deadline = lease
    if mode() != selected:
        raise Denied("ratings_mode_changed")
    value = row(cur)
    if value is None:
        if selected != "inline" or expected is not None:
            raise Denied("ratings_control_missing")
    elif (value["mode"] != selected or value["owner_id"] != owner
          or str(value["epoch"]) != expected):
        raise Denied("ratings_control_changed")
    if selected == "external" and epoch() != expected:
        raise Denied("ratings_epoch_changed")
    cur.execute("""SELECT clock_timestamp() < %s AS fresh,
      EXISTS(SELECT FROM pg_locks WHERE locktype='advisory'
        AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
        AND classid=%s AND objid=%s AND objsubid=2 AND pid=%s AND granted) AS owned""",
                (deadline, *LOCK, pid))
    witness = cur.fetchone()
    if not witness["fresh"] or not witness["owned"]:
        raise Denied("ratings_lease_lost")


def fence(cur):
    lease = ACTIVE.get()
    if lease is not None:
        check(cur, lease)
    elif mode() != "inline" or row(cur) is not None:
        # Legacy direct unit/fixture callers are compatible only before the
        # reviewed control installation. Once installed all paths need a lease.
        raise Denied("ratings_lease_required")


@contextmanager
def admission(selected, connection, owner):
    if selected not in ("inline", "external") or mode() != selected or not owner:
        raise Denied("ratings_admission_refused")
    with connection() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s,%s) AS acquired,pg_backend_pid() AS pid,clock_timestamp() AS now", LOCK)
        slot = cur.fetchone()
        if not slot["acquired"]:
            raise Denied("ratings_worker_busy")
        try:
            value = row(cur)
            expected = epoch() if selected == "external" else (str(value["epoch"]) if value else None)
            lease = (selected, owner, expected, slot["pid"], slot["now"] + MAX_CYCLE)
            check(cur, lease)
            db.commit()
            token = ACTIVE.set(lease)
            try:
                yield db
            finally:
                ACTIVE.reset(token)
        finally:
            db.rollback()
            cur.execute("SELECT pg_advisory_unlock(%s,%s)", LOCK)
            db.commit()


def record(db, result):
    lease = ACTIVE.get()
    if lease is None or lease[2] is None:
        return
    with db.cursor(cursor_factory=RealDictCursor) as cur:
        check(cur, lease)
        cur.execute("UPDATE " + TABLE + " SET last_attempt=clock_timestamp(),last_result=%s"
                    " WHERE singleton AND epoch=%s::uuid",
                    (result if result in RESULTS else "not_ready", lease[2]))
        if cur.rowcount != 1:
            raise Denied("ratings_control_changed")
    db.commit()
