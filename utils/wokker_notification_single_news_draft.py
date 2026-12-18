"""One fixed news permit, no scheduling, credentials, or runtime registration."""
import asyncio

from utils.wokker_notification_delivery import ProviderOutcome


async def run_single_news(pool, *, event_id, account_id, sender, enabled=False):
    """Call provider once after confirmed commit. An uncertain attempt never retries."""
    if enabled is not True:
        return "disabled"
    if not callable(sender) or any(type(value) is not int or not 1 <= value < 2**63
                                  for value in (event_id, account_id)):
        raise ValueError("Invalid pilot scope")
    async with pool.acquire(timeout=3) as conn, conn.transaction():
        row = await conn.fetchrow(
            "SELECT generation,provider_token FROM wokker_push_private.admit_single_news($1,$2)",
            event_id, account_id, timeout=3,
        )
    if row is None:
        return "not_admitted"
    generation, token = row["generation"], row["provider_token"]
    del row
    state = "uncertain"
    try:
        result = await asyncio.wait_for(sender(token), timeout=8)
        if result.outcome is ProviderOutcome.ACCEPTED:
            state = "accepted"
        elif result.outcome is ProviderOutcome.REJECTED:
            state = "rejected"
    except Exception:
        pass
    finally:
        del token
    async with pool.acquire(timeout=3) as conn:
        recorded = await conn.fetchval(
            "SELECT wokker_push_private.finish_single_news($1,$2,$3,$4)",
            event_id, account_id, generation, state, timeout=3,
        )
    return recorded if recorded in ("accepted", "rejected", "uncertain") else "uncertain"
