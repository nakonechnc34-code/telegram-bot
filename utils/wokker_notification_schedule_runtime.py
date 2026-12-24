"""Unregistered, default-OFF transport adapter for the private schedule queue."""
import asyncio
import re
import os

from utils.wokker_notification_contract import STAFF_TRANSACTION, v7_point_transaction, v7_point_enabled, valid_target
from utils.wokker_notification_delivery import ProviderOutcome


async def run_schedule_cycle(pool, *, sender, enabled=False, unified=False, first_day=None, pilot_uid=None,
                             cancellations=False, staff=False):
    """Claim only via the restricted SQL boundary, commit, then send once."""
    if (enabled is not True or not valid_target(unified, pilot_uid, staff)
            or (unified and first_day is None)):
        return None
    async with pool.acquire(timeout=3) as conn, conn.transaction(isolation="read_committed"):
        if staff:
            await conn.execute(STAFF_TRANSACTION, timeout=3)
            if v7_point_enabled(os.environ):
                await conn.execute(v7_point_transaction(os.environ), timeout=3)
        query = ("SELECT * FROM wokker_work.android_schedule($1,$2)" if unified
                 else "SELECT * FROM wokker_push_schedule.take_schedule()")
        args = (first_day,pilot_uid) if unified else ()
        if unified and cancellations is True:
            await conn.execute("SET LOCAL wokker_work.allow_cancellation = 'on'", timeout=3)
        row = await conn.fetchrow(query, *args, timeout=3)
        if unified and not staff and row is not None and row["user_id"] != pilot_uid:
            raise RuntimeError("Unexpected Android recipient")
    if row is None:
        return None
    fence = tuple(row[key] for key in ("outbox_id", "user_id", "generation"))
    token = row["provider_token"]
    del row
    state = "uncertain"
    try:
        if isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_:.-]{20,4096}", token):
            result = await asyncio.wait_for(sender(token), timeout=8)
            if result.outcome is ProviderOutcome.ACCEPTED:
                state = "accepted"
            elif result.outcome in (ProviderOutcome.REJECTED, ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION):
                state = "rejected"
    except Exception:
        pass  # There is no retry after a transport ambiguity.
    finally:
        del token
    async with pool.acquire(timeout=3) as conn:
        return await conn.fetchval(
            "SELECT wokker_push_schedule.finish_schedule($1,$2,$3,$4)", *fence, state, timeout=3,
        )
