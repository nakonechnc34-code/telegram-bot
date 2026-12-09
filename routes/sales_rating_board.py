"""Authenticated, read-only view over materialized sales ratings."""

import json
from datetime import date, datetime, timedelta

from aiohttp import web
from asyncpg.exceptions import UndefinedTableError

import db
from utils.sales_restaurant_status import active_sql
from utils import iiko_rating_worker as facts
from utils.iiko_sales_worker import ACTIVE_CARD_RESTAURANTS, CLOCK


def _reply(data, status=200):
    return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})


def parse(body, today):
    if type(body) is not dict or set(body) != {"category", "date_from", "date_to", "restaurant_keys"}:
        raise ValueError
    category, raw_start, raw_end, keys = (body[k] for k in ("category", "date_from", "date_to", "restaurant_keys"))
    if type(category) is not str or category not in facts.KEYS or type(keys) is not list or len(keys) > 100:
        raise ValueError
    if any(type(k) is not str or not 1 <= len(k) <= 150 or k.strip() != k or not k.isprintable() for k in keys):
        raise ValueError
    if len(set(keys)) != len(keys):
        raise ValueError
    first, last = date.fromisoformat(raw_start), date.fromisoformat(raw_end)
    if (first.isoformat() != raw_start or last.isoformat() != raw_end
            or not today - timedelta(days=facts.LOOKBACK-1) <= first <= last <= today):
        raise ValueError
    return category, first, last, keys


def summarize(directory, rows, versions, category, days):
    data = {}
    for row in rows:
        key = row["restaurant_key"]
        if key not in directory or versions.get(key) != row["fingerprint"]:
            continue
        value = facts.object_value(row["quantities"]).get(category)
        partial = isinstance(value, dict)
        n = value.get("confirmed_quantity") if partial else value
        checked, attempted = row.get("checked_at"), row.get("last_attempt_at")
        if type(n) is int and abs(n) <= 10_000_000:
            data[key, row["sale_date"]] = (n, partial, checked if attempted and checked and attempted > checked else None)
    result = []
    for key, name in directory.items():
        counts = [data.get((key, day)) for day in days]
        entry = {"key": key, "name": name, "quantity": None}
        if counts and all(c is not None for c in counts):
            value = sum(c[0] for c in counts)
            stale = [c[2] for c in counts if c[2] is not None]
            partial = any(c[1] for c in counts)
            if stale:
                entry.update(last_known_quantity=value, stale_since=min(stale).isoformat())
            elif partial:
                entry["confirmed_quantity"] = value
            else:
                entry["quantity"] = value
            if partial:
                entry["partial"] = True
        result.append(entry)
    result.sort(key=lambda row: (row["quantity"] is None, -(row["quantity"] or 0), row["name"].casefold()))
    return result


async def board(request, allowed):
    if request.content_type != "application/json":
        return _reply({"error": "Ожидается JSON."}, 415)
    raw = bytearray()
    async for part in request.content.iter_chunked(1024):
        if len(raw) + len(part) > 16000:
            return _reply({"error": "Запрос слишком большой."}, 413)
        raw.extend(part)
    try:
        category, first, last, keys = parse(json.loads(raw), datetime.now(CLOCK).date())
    except (ValueError, TypeError, RecursionError):
        return _reply({"error": "Выбери категорию и период в пределах последних 30 дней."}, 400)
    if set(keys) - set(allowed):
        return _reply({"error": "Один из ресторанов недоступен."}, 403)
    selected = keys or allowed
    days = [first + timedelta(days=n) for n in range((last-first).days+1)]
    try:
        async with db.get_pool(request.app).acquire() as conn:
            async with conn.transaction(isolation="repeatable_read", readonly=True):
                configured = await conn.fetch(ACTIVE_CARD_RESTAURANTS + " AND r.key=ANY($1::text[])", selected)
                directory = {r["key"]: r["name"] for r in await conn.fetch(
                    "SELECT key,name FROM restaurants WHERE key=ANY($1::text[]) "
                    f"AND {active_sql()} "
                    "AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'", selected)}
                mapping, groups = await facts.configuration(conn)
                versions = {r["key"]: facts.fingerprint(r, mapping, groups) for r in configured}
                rows = await conn.fetch("""
                    SELECT restaurant_key,sale_date,fingerprint,quantities,checked_at,last_attempt_at
                    FROM sales_rating_daily_facts WHERE restaurant_key=ANY($1::text[]) AND sale_date BETWEEN $2 AND $3
                """, list(directory), first, last)
                goal = await conn.fetchval("""
                    SELECT CASE WHEN count(goal)=count(*) THEN sum(goal) ELSE NULL END
                    FROM (
                        SELECT ((SELECT to_jsonb(g)->>($2::text)
                          FROM sales_rating_goal_versions g WHERE effective_from <= d.day
                          ORDER BY effective_from DESC LIMIT 1))::integer AS goal
                        FROM unnest($1::date[]) AS d(day)
                    ) day_goals
                """, days, category)
    except UndefinedTableError:
        return _reply({"error": "Рейтинг ещё недоступен."}, 503)
    return _reply({"success": True, "category": category, "period_goal": goal,
                   "configured": category in groups and "Зал" in mapping.values(),
                   "rows": summarize(directory, rows, versions, category, days)})
