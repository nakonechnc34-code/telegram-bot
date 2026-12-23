"""One-off, gap-only history batches. Does not change the live iiko schedule."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from decimal import Decimal

from utils.iiko_sales import SyncError, fetch_card_sales_range
from utils.iiko_sales_worker import CARD_IDENTITY, CLOCK, RESTAURANT_ACTIVE, _store_snapshot
from utils.iiko_sales_resync import active_pause_until

_OCCUPIED = """
    SELECT sale_date FROM sales_records WHERE restaurant_key=$1 AND sale_date BETWEEN $2 AND $3
    UNION
    SELECT sale_date FROM sales_iiko_snapshots WHERE restaurant_key=$1 AND sale_date BETWEEN $2 AND $3
"""


_INVENTORY = """
    SELECT restaurant_key, sale_date, bool_or(has_records) AS has_records
      FROM (
        SELECT restaurant_key, sale_date, TRUE AS has_records FROM sales_records
         WHERE restaurant_key=ANY($1::text[]) AND sale_date BETWEEN $2 AND $3
         GROUP BY restaurant_key,sale_date
        UNION ALL
        SELECT restaurant_key, sale_date, FALSE FROM sales_iiko_snapshots
         WHERE restaurant_key=ANY($1::text[]) AND sale_date BETWEEN $2 AND $3
      ) occupied
     GROUP BY restaurant_key,sale_date
"""


def _ranges(days):
    """Return contiguous date intervals without treating absence as zero turnover."""
    windows = []
    for day in days:
        if windows and day == windows[-1][1] + timedelta(days=1):
            windows[-1][1] = day
        else:
            windows.append([day, day])
    return [[first.isoformat(), last.isoformat()] for first, last in windows]


async def history_inventory(pool, keys, start, end, *, clock=datetime):
    """Read only the local Sales dates; no provider call or writes."""
    if (type(start) is not date or type(end) is not date
            or not 0 <= (end-start).days <= 366
            or end >= clock.now(CLOCK).date() - timedelta(days=1)):
        raise SyncError("Покрытие архива: от 1 до 367 дней, до позавчера включительно.")
    keys = sorted(set(keys))
    days = tuple(start + timedelta(days=i) for i in range((end-start).days + 1))
    by_key = {key: {} for key in keys}
    async with pool.acquire() as conn:
        rows = await conn.fetch(_INVENTORY, keys, start, end)
    for row in rows:
        by_key[row["restaurant_key"]][row["sale_date"]] = row["has_records"]
    result = {}
    for key, occupied in by_key.items():
        protected = sorted(day for day, has_records in occupied.items() if not has_records)
        missing = [day for day in days if day not in occupied]
        result[key] = {"requested_days": len(days),
                       "stored_days": len(occupied) - len(protected),
                       "protected_snapshot_days": len(protected),
                       "missing_days": len(missing),
                       "missing_ranges": _ranges(missing)}
    return result


def history_days(start, end, today):
    if (type(start) is not date or type(end) is not date or not 0 <= (end-start).days < 7
            or end >= today - timedelta(days=1)):
        raise SyncError("Выберите от одного до семи дней: сегодня и вчера обновляет автоимпорт.")
    return tuple(start + timedelta(days=n) for n in range((end-start).days + 1))


def _preview_days(days, existing, snapshots, *, totals):
    states = {day: "existing" if day in existing else "available" if snapshots[day] else "empty"
              for day in days}
    if not totals:
        return states
    result = {}
    for day, state in states.items():
        amount = None
        if state == "available":
            try:
                values = [row["total_amount"] for row in snapshots[day]]
                if any(type(value) is not Decimal or not value.is_finite()
                       or value != value.quantize(Decimal("0.01")) for value in values):
                    raise ValueError
                amount = format(sum(values, Decimal(0)).quantize(Decimal("0.01")), "f")
            except (ArithmeticError, KeyError, TypeError, ValueError):
                raise SyncError("Некорректная выручка при сверке исторического дня.") from None
        result[day] = {"state": state, "iiko_turnover": amount}
    return result


async def history_batch(pool, card, start, end, *, save_records, recalc_summary, apply=False,
                        fetch=None, clock=datetime, preview_totals=False):
    """Report one result per day; write only to still-empty, active restaurant dates."""
    if apply and preview_totals:
        raise SyncError("Предпросмотр суммы не допускает запись.")
    days = history_days(start, end, clock.now(CLOCK).date())
    key = card.restaurant_key

    async def occupied(conn):
        return {r["sale_date"] for r in await conn.fetch(_OCCUPIED, key, start, end)}

    async with pool.acquire() as conn:
        if not await conn.fetchval(RESTAURANT_ACTIVE, key) or not await conn.fetchval(CARD_IDENTITY, key, *card.identity):
            return ({day: {"state": "inactive_or_changed", "iiko_turnover": None} for day in days}
                    if preview_totals else {day: "inactive_or_changed" for day in days})
        existing = await occupied(conn)
        if len(existing) == len(days):
            return _preview_days(days, existing, {}, totals=preview_totals)
        if await active_pause_until(conn) is not None:
            raise SyncError("История не загружается во время общей паузы iiko.")
    if fetch is None:
        def fetch(point, first, last):
            return fetch_card_sales_range(point, first, last, stop_on_throttle=True)
    # Leave the connection and transaction before the external call.
    snapshots = await asyncio.wait_for(asyncio.to_thread(fetch, card, start, end), timeout=58)
    if set(snapshots) != set(days):
        raise SyncError("Ответ iiko не соответствует запрошенному диапазону.")
    if not apply:
        return _preview_days(days, existing, snapshots, totals=preview_totals)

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
        changed = sorted(day for day, state in result.items() if state == "imported")
        if changed:
            await recalc_summary(conn, key, sale_dates=changed)
        return result
