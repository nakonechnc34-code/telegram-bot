"""Network-wide quantity goals, edited only in Sales by a superadmin."""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from aiohttp import web
from asyncpg.exceptions import UndefinedTableError

import db
from utils.sales_product_rating import CATEGORIES

NO_STORE = {"Cache-Control": "no-store"}
KEYS = tuple(k for k, _ in CATEGORIES)
MAX_BODY_BYTES = 2048

_READ = """
    SELECT effective_from, starters, extras, topping, lemonades, revision
    FROM sales_rating_goal_versions
    WHERE effective_from <= $1 ORDER BY effective_from DESC LIMIT 1
"""
_SAVE = """
    INSERT INTO sales_rating_goal_versions
        (effective_from, starters, extras, topping, lemonades, updated_by)
    SELECT $1::date, $2::integer, $3::integer, $4::integer, $5::integer, $6::bigint
    WHERE $7::integer = 0 OR EXISTS (
        SELECT 1 FROM sales_rating_goal_versions WHERE effective_from = $1 AND revision = $7
    )
    ON CONFLICT (effective_from) DO UPDATE SET
        starters = EXCLUDED.starters, extras = EXCLUDED.extras,
        topping = EXCLUDED.topping, lemonades = EXCLUDED.lemonades,
        updated_by = EXCLUDED.updated_by, updated_at = now(),
        revision = sales_rating_goal_versions.revision + 1
    WHERE sales_rating_goal_versions.revision = $7
    RETURNING effective_from, starters, extras, topping, lemonades, revision
"""


def _reply(data, status=200):
    return web.json_response(data, status=status, headers=NO_STORE)


def _parse(payload, today):
    if (type(payload) is not dict or set(payload) != {"goals", "day", "revision"}
        or payload["day"] != today.isoformat()
        or type(payload["revision"]) is not int or not 0 <= payload["revision"] < 2**31 - 1):
        raise ValueError
    goals = payload["goals"]
    if type(goals) is not dict or set(goals) != set(KEYS):
        raise ValueError
    if any(n is not None and (type(n) is not int or not 1 <= n <= 100000) for n in goals.values()):
        raise ValueError
    return goals, payload["revision"]


async def settings(request):
    if request["user"].get("is_super_admin") is not True:
        return _reply({"error": "Цели может менять только супер-администратор Sales."}, 403)
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    args = None
    if request.method == "PUT":
        if request.content_type != "application/json":
            return _reply({"error": "Ожидается JSON."}, 415)
        if request.content_length is not None and request.content_length > MAX_BODY_BYTES:
            return _reply({"error": "Запрос слишком большой."}, 413)
        raw = bytearray()
        async for part in request.content.iter_chunked(1024):
            if len(raw) + len(part) > MAX_BODY_BYTES:
                return _reply({"error": "Запрос слишком большой."}, 413)
            raw.extend(part)
        try:
            values, revision = _parse(json.loads(raw), today)
        except (ValueError, RecursionError):
            return _reply({"error": "Укажи целые цели от 1 до 100 000 или оставь поле пустым. Если сменилась дата, открой настройки заново."}, 400)
        args = (today, *(values[k] for k in KEYS), request["user"]["user_id"], revision)
    try:
        async with db.get_pool(request.app).acquire() as conn:
            row = await conn.fetchrow(_SAVE, *args) if args is not None else await conn.fetchrow(_READ, today)
    except UndefinedTableError:
        return _reply({"error": "Хранилище целей ещё недоступно."}, 503)
    if args is not None and row is None:
        return _reply({"error": "Цели уже обновились. Закрой и заново открой карточку."}, 409)
    return _reply({
        "ok": True, "day": today.isoformat(),
        "goals": {k: row[k] if row else None for k in KEYS},
        "revision": row["revision"] if row and row["effective_from"] == today else 0,
    })
