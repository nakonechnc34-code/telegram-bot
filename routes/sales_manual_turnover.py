"""Manual Sales actuals in a separate, append-only daily ledger."""
import re
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from aiohttp import web

import db
from utils.sales_restaurant_status import active_sql

MOSCOW = ZoneInfo("Europe/Moscow")
NO_STORE = {"Cache-Control": "no-store"}
AMOUNT = re.compile(r"[0-9]{1,12}(?:[.,][0-9]{1,2})?")
REVISION = re.compile(r"[0-9]{1,19}")


def _error(message, status=400):
    return web.json_response({"error": message}, status=status, headers=NO_STORE)


def _day(value):
    parsed = date.fromisoformat(value)
    if value != parsed.isoformat() or not 2000 <= parsed.year or parsed > datetime.now(MOSCOW).date():
        raise ValueError()
    return parsed


def _save_values(body):
    day = _day(body["day"])
    key, amount, note, revision = (body.get(k) for k in ("restaurant_key", "amount", "note", "revision"))
    if not isinstance(key, str) or not key or len(key) > 200 or "\x00" in key:
        raise ValueError()
    if not isinstance(amount, str) or not AMOUNT.fullmatch(amount):
        raise ValueError()
    if not isinstance(note, str) or not 1 <= len(note.strip()) <= 300 or not note.isprintable():
        raise ValueError()
    if not isinstance(revision, str) or not REVISION.fullmatch(revision) or int(revision) > 2**63 - 1:
        raise ValueError()
    return day, key, Decimal(amount.replace(",", ".")), note.strip(), int(revision)


async def settings(request, *, permitted, scope, is_office):
    user = request["admin"]
    if not permitted(user):
        return _error("Ручной товарооборот недоступен для этой роли.", 403)
    saving = request.method == "POST"
    try:
        if saving:
            day, key, amount, note, wanted_revision = _save_values(await request.json())
        else:
            day = _day(request.query["day"])
    except (ValueError, KeyError, TypeError):
        return _error("Выберите дату не позднее сегодняшней по Москве и проверьте сумму и основание.")
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            allowed = await scope(request, conn, active_only=True)
            if saving:
                if allowed is not None and key not in allowed:
                    return _error("Ресторан недоступен для ручного ввода.", 403)
                # Serialize saves per restaurant and prevent a save across a
                # concurrent change to its operational status.
                restaurant = await conn.fetchrow(f"""
                    SELECT r.key, r.name FROM restaurants r
                    WHERE r.key=$1 AND {active_sql("r.force_status")} FOR NO KEY UPDATE
                """, key)
                if restaurant is None or is_office(restaurant["name"], restaurant["key"]):
                    return _error("Ресторан недоступен для ручного ввода.", 403)
                revision = await conn.fetchval("""
                    SELECT revision FROM sales_manual_turnover
                    WHERE restaurant_key=$1 AND sale_date=$2
                    ORDER BY revision DESC LIMIT 1
                """, key, day)
                if (revision or 0) != wanted_revision:
                    return _error("Запись уже изменилась. Обновите день перед сохранением.", 409)
                revision = await conn.fetchval("""
                    INSERT INTO sales_manual_turnover (restaurant_key,sale_date,amount,note,actor_id)
                    VALUES ($1,$2,$3,$4,$5) RETURNING revision
                """, key, day, amount, note, user["user_id"])
                return web.json_response({"success": True, "revision": str(revision)}, headers=NO_STORE)
            # Other sources are a status indicator, not joined into the
            # manual total or overwritten by it. Zero source rows still exist.
            rows = await conn.fetch(f"""
                SELECT r.key, r.name, m.revision, m.amount, m.note, m.recorded_at,
                    EXISTS (SELECT 1 FROM sales_records sr
                        WHERE sr.restaurant_key=r.key AND sr.sale_date=$1) AS has_sales
                FROM restaurants r
                LEFT JOIN LATERAL (
                    SELECT revision,amount,note,recorded_at FROM sales_manual_turnover
                    WHERE restaurant_key=r.key AND sale_date=$1
                    ORDER BY revision DESC LIMIT 1
                ) m ON TRUE
                WHERE ($2::text[] IS NULL OR r.key=ANY($2)) AND {active_sql("r.force_status")}
                ORDER BY r.sort NULLS FIRST, r.name
            """, day, allowed)
    return web.json_response({"success": True, "restaurants": [
        {"key": row["key"], "name": row["name"], "has_sales": row["has_sales"],
         "revision": str(row["revision"] or 0), "amount": str(row["amount"]) if row["amount"] is not None else None,
         "note": row["note"], "recorded_at": row["recorded_at"].astimezone(MOSCOW).isoformat() if row["recorded_at"] else None}
        for row in rows if not is_office(row["name"], row["key"])
    ]}, headers=NO_STORE)
