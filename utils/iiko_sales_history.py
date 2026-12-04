"""One-off, gap-only history batches. Does not change the live iiko schedule."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

from utils.iiko_sales import SyncError, fetch_card_sales_range
from utils.iiko_sales_worker import CARD_IDENTITY, CLOCK, RESTAURANT_ACTIVE, _store_snapshot

_OCCUPIED = """
    SELECT sale_date FROM sales_records WHERE restaurant_key=$1 AND sale_date BETWEEN $2 AND $3
    UNION
    SELECT sale_date FROM sales_iiko_snapshots WHERE restaurant_key=$1 AND sale_date BETWEEN $2 AND $3
"""


def history_days(start, end, today):
    if (type(start) is not date or type(end) is not date or not 0 <= (end-start).days < 7
            or end >= today - timedelta(days=1)):
        raise SyncError("Выберите от одного до семи дней: сегодня и вчера обновляет автоимпорт.")
    return tuple(start + timedelta(days=n) for n in range((end-start).days + 1))


async def history_batch(pool, card, start, end, *, save_records, recalc_summary, apply=False,
                        fetch=fetch_card_sales_range, clock=datetime):
    """Report one result per day; write only to still-empty, active restaurant dates."""
    days = history_days(start, end, clock.now(CLOCK).date())
    key = card.restaurant_key

    async def occupied(conn):
        return {r["sale_date"] for r in await conn.fetch(_OCCUPIED, key, start, end)}

    async with pool.acquire() as conn:
        if not await conn.fetchval(RESTAURANT_ACTIVE, key) or not await conn.fetchval(CARD_IDENTITY, key, *card.identity):
            return {day: "inactive_or_changed" for day in days}
        existing = await occupied(conn)

    if len(existing) == len(days):
        return {day: "existing" for day in days}
    # Leave the connection and transaction before the external call.
    snapshots = await asyncio.wait_for(asyncio.to_thread(fetch, card, start, end), timeout=58)
    if set(snapshots) != set(days):
        raise SyncError("Ответ iiko не соответствует запрошенному диапазону.")
    if not apply:
        return {day: "existing" if day in existing else "available" if snapshots[day] else "empty"
                for day in days}

    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '5s'")
        await conn.execute("SELECT pg_advisory_xact_lock(814726, 1)")
        if (not await conn.fetchval(RESTAURANT_ACTIVE + " FOR NO KEY UPDATE", key)
                or not await conn.fetchval(CARD_IDENTITY + " FOR SHARE", key, *card.identity)):
            return {day: "inactive_or_changed" for day in days}
        # Re-read under the same lock used by live and Excel imports. Treat deleted
        # snapshots and any other existing data as occupied, even without rows.
        existing = await occupied(conn)
        result = {}
        for day in days:
            result[day] = ("existing" if day in existing else
                           await _store_snapshot(conn, key, day, snapshots[day], save_records))
        if "imported" in result.values():
            await recalc_summary(conn, key)
        return result
