"""Superadmin-only Sales product selection, separate from goals and turnover."""

import asyncio
import json
import logging
import time
from uuid import UUID

from aiohttp import web
from asyncpg.exceptions import UndefinedTableError

import db
from scripts import check_iiko_sales_access as access
from utils.sales_product_rating import CATEGORIES

KEYS = {key for key, _ in CATEGORIES}
PAGE = 100
MAX_REQUESTS = 60
DOWNLOAD_BUDGET = 60
logger = logging.getLogger(__name__)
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


class CatalogueFormatError(ValueError):
    """Fixed diagnostic codes only; never includes an upstream value."""

    def __init__(self, code, offset):
        super().__init__(code)
        self.offset = offset


def _display(value, limit):
    if not isinstance(value, str):
        return ""
    return "".join(c if c.isprintable() else " " for c in value).strip()[:limit]


def _picker_page(raw, *, limit, offset):
    if (type(raw) is not dict or type(raw.get("items")) is not list
            or type(raw.get("offset")) is not int or raw["offset"] != offset
            or type(raw.get("totalCount")) is not int):
        raise CatalogueFormatError("pagination_envelope", offset)
    entries, total = raw["items"], raw["totalCount"]
    if not 0 <= total <= MAX_CATALOGUE:
        raise CatalogueFormatError("catalogue_count_limit", offset)
    if len(entries) > limit or offset + len(entries) > total or not entries and offset < total:
        raise CatalogueFormatError("page_size", offset)
    page = []
    for row in entries:
        try:
            if type(row) is not dict or row.get("isDeleted") is True or type(row.get("productId")) is not str:
                raise ValueError
            uid = UUID(row["productId"])
            if not uid.int:
                raise ValueError
        except ValueError:
            raise CatalogueFormatError("product_identity", offset) from None
        code = _display(row.get("code"), 32)
        name = _display(row.get("name"), 250)
        if not name and not code:
            raise CatalogueFormatError("product_label", offset)
        # Parent group and other optional metadata are not needed to choose a product.
        page.append({"id": str(uid), "name": name or code, "code": code, "kind": _display(row.get("type"), 32)})
    return page, total


def _download():
    values = access.credentials(interactive=False)
    index = next(i for i, (path, _) in enumerate(access.CHECKS) if path == _PRODUCT_PATH)
    products, expected, limit = {}, None, PAGE
    deadline = time.monotonic() + DOWNLOAD_BUDGET
    with access.manual_session() as opener:
        token = access.report_token(access.iiko_request(opener, 0, values, timeout=8))
        for _ in range(MAX_REQUESTS):
            offset = len(products)
            remaining = deadline - time.monotonic()
            if remaining < 1:
                raise CatalogueFormatError("download_budget", offset)
            payload = {"limit": limit, "offset": offset,
                       "filters": [{"field": "isDeleted", "op": "eq", "value": False}]}
            try:
                raw = access.iiko_request(opener, index, payload, token,
                                          timeout=min(access.MANUAL_METADATA_TIMEOUT, int(remaining)))
            except access.ProbeError as error:
                if limit > 1 and (getattr(error, "reason", None) in {"response_too_large", "timeout"}
                                  or getattr(error, "status", None) == 413):
                    limit = max(1, limit // 2)
                    continue
                raise
            page, total = _picker_page(raw, limit=limit, offset=offset)
            if expected is not None and total != expected:
                raise CatalogueFormatError("catalogue_changed", offset)
            expected = total
            for item in page:
                if item["id"] in products:
                    raise CatalogueFormatError("duplicate_product", offset)
                products[item["id"]] = item
            if len(products) == expected:
                return products
    raise CatalogueFormatError("page_request_limit", len(products))


def init_catalogue(app):
    app[_STATE] = {"lock": asyncio.Lock(), "data": None, "expires": 0.0, "retry": 0.0}


def cached_product_label(app, product_id):
    """Use already loaded catalogue metadata without another request to iiko."""
    data = (app.get(_STATE) or {}).get("data") or {}
    item = data.get(product_id)
    if not item:
        return None
    name, code = item.get("name"), item.get("code")
    return f"{name} · {code}" if name and code and name != code else name or code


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
        except (access.ProbeError, ValueError) as error:
            cooldown = max(30, getattr(error, "retry_after_seconds", None) or 0)
            state["retry"] = time.monotonic() + cooldown
            if isinstance(error, CatalogueFormatError):
                logger.warning("sales_rating_catalogue_invalid reason=%s offset=%d", error.args[0], error.offset)
            raise
        state.update(data=data, expires=time.monotonic() + 300, retry=0.0)
        return data


async def catalogue(request):
    if request["user"].get("is_super_admin") is not True:
        return _reply({"error": "Выбор товаров доступен только супер-администратору Sales."}, 403)
    try:
        products = await _catalogue(request.app)
    except CatalogueFormatError as error:
        # Fixed code and numeric offset are safe to share with the administrator for diagnosis.
        return _reply({"error": f"iiko не вернул полный справочник. Код: {error.args[0]} ({error.offset})."}, 502)
    except access.ProbeHTTPError as error:
        if error.status == 429:
            return _reply({"error": "iiko ограничил частоту запросов. Попробуй чуть позже."}, 503)
        return _reply({"error": f"iiko вернул ошибку HTTP {error.status} при загрузке справочника."}, 502)
    except (access.ProbeError, ValueError) as error:
        reason = getattr(error, "reason", None)
        details = {"timeout": "iiko не ответил вовремя", "response_too_large": "ответ iiko слишком большой",
                   "network": "нет соединения с iiko", "dns": "сервер не нашёл адрес iiko",
                   "invalid_json": "iiko прислал некорректный ответ"}
        return _reply({"error": "Не удалось загрузить справочник: " + details.get(reason, "проверка временно недоступна") + "."}, 502)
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
