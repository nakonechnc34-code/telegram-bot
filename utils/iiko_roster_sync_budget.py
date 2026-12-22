"""Private distributed provider-budget primitives; feature stays unwired/OFF."""
import asyncio
import math
import time
from uuid import UUID,uuid4


class Limited(Exception):
    def __init__(self,retry_after=None): self.retry_after=retry_after


def backoff(value):
    if type(value) not in (int,float) or value<0:return False,60
    if value>86400:return True,0
    if not math.isfinite(value):return False,60
    return False,max(60,math.ceil(value))


def claim(cur,scope,owner):
    """Returns a permit for a pre-provisioned scope. Must commit before HTTP."""
    if type(scope) is not UUID or type(owner) is not UUID:return False
    cur.execute('''WITH locked AS MATERIALIZED (
                     SELECT scope,observed_at FROM wokker_iiko_budget WHERE scope=%s FOR UPDATE
                   ), tick AS MATERIALIZED (
                     SELECT scope,greatest(clock_timestamp(),observed_at) AS ts FROM locked
                   ) UPDATE wokker_iiko_budget b SET observed_at=tick.ts,
                       not_before=tick.ts+interval '30 seconds',owner=%s,
                       lease_until=tick.ts+interval '45 seconds'
                   FROM tick WHERE b.scope=tick.scope AND b.not_before<=tick.ts
                     AND (b.owner IS NULL OR b.lease_until<=tick.ts) RETURNING b.owner''',
                (str(scope),str(owner)))
    row=cur.fetchone()
    return row is not None and str(row[0])==str(owner)


def finish(cur,scope,hold,seconds,owner):
    if (type(scope) is not UUID or type(owner) is not UUID or type(hold) is not bool
            or type(seconds) is not int or not 0<=seconds<=86400):return False
    cur.execute('''WITH locked AS MATERIALIZED (
                     SELECT scope,observed_at FROM wokker_iiko_budget WHERE scope=%s FOR UPDATE
                   ), tick AS MATERIALIZED (
                     SELECT scope,greatest(clock_timestamp(),observed_at) AS ts FROM locked
                   ) UPDATE wokker_iiko_budget b SET observed_at=tick.ts,
                       not_before=CASE WHEN %s THEN 'infinity'::timestamptz
                         ELSE greatest(b.not_before,tick.ts+make_interval(secs => %s)) END,
                       owner=NULL,lease_until='-infinity'
                   FROM tick WHERE b.scope=tick.scope AND b.owner=%s AND b.lease_until>tick.ts
                   RETURNING b.scope''',(str(scope),hold,seconds,str(owner)))
    return cur.fetchone() is not None


async def budget_read(scope,*,enabled=False,claim,finish,provider,now=time.monotonic):
    """Calls one HTTP transport invocation, never an entire paginated read.

    Callbacks run short committed DB transactions; a failed/unknown outcome
    keeps its lease until expiration. All callers of the same provider/method
    budget must share this gate. No production caller is activated here.
    """
    if enabled is not True:return 'disabled',None
    earliest=now();owner=uuid4()
    if not await claim(scope,owner):return 'waiting',None
    if now()-earliest>=10:return 'waiting',None
    try: answer=await asyncio.wait_for(provider(),timeout=12)
    except Limited as error:
        hold,seconds=backoff(error.retry_after)
        await finish(scope,hold,seconds,owner)
        return 'limited',None
    except (TimeoutError,OSError):return 'unavailable',None
    if not await finish(scope,False,0,owner):return 'unavailable',None
    return 'ready',answer

def claim_operation(cur, scope, point, owner):
    """Claim the whole bounded request and its restaurant cooldown, committed before HTTP."""
    if type(scope) is not UUID or type(owner) is not UUID or type(point) is not str or not 1<=len(point)<=200:
        return False
    cur.execute("SAVEPOINT wokker_op_claim")
    granted = claim(cur,scope,owner)
    if granted:
        # Keep the point time on the same monotonic-observed database clock.
        cur.execute("""UPDATE wokker_iiko_point_gate p
            SET not_before = greatest(clock_timestamp(), b.observed_at)+interval '300 seconds'
            FROM wokker_iiko_budget b WHERE p.budget_scope=b.scope AND p.budget_scope=%s
              AND p.point_key=%s AND p.not_before<=greatest(clock_timestamp(),b.observed_at)
            RETURNING 1""",(str(scope),point))
        granted = cur.fetchone() is not None
    if not granted:
        cur.execute("ROLLBACK TO SAVEPOINT wokker_op_claim")
    cur.execute("RELEASE SAVEPOINT wokker_op_claim")
    return granted

def foreground_interest(cur,group):
    cur.execute("UPDATE wokker_iiko_budget SET foreground_until=greatest(foreground_until,clock_timestamp()+interval '45 seconds') WHERE scope=%s RETURNING 1",(str(group),))
    return cur.fetchone() is not None

def claim_warm(cur,group,point,owner):
    # Same row/lock order as foreground admission. No lock held across HTTP.
    cur.execute("SELECT foreground_until<=clock_timestamp() FROM wokker_iiko_budget WHERE scope=%s FOR UPDATE",(str(group),))
    row=cur.fetchone()
    return bool(row and row[0] is True and claim_operation(cur,group,point,owner))

def warm_keys(cur, group, account):
    """Advisory bounded worklist only; claim_warm and transport holds remain authoritative."""
    if type(group) is not UUID or type(account) is not UUID:
        return ()
    # Return every configured candidate (up to overflow sentinel) before filtering
    # per-point cooldown. Otherwise a 16th point could silently relax the pilot cap.
    cur.execute("""WITH tick AS MATERIALIZED (SELECT clock_timestamp() AS ts)
                   SELECT p.point_key,p.not_before<=greatest(t.ts,b.observed_at) AS due
                   FROM wokker_iiko_point_gate p
                   JOIN wokker_iiko_budget b ON b.scope=p.budget_scope
                   JOIN wokker_iiko_account_hold h ON h.scope=%s
                   CROSS JOIN tick t
                   WHERE p.budget_scope=%s AND h.not_before<=t.ts
                     AND b.foreground_until<=t.ts
                     AND b.not_before<=greatest(t.ts,b.observed_at)
                     AND (b.owner IS NULL OR b.lease_until<=greatest(t.ts,b.observed_at))
                   ORDER BY p.point_key LIMIT 16""", (str(account),str(group)))
    rows = cur.fetchall()
    if not 1 <= len(rows) <= 15:
        return ()
    # Same ordering as the Python round-robin cursor, independent of DB collation.
    return tuple(sorted(key for key, due in rows if due is True))


def point_count(cur, group):
    """Count only pre-provisioned points of exactly one known operation group."""
    if type(group) is not UUID:
        return None
    cur.execute("""SELECT (SELECT count(*) FROM wokker_iiko_point_gate p
                            WHERE p.budget_scope=b.scope)
                     FROM wokker_iiko_budget b WHERE b.scope=%s""", (str(group),))
    row = cur.fetchone()
    return row[0] if row and type(row[0]) is int and row[0] >= 0 else None
