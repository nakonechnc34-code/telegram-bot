"""Unregistered, default-OFF transport adapter for the private schedule queue."""
import asyncio
import re
import os

from utils.wokker_notification_contract import STAFF_TRANSACTION, v7_point_transaction, v7_point_enabled, valid_target
from utils.wokker_notification_delivery import ProviderOutcome
from utils import wokker_staff_provider_drain as provider_drain
from utils import wokker_schedule_provider_gate as schedule_gate


async def run_schedule_cycle(pool, *, sender, enabled=False, unified=False, first_day=None, pilot_uid=None,
                             cancellations=False, staff=False):
    """Claim only via the restricted SQL boundary, commit, then send once."""
    if (enabled is not True or not valid_target(unified, pilot_uid, staff)
            or (unified and first_day is None)):
        return None
    if not provider_drain.can_claim(staff):
        return None
    try:
        permit=schedule_gate.new_permit(staff)
    except provider_drain.AdmissionClosed:
        provider_drain.ledger.mark_unknown()
        return None
    try:
        async with pool.acquire(timeout=3) as conn, conn.transaction(isolation="read_committed"):
            if permit and not await permit.reserve(conn):
                provider_drain.ledger.mark_unknown()
                return None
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
            if row is None and permit:
                await permit.finish(conn,"terminal")
    except BaseException:
        if permit:
            provider_drain.ledger.mark_unknown()
        raise
    if row is None:
        return None
    fence = tuple(row[key] for key in ("outbox_id", "user_id", "generation"))
    token = row["provider_token"]
    del row
    state = "uncertain"
    try:
        if isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_:.-]{20,4096}", token):
            result = await provider_drain.provider_call(
                staff, lambda: sender(token), timeout=8,
                terminal=lambda value: value.outcome in (
                    ProviderOutcome.ACCEPTED, ProviderOutcome.REJECTED,
                    ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION),
            )
            if result.outcome is ProviderOutcome.ACCEPTED:
                state = "accepted"
            elif result.outcome in (ProviderOutcome.REJECTED, ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION):
                state = "rejected"
    except Exception:
        pass  # There is no retry after a transport ambiguity.
    finally:
        del token
    try:
        async with pool.acquire(timeout=3) as conn:
            if permit:
                async with conn.transaction(isolation="read_committed"):
                    result=await conn.fetchval(
                        "SELECT wokker_push_schedule.finish_schedule($1,$2,$3,$4)", *fence, state, timeout=3,
                    )
                    terminal=state in ("accepted","rejected") and result==state
                    await permit.finish(conn,"terminal" if terminal else "unknown")
                    if not terminal:
                        provider_drain.ledger.mark_unknown()
                    return result
            return await conn.fetchval(
                "SELECT wokker_push_schedule.finish_schedule($1,$2,$3,$4)", *fence, state, timeout=3,
            )
    except BaseException:
        provider_drain.uncertain_finish(staff)
        raise
