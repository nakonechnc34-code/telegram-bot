"""Explicit, atomic repair for iiko-owned records on one closed business day."""

from decimal import Decimal
import asyncio
import os
from uuid import uuid4

from utils import iiko_sales as iiko
from utils.iiko_sales_worker import ACTIVE_CARD_RESTAURANTS, CARD_IDENTITY, RESTAURANT_ACTIVE, _fingerprint, _store_snapshot


class ResyncConflict(Exception):
    pass


async def _baseline(conn, key, day):
    return dict(await conn.fetchrow("""
        SELECT s.import_id, s.fingerprint,
            COUNT(r.id) AS row_count, MAX(r.id) AS latest_id, SUM(r.total_amount) AS revenue,
            COUNT(r.id) FILTER (WHERE r.import_id IS DISTINCT FROM s.import_id) AS other_rows
        FROM (SELECT $1::text AS restaurant_key, $2::date AS sale_date) q
        LEFT JOIN sales_iiko_snapshots s USING (restaurant_key, sale_date)
        LEFT JOIN sales_records r USING (restaurant_key, sale_date)
        GROUP BY s.import_id, s.fingerprint
        """, key, day))


def _plan(cards, baselines, snapshots, day):
    preview = []
    for card, label in cards:
        key = card.restaurant_key
        before, rows = baselines[key], snapshots[key]
        status = "ready"
        if before["fingerprint"] and before["import_id"] is None:
            status = "deleted"
        elif not rows:
            status = "empty"
        elif before["fingerprint"] and ":" in before["fingerprint"] and not all(
                row.get("iiko_hour_checks_contribution") is not None
                and row.get("iiko_hour_discount_contribution") is not None for row in rows):
            status = "missing_metrics"
        elif before["other_rows"]:
            status = "replace_file"
        preview.append({
            "name": label, "restaurant_key": key, "iiko_name": card.name, "iiko_code": card.code,
            "before": None if before["revenue"] is None else str(before["revenue"]),
            "after": str(sum((row["total_amount"] for row in rows), Decimal(0))) if rows else None,
            "status": status,
        })
    # Reordering the provider's report must not invalidate an otherwise identical preview.
    version = _fingerprint([day, [(card.restaurant_key, label, card.identity,
                                  baselines[card.restaurant_key],
                                  sorted(snapshots[card.restaurant_key], key=_fingerprint))
                                 for card, label in cards]])
    return preview, version


async def resync(pool, keys, day, *, actor_id, version=None, save_records, recalc_summary, fetch=None):
    if fetch is None:
        fetch = iiko.fetch_card_sales_range
    ordered_keys = sorted(keys)
    async with pool.acquire() as conn:
        rows = await conn.fetch(ACTIVE_CARD_RESTAURANTS + " AND r.key=ANY($1::text[]) ORDER BY r.key", ordered_keys)
        if [r["key"] for r in rows] != ordered_keys:
            raise ResyncConflict("Не у всех выбранных ресторанов есть действующая карточка iiko.")
        cards = [(iiko.RestaurantCard(row["key"], row["iiko_name"], row["iiko_code"]), row["name"]) for row in rows]
        identities = {(card.name.strip().casefold(), card.code.strip().casefold()) for card, _ in cards}
        if len(identities) != len(cards):
            raise ResyncConflict("Две карточки указывают на одну точку iiko. Сначала исправьте сопоставление.")
        before = {key: await _baseline(conn, key, day) for key in ordered_keys}

    with_metrics = os.getenv(iiko.CARD_METRICS_ENV, "").lower() == "true"

    async def read(card):
        return await asyncio.to_thread(fetch, card, day, day, with_metrics=with_metrics)

    responses = await asyncio.wait_for(asyncio.gather(*(read(card) for card, _ in cards)), timeout=58)
    if any(set(response) != {day} for response in responses):
        raise iiko.SyncError("Ответ iiko не соответствует выбранной дате.")
    snapshots = {key: response[day] for key, response in zip(ordered_keys, responses)}
    preview, exact = _plan(cards, before, snapshots, day)
    can_apply = all(row["status"] in {"ready", "replace_file"} for row in preview)
    if version is None:
        return {"rows": preview, "version": exact if can_apply else None, "applied": False}
    if not can_apply or exact != version:
        raise ResyncConflict("Продажи или ответ iiko изменились. Сделайте новый предпросмотр.")

    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '5s'")
        await conn.execute("SELECT pg_advisory_xact_lock(814726, 1)")
        # Keep a slower scheduled read from overwriting an explicitly repaired day.
        await conn.execute("""
            UPDATE sales_iiko_schedule SET attempt_id=$2, state='manual_resync', updated_at=NOW()
            WHERE restaurant_key=ANY($1::text[]) AND state='running'
            """, ordered_keys, uuid4())
        for card, _ in cards:
            key = card.restaurant_key
            if (not await conn.fetchval(RESTAURANT_ACTIVE + " FOR NO KEY UPDATE", key)
                    or not await conn.fetchval(CARD_IDENTITY + " FOR SHARE", key, *card.identity)
                    or await _baseline(conn, key, day) != before[key]):
                raise ResyncConflict("Карточка или продажи изменились. Сделайте новый предпросмотр.")
        for row in preview:
            key = row["restaurant_key"]
            if before[key]["other_rows"]:
                # Preserve a restorable copy, then replace only foreign-source
                # rows of the confirmed restaurant/day, in the same transaction.
                await conn.execute("""
                    WITH removed AS (
                        DELETE FROM sales_records r
                        WHERE r.restaurant_key=$1 AND r.sale_date=$2 AND r.import_id IS DISTINCT FROM $3
                        RETURNING r.*
                    )
                    INSERT INTO sales_iiko_replaced_records
                         (original_id, restaurant_key, sale_date, replaced_by, original_row)
                    SELECT old.id, old.restaurant_key, old.sale_date, $4, to_jsonb(old)
                    FROM removed old
                    """, key, day, before[key]["import_id"], actor_id)
            state = await _store_snapshot(conn, key, day, snapshots[key], save_records)
            if state not in {"imported", "unchanged"}:
                raise ResyncConflict("Замена не выполнена. Ни одна выбранная точка не изменена.")
            if state == "imported" or before[key]["other_rows"]:
                await recalc_summary(conn, key)
            row["status"] = state
    return {"rows": preview, "applied": True}
