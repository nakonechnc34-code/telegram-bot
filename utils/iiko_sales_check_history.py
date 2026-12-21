"""Fill verified payment check counts in existing iiko snapshots, never reimport sales."""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from scripts.check_iiko_sales_access import ProbeError
from utils import iiko_sales
from utils.iiko_sales_resync import active_pause_until
from utils.iiko_sales_worker import ACTIVE_CARD_RESTAURANTS, CARD_IDENTITY, CLOCK, RESTAURANT_ACTIVE

logger = logging.getLogger(__name__)
CHECK_COUNT = "check_count"
HOURLY = "iiko_hour_checks_contribution"
VERIFIED = "iiko_verified_payment_checks"
MAX_COUNT = 2147483647
REQUEST_GAP = 30

_CANDIDATES = """
SELECT s.restaurant_key, s.sale_date,
       bool_or(NOT (COALESCE(sr.extra_data::jsonb,'{}'::jsonb) ? 'check_count')) AS missing_checks,
       bool_and(COALESCE(sr.extra_data::jsonb,'{}'::jsonb) ? 'iiko_hour_checks_contribution') AS has_hourly
FROM sales_iiko_snapshots s
JOIN sales_imports i ON i.id=s.import_id AND i.status='completed'
JOIN sales_records sr ON sr.import_id=s.import_id
 AND sr.restaurant_key=s.restaurant_key AND sr.sale_date=s.sale_date
WHERE s.restaurant_key=ANY($1::text[]) AND s.sale_date<$2
AND ($3::date IS NULL OR s.sale_date >= $3) AND ($4::date IS NULL OR s.sale_date <= $4)
GROUP BY s.restaurant_key,s.sale_date
ORDER BY s.restaurant_key,s.sale_date DESC
"""


def _count(value):
    return value if type(value) is int and 0 <= value <= MAX_COUNT else None


def _key(hour, payment):
    if type(hour) is not int or not 0 <= hour <= 23 or not isinstance(payment, str) or not payment.strip():
        raise ValueError
    return hour, payment


def _updates(saved, fetched):
    """Match every saved row and every hourly count, or don't write anything."""
    if not saved or not fetched:
        return None
    remote = {}
    local = {}
    per_hour = defaultdict(lambda: [0, 0])
    try:
        for row in fetched:
            key = _key(row["opening_hour"], row["payment_method"])
            amount, count = row["total_amount"], _count(row.get(VERIFIED))
            if key in remote or not isinstance(amount, Decimal) or not amount.is_finite() or count is None:
                return None
            remote[key] = (amount, count)
        updates = []
        for row in saved:
            extra = row["extra_data"]
            if isinstance(extra, str):
                extra = json.loads(extra)
            if not isinstance(extra, dict) or extra.get("iiko_confirmed_empty"):
                return None
            key = _key(extra.get("opening_hour"), row["payment_method"])
            if key in local or key not in remote or remote[key][0] != row["total_amount"]:
                return None
            local[key] = row["id"]
            count = remote[key][1]
            stored = _count(extra.get(CHECK_COUNT, extra.get(HOURLY)))
            if stored is None or (CHECK_COUNT in extra and stored != count):
                return None
            per_hour[key[0]][0] += stored
            per_hour[key[0]][1] += count
            if CHECK_COUNT not in extra:
                updates.append((row["id"], count))
        if local.keys() != remote.keys() or any(old != new for old, new in per_hour.values()):
            return None
        return updates
    except (ValueError, KeyError, TypeError):
        return None


def _windows(days):
    """Cover sparse candidate dates with contiguous provider windows <= 7 calendar days."""
    days = sorted(set(days), reverse=True)
    group = []
    for day in days:
        if group and (group[0] - day).days > 6:
            yield group
            group = []
        group.append(day)
    if group:
        yield group


async def _write_day(pool, card, day, remote):
    if not remote or any(VERIFIED not in row for row in remote):
        return "unconfirmed"
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL lock_timeout='5s'")
        # Use the same write lock as imports, replacements and manual resync.
        await conn.execute("SELECT pg_advisory_xact_lock(814726,1)")
        key = card.restaurant_key
        if not await conn.fetchval(RESTAURANT_ACTIVE + " FOR SHARE", key) or not await conn.fetchval(
                CARD_IDENTITY + " FOR SHARE", key, *card.identity):
            return "changed"
        current = await conn.fetchval("""
            SELECT s.import_id FROM sales_iiko_snapshots s
            JOIN sales_imports i ON i.id=s.import_id AND i.status='completed'
            WHERE s.restaurant_key=$1 AND s.sale_date=$2 FOR UPDATE OF s, i
        """, key, day)
        if current is None:
            return "changed"
        rows = await conn.fetch("""
            SELECT id, import_id, payment_method, total_amount, extra_data
              FROM sales_records WHERE restaurant_key=$1 AND sale_date=$2 ORDER BY id FOR UPDATE
        """, key, day)
        if any(row["import_id"] != current for row in rows):
            return "changed"
        updates = _updates(rows, remote)
        if updates is None:
            return "unconfirmed"
        if not updates:
            return "already"
        await conn.executemany("""
            UPDATE sales_records
               SET extra_data=jsonb_set(extra_data::jsonb,'{check_count}',to_jsonb($2::integer),true)
             WHERE id=$1 AND import_id=$3 AND restaurant_key=$4 AND sale_date=$5
               AND NOT (extra_data::jsonb ? 'check_count')
        """, [(row_id, count, current, key, day) for row_id, count in updates])
        # Do not change timestamps/cache revision of turnover or replace the import.
        return "filled"


class Job:
    """One explicit, bounded-pacing job on the Sales process. Reruns skip filled days."""

    def __init__(self):
        self.task = None
        self.progress = {"state": "idle"}
        self.resume_at = None

    def start(self, pool, first, last, actor, *, restaurant_key=None):
        if (self.task and not self.task.done()
                or self.resume_at is not None and datetime.now(CLOCK) < self.resume_at):
            return False
        self.progress = dict(state="running", candidates=0, filled=0, already=0, changed=0, unconfirmed=0, no_hourly=0)
        self.task = asyncio.create_task(self._run(pool, first, last, actor, restaurant_key=restaurant_key))
        return True

    async def stop(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.progress["state"] = "stopped"
            # A cancelled to_thread call may still be finishing at the provider.
            self.resume_at = max(self.resume_at or datetime.now(CLOCK), datetime.now(CLOCK) + timedelta(seconds=60))
            self.progress["paused_until"] = self.resume_at.isoformat()

    async def _run(self, pool, first, last, actor, *, restaurant_key=None):
        p = self.progress
        try:
            async with pool.acquire() as conn:
                cards = await conn.fetch(ACTIVE_CARD_RESTAURANTS)
                identities = defaultdict(list)
                for card in cards:
                    i = card["iiko_name"].strip().casefold(), card["iiko_code"].strip().casefold()
                    if all(i):
                        identities[i].append(card)
                cards = {items[0]["key"]: items[0] for items in identities.values() if len(items) == 1}
                if restaurant_key is not None:
                    # Reject a missing, closed or ambiguously mapped restaurant before contacting iiko.
                    if restaurant_key not in cards:
                        p["state"] = "restaurant_unavailable"
                        return
                    cards = {restaurant_key: cards[restaurant_key]}
                rows = await conn.fetch(_CANDIDATES, list(cards), datetime.now(CLOCK).date(), first, last)
            p["no_hourly"] = sum(row["missing_checks"] and not row["has_hourly"] for row in rows)
            rows = [row for row in rows if row["missing_checks"] and row["has_hourly"]]
            p["candidates"] = len(rows)
            by_key = defaultdict(list)
            for row in rows:
                by_key[row["restaurant_key"]].append(row["sale_date"])
            # Newest windows first across the network; one request sequence at a time.
            batches = sorted(((days[0], k, days) for k, dates in by_key.items() for days in _windows(dates)),
                             reverse=True)
            for index, (_, key, days) in enumerate(batches):
                if index:
                    await asyncio.sleep(REQUEST_GAP)
                async with pool.acquire() as conn:
                    pause = await active_pause_until(conn)
                if pause:
                    self.resume_at = pause
                    p.update(state="paused", paused_until=pause.isoformat())
                    break
                row = cards[key]
                card = iiko_sales.RestaurantCard(key, row["iiko_name"], row["iiko_code"])
                try:
                    remote = await asyncio.wait_for(asyncio.to_thread(
                        iiko_sales.fetch_card_sales_range, card, days[-1], days[0],
                        with_metrics=True, with_channel_checks=True, stop_on_throttle=True,
                    ), timeout=58)
                except (ProbeError, TimeoutError) as error:
                    retry = getattr(error, "retry_after_seconds", None)
                    p["state"] = "provider_stopped"
                    if getattr(error, "status", None) == 429 or getattr(error, "retry_after", False):
                        seconds = retry if type(retry) is int and 0 < retry < 86400 else 0
                        self.resume_at = datetime.now(CLOCK) + timedelta(seconds=max(1800, seconds))
                        p["paused_until"] = self.resume_at.isoformat()
                    break
                for day in days:
                    p[await _write_day(pool, card, day, remote.get(day, []))] += 1
            if p["state"] == "running":
                p["state"] = "finished"
        except asyncio.CancelledError:
            p["state"] = "stopped"
            raise
        except Exception:
            p["state"] = "failed"
            logger.exception("Sales check history stopped")
        finally:
            logger.info("Sales check history actor=%s state=%s candidates=%s filled=%s",
                        actor, p["state"], p["candidates"], p["filled"])
