"""Default-off, one-cycle supervisor; no app imports, scheduler, keys or provider."""
import asyncio
import os

from utils.wokker_notification_contract import Kind,event_enabled

_FLAG="WOKKER_WORK_NOTIFICATION_SUPERVISOR"
_MANUAL_FLAG="WOKKER_WORK_NOTIFICATION_MANUAL_BATCH"
_KINDS=(Kind.SCHEDULE_PUBLISHED,Kind.ORDER_SUBMITTED,Kind.NEWS_PUBLISHED)


def _timeout(cur):
    cur.execute("SET LOCAL statement_timeout = '2s'")
    cur.execute("SET LOCAL lock_timeout = '2s'")


def _claim(cur,kinds):
    _timeout(cur)
    cur.execute("""UPDATE wokker_notification_supervisor
                   SET generation=generation+1,lease_until=clock_timestamp()+interval '60 seconds'
                   WHERE singleton AND lease_until<=clock_timestamp()
                   RETURNING generation,after_event""")
    lease=cur.fetchone()
    if lease is None:
        return None
    generation,after=lease
    cur.execute("""SELECT id FROM wokker_notification_outbox
                   WHERE id>%s AND created_at>now()-interval '2 days' AND kind IN ('schedule.published','order.submitted','news.published') AND kind=ANY(%s)
                   ORDER BY id LIMIT 1""",(after,kinds))
    event=cur.fetchone()
    if event is None:
        return generation,None,0
    event_id=event[0]
    cur.execute("SELECT after_account FROM wokker_notification_supervisor_progress WHERE event_id=%s",(event_id,))
    row=cur.fetchone()
    return generation,event_id,row[0] if row else 0


def _still_current(cur,generation):
    _timeout(cur)
    cur.execute("""SELECT 1 FROM wokker_notification_supervisor WHERE singleton AND generation=%s
                     AND lease_until>clock_timestamp()+interval '10 seconds'""",(generation,))
    return cur.fetchone() is not None


def _finish(cur,generation,event_id,after_account,completed,advance):
    _timeout(cur)
    cur.execute("""UPDATE wokker_notification_supervisor SET lease_until='-infinity',
                       after_event=CASE WHEN %s THEN %s ELSE after_event END
                   WHERE singleton AND generation=%s AND lease_until>clock_timestamp() RETURNING 1""",
                (advance,event_id or 0,generation))
    if not cur.fetchone() or not completed or event_id is None:
        return
    if after_account:
        cur.execute("""INSERT INTO wokker_notification_supervisor_progress(event_id,after_account) VALUES (%s,%s)
                       ON CONFLICT(event_id) DO UPDATE SET after_account=EXCLUDED.after_account""",
                    (event_id,after_account))
    else:
        cur.execute("DELETE FROM wokker_notification_supervisor_progress WHERE event_id=%s",(event_id,))


async def run_cycle(*,connection,prepared_sender,env=None,worker=None):
    """One bounded cycle. No auto-start. Lease transaction ends before worker runs."""
    from utils import wokker_notification_manual_batch as manual
    env=os.environ if env is None else env
    if env.get(_FLAG)!="1" or env.get(_MANUAL_FLAG)!="1" or not callable(prepared_sender):
        return "disabled"
    kinds=[k.value for k in _KINDS if event_enabled(k)]
    if not kinds:
        return "no_sources"
    with connection() as db,db.cursor() as cur:
        entry=_claim(cur,kinds)
    if entry is None:
        return "busy"
    generation,event_id,after=entry
    completed=False
    next_account=None

    async def guarded_sender(token):
        # If a stale worker resumes, refuse before touching the provider. No DB
        # connection or row lock survives this transaction into provider I/O.
        with connection() as db,db.cursor() as cur:
            current=_still_current(cur,generation)
        if not current:
            raise TimeoutError("supervisor_lease_expired")
        return await prepared_sender(token)

    try:
        if event_id is None:
            completed=True
            return "sweep_complete"
        process=manual.run_once if worker is None else worker
        batch=await asyncio.wait_for(process(event_id,connection=connection,
                prepared_sender=guarded_sender,after=after,limit=2,env=env),timeout=30)
        next_account=batch.next_account
        completed=True
        return "processed"
    except Exception:
        # Do not log exceptions or starve later events; resume its saved cursor on wrap.
        return "cycle_failed"
    finally:
        with connection() as db,db.cursor() as cur:
            _finish(cur,generation,event_id,next_account,completed,completed or event_id is not None)
