"""
Routes для дашборда Товарооборот.
Загрузка Excel/CSV, аналитика, агрегации.
"""

import io
import csv
import json
import os
import asyncio
import uuid
import secrets
import hashlib
import logging
from datetime import datetime, date, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
from functools import wraps

from aiohttp import web
import openpyxl
from asyncpg.exceptions import UndefinedTableError, LockNotAvailableError, DeadlockDetectedError, QueryCanceledError

import db
from middleware.rate_limit import get_client_ip
from utils.security import validate_login_data, verify_password, _check_rate_limit, _reset_rate_limit
from routes.auth import _sync_get_user_by_login
from utils.auth_helpers import _is_tu, _sync_get_tu_rests

routes = web.RouteTableDef()


# ==================== ХЕЛПЕРЫ ====================

def _sales_allowed(user):
    """Superadmins have implicit Sales access; other admins require an explicit grant."""
    if not user or user.get("is_fired"):
        return False
    if user.get("is_super_admin"):
        return True
    if not user.get("is_admin"):
        return False
    perms = user.get("permissions") or {}
    if isinstance(perms, str):
        try:
            perms = json.loads(perms)
        except (ValueError, TypeError):
            return False
    return isinstance(perms, dict) and perms.get("sales_access") is True


def _sales_token(request):
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth[7:].strip()
    return token if len(token) >= 32 and len(token) <= 256 else None


async def _sales_user(request):
    token = _sales_token(request)
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT u.* FROM sales_sessions ss
            JOIN users u ON u.user_id = ss.user_id
            WHERE ss.token_hash=$1 AND ss.expires_at > NOW()
        """, token_hash)
    user = dict(row) if row else None
    return user if _sales_allowed(user) else None


def sales_required(handler):
    @wraps(handler)
    async def wrapper(request):
        user = await _sales_user(request)
        if not user:
            return web.json_response({"error": "Sales: требуется вход или право доступа"}, status=403)
        request["admin"] = user
        request["user"] = user
        return await handler(request)
    return wrapper


@routes.post("/api/sales/login")
async def sales_login(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
    data, err = validate_login_data(body)
    if err:
        return web.json_response({"error": "Некорректный логин или пароль"}, status=400)
    ip = get_client_ip(request)
    if not _check_rate_limit(ip):
        return web.json_response({"error": "Слишком много попыток. Повторите позже"}, status=429)
    user = await db._run(_sync_get_user_by_login, data["login"])
    if not user or not verify_password(data["password"], user.get("password_hash") or ""):
        return web.json_response({"error": "Неверный логин или пароль"}, status=401)
    if not _sales_allowed(user):
        return web.json_response({"error": "Доступ к Sales не назначен в админ-панели"}, status=403)
    _reset_rate_limit(ip)
    token = secrets.token_urlsafe(48)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO sales_sessions(token_hash, user_id) VALUES($1,$2)",
            hashlib.sha256(token.encode("utf-8")).hexdigest(), user["user_id"])
    return web.json_response({"success": True, "token": token, "full_name": user.get("full_name") or ""}, headers={"Cache-Control": "no-store"})


@routes.post("/api/sales/logout")
async def sales_logout(request: web.Request) -> web.Response:
    token = _sales_token(request)
    if token:
        pool = db.get_pool(request.app)
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM sales_sessions WHERE token_hash=$1",
                               hashlib.sha256(token.encode("utf-8")).hexdigest())
    return web.json_response({"success": True}, headers={"Cache-Control": "no-store"})


@routes.post("/api/sales/me")
@sales_required
async def sales_me(request: web.Request) -> web.Response:
    user = request["user"]
    return web.json_response({"success": True, "full_name": user.get("full_name") or "", "layout_scope": str(user["user_id"])}, headers={"Cache-Control": "no-store"})


def _to_date(val):
    if val is None or val == "":
        return None
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    try:
        return datetime.strptime(str(val).strip()[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def _upload_dir():
    base = os.getenv("DATA_DIR") or ("/data" if os.path.exists("/data") else os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
    return os.path.join(base, "data", "uploads", "sales")


async def _allowed_rests(user):
    return await db._run(_sync_get_tu_rests, user["user_id"]) if _is_tu(user) else None


def _is_sales_office(name):
    return str(name or "").strip().casefold() == "офис"


async def _sales_restaurant_scope(request, conn=None):
    """Sales-only scope; never modify the shared restaurant directory."""
    allowed = await _allowed_rests(request["admin"])
    if conn is None:
        async with db.get_pool(request.app).acquire() as connection:
            rows = await connection.fetch("SELECT key, name FROM restaurants")
    else:
        rows = await conn.fetch("SELECT key, name FROM restaurants")
    return [r["key"] for r in rows if not _is_sales_office(r["name"])
            and (allowed is None or r["key"] in allowed)]


def _where(conditions, params):
    return f"WHERE {' AND '.join(conditions)}" if conditions else "", params


# ==================== ПАРСЕРЫ ====================

def _optional_metric(value):
    try:
        return float(str(value).replace(" ", "").replace(",", ".")) if value is not None else None
    except (ValueError, TypeError):
        return None


def _parse_iiko_daily(ws) -> list[dict]:
    """Парсит сводный 'Дневной отчет' iiko."""
    rows = list(ws.iter_rows(values_only=True))
    header_idx = next(
        (i for i, row in enumerate(rows)
         if row and any(c and ("учетный день" in str(c).lower() or "тип оплаты" in str(c).lower()) for c in row)),
        -1
    )
    if header_idx == -1:
        return []

    headers = [str(c).strip().lower() if c else "" for c in rows[header_idx]]
    def col(*names): return next((i for i, h in enumerate(headers) if any(n in h for n in names)), -1)

    i_date, i_rest, i_pay = col("учетный день", "дата"), col("торговое предприятие", "ресторан"), col("тип оплаты", "оплата")
    i_sum, i_chk = col("сумма со скидкой", "сумма"), col("чеков", "кол-во")
    i_hour = col("час открытия")
    i_guests = col("количество гостей", "гостей")
    i_discount = col("сумма скидки", "скидка")

    if i_sum == -1 or i_pay == -1 or i_rest == -1 or i_date == -1:
        return []

    records, cur_date, cur_rest, cur_hour = [], None, None, None
    for row in rows[header_idx + 1:]:
        if not row or all(v is None or str(v).strip() == "" for v in row):
            continue
        get = lambda i: row[i] if 0 <= i < len(row) else None
        raw_date, raw_rest, raw_pay, raw_sum, raw_chk = get(i_date), get(i_rest), get(i_pay), get(i_sum), get(i_chk)

        if raw_rest and "всего" in str(raw_rest).lower(): continue
        if raw_date and "всего" in str(raw_date).lower(): continue

        cur_date = _to_date(raw_date) or cur_date
        if raw_rest:
            cur_rest = str(raw_rest).strip()
            cur_hour = None
        raw_hour = get(i_hour)
        if raw_hour is not None and str(raw_hour).strip():
            hour_text = str(raw_hour).strip()
            if 'всего' in hour_text.lower():
                cur_hour = None
                continue
            try:
                hour = int(float(hour_text.split(':')[0].replace(',', '.')))
                cur_hour = hour if 0 <= hour <= 23 else None
            except (ValueError, TypeError):
                cur_hour = None

        if raw_pay is None or raw_sum is None or cur_date is None: continue
        if "всего" in str(raw_pay).lower(): continue
        try: total = float(str(raw_sum).replace(",", ".").strip())
        except (ValueError, TypeError): continue
        try: checks = int(float(str(raw_chk).replace(",", "."))) if raw_chk else 0
        except (ValueError, TypeError): checks = 0

        records.append({
            "sale_date": cur_date, "payment_method": str(raw_pay).strip(),
            "total_amount": total, "quantity": checks,
            "check_count": checks if i_chk >= 0 and raw_chk is not None else None,
            "guest_count": _optional_metric(get(i_guests)),
            "reported_discount": _optional_metric(get(i_discount)),
            "category": None, "product_name": None,
            "cost_amount": 0, "profit_amount": 0,
            "source_restaurant": cur_rest,
            "opening_hour": cur_hour,
        })
    return records


FLAT_FIELDS = {
    "дата": "sale_date", "дата продажи": "sale_date",
    "категория": "category", "группа": "category",
    "блюдо": "product_name", "наименование": "product_name", "товар": "product_name",
    "количество": "quantity", "кол-во": "quantity",
    "сумма": "total_amount", "сумма продажи": "total_amount",
    "себестоимость": "cost_amount",
    "оплата": "payment_method",
    "скидка": "discount_amount",
}
NUM_FIELDS = {"quantity", "shift_number"}
MONEY_FIELDS = {"unit_price", "total_amount", "cost_amount", "profit_amount", "discount_amount"}


def _normalize(record: dict) -> dict:
    """Приводит строку из Excel/CSV к sales_records."""
    rec = {}
    for src, val in record.items():
        key = src.lower().strip() if isinstance(src, str) else str(src)
        key = FLAT_FIELDS.get(key, key)
        if key in NUM_FIELDS:
            try: val = int(val) if val is not None else 0
            except (ValueError, TypeError): val = 0
        elif key in MONEY_FIELDS:
            try: val = float(str(val).replace(",", ".")) if val is not None else 0.0
            except (ValueError, TypeError): val = 0.0
        elif key == "sale_date":
            val = _to_date(val) or val
        elif val is not None:
            val = str(val).strip() if val else None
        rec[key] = val
    if "sale_date" not in rec or "total_amount" not in rec:
        return {}
    rec.setdefault("quantity", 1)
    rec.setdefault("unit_price", rec["total_amount"])
    rec.setdefault("category", None)
    rec.setdefault("product_name", None)
    rec.setdefault("payment_method", None)
    return rec


def _parse_flat(ws) -> list[dict]:
    rows = list(ws.iter_rows(values_only=True))
    if not rows: return []
    headers = [str(c).lower().strip() if c else "" for c in rows[0]]
    records = []
    for row in rows[1:]:
        if not any(v is not None for v in row): continue
        raw = {headers[i]: row[i] for i in range(min(len(headers), len(row)))}
        rec = _normalize(raw)
        if rec: records.append(rec)
    return records


def _parse_excel(file_obj: io.BytesIO) -> list[dict]:
    wb = openpyxl.load_workbook(file_obj, read_only=True, data_only=True)
    ws = wb.active
    try:
        iiko = _parse_iiko_daily(ws)
        return iiko if iiko else _parse_flat(ws)
    finally:
        wb.close()


def _parse_csv(text: str) -> list[dict]:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\\t")
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    except csv.Error:
        reader = csv.DictReader(io.StringIO(text))
    return [rec for row in reader if (rec := _normalize(row))]


# ==================== СОХРАНЕНИЕ ====================

EXTRA_KEYS = {"sale_date", "category", "subcategory", "product_name", "sku", "quantity",
              "unit_price", "total_amount", "cost_amount", "profit_amount", "profit_margin",
              "payment_method", "shift_number", "employee_name", "discount_amount"}

INSERT_SQL = """
    INSERT INTO sales_records (
        import_id, restaurant_key, sale_date, category, subcategory,
        product_name, sku, quantity, unit_price, total_amount,
        cost_amount, profit_amount, profit_margin, payment_method,
        shift_number, employee_name, discount_amount, extra_data
    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18)
"""


async def _save_records(conn, import_id, restaurant_key, records):
    """Write records in bounded batches to avoid one round-trip per row."""
    batch = []
    for rec in records:
        sale_date = _to_date(rec.get("sale_date"))
        if sale_date is None:
            continue
        extra = {k: v for k, v in rec.items() if k not in EXTRA_KEYS}
        batch.append((
            import_id, restaurant_key, sale_date,
            rec.get("category"), rec.get("subcategory"), rec.get("product_name"), rec.get("sku"),
            rec.get("quantity", 1), rec.get("unit_price", 0), rec.get("total_amount", 0),
            rec.get("cost_amount", 0), rec.get("profit_amount", 0), rec.get("profit_margin"),
            rec.get("payment_method"), rec.get("shift_number"), rec.get("employee_name"),
            rec.get("discount_amount", 0), json.dumps(extra) if extra else None,
        ))
        if len(batch) >= 500:
            await conn.executemany(INSERT_SQL, batch)
            batch.clear()
    if batch:
        await conn.executemany(INSERT_SQL, batch)


async def _recalc_summary(conn, restaurant_key):
    """Пересчитывает дневные сводки."""
    await conn.execute("DELETE FROM sales_daily_summary WHERE restaurant_key = $1", restaurant_key)
    rows = await conn.fetch("""
        SELECT sale_date,
            SUM(total_amount) AS total_sales, SUM(cost_amount) AS total_cost,
            SUM(profit_amount) AS total_profit,
            CASE WHEN SUM(total_amount) > 0
                 THEN ROUND(SUM(profit_amount)*100.0 / NULLIF(SUM(total_amount),0), 2)
                 ELSE 0 END AS avg_margin,
            SUM(quantity) AS total_items_sold,
            COUNT(DISTINCT id) AS total_transactions,
            SUM(CASE WHEN payment_method IN ('Наличные','cash') THEN total_amount ELSE 0 END) AS cash_sales,
            SUM(CASE WHEN payment_method IN ('Карта','card','ВТБ БАНК') THEN total_amount ELSE 0 END) AS card_sales,
            SUM(CASE WHEN payment_method IN ('Онлайн','online') OR payment_method LIKE 'Яндекс%' THEN total_amount ELSE 0 END) AS online_sales,
            COUNT(DISTINCT product_name) AS unique_products
        FROM sales_records WHERE restaurant_key = $1 GROUP BY sale_date ORDER BY sale_date
    """, restaurant_key)
    batch = []
    for r in rows:
        ts = float(r["total_sales"] or 0); items = r["total_items_sold"] or 0
        batch.append((restaurant_key, r["sale_date"], ts, float(r["total_cost"] or 0), float(r["total_profit"] or 0),
            float(r["avg_margin"] or 0), items, r["total_transactions"] or 0,
            round(ts / items, 2) if items else 0,
            float(r["cash_sales"] or 0), float(r["card_sales"] or 0), float(r["online_sales"] or 0),
            r["unique_products"] or 0))
    if batch:
        await conn.executemany("""
            INSERT INTO sales_daily_summary
            (restaurant_key, summary_date, total_sales, total_cost, total_profit,
             avg_margin, total_items_sold, total_transactions, avg_check,
             cash_sales, card_sales, online_sales, unique_products)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
        """, batch)


# ==================== РОУТЫ ====================

@routes.post("/api/sales/upload")
@sales_required
async def upload_sales_file(request: web.Request) -> web.Response:
    user = request["user"]
    reader = await request.post()
    f = reader.get("file")
    if not isinstance(f, web.FileField) or not f.filename: return web.json_response({"error": "Файл не найден"}, status=400)
    key = (reader.get("restaurant_key") or "").strip()
    if not key: return web.json_response({"error": "Укажите restaurant_key"}, status=400)

    allowed = await _sales_restaurant_scope(request)
    if allowed is not None and key not in allowed:
        return web.json_response({"error": "Нет прав"}, status=403)

    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        if not await conn.fetchrow("SELECT 1 FROM restaurants WHERE key = $1", key):
            return web.json_response({"error": "Ресторан не найден"}, status=404)

    filename = os.path.basename(f.filename)
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".xlsx", ".csv"):
        return web.json_response({"error": "Форматы: .xlsx, .csv"}, status=400)

    os.makedirs(_upload_dir(), exist_ok=True)
    stored = f"{datetime.utcnow():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}{ext}"
    path = os.path.join(_upload_dir(), stored)
    # Bound uploads before parsing: large XLSX/CSV can exhaust worker memory.
    data = await asyncio.to_thread(f.file.read, 10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        return web.json_response({"error": "Максимальный размер файла — 10 МБ"}, status=413)
    if not data:
        return web.json_response({"error": "Пустой файл"}, status=400)
    with open(path, "wb") as fp: fp.write(data)

    async with pool.acquire() as conn:
        import_id = (await conn.fetchrow(
            "INSERT INTO sales_imports (restaurant_key, filename, file_path, uploaded_by, status) "
            "VALUES ($1, $2, $3, $4, 'processing') RETURNING id",
            key, filename, path, user["user_id"]))["id"]

    try:
        records = (await asyncio.to_thread(_parse_excel, io.BytesIO(data))
                   if ext == ".xlsx" else _parse_csv(data.decode("utf-8-sig")))
        if not records:
            raise ValueError("В файле нет распознанных строк продаж")
        # Route every restaurant in a multi-restaurant iiko daily report to
        # its own database key; reject unknown/ambiguous or unauthorized names.
        daily = any("source_restaurant" in rec for rec in records)
        by_key = {}
        if daily:
            async with pool.acquire() as conn:
                db_rests = await conn.fetch("SELECT key, name FROM restaurants")
            def norm_name(value):
                import re
                value = str(value or "").casefold().replace("ё", "е")
                value = re.sub(r"^\s*(?:wokker|воккер)\s*[-–—:]\s*", "", value)
                # iiko may omit the shopping-centre prefix and use spaces
                # instead of hyphens (e.g. "Белая дача" / "Мега Белая Дача").
                value = re.sub(r"[^\w\s]", " ", value)
                value = " ".join(value.split())
                return re.sub(r"^мега\s+", "", value)
            office_keys = {restaurant["key"] for restaurant in db_rests if _is_sales_office(restaurant["name"])}
            matches = {}
            for restaurant in db_rests:
                matches.setdefault(norm_name(restaurant["name"]), []).append(restaurant["key"])
            unknown = []
            for rec in records:
                name = rec.get("source_restaurant")
                candidates = matches.get(norm_name(name), [])
                if len(candidates) != 1:
                    unknown.append(name or "(без названия)")
                    continue
                rest_key = candidates[0]
                if rest_key in office_keys:
                    continue
                if allowed is not None and rest_key not in allowed:
                    raise PermissionError("Нет прав на ресторан: " + str(name))
                by_key.setdefault(rest_key, []).append(rec)
            if unknown:
                raise ValueError("Не удалось однозначно сопоставить рестораны: " + ", ".join(sorted(set(unknown))))
        else:
            by_key[key] = records

        if not by_key:
            raise ValueError("В отчёте нет данных обслуживающих гостей ресторанов")
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL lock_timeout = '5s'")
                await conn.execute("SELECT pg_advisory_xact_lock(814726, 1)")
                # A cancelled import must never write sales after deletion.
                if await conn.fetchval("SELECT status FROM sales_imports WHERE id=$1 FOR UPDATE", import_id) != "processing":
                    return web.json_response({"error": "Загрузка отменена"}, status=409)
                for rest_key in sorted(by_key):
                    await conn.fetchval("SELECT key FROM restaurants WHERE key = $1 FOR NO KEY UPDATE", rest_key)
                for rest_key, grouped in by_key.items():
                    # One authoritative snapshot per restaurant and report date.
                    # Replace only dates included in this file, preserving all
                    # other dates, restaurants and the import audit history.
                    report_dates = sorted({d for rec in grouped
                                           if (d := _to_date(rec.get("sale_date"))) is not None})
                    if not report_dates:
                        raise ValueError("В отчёте отсутствуют корректные даты продаж")
                    await conn.execute(
                        "DELETE FROM sales_records WHERE restaurant_key=$1 AND sale_date=ANY($2::date[])",
                        rest_key, report_dates)
                    await _save_records(conn, import_id, rest_key, grouped)
                    await _recalc_summary(conn, rest_key)
                # Mark fully superseded imports; retain their audit records.
                await conn.execute("""
                    UPDATE sales_imports si SET status='replaced'
                    WHERE si.status='completed'
                      AND NOT EXISTS (SELECT 1 FROM sales_records sr WHERE sr.import_id=si.id)
                """)
                await conn.execute(
                    "UPDATE sales_imports SET status='completed', rows_count=$1, processed_at=NOW() WHERE id=$2",
                    len(records), import_id,
                )
        return web.json_response({"success": True, "import_id": import_id, "rows_count": len(records),
                                  "restaurants_count": len(by_key),
                                  "message": f"Загружено {len(records)} записей"})
    except (LockNotAvailableError, DeadlockDetectedError, QueryCanceledError):
        async with pool.acquire() as conn:
            await conn.execute("UPDATE sales_imports SET status='error', error_message=$1 WHERE id=$2",
                               "Данные Sales заняты другой операцией", import_id)
        return web.json_response({"error": "Данные Sales заняты другой операцией. Повторите загрузку позже.", "import_id": import_id}, status=409)
    except Exception as e:
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE sales_imports SET status='error', error_message=$1 WHERE id=$2",
                str(e)[:1000], import_id)
        return web.json_response({"error": f"Ошибка: {str(e)[:500]}", "import_id": import_id}, status=500)


# Configurable payment-method mapping. Persisted centrally for every Sales user.
DEFAULT_ORDER_TYPES = {
    "ВТБ БАНК": "Зал", "Наличные": "Зал", "Starter": "Зал",
    "Магнит": "Зал", "Яндекс.Еда": "Доставка", "Я.Бейдж!": "Доставка",
}


async def _order_type_mapping(conn):
    try:
        saved = await conn.fetchval("SELECT mapping FROM sales_order_type_settings WHERE id = 1")
    except UndefinedTableError:
        # Migration 004 is not applied yet; keep the dashboard readable.
        return dict(DEFAULT_ORDER_TYPES)
    return (json.loads(saved) if isinstance(saved, str) else dict(saved)) if saved is not None else dict(DEFAULT_ORDER_TYPES)


@routes.post("/api/sales/order-type-settings")
@sales_required
async def sales_order_type_settings(request: web.Request) -> web.Response:
    user = request["admin"]
    body = await request.json()
    action = body.get("action", "get")
    if action not in ("get", "save"):
        return web.json_response({"error": "Неизвестное действие"}, status=400)
    if action == "save" and not user.get("is_super_admin"):
        return web.json_response({"error": "Редактирование доступно администратору сети"}, status=403)
    # Optional period for turnover preview; legacy callers retain their response.
    start = end = None
    if "date_from" in body or "date_to" in body:
        try:
            start = date.fromisoformat(body["date_from"])
            end = date.fromisoformat(body["date_to"])
            if not 0 <= (end - start).days <= 366:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            return web.json_response({"error": "Выберите период от 1 до 367 дней"}, status=400)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        if action == "save":
            mapping = body.get("mapping")
            if (not isinstance(mapping, dict) or len(mapping) > 200 or
                any(not isinstance(k, str) or not k.strip() or len(k) > 120 or
                    v not in ("Зал", "Доставка", "Не распределено")
                    for k, v in mapping.items())):
                return web.json_response({"error": "Некорректные настройки"}, status=400)
            try:
                await conn.execute("""
                INSERT INTO sales_order_type_settings (id, mapping, updated_at)
                VALUES (1, $1::jsonb, NOW())
                ON CONFLICT (id) DO UPDATE SET mapping=EXCLUDED.mapping, updated_at=NOW()
                """, json.dumps(mapping, ensure_ascii=False))
            except UndefinedTableError:
                return web.json_response({"error": "Требуется миграция database/004_sales_order_type_settings.sql"}, status=503)
        mapping = await _order_type_mapping(conn)
        # Discover methods actually present in accessible Sales records.
        allowed = await _sales_restaurant_scope(request, conn)
        if allowed is None:
            rows = await conn.fetch("SELECT DISTINCT payment_method FROM sales_records WHERE payment_method IS NOT NULL ORDER BY payment_method")
        else:
            rows = await conn.fetch("SELECT DISTINCT payment_method FROM sales_records WHERE restaurant_key = ANY($1) AND payment_method IS NOT NULL ORDER BY payment_method", allowed)
        turnover = None
        if start is not None:
            # Always intersect with the same Sales-only scope used to discover methods.
            scoped = " AND restaurant_key = ANY($3::text[])" if allowed is not None else ""
            args = [start, end] + ([allowed] if allowed is not None else [])
            amounts = await conn.fetch(
                "SELECT payment_method, SUM(total_amount) AS sales FROM sales_records "
                "WHERE sale_date BETWEEN $1 AND $2" + scoped + " GROUP BY payment_method", *args)
            turnover = {
                "methods": {row["payment_method"]: float(row["sales"] or 0)
                            for row in amounts if row["payment_method"] is not None},
                "unidentified_sales": sum(float(row["sales"] or 0) for row in amounts
                                          if row["payment_method"] is None),
                "has_data": bool(amounts),
                "date_from": str(start), "date_to": str(end),
            }
    methods = sorted(set(mapping) | {r["payment_method"] for r in rows})
    return web.json_response({"success": True, "data": {
        "mapping": mapping, "methods": methods, "can_edit": bool(user.get("is_super_admin")),
        "turnover": turnover,
    }})


@routes.post("/api/sales/imports/delete")
@sales_required
async def delete_sales_import(request: web.Request) -> web.Response:
    """Remove an import and only the sales rows still owned by that import."""
    user = request["admin"]
    body = await request.json()
    import_id = body.get("import_id")
    if type(import_id) is not int or import_id <= 0:
        return web.json_response({"error": "Некорректный идентификатор отчёта"}, status=400)

    allowed = await _sales_restaurant_scope(request)
    pool = db.get_pool(request.app)
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL lock_timeout = '5s'")
                # Serialize Sales writes before acquiring import or restaurant row locks.
                await conn.execute("SELECT pg_advisory_xact_lock(814726, 1)")
                imp = await conn.fetchrow(
                    "SELECT id, restaurant_key, status FROM sales_imports WHERE id=$1 FOR UPDATE", import_id)
                if imp is None:
                    return web.json_response({"error": "Отчёт не найден"}, status=404)
                affected = await conn.fetch(
                    "SELECT DISTINCT restaurant_key FROM sales_records WHERE import_id=$1", import_id)
                keys = {imp["restaurant_key"]} | {row["restaurant_key"] for row in affected}
                if allowed is not None and not keys.issubset(set(allowed)):
                    return web.json_response({"error": "Отчёт содержит данные ресторанов вне вашей территории."}, status=403)
                # Shared advisory lock excludes active database writes. Parsing
                # uploads can be cancelled: upload rechecks status before writing.
                logging.info("Sales delete import=%s status=%s restaurants=%s", import_id, imp["status"], len(keys))
                for key in sorted({row["restaurant_key"] for row in affected}):
                    await conn.fetchval("SELECT key FROM restaurants WHERE key=$1 FOR NO KEY UPDATE", key)
                deleted = await conn.fetchval(
                    "WITH removed AS (DELETE FROM sales_records WHERE import_id=$1 RETURNING id) "
                    "SELECT COUNT(*) FROM removed", import_id)
                for key in sorted({row["restaurant_key"] for row in affected}):
                    await _recalc_summary(conn, key)
                await conn.execute("DELETE FROM sales_imports WHERE id=$1", import_id)
    except (LockNotAvailableError, DeadlockDetectedError, QueryCanceledError) as exc:
        logging.warning("Sales delete import=%s contention=%s sqlstate=%s", import_id, type(exc).__name__, exc.sqlstate)
        return web.json_response({"error": "Данные Sales заняты другой операцией. Повторите удаление позже."}, status=409)

    return web.json_response({"success": True, "deleted_records": int(deleted or 0)})



@routes.post("/api/sales/hourly-comparison")
@sales_required
async def sales_hourly_comparison(request: web.Request) -> web.Response:
    body = await request.json()
    try:
        current = date.fromisoformat(body["current"])
        previous = date.fromisoformat(body["previous"])
        cutoff = body["cutoff"]
        if type(cutoff) is not int or not 0 <= cutoff <= 24 or current == previous:
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.json_response({"error": "Укажите две разные даты и час от 0 до 24"}, status=400)
    allowed = await _sales_restaurant_scope(request)
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT r.key, r.name, r.territory_manager_id, u.full_name AS territory_manager_name "
            "FROM restaurants r LEFT JOIN users u ON u.user_id = r.territory_manager_id" +
            (" WHERE r.key = ANY($1)" if allowed is not None else "") +
            " ORDER BY r.sort NULLS FIRST, r.name", *([allowed] if allowed is not None else []))
        keys = [r["key"] for r in restaurants]
        rows = await conn.fetch("""
            SELECT restaurant_key, sale_date, payment_method,
                   SUM(CASE WHEN hour < $3 THEN total_amount ELSE 0 END) AS sales
            FROM (
                SELECT restaurant_key, sale_date, payment_method, total_amount,
                       CASE WHEN (extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (extra_data::jsonb->>'opening_hour')::int END AS hour
                FROM sales_records WHERE sale_date IN ($1, $2) AND restaurant_key = ANY($4::text[])
            ) records WHERE hour IS NOT NULL
            GROUP BY 1, 2, 3
        """, current, previous, cutoff, keys)
        mapping = await _order_type_mapping(conn)
    buckets = {}
    for row in rows:
        bucket = buckets.setdefault((row["restaurant_key"], row["sale_date"]),
                                    {"hall": 0.0, "delivery": 0.0, "other": 0.0, "total": 0.0})
        channel = {"Зал": "hall", "Доставка": "delivery"}.get(mapping.get(row["payment_method"] or ""), "other")
        amount = float(row["sales"] or 0)
        bucket[channel] += amount
        bucket["total"] += amount
    return web.json_response({"success": True, "data": [
        {"key": r["key"], "name": r["name"],
         "territory_manager_id": str(r["territory_manager_id"]) if r["territory_manager_id"] is not None else None,
         "territory_manager_name": r["territory_manager_name"],
         "current": buckets.get((r["key"], current)),
         "previous": buckets.get((r["key"], previous))} for r in restaurants]})


@routes.post("/api/sales/hourly-average")
@sales_required
async def sales_hourly_average(request: web.Request) -> web.Response:
    allowed = await _sales_restaurant_scope(request)
    body = await request.json()
    if not isinstance(body, dict):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
    key = body.get("restaurant_key")
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    dates = [today - timedelta(days=i) for i in range(1, 22)]
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT key, name FROM restaurants WHERE key = ANY($1::text[]) ORDER BY sort NULLS FIRST, name", allowed)
        if key is None:
            key = restaurants[0]["key"] if restaurants else None
        if key is not None and (not isinstance(key, str) or key not in allowed):
            return web.json_response({"error": "Ресторан недоступен"}, status=403)
        rows = await conn.fetch("""
            SELECT sale_date, hour, SUM(total_amount) AS sales FROM (
                SELECT sale_date, total_amount,
                       CASE WHEN (extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (extra_data::jsonb->>'opening_hour')::int END AS hour
                FROM sales_records WHERE restaurant_key=$1 AND sale_date BETWEEN $2 AND $3
            ) records WHERE hour IS NOT NULL GROUP BY 1, 2
        """, key, dates[-1], dates[0]) if key is not None else []
    daily = {(r["sale_date"], r["hour"]): float(r["sales"] or 0) for r in rows}
    covered = {r["sale_date"] for r in rows}
    days = []
    for weekday in range(7):
        expected = sorted(d for d in dates if d.weekday() == weekday)
        available = [d for d in expected if d in covered]
        days.append({"dates": [d.isoformat() for d in expected],
                     "available": [d.isoformat() for d in available],
                     "hours": [sum(daily.get((d, h), 0) for d in available) / len(available)
                               if available else None for h in range(24)]})
    return web.json_response({"success": True, "restaurants": [dict(r) for r in restaurants],
                              "restaurant_key": key, "days": days})


@routes.post("/api/sales/restaurant-turnover")
@sales_required
async def sales_restaurant_turnover(request: web.Request) -> web.Response:
    try:
        body = await request.json()
        start = date.fromisoformat(body["date_from"])
        end = date.fromisoformat(body["date_to"])
        if not 0 <= (end - start).days <= 366:
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.json_response({"error": "Выберите период от 1 до 367 дней"}, status=400)
    allowed = await _sales_restaurant_scope(request)
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT r.key, r.name, r.territory_manager_id, u.full_name AS territory_manager_name "
            "FROM restaurants r LEFT JOIN users u ON u.user_id = r.territory_manager_id" +
            (" WHERE r.key = ANY($1)" if allowed is not None else "") +
            " ORDER BY r.sort NULLS FIRST, r.name", *([allowed] if allowed is not None else []))
        rows = await conn.fetch("""
            SELECT restaurant_key, payment_method, SUM(total_amount) AS sales
            FROM sales_records WHERE sale_date BETWEEN $1 AND $2
            AND restaurant_key = ANY($3::text[]) GROUP BY 1, 2
        """, start, end, [r["key"] for r in restaurants])
        mapping = await _order_type_mapping(conn)
    buckets = {}
    for row in rows:
        bucket = buckets.setdefault(row["restaurant_key"], {"hall": 0.0, "delivery": 0.0, "total": 0.0})
        amount = float(row["sales"] or 0)
        bucket["total"] += amount
        channel = {"Зал": "hall", "Доставка": "delivery"}.get(mapping.get(row["payment_method"] or ""))
        if channel:
            bucket[channel] += amount
    return web.json_response({"success": True, "data": [
        {"key": r["key"], "name": r["name"],
         "territory_manager_id": str(r["territory_manager_id"]) if r["territory_manager_id"] is not None else None,
         "territory_manager_name": r["territory_manager_name"], "turnover": buckets.get(r["key"])}
        for r in restaurants]})


@routes.post("/api/sales/order-type-report")
@sales_required
async def sales_order_type_report(request: web.Request) -> web.Response:
    try:
        body = await request.json()
        start = date.fromisoformat(body["date_from"])
        end = date.fromisoformat(body["date_to"])
        if not 0 <= (end - start).days <= 366:
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.json_response({"error": "Выберите период от 1 до 367 дней"}, status=400)
    allowed = await _sales_restaurant_scope(request)
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT r.key, r.name, r.territory_manager_id, u.full_name AS territory_manager_name "
            "FROM restaurants r LEFT JOIN users u ON u.user_id = r.territory_manager_id" +
            (" WHERE r.key = ANY($1)" if allowed is not None else "") +
            " ORDER BY r.sort NULLS FIRST, r.name", *([allowed] if allowed is not None else []))
        rows = await conn.fetch("""
            SELECT restaurant_key, payment_method, SUM(total_amount) AS sales,
                   COUNT(*) AS row_count,
                   COUNT(CASE WHEN extra_data::jsonb ? 'check_count' THEN (extra_data::jsonb->>'check_count')::numeric WHEN extra_data::jsonb ? 'source_restaurant' THEN quantity END) AS check_rows,
                   SUM(CASE WHEN extra_data::jsonb ? 'check_count' THEN (extra_data::jsonb->>'check_count')::numeric WHEN extra_data::jsonb ? 'source_restaurant' THEN quantity END) AS checks
            FROM sales_records WHERE sale_date BETWEEN $1 AND $2
            AND restaurant_key = ANY($3::text[]) GROUP BY 1, 2
        """, start, end, [r["key"] for r in restaurants])
        mapping = await _order_type_mapping(conn)
    buckets = {}
    for row in rows:
        bucket = buckets.setdefault(row["restaurant_key"], {k: {"sales": 0.0, "checks": 0} for k in ("total", "hall", "delivery")})
        channel = {"Зал": "hall", "Доставка": "delivery"}.get(mapping.get(row["payment_method"] or ""))
        for key in ("total", channel):
            if key is None:
                continue
            metric = bucket[key]
            metric["sales"] += float(row["sales"] or 0)
            if row["check_rows"] != row["row_count"] or row["checks"] is None:
                metric["checks"] = None
            elif metric["checks"] is not None:
                metric["checks"] += int(row["checks"])
    return web.json_response({"success": True, "data": [
        {"key": r["key"], "name": r["name"],
         "territory_manager_id": str(r["territory_manager_id"]) if r["territory_manager_id"] is not None else None,
         "territory_manager_name": r["territory_manager_name"], "metrics": buckets.get(r["key"])}
        for r in restaurants]})



def _executive_restaurant_metrics(rows, mapping):
    """Aggregate real turnover and propagate incomplete check/discount coverage."""
    result = {}
    for row in rows:
        item = result.setdefault(row["restaurant_key"], {
            "sales": 0.0, "hall": 0.0, "delivery": 0.0, "other": 0.0,
            "checks": 0.0, "discounts": 0.0,
        })
        amount = float(row["sales"] or 0)
        channel = {"Зал": "hall", "Доставка": "delivery"}.get(
            mapping.get(row["payment_method"] or ""), "other")
        item["sales"] += amount
        item[channel] += amount
        for metric, coverage in (("checks", "check_rows"), ("discounts", "discount_rows")):
            if row[coverage] != row["row_count"] or row[metric] is None:
                item[metric] = None
            elif item[metric] is not None:
                item[metric] += float(row[metric])
    for item in result.values():
        item["avg_check"] = item["sales"] / item["checks"] if item["checks"] else None
        gross = item["sales"] + item["discounts"] if item["discounts"] is not None else None
        item["discount_share"] = 100 * item["discounts"] / gross if gross and gross > 0 else None
    return result


def _parse_sales_plan_amount(value):
    """Validate a nonnegative amount without silently rounding."""
    if type(value) not in (str, int, float):
        raise ValueError("Некорректная сумма плана")
    raw = str(value)
    if len(raw) > 32 or not raw or any(c not in "0123456789." for c in raw):
        raise ValueError("Некорректная сумма плана")
    try:
        amount = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise ValueError("Некорректная сумма плана") from None
    if not amount.is_finite() or amount < 0 or amount > Decimal("999999999999.99"):
        raise ValueError("Некорректная сумма плана")
    if amount.as_tuple().exponent < -2:
        raise ValueError("Допустимо не более двух знаков после запятой")
    return amount


@routes.post("/api/sales/plans")
@sales_required
async def sales_plans(request: web.Request) -> web.Response:
    user = request["admin"]
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError()
        action = body.get("action", "get")
        start = date.fromisoformat(body["date_from"])
        end = date.fromisoformat(body["date_to"])
        if action not in ("get", "save") or not 0 <= (end-start).days <= 366 or (action == "save" and start != end):
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        return web.json_response({"error": "Выберите период до 367 дней; план сохраняется за один день"}, status=400)
    if action == "save" and not user.get("is_super_admin"):
        return web.json_response({"error": "Редактирование планов доступно супер-администратору"}, status=403)
    allowed = await _sales_restaurant_scope(request)
    key = body.get("restaurant_key")
    selected = body.get("restaurant_keys")
    if key is not None and (not isinstance(key, str) or not key):
        return web.json_response({"error": "Некорректный ресторан"}, status=400)
    if selected is not None and (not isinstance(selected, list) or len(selected) > 5000 or any(not isinstance(k, str) or not k for k in selected)):
        return web.json_response({"error": "Некорректный список ресторанов"}, status=400)
    if allowed is not None and ((key and key not in allowed) or (selected is not None and any(k not in allowed for k in selected))):
        return web.json_response({"error": "Forbidden"}, status=403)
    scoped = [key] if key else list(dict.fromkeys(selected)) if selected is not None else allowed
    days = (end-start).days+1
    try:
        async with db.get_pool(request.app).acquire() as conn:
            if action == "save":
                if not key:
                    return web.json_response({"error": "Выберите ресторан"}, status=400)
                if not await conn.fetchval("SELECT EXISTS(SELECT 1 FROM restaurants WHERE key=$1)", key):
                    return web.json_response({"error": "Ресторан не найден"}, status=404)
                try:
                    amount = _parse_sales_plan_amount(body.get("amount"))
                except ValueError as exc:
                    return web.json_response({"error": str(exc)}, status=400)
                await conn.execute("""
                    INSERT INTO sales_daily_plans (restaurant_key,plan_date,amount,updated_by)
                    VALUES ($1,$2,$3,$4)
                    ON CONFLICT (restaurant_key,plan_date) DO UPDATE
                    SET amount=EXCLUDED.amount, updated_by=EXCLUDED.updated_by, updated_at=NOW()
                """, key, start, amount, user["user_id"])
            rows = await conn.fetch("""
                WITH plans AS (
                    SELECT restaurant_key, SUM(amount) AS plan, COUNT(*) AS plan_days
                    FROM sales_daily_plans WHERE plan_date BETWEEN $1 AND $2
                      AND ($3::text[] IS NULL OR restaurant_key=ANY($3::text[]))
                    GROUP BY restaurant_key
                ), actual AS (
                    SELECT restaurant_key, SUM(total_amount) AS actual, COUNT(DISTINCT sale_date) AS actual_days
                    FROM sales_records WHERE sale_date BETWEEN $1 AND $2
                      AND ($3::text[] IS NULL OR restaurant_key=ANY($3::text[]))
                    GROUP BY restaurant_key
                )
                SELECT r.key,r.name,p.plan,p.plan_days,a.actual,a.actual_days
                FROM restaurants r LEFT JOIN plans p ON p.restaurant_key=r.key
                LEFT JOIN actual a ON a.restaurant_key=r.key
                WHERE ($3::text[] IS NULL OR r.key=ANY($3::text[]))
                ORDER BY r.name
            """, start, end, scoped)
    except UndefinedTableError:
        return web.json_response({"error": "Требуется миграция планов Sales"}, status=503)
    return web.json_response({"success": True, "data": {
        "date_from": str(start), "date_to": str(end), "days": days,
        "can_edit": bool(user.get("is_super_admin")),
        "restaurants": [{"key": row["key"], "name": row["name"],
            "plan": float(row["plan"]) if row["plan"] is not None else None,
            "plan_days": int(row["plan_days"] or 0),
            "actual": float(row["actual"]) if row["actual"] is not None else None,
            "actual_days": int(row["actual_days"] or 0)} for row in rows],
    }}, headers={"Cache-Control": "no-store"})


def _sales_completed_hour_condition(cutoff):
    """Server-derived integer hour, never interpolate unvalidated request text."""
    if type(cutoff) is not int or not 0 <= cutoff <= 24:
        raise ValueError("Invalid cutoff")
    return (
        "CASE WHEN (sr.extra_data::jsonb->>'opening_hour') "
        "~ '^(?:[0-9]|1[0-9]|2[0-3])
@sales_required
async def sales_dashboard(request: web.Request) -> web.Response:
    user = request['admin']
    body = await request.json()
    now_moscow = datetime.now(ZoneInfo("Europe/Moscow"))
    period = body.get("period", "1d")
    key = body.get("restaurant_key")
    allowed = await _sales_restaurant_scope(request)
    if allowed is not None and key and key not in allowed:
        return web.json_response({"error": "Forbidden"}, status=403)
    # None means all restaurants (unrestricted admin). An empty list means no
    # restaurants. Never silently replace "all" with the TU's first restaurant.
    scoped_keys = [key] if key else allowed
    if not key and "restaurant_keys" in body and body["restaurant_keys"] is not None:
        selected = body["restaurant_keys"]
        if not isinstance(selected, list) or any(not isinstance(k, str) or not k for k in selected):
            return web.json_response({"error": "Некорректный список ресторанов"}, status=400)
        if allowed is not None and any(k not in allowed for k in selected):
            return web.json_response({"error": "Forbidden"}, status=403)
        scoped_keys = list(dict.fromkeys(selected))
    if period == "custom":
        try:
            date_from = date.fromisoformat(body["date_from"])
            date_to = date.fromisoformat(body["date_to"])
        except (ValueError, TypeError, KeyError):
            return web.json_response({"error": "Укажите корректные даты начала и окончания"}, status=400)
        if date_to < date_from or (date_to - date_from).days > 366:
            return web.json_response({"error": "Период должен быть от 1 до 367 дней"}, status=400)
        days = (date_to - date_from).days + 1
    else:
        days = {"1d": 1, "7d": 7, "30d": 30, "90d": 90, "365d": 365}.get(period, 30)
        date_to = now_moscow.date()
        date_from = date_to - timedelta(days=days - 1)
    end_exclusive = date_to + timedelta(days=1)
    conditions = ["sr.sale_date >= $1", "sr.sale_date < $2"]
    params = [date_from, end_exclusive]
    if scoped_keys is not None:
        conditions.append("sr.restaurant_key = ANY($3)")
        params.append(scoped_keys)
    # Same completed hours on both sides for today; no guessed opening hours.
    cutoff = now_moscow.hour if days == 1 and date_from == now_moscow.date() else None
    if cutoff is not None:
        conditions.append(_sales_completed_hour_condition(cutoff))
    w, _ = _where(conditions, params)

    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"SELECT COALESCE(SUM(sr.total_amount), 0) AS s, COALESCE(SUM(sr.cost_amount), 0) AS c, "
            f"COALESCE(SUM(sr.profit_amount), 0) AS p, COALESCE(SUM(sr.quantity), 0) AS i, COUNT(*) AS row_count "
            f"FROM sales_records sr {w}", *params)
        ts, tc, tp, ti = float(row["s"]), float(row["c"]), float(row["p"]), int(row["i"])
        overview = {
            "total_sales": ts, "total_cost": tc, "total_profit": tp,
            "avg_margin": round(tp * 100 / ts, 2) if ts else 0,
            "total_items_sold": ti, "period_days": days,
            "has_data": bool(row["row_count"]), "cutoff_hour": cutoff,
        }
        async def period_metrics(where, args, sales):
            metrics = await conn.fetchrow(
                f"""SELECT COUNT(*) AS rows_count,
                SUM(CASE WHEN sr.extra_data::jsonb ? 'check_count'
                         THEN (sr.extra_data::jsonb->>'check_count')::numeric
                         WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END) AS checks,
                SUM((sr.extra_data::jsonb->>'guest_count')::numeric) AS guests,
                SUM((sr.extra_data::jsonb->>'reported_discount')::numeric) AS discounts,
                COUNT(CASE WHEN sr.extra_data::jsonb ? 'check_count' THEN (sr.extra_data::jsonb->>'check_count')::numeric
                           WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END) AS check_rows,
                COUNT(sr.extra_data::jsonb->>'guest_count') AS guest_rows,
                COUNT(sr.extra_data::jsonb->>'reported_discount') AS discount_rows
                FROM sales_records sr {where}""", *args)
            result = {}
            for field, coverage in (("checks", "check_rows"), ("guests", "guest_rows"), ("discounts", "discount_rows")):
                result[field] = float(metrics[field]) if metrics[field] is not None and metrics[coverage] == metrics["rows_count"] else None
            result["avg_check"] = sales / result["checks"] if result["checks"] else None
            result["sales_per_guest"] = sales / result["guests"] if result["guests"] else None
            return result

        overview.update(await period_metrics(w, params, ts))
        daily_trend = await conn.fetch(
            f"SELECT sr.sale_date, SUM(sr.total_amount) s, SUM(sr.cost_amount) c, "
            f"SUM(sr.profit_amount) p, SUM(sr.quantity) q "
            f"FROM sales_records sr {w} GROUP BY sr.sale_date ORDER BY sr.sale_date", *params)

        # Restrict both the LEFT JOIN and restaurant rows to the same scope.
        rest_filter = "WHERE r.key = ANY($3)" if scoped_keys is not None else ""
        join_filter = "AND sr.restaurant_key = ANY($3)" if scoped_keys is not None else ""
        by_rest = await conn.fetch(f"""
            SELECT r.name, r.key, COALESCE(SUM(sr.total_amount),0) total,
                   COALESCE(SUM(sr.profit_amount),0) profit
            FROM restaurants r LEFT JOIN sales_records sr
              ON sr.restaurant_key = r.key AND sr.sale_date >= $1 AND sr.sale_date < $2 {join_filter}
            {rest_filter}
            GROUP BY r.key, r.name ORDER BY total DESC""", *params)

        # Per-restaurant channel split uses the same authorized scope and date range.
        restaurant_channel_rows = await conn.fetch(
            f"""SELECT sr.restaurant_key, sr.payment_method, SUM(sr.total_amount) AS sales
                FROM sales_records sr {w}
                GROUP BY sr.restaurant_key, sr.payment_method""", *params)

        # Aggregate only records that carry a valid opening hour.
        hour_conditions = conditions + [
            "sr.extra_data IS NOT NULL",
            "(sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'"
        ]
        hour_where, _ = _where(hour_conditions, params)
        hourly = await conn.fetch(
            f"""SELECT (sr.extra_data::jsonb->>'opening_hour')::int AS opening_hour,
                       SUM(sr.total_amount) sales, SUM(sr.quantity) checks
                FROM sales_records sr {hour_where}
                GROUP BY 1 ORDER BY 1""", *params)

        # Previous equal-length period: turnover and Hall/Delivery comparison.
        previous_from = date_from - timedelta(days=days)
        previous_conditions = [
            "sr.sale_date >= $1",
            "sr.sale_date < $2",
        ]
        previous_params = [previous_from, date_from]
        if scoped_keys is not None:
            previous_conditions.append("sr.restaurant_key = ANY($3)")
            previous_params.append(scoped_keys)
        if cutoff is not None:
            previous_conditions.append(_sales_completed_hour_condition(cutoff))
        previous_where, _ = _where(previous_conditions, previous_params)
        previous_rows = await conn.fetch(
            f"""SELECT sr.payment_method method, SUM(sr.total_amount) sales
                FROM sales_records sr {previous_where}
                GROUP BY sr.payment_method""", *previous_params)

        # Hour-by-hour breakdown by payment method, then map to order type.
        hourly_methods = await conn.fetch(
            f"""SELECT (sr.extra_data::jsonb->>'opening_hour')::int AS opening_hour,
                       sr.payment_method method, SUM(sr.total_amount) sales
                FROM sales_records sr {hour_where}
                GROUP BY 1, 2 ORDER BY 1""", *params)

        # Compare one selected day with the same weekday seven days earlier.
        # Cutoff is exclusive: 16:00 means sales through 15:59.
        try:
            comparison_day = date.fromisoformat(body.get("comparison_date") or str(datetime.now(ZoneInfo("Europe/Moscow")).date()))
            cutoff_hour = int(body.get("comparison_hour", datetime.now(ZoneInfo("Europe/Moscow")).hour))
        except (TypeError, ValueError):
            return web.json_response({"error": "Некорректная дата или час сравнения"}, status=400)
        if not 0 <= cutoff_hour <= 24:
            return web.json_response({"error": "Час сравнения должен быть от 0 до 24"}, status=400)
        last_week_day = comparison_day - timedelta(days=7)
        compare_filter = "AND sr.restaurant_key = ANY($4)" if scoped_keys is not None else ""
        compare_args = [comparison_day, last_week_day, cutoff_hour]
        if scoped_keys is not None:
            compare_args.append(scoped_keys)
        compare_rows = await conn.fetch(f"""
            SELECT sr.sale_date, (sr.extra_data::jsonb->>'opening_hour')::int AS opening_hour,
                   sr.payment_method AS method, SUM(sr.total_amount) AS sales
            FROM sales_records sr
            WHERE sr.sale_date IN ($1, $2)
              AND sr.extra_data IS NOT NULL
              AND (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
              AND (sr.extra_data::jsonb->>'opening_hour')::int < $3
              {compare_filter}
            GROUP BY 1, 2, 3 ORDER BY 1, 2
        """, *compare_args)
        comparison_days_present = await conn.fetch(
            "SELECT DISTINCT sale_date FROM sales_records WHERE sale_date IN ($1, $2)"
            + (" AND restaurant_key = ANY($3)" if scoped_keys is not None else ""),
            *([comparison_day, last_week_day, scoped_keys]
              if scoped_keys is not None else [comparison_day, last_week_day]))
        # Time-series for the leading chart. Both windows use the same restaurant scope.
        # Today compares with the same weekday last week; longer periods compare
        # with the immediately preceding period of equal length.
        chart_previous_from = date_from - timedelta(days=7) if days == 1 else previous_from
        chart_previous_to = chart_previous_from + timedelta(days=days)
        chart_previous_params = [chart_previous_from, chart_previous_to]
        if scoped_keys is not None:
            chart_previous_params.append(scoped_keys)
        chart_previous_where, _ = _where(previous_conditions, chart_previous_params)
        chart_current = await conn.fetch(
            f"""SELECT sr.sale_date AS day, sr.payment_method AS method,
                       CASE WHEN sr.extra_data IS NOT NULL
                             AND (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (sr.extra_data::jsonb->>'opening_hour')::int
                            ELSE NULL END AS hour,
                       SUM(sr.total_amount) AS sales
                FROM sales_records sr {w}
                GROUP BY 1, 2, 3""", *params)
        chart_previous = await conn.fetch(
            f"""SELECT sr.sale_date AS day, sr.payment_method AS method,
                       CASE WHEN sr.extra_data IS NOT NULL
                             AND (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (sr.extra_data::jsonb->>'opening_hour')::int
                            ELSE NULL END AS hour,
                       SUM(sr.total_amount) AS sales
                FROM sales_records sr {chart_previous_where}
                GROUP BY 1, 2, 3""", *chart_previous_params)
        order_mapping = await _order_type_mapping(conn)
        prior_sales = sum(float(item["sales"] or 0) for item in chart_previous)
        prior_delivery = sum(float(item["sales"] or 0) for item in chart_previous
                             if order_mapping.get(item["method"] or "") == "Доставка")
        prior_hall = sum(float(item["sales"] or 0) for item in chart_previous
                         if order_mapping.get(item["method"] or "") == "Зал")
        overview["previous_metrics"] = {
            **await period_metrics(chart_previous_where, chart_previous_params, prior_sales),
            "total_sales": prior_sales if chart_previous else None,
            "delivery_share": 100 * prior_delivery / prior_sales if prior_sales > 0 else None,
            "delivery_sales": prior_delivery if chart_previous else None,
            "hall_sales": prior_hall if chart_previous else None,
            "date_from": str(chart_previous_from),
            "date_to": str(chart_previous_to - timedelta(days=1)),
            "cutoff_hour": cutoff,
        }

        # Executive analytics uses exactly the same scope and comparison windows as KPIs.
        async def executive_metrics(where, args):
            rows = await conn.fetch(f"""
                SELECT sr.restaurant_key, sr.payment_method, COUNT(*) AS row_count,
                       SUM(sr.total_amount) AS sales,
                       COUNT(CASE WHEN sr.extra_data::jsonb ? 'check_count'
                                  THEN (sr.extra_data::jsonb->>'check_count')::numeric
                                  WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END) AS check_rows,
                       SUM(CASE WHEN sr.extra_data::jsonb ? 'check_count'
                                THEN (sr.extra_data::jsonb->>'check_count')::numeric
                                WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END) AS checks,
                       COUNT(sr.extra_data::jsonb->>'reported_discount') AS discount_rows,
                       SUM((sr.extra_data::jsonb->>'reported_discount')::numeric) AS discounts
                FROM sales_records sr {where} GROUP BY 1, 2
            """, *args)
            return _executive_restaurant_metrics(rows, order_mapping)

        executive_current = await executive_metrics(w, params)
        executive_previous = await executive_metrics(chart_previous_where, chart_previous_params)
        executive_restaurants = [
            {"key": r["key"], "name": r["name"],
             "current": executive_current.get(r["key"]),
             "previous": executive_previous.get(r["key"])}
            for r in by_rest
        ]

        def chart_points(rows, start):
            points = {}
            for item in rows:
                offset = (item["day"] - start).days
                idx = item["hour"] if days == 1 else offset
                if idx is None or idx < 0 or idx >= (24 if days == 1 else days):
                    continue
                category = order_mapping.get(item["method"] or "", "Не распределено")
                point = points.setdefault(idx, {"total": 0.0, "hall": 0.0, "delivery": 0.0})
                amount = float(item["sales"] or 0)
                point["total"] += amount
                if category == "Зал":
                    point["hall"] += amount
                elif category == "Доставка":
                    point["delivery"] += amount
            return points

        chart_current_points = chart_points(chart_current, date_from)
        chart_previous_points = chart_points(chart_previous, chart_previous_from)
        chart_length = 24 if days == 1 else days
        chart_series = {
            "granularity": "hour" if days == 1 else "day",
            "comparison_label": (f"Прошлая неделя до {cutoff:02d}:00" if cutoff is not None else "Тот же день прошлой недели" if days == 1 else "Предыдущий аналогичный период"),
            "previous_has_data": bool(chart_previous_points),
            "cutoff_hour": cutoff,
            "points": [
                {
                    "label": f"{i:02d}:00" if days == 1 else str(date_from + timedelta(days=i)),
                    **chart_current_points.get(i, {"total": 0.0, "hall": 0.0, "delivery": 0.0}),
                    "has_data": i in chart_current_points,
                    "previous_has_data": i in chart_previous_points,
                    "previous": chart_previous_points.get(i, {"total": 0.0, "hall": 0.0, "delivery": 0.0}),
                }
                for i in range(chart_length)
            ],
        }
        order_rows = await conn.fetch(
            f"""SELECT sr.payment_method method, SUM(sr.total_amount) sales,
                       SUM(sr.quantity) checks
                FROM sales_records sr {w}
                GROUP BY sr.payment_method""", *params)
        restaurant_channels = {}
        for item in restaurant_channel_rows:
            key = item["restaurant_key"]
            category = order_mapping.get(item["payment_method"] or "", "Не распределено")
            if category not in ("Зал", "Доставка"):
                category = "Не распределено"
            channel_totals = restaurant_channels.setdefault(
                key, {"Зал": 0.0, "Доставка": 0.0, "Не распределено": 0.0})
            channel_totals[category] += float(item["sales"] or 0)

        order_types = {name: {"type": name, "sales": 0.0, "checks": 0}
                       for name in ("Зал", "Доставка", "Не распределено")}
        for item in order_rows:
            method = item["method"] or ""
            category = order_mapping.get(method, "Не распределено")
            if category not in order_types:
                category = "Не распределено"
            order_types[category]["sales"] += float(item["sales"] or 0)
            order_types[category]["checks"] += int(item["checks"] or 0)

        day_comparison = {
            "date": str(comparison_day), "previous_date": str(last_week_day),
            "cutoff_hour": cutoff_hour,
            "has_current": comparison_day in {r["sale_date"] for r in comparison_days_present},
            "has_previous": last_week_day in {r["sale_date"] for r in comparison_days_present},
            "current": {"Зал": 0.0, "Доставка": 0.0, "Не распределено": 0.0},
            "previous": {"Зал": 0.0, "Доставка": 0.0, "Не распределено": 0.0},
            "hours": {},
        }
        for item in compare_rows:
            bucket = "current" if item["sale_date"] == comparison_day else "previous"
            category = order_mapping.get(item["method"] or "", "Не распределено")
            if category not in day_comparison[bucket]:
                category = "Не распределено"
            amount = float(item["sales"] or 0)
            day_comparison[bucket][category] += amount
            hour = int(item["opening_hour"])
            slot = day_comparison["hours"].setdefault(hour, {"hour": hour, "current": 0.0, "previous": 0.0})
            slot[bucket] += amount
        day_comparison["hours"] = [day_comparison["hours"][h] for h in sorted(day_comparison["hours"])]

        previous_types = {name: 0.0 for name in order_types}
        for item in previous_rows:
            category = order_mapping.get(item["method"] or "", "Не распределено")
            previous_types[category if category in previous_types else "Не распределено"] += float(item["sales"] or 0)
        hourly_types = {}
        for item in hourly_methods:
            hour = int(item["opening_hour"])
            category = order_mapping.get(item["method"] or "", "Не распределено")
            if category not in previous_types:
                category = "Не распределено"
            hourly_types.setdefault(hour, {"hour": hour, "Зал": 0.0,
                                            "Доставка": 0.0, "Не распределено": 0.0})
            hourly_types[hour][category] += float(item["sales"] or 0)

        by_payment = await conn.fetch(
            f"SELECT COALESCE(sr.payment_method,'Не указан') method, "
            f"SUM(sr.total_amount) total, COUNT(*) c "
            f"FROM sales_records sr {w} GROUP BY sr.payment_method ORDER BY total DESC", *params)

        # An import may contain rows for multiple restaurants even when its
        # history record is attached to a single restaurant. Match deletion scope.
        import_filter = "WHERE si.restaurant_key = ANY($1)" if scoped_keys is not None else ""
        deletion_scope = (
            "NOT EXISTS (SELECT 1 FROM sales_records sr WHERE sr.import_id = si.id "
            "AND NOT (sr.restaurant_key = ANY($2::text[])))"
            if allowed is not None else "TRUE"
        )
        imports = await conn.fetch(f"""
            SELECT si.*, u.full_name uploader_name,
                   {deletion_scope} AS can_delete
            FROM sales_imports si
            LEFT JOIN users u ON u.user_id = si.uploaded_by
            {import_filter} ORDER BY si.upload_date DESC LIMIT 20""",
            *([scoped_keys, allowed] if scoped_keys is not None and allowed is not None else ([scoped_keys] if scoped_keys is not None else [])))

        summary_filter = "AND restaurant_key = ANY($3)" if scoped_keys is not None else ""
        summaries = await conn.fetch(
            f"SELECT * FROM sales_daily_summary WHERE summary_date >= $1 AND summary_date < $2 {summary_filter} "
            f"ORDER BY summary_date DESC LIMIT 30", *params)

    return web.json_response({"success": True, "data": {
        "overview": overview,
        "daily_trend": [{"date": str(r["sale_date"]), "sales": float(r["s"] or 0),
                         "cost": float(r["c"] or 0), "profit": float(r["p"] or 0),
                         "items": int(r["q"] or 0)} for r in daily_trend],
        "by_order_type": [{**v, "previous_sales": previous_types[k]} for k, v in order_types.items()],
        "previous_total_sales": sum(previous_types.values()),
        "same_weekday_comparison": day_comparison,
        "hourly_by_order_type": [hourly_types[k] for k in sorted(hourly_types)],
        "hourly_revenue": [{"hour": int(r["opening_hour"]), "sales": float(r["sales"] or 0),
                            "checks": int(r["checks"] or 0)} for r in hourly],
        "restaurant_channels": restaurant_channels,
        "executive_restaurants": executive_restaurants,
        "turnover_chart": chart_series,
        "by_restaurant": [{"key": r["key"], "name": r["name"],
                           "total_sales": float(r["total"] or 0), "profit": float(r["profit"] or 0)} for r in by_rest],
        "by_payment": [{"method": r["method"], "total_sales": float(r["total"] or 0),
                        "count": int(r["c"] or 0)} for r in by_payment],
        "imports": [{"id": i["id"], "filename": i["filename"], "restaurant_key": i["restaurant_key"],
                     "upload_date": str(i["upload_date"]), "rows_count": int(i["rows_count"] or 0),
                     "status": i["status"], "can_delete": i["can_delete"], "error_message": i["error_message"],
                     "uploader_name": i["uploader_name"]} for i in imports],
        "daily_summaries": [{"date": str(s["summary_date"]), "total_sales": float(s["total_sales"] or 0),
                             "total_cost": float(s["total_cost"] or 0), "total_profit": float(s["total_profit"] or 0),
                             "avg_margin": float(s["avg_margin"] or 0), "items_sold": int(s["total_items_sold"] or 0),
                             "transactions": int(s["total_transactions"] or 0), "avg_check": float(s["avg_check"] or 0),
                             "cash_sales": float(s["cash_sales"] or 0), "card_sales": float(s["card_sales"] or 0),
                             "online_sales": float(s["online_sales"] or 0),
                             "unique_products": int(s["unique_products"] or 0)} for s in summaries],
    }})



@routes.post("/api/sales/products")
@sales_required
async def sales_products(request: web.Request) -> web.Response:
    """Aggregated products and categories, scoped to authorized restaurants."""
    user = request["admin"]
    body = await request.json()
    key = body.get("restaurant_key")
    allowed = await _sales_restaurant_scope(request)
    if allowed is not None and key and key not in allowed:
        return web.json_response({"error": "Forbidden"}, status=403)

    days = {"7d": 7, "30d": 30, "90d": 90}.get(body.get("period"), 30)
    since = datetime.utcnow().date() - timedelta(days=days - 1)
    scoped = [key] if key else allowed
    conditions = ["sr.sale_date >= $1", "NULLIF(TRIM(sr.product_name), '') IS NOT NULL"]
    params = [since]
    if scoped is not None:
        conditions.append("sr.restaurant_key = ANY($2)")
        params.append(scoped)
    where, _ = _where(conditions, params)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        products = await conn.fetch(
            f"""SELECT sr.product_name name, COALESCE(sr.category, 'Без категории') category,
                 SUM(sr.quantity) quantity, SUM(sr.total_amount) sales,
                 SUM(sr.cost_amount) cost, SUM(sr.profit_amount) profit
                 FROM sales_records sr {where}
                 GROUP BY sr.product_name, COALESCE(sr.category, 'Без категории')
                 ORDER BY sales DESC LIMIT 100""", *params)
        categories = await conn.fetch(
            f"""SELECT COALESCE(sr.category, 'Без категории') name,
                 SUM(sr.quantity) quantity, SUM(sr.total_amount) sales,
                 SUM(sr.profit_amount) profit
                 FROM sales_records sr {where}
                 GROUP BY COALESCE(sr.category, 'Без категории')
                 ORDER BY sales DESC LIMIT 50""", *params)
    def normalize(rows, include_product_fields=False):
        return [{"name": r["name"],
                 "category": r["category"] if include_product_fields else None,
                 "quantity": float(r["quantity"] or 0),
                 "sales": float(r["sales"] or 0),
                 "profit": float(r["profit"] or 0),
                 **({"cost": float(r["cost"] or 0)} if include_product_fields else {})} for r in rows]
    return web.json_response({"success": True, "data": {
        "products": normalize(products, True), "categories": normalize(categories),
        "period_days": days,
    }})


@routes.post("/api/sales/records")
@sales_required
async def sales_records(request: web.Request) -> web.Response:
    user = request['admin']
    body = await request.json()
    key = body.get("restaurant_key")
    df, dt = _to_date(body.get("date_from")), _to_date(body.get("date_to"))
    cat = body.get("category"); prod = body.get("product_name")
    page = max(1, int(body.get("page", 1) or 1)); limit = max(1, min(500, int(body.get("limit", 100) or 100)))
    allowed = await _sales_restaurant_scope(request)

    cond, params, idx = [], [], 1
    if allowed is not None:
        if key and key not in allowed: return web.json_response({"error": "Forbidden"}, status=403)
        cond.append(f"sr.restaurant_key = ANY(${idx})"); params.append([key] if key else allowed); idx += 1
    elif key:
        cond.append(f"sr.restaurant_key = ${idx}"); params.append(key); idx += 1
    if df: cond.append(f"sr.sale_date >= ${idx}"); params.append(df); idx += 1
    if dt: cond.append(f"sr.sale_date <= ${idx}"); params.append(dt); idx += 1
    if cat: cond.append(f"sr.category ILIKE ${idx}"); params.append(f"%{cat}%"); idx += 1
    if prod: cond.append(f"sr.product_name ILIKE ${idx}"); params.append(f"%{prod}%"); idx += 1
    w, _ = _where(cond, params)

    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        total = await conn.fetchval(f"SELECT COUNT(*) FROM sales_records sr {w}", *params)
        rows = await conn.fetch(
            f"SELECT sr.*, r.name restaurant_name FROM sales_records sr "
            f"LEFT JOIN restaurants r ON r.key = sr.restaurant_key {w} "
            f"ORDER BY sr.sale_date DESC, sr.id DESC LIMIT ${idx} OFFSET ${idx+1}",
            *params, limit, (page - 1) * limit)

    return web.json_response({"success": True, "data": {
        "records": [_rec_to_json(r) for r in rows],
        "total": total, "page": page, "limit": limit,
        "pages": (total + limit - 1) // limit if limit > 0 else 1,
    }})


def _rec_to_json(r):
    return {"id": r["id"], "restaurant_key": r["restaurant_key"], "restaurant_name": r["restaurant_name"],
            "sale_date": str(r["sale_date"]), "category": r["category"], "subcategory": r["subcategory"],
            "product_name": r["product_name"], "sku": r["sku"], "quantity": int(r["quantity"] or 0),
            "unit_price": float(r["unit_price"] or 0), "total_amount": float(r["total_amount"] or 0),
            "cost_amount": float(r["cost_amount"] or 0), "profit_amount": float(r["profit_amount"] or 0),
            "profit_margin": float(r["profit_margin"] or 0), "payment_method": r["payment_method"],
            "shift_number": int(r["shift_number"] or 0), "employee_name": r["employee_name"],
            "discount_amount": float(r["discount_amount"] or 0)}


@routes.post("/api/sales/restaurants")
@sales_required
async def sales_restaurants(request: web.Request) -> web.Response:
    user = request['admin']
    allowed = await _sales_restaurant_scope(request)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        if allowed is not None:
            rows = await conn.fetch("""
                SELECT r.key, r.name, r.address,
                  (SELECT COUNT(*) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_records,
                  (SELECT COALESCE(SUM(total_amount),0) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_sales,
                  (SELECT MAX(sale_date) FROM sales_records sr WHERE sr.restaurant_key = r.key) last_sale_date
                FROM restaurants r WHERE r.key = ANY($1) ORDER BY r.sort NULLS FIRST, r.name""", allowed)
        else:
            rows = await conn.fetch("""
                SELECT r.key, r.name, r.address,
                  (SELECT COUNT(*) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_records,
                  (SELECT COALESCE(SUM(total_amount),0) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_sales,
                  (SELECT MAX(sale_date) FROM sales_records sr WHERE sr.restaurant_key = r.key) last_sale_date
                FROM restaurants r ORDER BY r.sort NULLS FIRST, r.name""")
    return web.json_response({"success": True, "data": [
        {"key": r["key"], "name": r["name"], "address": r["address"],
         "total_records": int(r["total_records"] or 0), "total_sales": float(r["total_sales"] or 0),
         "last_sale_date": str(r["last_sale_date"]) if r["last_sale_date"] else None} for r in rows]})


@routes.post("/api/sales/export")
@sales_required
async def export_sales(request: web.Request) -> web.Response:
    user = request['admin']
    body = await request.json()
    key = body.get("restaurant_key")
    df, dt = _to_date(body.get("date_from")), _to_date(body.get("date_to"))
    if not df and isinstance(body.get("period"), str):
        days = {"7d": 7, "30d": 30, "90d": 90}.get(body["period"], 30)
        df = datetime.utcnow().date() - timedelta(days=days)
    allowed = await _sales_restaurant_scope(request)

    cond, params, idx = [], [], 1
    if allowed is not None:
        if key and key not in allowed: return web.json_response({"error": "Forbidden"}, status=403)
        cond.append(f"sr.restaurant_key = ANY(${idx})"); params.append([key] if key else allowed); idx += 1
    elif key:
        cond.append(f"sr.restaurant_key = ${idx}"); params.append(key); idx += 1
    if df: cond.append(f"sr.sale_date >= ${idx}"); params.append(df); idx += 1
    if dt: cond.append(f"sr.sale_date <= ${idx}"); params.append(dt); idx += 1
    w, _ = _where(cond, params)

    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"SELECT sr.sale_date, sr.restaurant_key, r.name restaurant_name, sr.category, "
            f"sr.product_name, sr.quantity, sr.unit_price, sr.total_amount, sr.cost_amount, "
            f"sr.profit_amount, sr.payment_method, sr.employee_name "
            f"FROM sales_records sr LEFT JOIN restaurants r ON r.key = sr.restaurant_key {w} "
            f"ORDER BY sr.sale_date DESC", *params)

    def make_xlsx():
        from openpyxl.styles import Font, PatternFill
        wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Товарооборот"
        ws.append(["Дата", "Ресторан", "Ключ", "Категория", "Товар", "Кол-во",
                   "Цена", "Сумма", "Себестоимость", "Прибыль", "Оплата", "Сотрудник"])
        fill = PatternFill("solid", start_color="667eea")
        for c in ws[1]: c.fill = fill; c.font = Font(bold=True, color="FFFFFF")
        for r in rows:
            ws.append([r["sale_date"], r["restaurant_name"], r["restaurant_key"], r["category"],
                       r["product_name"], r["quantity"], r["unit_price"], r["total_amount"],
                       r["cost_amount"], r["profit_amount"], r["payment_method"], r["employee_name"]])
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col if c.value), default=0) + 4
            ws.column_dimensions[col[0].column_letter].width = min(width, 40)
        out = io.BytesIO(); wb.save(out); out.seek(0); wb.close()
        return out.read()

    data = await asyncio.to_thread(make_xlsx)
    return web.Response(body=data,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=sales_{datetime.utcnow():%Y%m%d_%H%M%S}.xlsx"})


@routes.get("/api/sales/template")
@sales_required
async def sales_template(request: web.Request) -> web.Response:
    def make():
        from openpyxl.styles import Font, PatternFill
        wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Шаблон"
        headers = ["sale_date", "restaurant_key", "category", "subcategory", "product_name", "sku",
                   "quantity", "unit_price", "total_amount", "cost_amount", "profit_amount",
                   "profit_margin", "payment_method", "shift_number", "employee_name", "discount_amount"]
        ws.append(headers)
        ws.append(["2026-11-20", "restaurant_1", "Напитки", "Кофе", "Капучино", "SKU001",
                   15, 250, 3750, 1200, 2550, 68.0, "Карта", 1, "Иванов И.И.", 0])
        fill = PatternFill("solid", start_color="667eea")
        for c in ws[1]: c.fill = fill; c.font = Font(bold=True, color="FFFFFF")
        out = io.BytesIO(); wb.save(out); out.seek(0); wb.close()
        return out.read()
    data = await asyncio.to_thread(make)
    return web.Response(body=data,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=sales_template.xlsx"})
 "
        "THEN (sr.extra_data::jsonb->>'opening_hour')::int END "
        f"< {cutoff}"
    )


@routes.post("/api/sales/dashboard")
@sales_required
async def sales_dashboard(request: web.Request) -> web.Response:
    user = request['admin']
    body = await request.json()
    now_moscow = datetime.now(ZoneInfo("Europe/Moscow"))
    period = body.get("period", "1d")
    key = body.get("restaurant_key")
    allowed = await _sales_restaurant_scope(request)
    if allowed is not None and key and key not in allowed:
        return web.json_response({"error": "Forbidden"}, status=403)
    # None means all restaurants (unrestricted admin). An empty list means no
    # restaurants. Never silently replace "all" with the TU's first restaurant.
    scoped_keys = [key] if key else allowed
    if not key and "restaurant_keys" in body and body["restaurant_keys"] is not None:
        selected = body["restaurant_keys"]
        if not isinstance(selected, list) or any(not isinstance(k, str) or not k for k in selected):
            return web.json_response({"error": "Некорректный список ресторанов"}, status=400)
        if allowed is not None and any(k not in allowed for k in selected):
            return web.json_response({"error": "Forbidden"}, status=403)
        scoped_keys = list(dict.fromkeys(selected))
    if period == "custom":
        try:
            date_from = date.fromisoformat(body["date_from"])
            date_to = date.fromisoformat(body["date_to"])
        except (ValueError, TypeError, KeyError):
            return web.json_response({"error": "Укажите корректные даты начала и окончания"}, status=400)
        if date_to < date_from or (date_to - date_from).days > 366:
            return web.json_response({"error": "Период должен быть от 1 до 367 дней"}, status=400)
        days = (date_to - date_from).days + 1
    else:
        days = {"1d": 1, "7d": 7, "30d": 30, "90d": 90, "365d": 365}.get(period, 30)
        date_to = now_moscow.date()
        date_from = date_to - timedelta(days=days - 1)
    end_exclusive = date_to + timedelta(days=1)
    conditions = ["sr.sale_date >= $1", "sr.sale_date < $2"]
    params = [date_from, end_exclusive]
    if scoped_keys is not None:
        conditions.append("sr.restaurant_key = ANY($3)")
        params.append(scoped_keys)
    # Same completed hours on both sides for today; no guessed opening hours.
    cutoff = now_moscow.hour if days == 1 and date_from == now_moscow.date() else None
    if cutoff is not None:
        conditions.append(_sales_completed_hour_condition(cutoff))
    w, _ = _where(conditions, params)

    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"SELECT COALESCE(SUM(sr.total_amount), 0) AS s, COALESCE(SUM(sr.cost_amount), 0) AS c, "
            f"COALESCE(SUM(sr.profit_amount), 0) AS p, COALESCE(SUM(sr.quantity), 0) AS i, COUNT(*) AS row_count "
            f"FROM sales_records sr {w}", *params)
        ts, tc, tp, ti = float(row["s"]), float(row["c"]), float(row["p"]), int(row["i"])
        overview = {
            "total_sales": ts, "total_cost": tc, "total_profit": tp,
            "avg_margin": round(tp * 100 / ts, 2) if ts else 0,
            "total_items_sold": ti, "period_days": days,
            "has_data": bool(row["row_count"]), "cutoff_hour": cutoff,
        }
        async def period_metrics(where, args, sales):
            metrics = await conn.fetchrow(
                f"""SELECT COUNT(*) AS rows_count,
                SUM(CASE WHEN sr.extra_data::jsonb ? 'check_count'
                         THEN (sr.extra_data::jsonb->>'check_count')::numeric
                         WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END) AS checks,
                SUM((sr.extra_data::jsonb->>'guest_count')::numeric) AS guests,
                SUM((sr.extra_data::jsonb->>'reported_discount')::numeric) AS discounts,
                COUNT(CASE WHEN sr.extra_data::jsonb ? 'check_count' THEN (sr.extra_data::jsonb->>'check_count')::numeric
                           WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END) AS check_rows,
                COUNT(sr.extra_data::jsonb->>'guest_count') AS guest_rows,
                COUNT(sr.extra_data::jsonb->>'reported_discount') AS discount_rows
                FROM sales_records sr {where}""", *args)
            result = {}
            for field, coverage in (("checks", "check_rows"), ("guests", "guest_rows"), ("discounts", "discount_rows")):
                result[field] = float(metrics[field]) if metrics[field] is not None and metrics[coverage] == metrics["rows_count"] else None
            result["avg_check"] = sales / result["checks"] if result["checks"] else None
            result["sales_per_guest"] = sales / result["guests"] if result["guests"] else None
            return result

        overview.update(await period_metrics(w, params, ts))
        daily_trend = await conn.fetch(
            f"SELECT sr.sale_date, SUM(sr.total_amount) s, SUM(sr.cost_amount) c, "
            f"SUM(sr.profit_amount) p, SUM(sr.quantity) q "
            f"FROM sales_records sr {w} GROUP BY sr.sale_date ORDER BY sr.sale_date", *params)

        # Restrict both the LEFT JOIN and restaurant rows to the same scope.
        rest_filter = "WHERE r.key = ANY($3)" if scoped_keys is not None else ""
        join_filter = "AND sr.restaurant_key = ANY($3)" if scoped_keys is not None else ""
        by_rest = await conn.fetch(f"""
            SELECT r.name, r.key, COALESCE(SUM(sr.total_amount),0) total,
                   COALESCE(SUM(sr.profit_amount),0) profit
            FROM restaurants r LEFT JOIN sales_records sr
              ON sr.restaurant_key = r.key AND sr.sale_date >= $1 AND sr.sale_date < $2 {join_filter}
            {rest_filter}
            GROUP BY r.key, r.name ORDER BY total DESC""", *params)

        # Per-restaurant channel split uses the same authorized scope and date range.
        restaurant_channel_rows = await conn.fetch(
            f"""SELECT sr.restaurant_key, sr.payment_method, SUM(sr.total_amount) AS sales
                FROM sales_records sr {w}
                GROUP BY sr.restaurant_key, sr.payment_method""", *params)

        # Aggregate only records that carry a valid opening hour.
        hour_conditions = conditions + [
            "sr.extra_data IS NOT NULL",
            "(sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'"
        ]
        hour_where, _ = _where(hour_conditions, params)
        hourly = await conn.fetch(
            f"""SELECT (sr.extra_data::jsonb->>'opening_hour')::int AS opening_hour,
                       SUM(sr.total_amount) sales, SUM(sr.quantity) checks
                FROM sales_records sr {hour_where}
                GROUP BY 1 ORDER BY 1""", *params)

        # Previous equal-length period: turnover and Hall/Delivery comparison.
        previous_from = date_from - timedelta(days=days)
        previous_conditions = [
            "sr.sale_date >= $1",
            "sr.sale_date < $2",
        ]
        previous_params = [previous_from, date_from]
        if scoped_keys is not None:
            previous_conditions.append("sr.restaurant_key = ANY($3)")
            previous_params.append(scoped_keys)
        if cutoff is not None:
            previous_conditions.append(_sales_completed_hour_condition(cutoff))
        previous_where, _ = _where(previous_conditions, previous_params)
        previous_rows = await conn.fetch(
            f"""SELECT sr.payment_method method, SUM(sr.total_amount) sales
                FROM sales_records sr {previous_where}
                GROUP BY sr.payment_method""", *previous_params)

        # Hour-by-hour breakdown by payment method, then map to order type.
        hourly_methods = await conn.fetch(
            f"""SELECT (sr.extra_data::jsonb->>'opening_hour')::int AS opening_hour,
                       sr.payment_method method, SUM(sr.total_amount) sales
                FROM sales_records sr {hour_where}
                GROUP BY 1, 2 ORDER BY 1""", *params)

        # Compare one selected day with the same weekday seven days earlier.
        # Cutoff is exclusive: 16:00 means sales through 15:59.
        try:
            comparison_day = date.fromisoformat(body.get("comparison_date") or str(datetime.now(ZoneInfo("Europe/Moscow")).date()))
            cutoff_hour = int(body.get("comparison_hour", datetime.now(ZoneInfo("Europe/Moscow")).hour))
        except (TypeError, ValueError):
            return web.json_response({"error": "Некорректная дата или час сравнения"}, status=400)
        if not 0 <= cutoff_hour <= 24:
            return web.json_response({"error": "Час сравнения должен быть от 0 до 24"}, status=400)
        last_week_day = comparison_day - timedelta(days=7)
        compare_filter = "AND sr.restaurant_key = ANY($4)" if scoped_keys is not None else ""
        compare_args = [comparison_day, last_week_day, cutoff_hour]
        if scoped_keys is not None:
            compare_args.append(scoped_keys)
        compare_rows = await conn.fetch(f"""
            SELECT sr.sale_date, (sr.extra_data::jsonb->>'opening_hour')::int AS opening_hour,
                   sr.payment_method AS method, SUM(sr.total_amount) AS sales
            FROM sales_records sr
            WHERE sr.sale_date IN ($1, $2)
              AND sr.extra_data IS NOT NULL
              AND (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
              AND (sr.extra_data::jsonb->>'opening_hour')::int < $3
              {compare_filter}
            GROUP BY 1, 2, 3 ORDER BY 1, 2
        """, *compare_args)
        comparison_days_present = await conn.fetch(
            "SELECT DISTINCT sale_date FROM sales_records WHERE sale_date IN ($1, $2)"
            + (" AND restaurant_key = ANY($3)" if scoped_keys is not None else ""),
            *([comparison_day, last_week_day, scoped_keys]
              if scoped_keys is not None else [comparison_day, last_week_day]))
        # Time-series for the leading chart. Both windows use the same restaurant scope.
        # Today compares with the same weekday last week; longer periods compare
        # with the immediately preceding period of equal length.
        chart_previous_from = date_from - timedelta(days=7) if days == 1 else previous_from
        chart_previous_to = chart_previous_from + timedelta(days=days)
        chart_previous_params = [chart_previous_from, chart_previous_to]
        if scoped_keys is not None:
            chart_previous_params.append(scoped_keys)
        chart_previous_where, _ = _where(previous_conditions, chart_previous_params)
        chart_current = await conn.fetch(
            f"""SELECT sr.sale_date AS day, sr.payment_method AS method,
                       CASE WHEN sr.extra_data IS NOT NULL
                             AND (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (sr.extra_data::jsonb->>'opening_hour')::int
                            ELSE NULL END AS hour,
                       SUM(sr.total_amount) AS sales
                FROM sales_records sr {w}
                GROUP BY 1, 2, 3""", *params)
        chart_previous = await conn.fetch(
            f"""SELECT sr.sale_date AS day, sr.payment_method AS method,
                       CASE WHEN sr.extra_data IS NOT NULL
                             AND (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (sr.extra_data::jsonb->>'opening_hour')::int
                            ELSE NULL END AS hour,
                       SUM(sr.total_amount) AS sales
                FROM sales_records sr {chart_previous_where}
                GROUP BY 1, 2, 3""", *chart_previous_params)
        order_mapping = await _order_type_mapping(conn)
        prior_sales = sum(float(item["sales"] or 0) for item in chart_previous)
        prior_delivery = sum(float(item["sales"] or 0) for item in chart_previous
                             if order_mapping.get(item["method"] or "") == "Доставка")
        overview["previous_metrics"] = {
            **await period_metrics(chart_previous_where, chart_previous_params, prior_sales),
            "total_sales": prior_sales if chart_previous else None,
            "delivery_share": 100 * prior_delivery / prior_sales if prior_sales > 0 else None,
            "date_from": str(chart_previous_from),
            "date_to": str(chart_previous_to - timedelta(days=1)),
            "cutoff_hour": cutoff,
        }

        # Executive analytics uses exactly the same scope and comparison windows as KPIs.
        async def executive_metrics(where, args):
            rows = await conn.fetch(f"""
                SELECT sr.restaurant_key, sr.payment_method, COUNT(*) AS row_count,
                       SUM(sr.total_amount) AS sales,
                       COUNT(CASE WHEN sr.extra_data::jsonb ? 'check_count'
                                  THEN (sr.extra_data::jsonb->>'check_count')::numeric
                                  WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END) AS check_rows,
                       SUM(CASE WHEN sr.extra_data::jsonb ? 'check_count'
                                THEN (sr.extra_data::jsonb->>'check_count')::numeric
                                WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END) AS checks,
                       COUNT(sr.extra_data::jsonb->>'reported_discount') AS discount_rows,
                       SUM((sr.extra_data::jsonb->>'reported_discount')::numeric) AS discounts
                FROM sales_records sr {where} GROUP BY 1, 2
            """, *args)
            return _executive_restaurant_metrics(rows, order_mapping)

        executive_current = await executive_metrics(w, params)
        executive_previous = await executive_metrics(chart_previous_where, chart_previous_params)
        executive_restaurants = [
            {"key": r["key"], "name": r["name"],
             "current": executive_current.get(r["key"]),
             "previous": executive_previous.get(r["key"])}
            for r in by_rest
        ]

        def chart_points(rows, start):
            points = {}
            for item in rows:
                offset = (item["day"] - start).days
                idx = item["hour"] if days == 1 else offset
                if idx is None or idx < 0 or idx >= (24 if days == 1 else days):
                    continue
                category = order_mapping.get(item["method"] or "", "Не распределено")
                point = points.setdefault(idx, {"total": 0.0, "hall": 0.0, "delivery": 0.0})
                amount = float(item["sales"] or 0)
                point["total"] += amount
                if category == "Зал":
                    point["hall"] += amount
                elif category == "Доставка":
                    point["delivery"] += amount
            return points

        chart_current_points = chart_points(chart_current, date_from)
        chart_previous_points = chart_points(chart_previous, chart_previous_from)
        chart_length = 24 if days == 1 else days
        chart_series = {
            "granularity": "hour" if days == 1 else "day",
            "comparison_label": (f"Прошлая неделя до {cutoff:02d}:00" if cutoff is not None else "Тот же день прошлой недели" if days == 1 else "Предыдущий аналогичный период"),
            "previous_has_data": bool(chart_previous_points),
            "cutoff_hour": cutoff,
            "points": [
                {
                    "label": f"{i:02d}:00" if days == 1 else str(date_from + timedelta(days=i)),
                    **chart_current_points.get(i, {"total": 0.0, "hall": 0.0, "delivery": 0.0}),
                    "has_data": i in chart_current_points,
                    "previous_has_data": i in chart_previous_points,
                    "previous": chart_previous_points.get(i, {"total": 0.0, "hall": 0.0, "delivery": 0.0}),
                }
                for i in range(chart_length)
            ],
        }
        order_rows = await conn.fetch(
            f"""SELECT sr.payment_method method, SUM(sr.total_amount) sales,
                       SUM(sr.quantity) checks
                FROM sales_records sr {w}
                GROUP BY sr.payment_method""", *params)
        restaurant_channels = {}
        for item in restaurant_channel_rows:
            key = item["restaurant_key"]
            category = order_mapping.get(item["payment_method"] or "", "Не распределено")
            if category not in ("Зал", "Доставка"):
                category = "Не распределено"
            channel_totals = restaurant_channels.setdefault(
                key, {"Зал": 0.0, "Доставка": 0.0, "Не распределено": 0.0})
            channel_totals[category] += float(item["sales"] or 0)

        order_types = {name: {"type": name, "sales": 0.0, "checks": 0}
                       for name in ("Зал", "Доставка", "Не распределено")}
        for item in order_rows:
            method = item["method"] or ""
            category = order_mapping.get(method, "Не распределено")
            if category not in order_types:
                category = "Не распределено"
            order_types[category]["sales"] += float(item["sales"] or 0)
            order_types[category]["checks"] += int(item["checks"] or 0)

        day_comparison = {
            "date": str(comparison_day), "previous_date": str(last_week_day),
            "cutoff_hour": cutoff_hour,
            "has_current": comparison_day in {r["sale_date"] for r in comparison_days_present},
            "has_previous": last_week_day in {r["sale_date"] for r in comparison_days_present},
            "current": {"Зал": 0.0, "Доставка": 0.0, "Не распределено": 0.0},
            "previous": {"Зал": 0.0, "Доставка": 0.0, "Не распределено": 0.0},
            "hours": {},
        }
        for item in compare_rows:
            bucket = "current" if item["sale_date"] == comparison_day else "previous"
            category = order_mapping.get(item["method"] or "", "Не распределено")
            if category not in day_comparison[bucket]:
                category = "Не распределено"
            amount = float(item["sales"] or 0)
            day_comparison[bucket][category] += amount
            hour = int(item["opening_hour"])
            slot = day_comparison["hours"].setdefault(hour, {"hour": hour, "current": 0.0, "previous": 0.0})
            slot[bucket] += amount
        day_comparison["hours"] = [day_comparison["hours"][h] for h in sorted(day_comparison["hours"])]

        previous_types = {name: 0.0 for name in order_types}
        for item in previous_rows:
            category = order_mapping.get(item["method"] or "", "Не распределено")
            previous_types[category if category in previous_types else "Не распределено"] += float(item["sales"] or 0)
        hourly_types = {}
        for item in hourly_methods:
            hour = int(item["opening_hour"])
            category = order_mapping.get(item["method"] or "", "Не распределено")
            if category not in previous_types:
                category = "Не распределено"
            hourly_types.setdefault(hour, {"hour": hour, "Зал": 0.0,
                                            "Доставка": 0.0, "Не распределено": 0.0})
            hourly_types[hour][category] += float(item["sales"] or 0)

        by_payment = await conn.fetch(
            f"SELECT COALESCE(sr.payment_method,'Не указан') method, "
            f"SUM(sr.total_amount) total, COUNT(*) c "
            f"FROM sales_records sr {w} GROUP BY sr.payment_method ORDER BY total DESC", *params)

        # An import may contain rows for multiple restaurants even when its
        # history record is attached to a single restaurant. Match deletion scope.
        import_filter = "WHERE si.restaurant_key = ANY($1)" if scoped_keys is not None else ""
        deletion_scope = (
            "NOT EXISTS (SELECT 1 FROM sales_records sr WHERE sr.import_id = si.id "
            "AND NOT (sr.restaurant_key = ANY($2::text[])))"
            if allowed is not None else "TRUE"
        )
        imports = await conn.fetch(f"""
            SELECT si.*, u.full_name uploader_name,
                   {deletion_scope} AS can_delete
            FROM sales_imports si
            LEFT JOIN users u ON u.user_id = si.uploaded_by
            {import_filter} ORDER BY si.upload_date DESC LIMIT 20""",
            *([scoped_keys, allowed] if scoped_keys is not None and allowed is not None else ([scoped_keys] if scoped_keys is not None else [])))

        summary_filter = "AND restaurant_key = ANY($3)" if scoped_keys is not None else ""
        summaries = await conn.fetch(
            f"SELECT * FROM sales_daily_summary WHERE summary_date >= $1 AND summary_date < $2 {summary_filter} "
            f"ORDER BY summary_date DESC LIMIT 30", *params)

    return web.json_response({"success": True, "data": {
        "overview": overview,
        "daily_trend": [{"date": str(r["sale_date"]), "sales": float(r["s"] or 0),
                         "cost": float(r["c"] or 0), "profit": float(r["p"] or 0),
                         "items": int(r["q"] or 0)} for r in daily_trend],
        "by_order_type": [{**v, "previous_sales": previous_types[k]} for k, v in order_types.items()],
        "previous_total_sales": sum(previous_types.values()),
        "same_weekday_comparison": day_comparison,
        "hourly_by_order_type": [hourly_types[k] for k in sorted(hourly_types)],
        "hourly_revenue": [{"hour": int(r["opening_hour"]), "sales": float(r["sales"] or 0),
                            "checks": int(r["checks"] or 0)} for r in hourly],
        "restaurant_channels": restaurant_channels,
        "executive_restaurants": executive_restaurants,
        "turnover_chart": chart_series,
        "by_restaurant": [{"key": r["key"], "name": r["name"],
                           "total_sales": float(r["total"] or 0), "profit": float(r["profit"] or 0)} for r in by_rest],
        "by_payment": [{"method": r["method"], "total_sales": float(r["total"] or 0),
                        "count": int(r["c"] or 0)} for r in by_payment],
        "imports": [{"id": i["id"], "filename": i["filename"], "restaurant_key": i["restaurant_key"],
                     "upload_date": str(i["upload_date"]), "rows_count": int(i["rows_count"] or 0),
                     "status": i["status"], "can_delete": i["can_delete"], "error_message": i["error_message"],
                     "uploader_name": i["uploader_name"]} for i in imports],
        "daily_summaries": [{"date": str(s["summary_date"]), "total_sales": float(s["total_sales"] or 0),
                             "total_cost": float(s["total_cost"] or 0), "total_profit": float(s["total_profit"] or 0),
                             "avg_margin": float(s["avg_margin"] or 0), "items_sold": int(s["total_items_sold"] or 0),
                             "transactions": int(s["total_transactions"] or 0), "avg_check": float(s["avg_check"] or 0),
                             "cash_sales": float(s["cash_sales"] or 0), "card_sales": float(s["card_sales"] or 0),
                             "online_sales": float(s["online_sales"] or 0),
                             "unique_products": int(s["unique_products"] or 0)} for s in summaries],
    }})



@routes.post("/api/sales/products")
@sales_required
async def sales_products(request: web.Request) -> web.Response:
    """Aggregated products and categories, scoped to authorized restaurants."""
    user = request["admin"]
    body = await request.json()
    key = body.get("restaurant_key")
    allowed = await _sales_restaurant_scope(request)
    if allowed is not None and key and key not in allowed:
        return web.json_response({"error": "Forbidden"}, status=403)

    days = {"7d": 7, "30d": 30, "90d": 90}.get(body.get("period"), 30)
    since = datetime.utcnow().date() - timedelta(days=days - 1)
    scoped = [key] if key else allowed
    conditions = ["sr.sale_date >= $1", "NULLIF(TRIM(sr.product_name), '') IS NOT NULL"]
    params = [since]
    if scoped is not None:
        conditions.append("sr.restaurant_key = ANY($2)")
        params.append(scoped)
    where, _ = _where(conditions, params)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        products = await conn.fetch(
            f"""SELECT sr.product_name name, COALESCE(sr.category, 'Без категории') category,
                 SUM(sr.quantity) quantity, SUM(sr.total_amount) sales,
                 SUM(sr.cost_amount) cost, SUM(sr.profit_amount) profit
                 FROM sales_records sr {where}
                 GROUP BY sr.product_name, COALESCE(sr.category, 'Без категории')
                 ORDER BY sales DESC LIMIT 100""", *params)
        categories = await conn.fetch(
            f"""SELECT COALESCE(sr.category, 'Без категории') name,
                 SUM(sr.quantity) quantity, SUM(sr.total_amount) sales,
                 SUM(sr.profit_amount) profit
                 FROM sales_records sr {where}
                 GROUP BY COALESCE(sr.category, 'Без категории')
                 ORDER BY sales DESC LIMIT 50""", *params)
    def normalize(rows, include_product_fields=False):
        return [{"name": r["name"],
                 "category": r["category"] if include_product_fields else None,
                 "quantity": float(r["quantity"] or 0),
                 "sales": float(r["sales"] or 0),
                 "profit": float(r["profit"] or 0),
                 **({"cost": float(r["cost"] or 0)} if include_product_fields else {})} for r in rows]
    return web.json_response({"success": True, "data": {
        "products": normalize(products, True), "categories": normalize(categories),
        "period_days": days,
    }})


@routes.post("/api/sales/records")
@sales_required
async def sales_records(request: web.Request) -> web.Response:
    user = request['admin']
    body = await request.json()
    key = body.get("restaurant_key")
    df, dt = _to_date(body.get("date_from")), _to_date(body.get("date_to"))
    cat = body.get("category"); prod = body.get("product_name")
    page = max(1, int(body.get("page", 1) or 1)); limit = max(1, min(500, int(body.get("limit", 100) or 100)))
    allowed = await _sales_restaurant_scope(request)

    cond, params, idx = [], [], 1
    if allowed is not None:
        if key and key not in allowed: return web.json_response({"error": "Forbidden"}, status=403)
        cond.append(f"sr.restaurant_key = ANY(${idx})"); params.append([key] if key else allowed); idx += 1
    elif key:
        cond.append(f"sr.restaurant_key = ${idx}"); params.append(key); idx += 1
    if df: cond.append(f"sr.sale_date >= ${idx}"); params.append(df); idx += 1
    if dt: cond.append(f"sr.sale_date <= ${idx}"); params.append(dt); idx += 1
    if cat: cond.append(f"sr.category ILIKE ${idx}"); params.append(f"%{cat}%"); idx += 1
    if prod: cond.append(f"sr.product_name ILIKE ${idx}"); params.append(f"%{prod}%"); idx += 1
    w, _ = _where(cond, params)

    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        total = await conn.fetchval(f"SELECT COUNT(*) FROM sales_records sr {w}", *params)
        rows = await conn.fetch(
            f"SELECT sr.*, r.name restaurant_name FROM sales_records sr "
            f"LEFT JOIN restaurants r ON r.key = sr.restaurant_key {w} "
            f"ORDER BY sr.sale_date DESC, sr.id DESC LIMIT ${idx} OFFSET ${idx+1}",
            *params, limit, (page - 1) * limit)

    return web.json_response({"success": True, "data": {
        "records": [_rec_to_json(r) for r in rows],
        "total": total, "page": page, "limit": limit,
        "pages": (total + limit - 1) // limit if limit > 0 else 1,
    }})


def _rec_to_json(r):
    return {"id": r["id"], "restaurant_key": r["restaurant_key"], "restaurant_name": r["restaurant_name"],
            "sale_date": str(r["sale_date"]), "category": r["category"], "subcategory": r["subcategory"],
            "product_name": r["product_name"], "sku": r["sku"], "quantity": int(r["quantity"] or 0),
            "unit_price": float(r["unit_price"] or 0), "total_amount": float(r["total_amount"] or 0),
            "cost_amount": float(r["cost_amount"] or 0), "profit_amount": float(r["profit_amount"] or 0),
            "profit_margin": float(r["profit_margin"] or 0), "payment_method": r["payment_method"],
            "shift_number": int(r["shift_number"] or 0), "employee_name": r["employee_name"],
            "discount_amount": float(r["discount_amount"] or 0)}


@routes.post("/api/sales/restaurants")
@sales_required
async def sales_restaurants(request: web.Request) -> web.Response:
    user = request['admin']
    allowed = await _sales_restaurant_scope(request)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        if allowed is not None:
            rows = await conn.fetch("""
                SELECT r.key, r.name, r.address,
                  (SELECT COUNT(*) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_records,
                  (SELECT COALESCE(SUM(total_amount),0) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_sales,
                  (SELECT MAX(sale_date) FROM sales_records sr WHERE sr.restaurant_key = r.key) last_sale_date
                FROM restaurants r WHERE r.key = ANY($1) ORDER BY r.sort NULLS FIRST, r.name""", allowed)
        else:
            rows = await conn.fetch("""
                SELECT r.key, r.name, r.address,
                  (SELECT COUNT(*) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_records,
                  (SELECT COALESCE(SUM(total_amount),0) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_sales,
                  (SELECT MAX(sale_date) FROM sales_records sr WHERE sr.restaurant_key = r.key) last_sale_date
                FROM restaurants r ORDER BY r.sort NULLS FIRST, r.name""")
    return web.json_response({"success": True, "data": [
        {"key": r["key"], "name": r["name"], "address": r["address"],
         "total_records": int(r["total_records"] or 0), "total_sales": float(r["total_sales"] or 0),
         "last_sale_date": str(r["last_sale_date"]) if r["last_sale_date"] else None} for r in rows]})


@routes.post("/api/sales/export")
@sales_required
async def export_sales(request: web.Request) -> web.Response:
    user = request['admin']
    body = await request.json()
    key = body.get("restaurant_key")
    df, dt = _to_date(body.get("date_from")), _to_date(body.get("date_to"))
    if not df and isinstance(body.get("period"), str):
        days = {"7d": 7, "30d": 30, "90d": 90}.get(body["period"], 30)
        df = datetime.utcnow().date() - timedelta(days=days)
    allowed = await _sales_restaurant_scope(request)

    cond, params, idx = [], [], 1
    if allowed is not None:
        if key and key not in allowed: return web.json_response({"error": "Forbidden"}, status=403)
        cond.append(f"sr.restaurant_key = ANY(${idx})"); params.append([key] if key else allowed); idx += 1
    elif key:
        cond.append(f"sr.restaurant_key = ${idx}"); params.append(key); idx += 1
    if df: cond.append(f"sr.sale_date >= ${idx}"); params.append(df); idx += 1
    if dt: cond.append(f"sr.sale_date <= ${idx}"); params.append(dt); idx += 1
    w, _ = _where(cond, params)

    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"SELECT sr.sale_date, sr.restaurant_key, r.name restaurant_name, sr.category, "
            f"sr.product_name, sr.quantity, sr.unit_price, sr.total_amount, sr.cost_amount, "
            f"sr.profit_amount, sr.payment_method, sr.employee_name "
            f"FROM sales_records sr LEFT JOIN restaurants r ON r.key = sr.restaurant_key {w} "
            f"ORDER BY sr.sale_date DESC", *params)

    def make_xlsx():
        from openpyxl.styles import Font, PatternFill
        wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Товарооборот"
        ws.append(["Дата", "Ресторан", "Ключ", "Категория", "Товар", "Кол-во",
                   "Цена", "Сумма", "Себестоимость", "Прибыль", "Оплата", "Сотрудник"])
        fill = PatternFill("solid", start_color="667eea")
        for c in ws[1]: c.fill = fill; c.font = Font(bold=True, color="FFFFFF")
        for r in rows:
            ws.append([r["sale_date"], r["restaurant_name"], r["restaurant_key"], r["category"],
                       r["product_name"], r["quantity"], r["unit_price"], r["total_amount"],
                       r["cost_amount"], r["profit_amount"], r["payment_method"], r["employee_name"]])
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col if c.value), default=0) + 4
            ws.column_dimensions[col[0].column_letter].width = min(width, 40)
        out = io.BytesIO(); wb.save(out); out.seek(0); wb.close()
        return out.read()

    data = await asyncio.to_thread(make_xlsx)
    return web.Response(body=data,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=sales_{datetime.utcnow():%Y%m%d_%H%M%S}.xlsx"})


@routes.get("/api/sales/template")
@sales_required
async def sales_template(request: web.Request) -> web.Response:
    def make():
        from openpyxl.styles import Font, PatternFill
        wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Шаблон"
        headers = ["sale_date", "restaurant_key", "category", "subcategory", "product_name", "sku",
                   "quantity", "unit_price", "total_amount", "cost_amount", "profit_amount",
                   "profit_margin", "payment_method", "shift_number", "employee_name", "discount_amount"]
        ws.append(headers)
        ws.append(["2026-11-20", "restaurant_1", "Напитки", "Кофе", "Капучино", "SKU001",
                   15, 250, 3750, 1200, 2550, 68.0, "Карта", 1, "Иванов И.И.", 0])
        fill = PatternFill("solid", start_color="667eea")
        for c in ws[1]: c.fill = fill; c.font = Font(bold=True, color="FFFFFF")
        out = io.BytesIO(); wb.save(out); out.seek(0); wb.close()
        return out.read()
    data = await asyncio.to_thread(make)
    return web.Response(body=data,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=sales_template.xlsx"})
