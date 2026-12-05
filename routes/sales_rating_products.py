"""Superadmin-only Sales product selection, separate from goals and turnover."""

import asyncio
import json
import time
from uuid import UUID

from aiohttp import web
from asyncpg.exceptions import UndefinedTableError

import db
from scripts import check_iiko_sales_access as access
from utils.sales_product_rating import CATEGORIES, compact_catalogue_page

KEYS = {key for key, _ in CATEGORIES}
PAGE = 250
MAX_CATALOGUE = 5000
MAX_SELECTED = 300
MAX_BODY = 14000
_STATE = web.AppKey("sales_rating_catalogue", dict)
_PRODUCT_PATH = "/api/nomenclature/v2/product/list"
_READ = "SELECT product_ids, revision FROM sales_rating_product_settings WHERE category = $1"
_SAVE = """
    INSERT INTO sales_rating_product_settings(category, product_ids, updated_by)
    SELECT $1::text, $2::uuid[], $3::bigint
    WHERE $4::integer = 0 OR EXISTS (
        SELECT 1 FROM sales_rating_product_settings WHERE category = $1 AND revision = $4
    )
    ON CONFLICT(category) DO UPDATE SET
        product_ids = EXCLUDED.product_ids, updated_by = EXCLUDED.updated_by,
        updated_at = now(), revision = sales_rating_product_settings.revision + 1
    WHERE sales_rating_product_settings.revision = $4
    RETURNING product_ids, revision
"""


def _reply(data, status=200):
    return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})


def _download():
    values = access.credentials(interactive=False)
    index = next(i for i, (path, _) in enumerate(access.CHECKS) if path == _PRODUCT_PATH)
    products, expected = {}, None
    with access.manual_session() as opener:
        token = access.report_token(access.iiko_request(opener, 0, values, timeout=8))
        for offset in range(0, MAX_CATALOGUE, PAGE):
            payload = {"limit": PAGE, "offset": offset,
                       "filters": [{"field": "isDeleted", "op": "eq", "value": False}]}
            raw = access.iiko_request(opener, index, payload, token, timeout=access.MANUAL_METADATA_TIMEOUT)
            page = compact_catalogue_page(raw, limit=PAGE, offset=offset)
            if expected is None:
                expected = page["total"]
            if (page["total"] != expected or expected > MAX_CATALOGUE
                    or len(page["items"]) != min(PAGE, expected - offset)):
                raise ValueError("Неполный ответ каталога")
            for item in page["items"]:
                if item["id"] in products:
                    raise ValueError("Повтор позиции в каталоге")
                products[item["id"]] = item
            if len(products) == expected:
                return products
    raise ValueError("Неполный ответ каталога")


def init_catalogue(app):
    app[_STATE] = {"lock": asyncio.Lock(), "data": None, "expires": 0.0, "retry": 0.0}


async def _catalogue(app):
    state = app[_STATE]
    async with state["lock"]:
        now = time.monotonic()
        if now < state["expires"]:
            return state["data"]
        if now < state["retry"]:
            raise ValueError("Каталог временно недоступен")
        try:
            data = await asyncio.to_thread(_download)
        except (access.ProbeError, ValueError):
            state["retry"] = time.monotonic() + 30
            raise
        state.update(data=data, expires=time.monotonic() + 300, retry=0.0)
        return data


async def catalogue(request):
    if request["user"].get("is_super_admin") is not True:
        return _reply({"error": "Выбор товаров доступен только супер-администратору Sales."}, 403)
    try:
        products = await _catalogue(request.app)
    except (access.ProbeError, ValueError):
        return _reply({"error": "Не удалось загрузить справочник iiko. Повтори через полминуты."}, 502)
    return _reply({"items": sorted(products.values(), key=lambda p: (p["name"].casefold(), p["code"], p["id"]))})


def _parse(payload):
    if type(payload) is not dict or set(payload) != {"revision", "product_ids"}:
        raise ValueError
    rev, ids = payload["revision"], payload["product_ids"]
    if (type(rev) is not int or not 0 <= rev < 2**31 - 1
            or type(ids) is not list or len(ids) > MAX_SELECTED):
        raise ValueError
    parsed = []
    for value in ids:
        if type(value) is not str or len(value) != 36:
            raise ValueError
        uid = UUID(value)
        if not uid.int or str(uid) != value:
            raise ValueError
        parsed.append(uid)
    if len(set(parsed)) != len(parsed):
        raise ValueError
    return rev, parsed


async def settings(request):
    if request["user"].get("is_super_admin") is not True:
        return _reply({"error": "Выбор товаров доступен только супер-администратору Sales."}, 403)
    key = request.match_info["category"]
    if key not in KEYS:
        return _reply({"error": "Категория не найдена."}, 404)
    if request.method == "PUT":
        if request.content_type != "application/json":
            return _reply({"error": "Ожидается JSON."}, 415)
        raw = bytearray()
        async for part in request.content.iter_chunked(1024):
            if len(raw) + len(part) > MAX_BODY:
                return _reply({"error": "Запрос слишком большой."}, 413)
            raw.extend(part)
        try:
            revision, selected = _parse(json.loads(raw))
        except (ValueError, RecursionError):
            return _reply({"error": "Некорректный выбор. Доступно до 300 позиций на категорию."}, 400)
    try:
        pool = db.get_pool(request.app)
        async with pool.acquire() as conn:
            row = await conn.fetchrow(_READ, key)
        if request.method == "PUT":
            if revision != (row["revision"] if row else 0):
                return _reply({"error": "Категория уже обновилась. Загрузи её заново."}, 409)
            added = set(selected) - set(row["product_ids"] if row else [])
            if added:
                try:
                    products = await _catalogue(request.app)
                except (access.ProbeError, ValueError):
                    return _reply({"error": "iiko не подтвердил товары. Настройки не изменены."}, 502)
                if any(str(uid) not in products for uid in added):
                    return _reply({"error": "Часть позиций больше недоступна. Настройки не изменены."}, 409)
            async with pool.acquire() as conn:
                row = await conn.fetchrow(_SAVE, key, selected, request["user"]["user_id"], revision)
            if row is None:
                return _reply({"error": "Категория уже обновилась. Загрузи её заново."}, 409)
    except UndefinedTableError:
        return _reply({"error": "Хранилище товаров ещё недоступно."}, 503)
    return _reply({"category": key, "revision": row["revision"] if row else 0,
                   "product_ids": [str(uid) for uid in row["product_ids"]] if row else []})
