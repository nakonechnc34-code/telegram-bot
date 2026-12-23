"""Opt-in iiko imports. Sales writes share a lock with manual Excel uploads."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from datetime import datetime
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from scripts.check_iiko_sales_access import ProbeError, ProbeHTTPError
from utils.iiko_sales import (
    INTERVAL_SECONDS, RestaurantCard, fetch_card_sales, fetch_snapshot, read_verified_card_mapping,
)

from utils.sales_restaurant_status import active_sql

RESTAURANT_ACTIVE = f"""
    SELECT key FROM restaurants WHERE key=$1 AND {active_sql()}
    AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'
"""
CLOCK = ZoneInfo("Europe/Moscow")
FAST_CARD_ENV = "IIKO_SALES_FAST_RESTAURANT_KEY"
FAST_NETWORK_ENV = "IIKO_SALES_FAST_ALL"
_NETWORK_START_GAP_SECONDS = 10
_NETWORK_RECOVERY_GAPS = (25, 16)
_NETWORK_TRANSIENT_ERRORS = {500, 502, 503, 504}
_NETWORK_BACKOFF_SECONDS = 90
FAST_INTERVAL_SECONDS = 60
NETWORK_INTERVAL_SECONDS = 180
_MINIMUM_LEASE_SECONDS = 120
_RATE_LIMIT_PAUSE_SECONDS = 1800


def _card_interval(key, fast_key, fast_all=False):
    if fast_all:
        return NETWORK_INTERVAL_SECONDS
    return FAST_INTERVAL_SECONDS if fast_key and key == fast_key else INTERVAL_SECONDS


class _StartPacer:
    """Pace a serial network sweep; it starts in recovery mode even after restart."""

    def __init__(self, *, clock=time.monotonic, sleep=asyncio.sleep):
        self._clock = clock
        self._sleep = sleep
        self._next_start = None
        self._recovery_successes = 0
        self._transient_streak = 0

    async def wait(self):
        if self._next_start is not None:
            delay = self._next_start - self._clock()
            if delay > 0:
                await self._sleep(delay)
        self._next_start = self._clock() + _NETWORK_START_GAP_SECONDS

    def _delay(self, seconds):
        self._next_start = max(self._next_start or 0, self._clock() + seconds)

    def succeeded(self):
        self._transient_streak = 0
        if self._recovery_successes < len(_NETWORK_RECOVERY_GAPS):
            self._delay(_NETWORK_RECOVERY_GAPS[self._recovery_successes])
            self._recovery_successes += 1

    def failed(self, *, status=None, limited=False):
        if limited:
            # The durable DB pause is the source of truth for the deadline.
            self._recovery_successes = 0
            self._transient_streak = 0
            return
        transient = status in _NETWORK_TRANSIENT_ERRORS
        self._transient_streak = self._transient_streak + 1 if transient else 0
        recovering = self._recovery_successes < len(_NETWORK_RECOVERY_GAPS)
        if self._transient_streak >= 3 or recovering:
            self._delay(_NETWORK_BACKOFF_SECONDS)
            self._recovery_successes = 0
            self._transient_streak = 0


CARD_IDENTITY = """
    SELECT 1 FROM restaurant_integrations WHERE restaurant_key=$1 AND iiko_name=$2 AND iiko_code=$3
"""

ACTIVE_CARD_RESTAURANTS = f"""
    SELECT r.key, r.name, ri.iiko_name, ri.iiko_code
      FROM restaurants r JOIN restaurant_integrations ri ON ri.restaurant_key = r.key
     WHERE {active_sql('r.force_status')}
       AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
       AND ri.iiko_name IS NOT NULL AND ri.iiko_code IS NOT NULL
"""


async def configured_cards(pool):
    async with pool.acquire() as conn:
        rows = await conn.fetch(ACTIVE_CARD_RESTAURANTS + " ORDER BY r.key")
    return tuple(RestaurantCard(row["key"], row["iiko_name"], row["iiko_code"]) for row in rows)


async def card_mappings(pool):
    async with pool.acquire() as conn:
        rows = await conn.fetch(f"""
            SELECT r.key, ri.iiko_name, ri.iiko_code, v.mapping_sha256, v.card_mapping::text AS mapping
            FROM sales_iiko_verified v JOIN restaurants r ON r.key=v.restaurant_key
            JOIN restaurant_integrations ri ON ri.restaurant_key=r.key
            WHERE v.card_mapping IS NOT NULL AND {active_sql('r.force_status')}
              AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
            ORDER BY r.key
        """)
    return tuple(pilot for row in rows if (pilot := read_verified_card_mapping(
        row["mapping"], row["key"], row["iiko_name"], row["iiko_code"], row["mapping_sha256"],
    )) is not None)



async def _claim(pool, key, mapping_sha256, card_identity, *, interval=INTERVAL_SECONDS):
    attempt = uuid4()
    name, code = card_identity or (None, None)
    async with pool.acquire() as conn:
        return await conn.fetchval(
            """
            INSERT INTO sales_iiko_schedule (restaurant_key,next_attempt,attempt_id,state,updated_at)
            SELECT key,NOW()+make_interval(secs=>$2),$3,'running',NOW()
              FROM (""" + RESTAURANT_ACTIVE + """) r
            WHERE ($4::text IS NULL OR EXISTS (SELECT 1 FROM sales_iiko_verified v
                                              WHERE v.restaurant_key=r.key AND v.mapping_sha256=$4))
              AND ($5::text IS NULL OR EXISTS (SELECT 1 FROM restaurant_integrations ri
                        WHERE ri.restaurant_key=r.key AND ri.iiko_name=$5 AND ri.iiko_code=$6))
              AND NOT EXISTS (SELECT 1 FROM sales_iiko_schedule limited
                              WHERE limited.state='rate_limited' AND limited.next_attempt>NOW())
            ON CONFLICT (restaurant_key) DO UPDATE SET
                next_attempt=EXCLUDED.next_attempt, attempt_id=EXCLUDED.attempt_id,
                state='running', updated_at=NOW()
            WHERE sales_iiko_schedule.next_attempt<=NOW()
            RETURNING attempt_id
            """, key, max(_MINIMUM_LEASE_SECONDS, interval), attempt, mapping_sha256, name, code,
        )


async def _finish(conn, key, attempt, state, *, success=False, defer=False,
                  interval=INTERVAL_SECONDS, cooldown=0):
    await conn.execute("""
        UPDATE sales_iiko_schedule
        SET state=$3, updated_at=NOW(), last_success=CASE WHEN $4 THEN NOW() ELSE last_success END,
            next_attempt=GREATEST(updated_at+make_interval(secs=>$5),
                                  NOW()+make_interval(secs=>$6))
        WHERE restaurant_key=$1 AND attempt_id=$2
        """, key, attempt, state, success, interval, max(cooldown, _RATE_LIMIT_PAUSE_SECONDS if defer else 0))


def _fingerprint(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


async def _store_snapshot(conn, key, day, rows, save_records, *, observed_at=None,
                          confirm_empty=False):
    empty = not rows
    if empty and not confirm_empty:
        return "empty"
    observed_at = observed_at or datetime.now(CLOCK)
    source = await conn.fetchrow("""
        SELECT import_id,fingerprint FROM sales_iiko_snapshots
        WHERE restaurant_key=$1 AND sale_date=$2
        """, key, day)
    previous = source["import_id"] if source else None
    if source and previous is None:
        return "empty" if empty else "deleted"
    if await conn.fetchval("""
        SELECT EXISTS(SELECT 1 FROM sales_records WHERE restaurant_key=$1 AND sale_date=$2
          AND import_id IS DISTINCT FROM $3)
        """, key, day, previous):
        return "empty" if empty else "excel"
    stored_fingerprint = source["fingerprint"] if source else ""
    if empty:
        # A validated empty report establishes zero only when no stronger
        # snapshot exists. Never zero out previously imported revenue, refresh
        # its timestamp, or overrule a deleted snapshot or an Excel report.
        if source and not stored_fingerprint.startswith("confirmed-empty:"):
            return "empty"
        rows = [{"opening_hour": 0, "payment_method": None, "total_amount": Decimal("0.00"),
                 "iiko_hour_checks_contribution": 0, "iiko_hour_discount_contribution": "0.00"}]
    # Contributions come from a separate report without payment grouping.
    # Do not turn them into payment-row quantities or discounts.
    raw_rows = rows
    rows = [
        {"sale_date": day, "opening_hour": row["opening_hour"], "payment_method": row["payment_method"],
         "total_amount": row["total_amount"], "quantity": None, "discount_amount": None}
        for row in raw_rows
    ]
    revenue_fingerprint = _fingerprint(rows)
    check_key, discount_key = "iiko_hour_checks_contribution", "iiko_hour_discount_contribution"
    has_metrics = all(check_key in row and discount_key in row for row in raw_rows)
    if has_metrics:
        for output, original in zip(rows, raw_rows):
            output.update({check_key: original[check_key], discount_key: original[discount_key]})
    fingerprint = revenue_fingerprint + ":" + _fingerprint(rows) if has_metrics else revenue_fingerprint
    # Write only complete verified hours. Never assign a payment count to
    # one row of a partially verified hour, or use hourly contributions as counts.
    check_count_key = "iiko_verified_payment_checks"
    by_hour = {}
    if has_metrics and not empty:
        for index, row in enumerate(raw_rows):
            by_hour.setdefault(row["opening_hour"], []).append(index)
    checked_indices = []
    for indices in by_hour.values():
        values = [raw_rows[index].get(check_count_key) for index in indices]
        total = [raw_rows[index][check_key] for index in indices]
        if (all(type(v) is int and 0 <= v <= 2147483647 for v in values + total)
                and not any(raw_rows[index].get("iiko_payment_checks_rejected") for index in indices)
                and sum(values) == sum(total)):
            checked_indices.extend(indices)
    has_channel_checks = bool(checked_indices)
    if has_channel_checks:
        for index in checked_indices:
            rows[index]["check_count"] = raw_rows[index][check_count_key]
        fingerprint += ":" + _fingerprint(rows)
    if empty:
        fingerprint = "confirmed-empty:" + fingerprint
        rows[0].update(iiko_confirmed_empty=True, check_count=0)
    retain_metrics = (not has_metrics and stored_fingerprint.startswith(revenue_fingerprint + ":")
                      or has_metrics and not has_channel_checks
                      and not any(row.get("iiko_payment_checks_rejected") for row in raw_rows)
                      and stored_fingerprint.startswith(fingerprint + ":"))
    if source and (stored_fingerprint == fingerprint or retain_metrics) and await conn.fetchval("""
        SELECT EXISTS (SELECT 1 FROM sales_records WHERE restaurant_key=$1 AND sale_date=$2 AND import_id=$3)
        """, key, day, previous):
        await conn.execute("""
            UPDATE sales_iiko_snapshots SET observed_at=GREATEST(observed_at,$3)
            WHERE restaurant_key=$1 AND sale_date=$2
        """, key, day, observed_at)
        return "unchanged"
    if previous is None:
        previous = await conn.fetchval("""
            INSERT INTO sales_imports (restaurant_key,filename,file_path,status,rows_count,processed_at)
            VALUES ($1,'Автоимпорт iikoCloud','', 'completed',$2,NOW()) RETURNING id
            """, key, len(rows))
        await conn.execute("""
            INSERT INTO sales_iiko_snapshots (restaurant_key,sale_date,import_id,fingerprint,observed_at)
            VALUES ($1,$2,$3,$4,$5)
            """, key, day, previous, fingerprint, observed_at)
    else:
        await conn.execute("""
            DELETE FROM sales_records WHERE restaurant_key=$1 AND sale_date=$2 AND import_id=$3
            """, key, day, previous)
        await conn.execute("""
            UPDATE sales_imports SET status='completed',rows_count=$2,processed_at=NOW() WHERE id=$1
            """, previous, len(rows))
        await conn.execute("""
            UPDATE sales_iiko_snapshots SET fingerprint=$3,observed_at=$4 WHERE restaurant_key=$1 AND sale_date=$2
            """, key, day, fingerprint, observed_at)
    await save_records(conn, previous, key, rows)
    return "imported"


async def _save(pool, key, mapping_sha256, card_identity, attempt, snapshots, *, save_records, recalc_summary, interval=INTERVAL_SECONDS, observed_at=None):
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SET LOCAL lock_timeout = '5s'")
            await conn.execute("SELECT pg_advisory_xact_lock(814726, 1)")
            # Protect against a delayed/expired run overwriting a newer run.
            lease = await conn.fetchval(
                """SELECT attempt_id FROM sales_iiko_schedule
                WHERE restaurant_key=$1 AND next_attempt > NOW() FOR UPDATE""", key,
            )
            if lease != attempt:
                return "expired"
            if mapping_sha256 is not None and not await conn.fetchval("""SELECT 1 FROM sales_iiko_verified
                WHERE restaurant_key=$1 AND mapping_sha256=$2 FOR SHARE""", key, mapping_sha256):
                state = "not_verified"
            elif not await conn.fetchval(RESTAURANT_ACTIVE + " FOR NO KEY UPDATE", key):
                state = "inactive"
            elif card_identity and not await conn.fetchval(CARD_IDENTITY + " FOR SHARE", key, *card_identity):
                state = "not_verified"
            else:
                # This path is the verified, department-scoped card report.
                # Timeouts/malformed responses raise before reaching the writer.
                # Legacy pilot and manual backfill empty results remain unchanged.
                confirm_empty = card_identity is not None and mapping_sha256 is None
                results = {day: await _store_snapshot(
                    conn, key, day, rows, save_records, observed_at=observed_at,
                    confirm_empty=confirm_empty) for day, rows in snapshots.items()}
                states = set(results.values())
                state = next((state for state in ("imported", "unchanged", "excel", "deleted") if state in states), "empty")
                changed_dates = sorted(day for day, result in results.items() if result == "imported")
                if changed_dates:
                    await recalc_summary(conn, key, sale_dates=changed_dates)
            await _finish(conn, key, attempt, state, success=state in {"imported","unchanged"},
                          interval=interval)
            return state


async def run_once(pool, pilot, day, *, save_records, recalc_summary, fetch=fetch_snapshot):
    card_identity = (pilot.organization_name, pilot.department_value) if pilot.card_bound else None
    return await _run(pool, pilot.restaurant_key, pilot.digest, card_identity,
                      lambda: {day: fetch(pilot, day)}, save_records=save_records, recalc_summary=recalc_summary)


async def run_card_once(pool, card, day, *, save_records, recalc_summary, fetch=None,
                        interval=INTERVAL_SECONDS, pacer=None):
    if fetch is None:
        fetch = (lambda point, date: fetch_card_sales(point, date, stop_on_throttle=True)
                 if interval in {FAST_INTERVAL_SECONDS, NETWORK_INTERVAL_SECONDS} else fetch_card_sales(point, date))
    return await _run(pool, card.restaurant_key, None, card.identity,
                      lambda: fetch(card, day), save_records=save_records, recalc_summary=recalc_summary,
                      interval=interval, pacer=pacer)


def _wait_longer_after_provider_error(error):
    # Not an immediate retry: the existing per-point interval remains in force.
    # Preserve the longer cooldown for throttling, explicit provider waits,
    # authentication and unclassified/validation failures.
    if isinstance(error, TimeoutError):
        return False
    return not (isinstance(error, ProbeHTTPError) and not error.retry_after
                and error.status in {500, 502, 503, 504})


async def _run(pool, key, mapping_sha256, card_identity, fetch, *, save_records, recalc_summary,
               interval=INTERVAL_SECONDS, pacer=None):
    attempt = await _claim(pool, key, mapping_sha256, card_identity, interval=interval)
    if attempt is None:
        return "not_due"
    started = time.monotonic()
    try:
        if pacer is not None:
            await pacer.wait()
            # A different slot could see 429 while this one waits. Read the
            # shared cooldown again immediately before starting an HTTP fetch.
            async with pool.acquire() as conn:
                allowed = await conn.fetchval("""
                    UPDATE sales_iiko_schedule own SET updated_at=clock_timestamp(),
                        next_attempt=GREATEST(own.next_attempt,clock_timestamp()+make_interval(secs=>$3))
                    WHERE own.restaurant_key=$1 AND own.attempt_id=$2 AND own.next_attempt>NOW()
                      AND NOT EXISTS (SELECT 1 FROM sales_iiko_schedule limited
                          WHERE limited.state='rate_limited' AND limited.next_attempt>NOW())
                    RETURNING 1
                """, key, attempt, _MINIMUM_LEASE_SECONDS)
                if allowed is None:
                    await _finish(conn, key, attempt, "rate_paused", interval=interval)
                    pacer.failed(limited=True)
                    return "rate_paused"
            started = time.monotonic()
        # HTTP is outside of a database connection/transaction; do not hold locks over iiko.
        snapshots = await asyncio.wait_for(asyncio.to_thread(fetch), timeout=58)
        observed_at = datetime.now(CLOCK)
        fetched = time.monotonic()
        if pacer is not None:
            pacer.succeeded()
        result = await _save(pool, key, mapping_sha256, card_identity, attempt, snapshots,
                             save_records=save_records, recalc_summary=recalc_summary, interval=interval,
                             observed_at=observed_at)
        logging.info("Sales iiko: restaurant=%r result=%s fetch_ms=%d write_ms=%d",
                     key, result, round((fetched - started) * 1000), round((time.monotonic() - fetched) * 1000))
        return result
    except (ProbeError, TimeoutError) as error:
        defer = _wait_longer_after_provider_error(error)
        status = getattr(error, "status", None)
        limited = status == 429 or bool(getattr(error, "retry_after", False))
        wait = getattr(error, "retry_after_seconds", None) or 0
        # A rate-limit/pause signal protects the shared key, not just this point.
        # Return the existing public state; the schedule uses a distinct state.
        async with pool.acquire() as conn:
            await _finish(conn, key, attempt, "rate_limited" if limited else "provider_error",
                          defer=defer, interval=interval, cooldown=wait)
        if pacer is not None:
            pacer.failed(status=status, limited=limited)
        logging.warning("Sales iiko: restaurant=%r result=provider_error http_status=%s "
                        "extra_cooldown=%s elapsed_ms=%d", key, status,
                        defer, round((time.monotonic() - started) * 1000))
        return "provider_error"
    except Exception:
        async with pool.acquire() as conn:
            await _finish(conn, key, attempt, "internal_error", defer=True, interval=interval)
        raise


async def _run_sweep(mappings, sync_point, *, serial=False):
    if serial:
        for mapping in mappings:
            await sync_point(mapping)
        return
    # Keep two outbound slots. A completed slot takes the next point without
    # waiting for the other slot, while the database still leases each point.
    remaining = iter(mappings)

    async def slot():
        for mapping in remaining:
            await sync_point(mapping)

    await asyncio.gather(slot(), slot())


async def worker(pool, mappings, *, save_records, recalc_summary, card_sync=False, card_import=False):
    logging.info("Sales iiko: card_import=%s card_sync=%s interval=%s seconds", card_import, card_sync, INTERVAL_SECONDS)
    run_point = run_card_once if card_import else run_once
    fast_key = os.getenv(FAST_CARD_ENV, "").strip() if card_import else ""
    fast_all = card_import and os.getenv(FAST_NETWORK_ENV, "").strip().casefold() == "true"
    pacer = _StartPacer() if fast_all else None
    if fast_all:
        logging.info("Sales iiko: network interval=%s seconds start_gap=%s seconds",
                     NETWORK_INTERVAL_SECONDS, _NETWORK_START_GAP_SECONDS)
    elif fast_key:
        logging.info("Sales iiko: pilot restaurant=%r interval=%s seconds", fast_key, FAST_INTERVAL_SECONDS)

    async def sync_point(mapping):
        try:
            options = ({"interval": _card_interval(mapping.restaurant_key, fast_key, fast_all), "pacer": pacer}
                       if card_import else {})
            await run_point(pool, mapping, datetime.now(CLOCK).date(),
                            save_records=save_records, recalc_summary=recalc_summary, **options)
        except Exception as exc:
            # Do not log SQL parameter values, API response details or credentials.
            logging.warning("Sales iiko: internal error type=%s", type(exc).__name__)

    while True:
        # Keep outbound report concurrency bounded. Database leases enforce
        # spacing independently for each restaurant.
        try:
            if card_import:
                active_mappings = await configured_cards(pool)
            elif card_sync:
                active_mappings = await card_mappings(pool)
            else:
                active_mappings = mappings
            await _run_sweep(active_mappings, sync_point, serial=fast_all)
        except Exception as exc:
            logging.warning("Sales iiko: mapping load failed type=%s", type(exc).__name__)
        await asyncio.sleep(2 if fast_all or fast_key else 10)
