"""Exclusive external Vendor execution, using the existing canonical PG ledger.

No startup DDL. External mode requires an independently provisioned owner/epoch
control row. Default inline legacy operation is unchanged until that row exists.
"""
from contextvars import ContextVar
from contextlib import contextmanager
from datetime import datetime, timezone
import os
from uuid import UUID

from psycopg2.extras import RealDictCursor

MODE='WOKKER_VENDOR_WORKER_MODE'
EPOCH='WOKKER_VENDOR_WORKER_EPOCH'
TABLE='wokker_vendor_reviews.worker_control'
LOCK=(572440194, 1)
ACTIVE=ContextVar('vendor_worker_lease',default=None)
RESULTS=frozenset({'snapshot_acknowledged','empty','source_checking','prepared_waiting_comment',
                   'disabled','blocked','unavailable_or_unconfirmed'})

class Denied(RuntimeError): pass


def mode():
    value=os.getenv(MODE,'inline')
    return value if value in {'inline','external','off'} else 'off'


def inline_enabled(): return mode()=='inline'


def epoch():
    try:
        value=os.environ[EPOCH]
        if str(UUID(value))!=value:raise ValueError
        return value
    except (ValueError,KeyError):raise Denied('worker_epoch_required') from None


def row(cur, *, locked=False):
    cur.execute('SELECT to_regclass(%s) IS NOT NULL AS installed',(TABLE,))
    if not cur.fetchone()['installed']:return None
    cur.execute('SELECT contract_version,owner_id,mode,epoch,last_result,last_attempt FROM '+TABLE+' WHERE singleton'+(' FOR SHARE' if locked else ''))
    value=cur.fetchone()
    if not value or value['contract_version']!=1:raise Denied('worker_contract_unavailable')
    return value


def live(cur, pid):
    cur.execute('''SELECT EXISTS(SELECT FROM pg_locks WHERE locktype='advisory' AND database=(SELECT oid FROM pg_database WHERE datname=current_database()) AND classid=%s AND objid=%s AND objsubid=2 AND pid=%s AND granted) AS owned''',(*LOCK,pid))
    return cur.fetchone()['owned'] is True


def current_owner():
    from utils import vendor_observation_transport as obs
    return obs.v.owner()


def check(cur, lease):
    selected,expected,pid,owner=lease
    value=row(cur,locked=True)
    if not live(cur,pid) or mode()!=selected:raise Denied('worker_fence_lost')
    if selected=='external':
        if not value or value['mode']!='external' or str(value['epoch'])!=expected or value['owner_id']!=owner or epoch()!=expected:
            raise Denied('worker_fence_lost')
    elif value is not None and (value['mode']!='inline' or value['owner_id']!=owner):
        raise Denied('worker_fence_lost')


def fence(cur):
    lease=ACTIVE.get()
    if lease is not None:check(cur,lease)


@contextmanager
def admission(selected):
    from utils import vendor_observation_transport as obs
    if selected not in {'external','inline'} or mode()!=selected:raise Denied('worker_mode_mismatch')
    owner=current_owner()
    if not owner:raise Denied('worker_owner_required')
    expected=epoch() if selected=='external' else None
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT pg_try_advisory_lock(%s,%s) AS acquired,pg_backend_pid() AS pid',LOCK)
        slot=cur.fetchone()
        if not slot['acquired']:raise Denied('worker_busy')
        try:
            lease=(selected,expected,slot['pid'],owner)
            check(cur,lease)
            # End the transaction before starting cycle. Keep exclusively the
            # session advisory lock, not the control-row share lock.
            db.commit()
            token=ACTIVE.set(lease)
            try:yield db
            finally:ACTIVE.reset(token)
        finally:
            db.rollback()
            cur.execute('SELECT pg_advisory_unlock(%s,%s)',LOCK)
            db.commit()


def record(db, result):
    lease=ACTIVE.get()
    if not lease or lease[0]!='external':return
    with db.cursor(cursor_factory=RealDictCursor) as cur:
        check(cur,lease)
        fixed=result if result in RESULTS else 'blocked'
        cur.execute('UPDATE '+TABLE+' SET last_result=%s,last_attempt=clock_timestamp() WHERE singleton AND mode=\'external\' AND epoch=%s::uuid',(fixed,lease[1]))
        if cur.rowcount!=1:raise Denied('worker_fence_lost')
    db.commit()


def owner_status(cur,uid,now=None):
    value=row(cur)
    if value is None or value['owner_id']!=uid:return None
    stamp=value['last_attempt']; now=now or datetime.now(timezone.utc)
    cur.execute("""SELECT count(*) FILTER(WHERE s.state='pending') AS pending,
      count(*) FILTER(WHERE s.state='attempted') AS attempted,
      count(*) FILTER(WHERE s.state='sent') AS sent,
      count(*) FILTER(WHERE s.state='unconfirmed') AS uncertain,
      count(*) FILTER(WHERE s.state='suppressed') AS suppressed
      FROM wokker_vendor_reviews.order_observation_seen s
      WHERE EXISTS(SELECT FROM wokker_vendor_reviews.order_observation_feed f WHERE f.singleton AND f.owner_id=%s)""",(uid,))
    counts=dict(cur.fetchone())
    return {'contract_version':1,'mode':value['mode'],'counts':counts,
            'last_attempt':stamp.isoformat() if stamp else None,
            'last_result': value['last_result'] if stamp and 0 <= (now-stamp).total_seconds() <= 600 and value['last_result'] in RESULTS else 'worker_status_stale'}


async def guarded_cycle(selected, cycle):
    # Shield the cycle and hold the session lease during graceful cancellation;
    # hard process failure leaves existing attempted claims irreversible.
    import asyncio
    with admission(selected) as db:
        task=asyncio.create_task(cycle())
        try:
            result=await asyncio.shield(task)
        except asyncio.CancelledError:
            try:await task
            finally:raise
        except Exception:
            record(db,'blocked')
            raise
        record(db,result)
        return result
