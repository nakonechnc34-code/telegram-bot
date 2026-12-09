"""Small, independent rating imports; website reads cache, never calls iiko."""

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timedelta
from time import monotonic
from uuid import uuid4

from scripts.check_iiko_sales_access import ProbeError, ProbeHTTPError
from utils import iiko_rating_cash_check
from utils.iiko_sales_worker import ACTIVE_CARD_RESTAURANTS, CLOCK
from utils.sales_product_rating import CATEGORIES

logger = logging.getLogger(__name__)
INTERVAL = 90
LOOKBACK = 30
FAILED_RETRY = timedelta(minutes=10)
REFRESH_TODAY = timedelta(minutes=45)
REFRESH_YESTERDAY = timedelta(hours=12)
KEYS = {key for key, _ in CATEGORIES}


def object_value(raw):
    obj = json.loads(raw) if isinstance(raw, str) else raw
    return obj if isinstance(obj, dict) else {}


async def configuration(conn):
    raw = await conn.fetchval("SELECT mapping FROM sales_order_type_settings WHERE id=1")
    mapping = {k: v for k, v in object_value(raw).items() if isinstance(k, str) and isinstance(v, str)}
    groups = {r["category"]: {str(uid) for uid in r["product_ids"]}
              for r in await conn.fetch("SELECT category, product_ids FROM sales_rating_product_settings")
              if r["category"] in KEYS and r["product_ids"]}
    return mapping, groups


def fingerprint(card, mapping, groups):
    return hashlib.sha256(json.dumps(
        ["cash-rating-v1", card["iiko_name"], card["iiko_code"], mapping,
         {key: sorted(ids) for key, ids in groups.items()}], sort_keys=True,
        ensure_ascii=False, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()


def pick(cards, snapshots, now):
    """Publish today's rows before filling missing historical ratings."""
    for offset in range(LOOKBACK):
        day = now.date() - timedelta(days=offset)
        ttl = (REFRESH_TODAY, REFRESH_YESTERDAY)[offset] if offset < 2 else None
        due = []
        for card, version in cards:
            row = snapshots.get((card["key"], day))
            if row is None or row["fingerprint"] != version:
                return card, day, version
            checked, attempted = row["checked_at"], row.get("last_attempt_at")
            if attempted is not None and (checked is None or attempted > checked):
                if now - attempted >= FAILED_RETRY:
                    due.append((attempted, card, version))
            elif checked is None:
                return card, day, version
            elif ttl is not None and now - checked >= ttl:
                due.append((checked, card, version))
        if due:
            _, card, version = min(due, key=lambda x: (x[0], x[1]["key"]))
            return card, day, version
    return None


def outcome_summary(results):
    """Report only fixed category names and result codes, not sales or payment details."""
    outcomes = {"preview", "no_cash_receipts", "no_selected_products", "no_product_rows",
                "unmatched_receipts", "ambiguous_payments", "invalid_rows", "invalid_quantity",
                "not_configured", "restaurant_unverified", "fields_missing"}
    return ",".join(
        f"{key}={outcome if type(outcome) is str and outcome in outcomes else 'unknown'}"
        for key in sorted(KEYS & results.keys())
        for outcome in [results[key].get("outcome")]
    )


def quantities(results):
    result = {}
    for key, row in results.items():
        outcome = row.get("outcome")
        if outcome == "preview" and type(row.get("quantity")) is int:
            result[key] = row["quantity"]
        elif outcome == "ambiguous_payments" and type(row.get("confirmed_quantity")) is int:
            result[key] = {"confirmed_quantity": row["confirmed_quantity"]}
        elif outcome in {"no_cash_receipts", "no_selected_products", "no_product_rows"}:
            # A complete parsed report proved no matching cash sales in this category.
            result[key] = 0
        else:
            result[key] = None
    return result


async def run_once(pool, now=None):
    now = now or datetime.now(CLOCK)
    lease = uuid4()
    async with pool.acquire() as conn:
        mapping, groups = await configuration(conn)
        if not groups or "Зал" not in mapping.values():
            return
        cards = tuple((r, fingerprint(r, mapping, groups)) for r in
                      await conn.fetch(ACTIVE_CARD_RESTAURANTS + " ORDER BY r.key"))
        if not cards:
            return
        records = await conn.fetch("""
            -- asyncpg decodes -infinity as a naive datetime, unlike real timestamptz.
            SELECT restaurant_key, sale_date, fingerprint,
                   NULLIF(checked_at, '-infinity'::timestamptz) AS checked_at, last_attempt_at
            FROM sales_rating_daily_facts WHERE sale_date >= $1
        """, now.date() - timedelta(days=LOOKBACK-1))
        target = pick(cards, {(r["restaurant_key"], r["sale_date"]): r for r in records}, now)
        if target is None:
            return
        claimed = await conn.fetchval("""
            INSERT INTO sales_rating_worker_lease(id,next_attempt,attempt_id)
            SELECT 1,NOW()+make_interval(secs=>$2),$1
            WHERE NOT EXISTS (SELECT 1 FROM sales_iiko_schedule WHERE state='rate_limited' AND next_attempt>NOW())
            ON CONFLICT(id) DO UPDATE SET next_attempt=EXCLUDED.next_attempt, attempt_id=EXCLUDED.attempt_id
            WHERE sales_rating_worker_lease.next_attempt<=NOW() RETURNING attempt_id
        """, lease, INTERVAL)
    if claimed != lease:
        return
    card, day, version = target
    started = monotonic()
    age_days = (now.date() - day).days
    try:
        results = await asyncio.to_thread(iiko_rating_cash_check.check_categories,
            card["iiko_name"].strip(), card["iiko_code"].strip(), day, groups, mapping)
    except ProbeError as error:
        throttled = isinstance(error, ProbeHTTPError) and (error.status == 429 or error.retry_after)
        cooldown = max(1800, error.retry_after_seconds or 0) if throttled else 300
        logger.info("Sales rating refresh failed: restaurant=%r age_days=%s elapsed_ms=%.0f http_status=%s cooldown_secs=%s",
                    card["key"], age_days, (monotonic()-started)*1000,
                    error.status if isinstance(error, ProbeHTTPError) else None, min(cooldown, 86400))
        async with pool.acquire() as conn:
            updated = await conn.fetchval("""
                UPDATE sales_rating_worker_lease SET next_attempt=GREATEST(next_attempt,NOW()+make_interval(secs=>$2))
                WHERE id=1 AND attempt_id=$1 RETURNING attempt_id
            """, lease, min(cooldown, 86400))
            if updated == lease and not throttled:
                await conn.execute("""
                    INSERT INTO sales_rating_daily_facts(
                        restaurant_key,sale_date,fingerprint,quantities,checked_at,last_attempt_at)
                    SELECT r.key,$2,$3,'{}'::jsonb,'-infinity'::timestamptz,NOW() FROM restaurants r WHERE r.key=$1
                    ON CONFLICT(restaurant_key,sale_date) DO UPDATE SET
                        last_attempt_at=NOW(),
                        checked_at=CASE WHEN sales_rating_daily_facts.fingerprint=EXCLUDED.fingerprint
                                        THEN sales_rating_daily_facts.checked_at ELSE EXCLUDED.checked_at END,
                        quantities=CASE WHEN sales_rating_daily_facts.fingerprint=EXCLUDED.fingerprint
                                        THEN sales_rating_daily_facts.quantities ELSE EXCLUDED.quantities END,
                        fingerprint=EXCLUDED.fingerprint
                """, card["key"], day, version)
        return
    processed = monotonic()
    facts = quantities(results)
    async with pool.acquire() as conn:
        async with conn.transaction():
            if not await conn.fetchval("SELECT 1 FROM sales_rating_worker_lease WHERE id=1 AND attempt_id=$1 FOR UPDATE", lease):
                logger.info("Sales rating response discarded: restaurant=%r age_days=%s reason=lease_changed",
                            card["key"], age_days)
                return
            # A change in routing or category membership invalidates the response rather than publishing mixed versions.
            current_mapping, current_groups = await configuration(conn)
            current = await conn.fetchrow(ACTIVE_CARD_RESTAURANTS + " AND r.key=$1", card["key"])
            if current is None or version != fingerprint(current, current_mapping, current_groups):
                logger.info("Sales rating response discarded: restaurant=%r age_days=%s reason=settings_changed",
                            card["key"], age_days)
                return
            await conn.execute("""
                INSERT INTO sales_rating_daily_facts(restaurant_key,sale_date,fingerprint,quantities,last_attempt_at)
                VALUES($1,$2,$3,$4::jsonb,NOW())
                ON CONFLICT(restaurant_key,sale_date) DO UPDATE SET
                    fingerprint=EXCLUDED.fingerprint, quantities=EXCLUDED.quantities, checked_at=NOW(), last_attempt_at=NOW()
            """, card["key"], day, version, json.dumps(facts))
            await conn.execute("DELETE FROM sales_rating_daily_facts WHERE sale_date < $1", now.date()-timedelta(days=60))
    logger.info("Sales rating refresh: restaurant=%r age_days=%s fetch_and_calculate_ms=%.0f save_ms=%.0f categories=%s",
                card["key"], age_days, (processed-started)*1000, (monotonic()-processed)*1000,
                outcome_summary(results))


async def worker(pool):
    while True:
        try:
            await run_once(pool)
        except Exception as error:
            logger.warning("Sales rating worker: type=%s", type(error).__name__)
        await asyncio.sleep(INTERVAL)
