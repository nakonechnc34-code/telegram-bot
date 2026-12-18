"""Durable, bounded async notification cycle; no automatic registration."""
import asyncio

from utils import wokker_notification_async_runtime as runtime
from utils import wokker_notification_authorization as policy
from utils import wokker_notification_delivery as durable
from utils.wokker_notification_contract import event_enabled


async def run_cycle(pool, *, sender, enabled=False):
    """One bounded round-robin turn with a generation-fenced supervisor lease."""
    if enabled is not True:
        return "disabled"
    if not callable(sender):
        raise ValueError("A prepared sender is required")
    kinds = sorted(kind.value for kind in policy.KINDS if event_enabled(kind))
    if not kinds:
        return "no_sources"
    async with pool.acquire(timeout=3) as conn, conn.transaction():
        lease = await conn.fetchrow("""UPDATE wokker_notification_supervisor
            SET generation=generation+1,lease_until=clock_timestamp()+interval '60 seconds'
            WHERE singleton AND lease_until<=clock_timestamp()
            RETURNING generation,after_event""", timeout=3)
    if lease is None:
        return "busy"
    generation, after = lease
    event_id = None
    cursor = None
    completed = False

    async def current(conn):
        return await conn.fetchval("""SELECT true FROM wokker_notification_supervisor
            WHERE singleton AND generation=$1
            AND lease_until>clock_timestamp()+interval '10 seconds'""", generation, timeout=2)

    async def authorize(conn, delivery):
        if not await current(conn):
            raise TimeoutError("Supervisor lease expired")
        return await policy.authorize_live_device(conn, delivery)

    async def guarded_sender(token):
        async with pool.acquire(timeout=3) as conn:
            if not await current(conn):
                raise TimeoutError("Supervisor lease expired")
        return await sender(token)

    async def process():
        nonlocal event_id, cursor
        async with pool.acquire(timeout=3) as conn:
            event = await conn.fetchrow("""SELECT e.id,COALESCE(p.after_account,0) AS cursor
                FROM wokker_notification_outbox e
                LEFT JOIN wokker_notification_supervisor_progress p ON p.event_id=e.id
                WHERE e.id>$1 AND e.created_at>now()-interval '2 days' AND e.kind=ANY($2::text[])
                ORDER BY e.id LIMIT 1""", after, kinds, timeout=3)
        if event is None:
            return "sweep_complete"
        event_id = event["id"]
        page = await runtime.stage_async_page(pool,resume_event=event_id,after_account=event["cursor"],
                                               limit=2,enabled=True)
        if page.event_id != event_id:
            return "source_unavailable"
        cursor = page.next_account
        async with pool.acquire(timeout=3) as conn, conn.transaction():
            await runtime._transition(conn,durable.recover_expired,2,event_id=event_id)
        await runtime.run_async_leases(pool,event_id,authorize=authorize,sender=guarded_sender,
                                       limit=2,enabled=True)
        return "processed"

    try:
        result = await asyncio.wait_for(process(), timeout=30)
        completed = True
        return result
    finally:
        async with pool.acquire(timeout=3) as conn, conn.transaction():
            advanced = await conn.fetchval("""UPDATE wokker_notification_supervisor
                SET lease_until='-infinity',after_event=$2 WHERE singleton AND generation=$1
                AND lease_until>clock_timestamp() RETURNING true""",generation,
                event_id if event_id is not None else (0 if completed else after),timeout=3)
            if advanced and completed and event_id is not None:
                if cursor is not None:
                    await conn.execute("""INSERT INTO wokker_notification_supervisor_progress(event_id,after_account)
                        VALUES($1,$2) ON CONFLICT(event_id) DO UPDATE SET after_account=EXCLUDED.after_account""",
                        event_id,cursor,timeout=3)
                else:
                    await conn.execute("DELETE FROM wokker_notification_supervisor_progress WHERE event_id=$1",
                                       event_id,timeout=3)
