"""
Routes для дашборда Товарооборот.
Загрузка Excel/CSV, аналитика, агрегации.
"""

import io
import csv
import json
from utils.sales_check_values import ALL_CHECKS, PAYMENT_CHECKS
import os
import asyncio
import uuid
import secrets
import hashlib
import logging
import math
import time
from datetime import datetime, date, timedelta
from calendar import monthrange
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
from functools import wraps

from aiohttp import web
import openpyxl
from asyncpg.exceptions import UndefinedTableError, LockNotAvailableError, DeadlockDetectedError, QueryCanceledError

import db
from middleware.rate_limit import get_client_ip
from utils.security import validate_login_data, verify_password, _check_rate_limit, _reset_rate_limit
from routes import sales_daily_report, sales_rating_board, sales_rating_goals, sales_rating_products
from routes import sales_telegram_demo, sales_telegram_schedule
from routes import sales_manual_turnover
from routes.auth import _sync_get_user_by_login
from routes.portal_access import role_for
from utils.portal_policy import Role
from utils.auth_helpers import _explicit_permission, _is_tu, _sync_get_tu_rests
from utils.auth_helpers import can_enter_sales_turnover

from scripts import check_iiko_sales_access as iiko_probe, check_iiko_sales_rating as iiko_rating_probe
from utils import iiko_rating_cash_check, iiko_rating_preview, iiko_sales, iiko_sales_check_history, iiko_sales_resync, iiko_sales_order_evidence
from utils.sales_monthly_plan import allocate_month
from utils.auth_helpers import operations_admin
from utils.sales_restaurant_status import active_sql
from utils.sales_hourly_plan import goal_through, hourly_goals, reference_dates
from utils.iiko_sales_worker import ACTIVE_CARD_RESTAURANTS, CARD_IDENTITY, RESTAURANT_ACTIVE

routes = web.RouteTableDef()


# ==================== ХЕЛПЕРЫ ====================

def is_ordinary_standards_specialist(user):
    position = user.get("position") if user else None
    return (isinstance(position, str) and user.get("is_super_admin") is not True
            and " ".join(position.casefold().split()) == "специалист по стандартам")


def standards_sales_read_allowed(user):
    return bool(is_ordinary_standards_specialist(user) and user.get("login") and not user.get("is_fired"))


def _sales_allowed(user):
    """Owner and operations delegates inherit Sales; other admins need a grant."""
    if not user or user.get("is_fired") or (user.get("position") or "").strip().casefold()=="тайный гость":
        return False
    if is_ordinary_standards_specialist(user):
        return False
    if operations_admin(user):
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
        headers = getattr(request, "headers", {})
        portal_request = "X-Wokker-Portal" in headers
        if portal_request:
            # Independent browser opt-in. Do not accept native/legacy bearer tokens
            # as a fallback and never advertise a second session to the frontend.
            from routes.portal_pilot import primary_enabled
            from routes.portal_sales import sales_allowed
            from routes.portal_session import get_portal_session_user

            no_cache = {"Cache-Control": "no-store"}
            if headers.getall("X-Wokker-Portal") != ["sales"] or not primary_enabled(request):
                return web.json_response({"error": "Sales: запрещённый контекст"}, status=403, headers=no_cache)
            user = await get_portal_session_user(request)
            if not user:
                return web.json_response({"error": "Sales: требуется вход"}, status=401, headers=no_cache)
            if is_ordinary_standards_specialist(user) or not sales_allowed(user):
                return web.json_response({"error": "Sales: право доступа отсутствует"}, status=403, headers=no_cache)
        else:
            user = await _sales_user(request)
            if not user:
                return web.json_response({"error": "Sales: требуется вход или право доступа"}, status=403)
        request["admin"] = user
        request["user"] = user
        response = await handler(request)
        if portal_request:
            response.headers["Cache-Control"] = "no-store"
        return response
    return wrapper


@routes.get("/api/sales/settings/rating-goals")
@routes.put("/api/sales/settings/rating-goals")
@sales_required
async def rating_goal_settings(request: web.Request) -> web.Response:
    return await sales_rating_goals.settings(request)


@routes.get("/api/sales/settings/rating-products/catalogue")
@sales_required
async def rating_catalogue(request: web.Request) -> web.Response:
    return await sales_rating_products.catalogue(request)


@routes.get("/api/sales/settings/rating-products/{category}")
@routes.put("/api/sales/settings/rating-products/{category}")
@sales_required
async def rating_product_settings(request: web.Request) -> web.Response:
    return await sales_rating_products.settings(request)


@routes.post("/api/sales/settings/telegram-demo")
@sales_required
async def sales_telegram_private_preview(request: web.Request) -> web.Response:
    return await sales_telegram_demo.private_preview(request)


@routes.get("/api/sales/settings/telegram-schedule")
@routes.post("/api/sales/settings/telegram-schedule")
@sales_required
async def telegram_schedule_settings(request: web.Request) -> web.Response:
    return await sales_telegram_schedule.settings(request)


@routes.get("/api/sales/settings/daily-report")
@routes.put("/api/sales/settings/daily-report")
@sales_required
async def daily_report_settings(request: web.Request) -> web.Response:
    return await sales_daily_report.settings(request)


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
        issued = await conn.fetchval(
            """INSERT INTO sales_sessions(token_hash, user_id)
               SELECT $1,u.user_id FROM users u
               WHERE u.user_id=$2 AND u.password_hash=$3 AND NOT u.is_fired
               FOR UPDATE OF u RETURNING user_id""",
            hashlib.sha256(token.encode("utf-8")).hexdigest(), user["user_id"], user["password_hash"])
    if issued is None:
        return web.json_response({"error": "Неверный логин или пароль"}, status=401)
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
    superadmin = user.get("is_super_admin") is True
    mappings = ()
    if superadmin:
        try:
            mappings = iiko_sales.sales_mappings(os.environ)
        except iiko_sales.SyncError:
            pass
    return web.json_response({
        "success": True, "full_name": user.get("full_name") or "", "layout_scope": str(user["user_id"]),
        "can_check_iiko": superadmin, "can_preview_iiko": bool(mappings),
        "iiko_restaurant_keys": [mapping.restaurant_key for mapping in mappings],
        "can_enter_sales_turnover": can_enter_sales_turnover(user),
    }, headers={"Cache-Control": "no-store"})


@routes.get("/api/sales/manual-turnover")
@routes.post("/api/sales/manual-turnover")
@sales_required
async def sales_manual_turnover_entry(request: web.Request) -> web.Response:
    return await sales_manual_turnover.settings(
        request, permitted=can_enter_sales_turnover, scope=_sales_restaurant_scope, is_office=_is_sales_office,
    )


# This endpoint is opt-in per click and never runs at startup or writes Sales data.
_iiko_next_check = 0.0
_iiko_check_running = False


@routes.post("/api/sales/iiko/check")
@sales_required
async def sales_iiko_check(request: web.Request) -> web.Response:
    global _iiko_next_check, _iiko_check_running
    headers = {"Cache-Control": "no-store"}
    if request["user"].get("is_super_admin") is not True:
        return web.json_response({"error": "Проверка доступна только супер-администратору."}, status=403, headers=headers)
    now = time.monotonic()
    if _iiko_check_running or now < _iiko_next_check:
        return web.json_response({"error": "Проверка только что запускалась. Повторите через минуту."}, status=429, headers={**headers, "Retry-After": "60"})
    try:
        values = iiko_probe.credentials(interactive=False)
    except iiko_probe.ProbeError:
        return web.json_response({"error": "Контейнер не получил все три секрета iiko."}, status=503, headers=headers)
    _iiko_next_check = now + 60
    _iiko_check_running = True
    try:
        organizations, fields = await asyncio.to_thread(iiko_probe.check_access, values, timeout=iiko_probe.MANUAL_METADATA_TIMEOUT)
    except iiko_probe.ProbeError as error:
        # ProbeError is formed locally; iiko response bodies are never exposed.
        return web.json_response({"error": str(error)}, status=502, headers=headers)
    finally:
        _iiko_check_running = False
    return web.json_response({"success": True, "organizations": organizations, "fields": fields}, headers=headers)


@routes.post("/api/sales/iiko/transport-check")
@sales_required
async def sales_iiko_transport_check(request: web.Request) -> web.Response:
    """Compare connection variants at a fixed public URL; never read iiko credentials."""
    global _iiko_next_check, _iiko_check_running
    headers = {"Cache-Control": "no-store"}
    if request["user"].get("is_super_admin") is not True:
        return web.json_response({"error": "Проверка доступна только супер-администратору."}, status=403, headers=headers)
    now = time.monotonic()
    if _iiko_check_running or now < _iiko_next_check:
        return web.json_response({"error": "Проверка только что запускалась. Повторите через минуту."},
                                 status=429, headers={**headers, "Retry-After": "60"})
    _iiko_next_check = now + 60
    _iiko_check_running = True
    try:
        result = await asyncio.wait_for(asyncio.to_thread(iiko_probe.compare_transports), timeout=22)
        return web.json_response({"success": True, **result}, headers=headers)
    except TimeoutError:
        return web.json_response({"error": "Истекло общее время сетевой проверки."}, status=504, headers=headers)
    finally:
        _iiko_check_running = False


@routes.post("/api/sales/iiko/saved-olap")
@sales_required
async def sales_iiko_saved_olap(request: web.Request) -> web.Response:
    """List saved iiko report templates on explicit superadmin request."""
    global _iiko_next_check, _iiko_check_running
    headers = {"Cache-Control": "no-store"}
    if request["user"].get("is_super_admin") is not True:
        return web.json_response({"error": "Проверка доступна только супер-администратору."}, status=403, headers=headers)
    now = time.monotonic()
    if _iiko_check_running or now < _iiko_next_check:
        return web.json_response({"error": "Повтори проверку через минуту."}, status=429,
                                 headers={**headers, "Retry-After": "60"})
    try:
        values = iiko_probe.credentials(interactive=False)
    except iiko_probe.ProbeError:
        return web.json_response({"error": "Контейнер не получил все три секрета iiko."}, status=503, headers=headers)
    _iiko_next_check = now + 60
    _iiko_check_running = True
    try:
        count, names = await asyncio.to_thread(iiko_probe.check_saved_olap, values)
        return web.json_response({"success": True, "count": count, "names": names}, headers=headers)
    except iiko_probe.ProbeError as error:
        return web.json_response({"error": str(error)}, status=502, headers=headers)
    finally:
        _iiko_check_running = False


@routes.post("/api/sales/iiko/catalogue-check")
@sales_required
async def sales_iiko_catalogue_check(request: web.Request) -> web.Response:
    """Check one iiko catalogue position using existing Sales credentials, without writes."""
    global _iiko_next_check, _iiko_check_running
    headers = {"Cache-Control": "no-store"}
    if request["user"].get("is_super_admin") is not True:
        return web.json_response({"error": "Проверка доступна только супер-администратору."}, status=403, headers=headers)
    if _iiko_check_running or time.monotonic() < _iiko_next_check:
        return web.json_response({"error": "Повтори проверку через минуту."}, status=429,
                                 headers={**headers, "Retry-After": "60"})
    try:
        values = iiko_probe.credentials(interactive=False)
    except iiko_probe.ProbeError:
        return web.json_response({"error": "Подключение iiko не настроено на сервере."}, status=503, headers=headers)
    _iiko_next_check = time.monotonic() + 60
    _iiko_check_running = True
    try:
        result = await asyncio.to_thread(iiko_rating_probe.check_catalogue, values)
        return web.json_response(result, headers=headers)
    except iiko_probe.ProbeError:
        return web.json_response({"error": "Не удалось проверить справочник iiko. Попробуй позже."},
                                 status=502, headers=headers)
    finally:
        _iiko_check_running = False


@routes.post("/api/sales/iiko/product-preview")
@sales_required
async def sales_iiko_product_preview(request: web.Request) -> web.Response:
    """Preview one configured restaurant and one closed Moscow day without writing to Sales."""
    global _iiko_next_check, _iiko_check_running
    headers = {"Cache-Control": "no-store"}
    def response(data, status=200):
        return web.json_response(data, status=status, headers=headers)
    if request["user"].get("is_super_admin") is not True:
        return response({"error": "Проверка доступна только супер-администратору."}, 403)
    try:
        b = await request.json()
        if type(b) is not dict or set(b) != {"restaurant_key", "day"}:
            raise ValueError
        key, raw_day = b["restaurant_key"], b["day"]
        day = date.fromisoformat(raw_day)
        today = datetime.now(ZoneInfo("Europe/Moscow")).date()
        if (type(key) is not str or not 1 <= len(key) <= 150 or key.strip() != key
                or not key.isprintable() or raw_day != day.isoformat() or not today-timedelta(days=31) <= day < today):
            raise ValueError
    except (TypeError, ValueError):
        return response({"error": "Выбери ресторан из карточек и закрытый день за последние 31 день."}, 400)
    if _iiko_check_running or time.monotonic() < _iiko_next_check:
        return web.json_response({"error": "Повтори проверку через минуту."}, status=429,
                                 headers={**headers, "Retry-After": "60"})
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        saved = await conn.fetchrow(ACTIVE_CARD_RESTAURANTS + " AND r.key = $1", key)
    if saved is None:
        return response({"error": "Ресторан закрыт либо его название и код iiko не настроены."}, 409)
    if _iiko_check_running or time.monotonic() < _iiko_next_check:
        return web.json_response({"error": "Повтори проверку через минуту."}, status=429,
                                 headers={**headers, "Retry-After": "60"})
    _iiko_next_check = time.monotonic() + 60
    _iiko_check_running = True
    try:
        result = await asyncio.wait_for(asyncio.to_thread(iiko_rating_preview.preview,
            saved["iiko_name"].strip(), saved["iiko_code"].strip(), day), timeout=55)
        return response({"success": True, "day": day.isoformat(), "restaurant_name": saved["name"], **result})
    except (iiko_probe.ProbeError, TimeoutError):
        return response({"error": "iiko не вернул данные предпросмотра. Продажи не изменились."}, 502)
    finally:
        _iiko_check_running = False


@routes.post("/api/sales/rating")
@sales_required
async def sales_rating(request: web.Request) -> web.Response:
    allowed = await _sales_restaurant_scope(request, active_only=True)
    return await sales_rating_board.board(request, allowed)


@routes.post("/api/sales/iiko/rating-cash-check")
@sales_required
async def sales_iiko_rating_cash_check(request: web.Request) -> web.Response:
    """Compare one configured category at one restaurant on a closed day, without writes."""
    global _iiko_next_check, _iiko_check_running
    def answer(data, status=200):
        return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})

    if request["user"].get("is_super_admin") is not True:
        return answer({"error": "Сверка доступна только супер-администратору Sales."}, 403)
    if request.content_type != "application/json":
        return answer({"error": "Ожидается JSON."}, 415)
    raw = bytearray()
    async for part in request.content.iter_chunked(512):
        if len(raw) + len(part) > 1024:
            return answer({"error": "Запрос слишком большой."}, 413)
        raw.extend(part)
    try:
        body = json.loads(raw)
        if type(body) is not dict or set(body) != {"restaurant_key", "day", "category"}:
            raise ValueError
        key, date_text, category = (body[k] for k in ("restaurant_key", "day", "category"))
        day = date.fromisoformat(date_text)
        today = datetime.now(ZoneInfo("Europe/Moscow")).date()
        if (type(key) is not str or not 1 <= len(key) <= 150 or key.strip() != key or not key.isprintable()
                or date_text != day.isoformat() or not today - timedelta(days=31) <= day < today
                or type(category) is not str or category not in sales_rating_products.KEYS):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        return answer({"error": "Выбери ресторан, категорию и закрытый день за последние 31 день."}, 400)
    if _iiko_check_running or time.monotonic() < _iiko_next_check:
        return answer({"error": "Повтори проверку через минуту."}, 429)
    try:
        async with db.get_pool(request.app).acquire() as conn:
            pause_until = await iiko_sales_resync.active_pause_until(conn)
            if pause_until is not None:
                return answer({"error": str(iiko_sales_resync.ResyncPaused(pause_until))}, 429)
            saved = await conn.fetchrow(ACTIVE_CARD_RESTAURANTS + " AND r.key = $1", key)
            if saved is None:
                return answer({"error": "Ресторан закрыт либо его карточка iiko не настроена."}, 409)
            items = await conn.fetchval(
                "SELECT product_ids FROM sales_rating_product_settings WHERE category = $1", category)
            # Do not use the legacy fallback mapping: only explicit settings can authorize cash attribution.
            raw_mapping = await conn.fetchval("SELECT mapping FROM sales_order_type_settings WHERE id = 1")
    except UndefinedTableError:
        return answer({"error": "Настройки рейтинга ещё недоступны."}, 503)
    mapping = json.loads(raw_mapping) if isinstance(raw_mapping, str) else raw_mapping
    if not items or not isinstance(mapping, dict) or not any(v == "Зал" for v in mapping.values()):
        return answer({"outcome": "not_configured"})
    if _iiko_check_running or time.monotonic() < _iiko_next_check:
        return answer({"error": "Повтори проверку через минуту."}, 429)
    _iiko_next_check = time.monotonic() + 60
    _iiko_check_running = True
    try:
        result = await asyncio.to_thread(iiko_rating_cash_check.check, saved["iiko_name"].strip(),
                                         saved["iiko_code"].strip(), day, {str(uid) for uid in items}, mapping,
                                         breakdown=True)
        for row in result.get("breakdown", ()):
            label = sales_rating_products.cached_product_label(request.app, row["product_id"])
            if label:
                row["product_label"] = label
        return answer({"day": day.isoformat(), "restaurant_name": saved["name"], "category": category, **result})
    except iiko_probe.ProbeError:
        return answer({"error": "iiko не вернул данные для сверки. Продажи не изменились."}, 502)
    finally:
        _iiko_check_running = False


@routes.post("/api/sales/iiko/configured-restaurants")
@sales_required
async def sales_iiko_configured_restaurants(request: web.Request) -> web.Response:
    headers = {"Cache-Control": "no-store"}
    if request["user"].get("is_super_admin") is not True:
        return web.json_response({"error": "forbidden"}, status=403, headers=headers)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        rows = await conn.fetch(ACTIVE_CARD_RESTAURANTS + " ORDER BY r.name, r.key")
    return web.json_response({"restaurants": [{"key": row["key"], "name": row["name"]} for row in rows]},
                             headers=headers)


@routes.get("/api/sales/iiko/pause-status")
@sales_required
async def sales_iiko_pause_status(request: web.Request) -> web.Response:
    """Read the recorded import cooldown; do not make a request to iiko."""
    headers = {"Cache-Control": "no-store"}
    if request["user"].get("is_super_admin") is not True:
        return web.json_response({"error": "Доступ только для супер-администратора."}, status=403, headers=headers)
    try:
        async with db.get_pool(request.app).acquire() as conn:
            until = await iiko_sales_resync.active_pause_until(conn)
    except UndefinedTableError:
        return web.json_response({"error": "Состояние паузы пока недоступно."}, status=503, headers=headers)
    return web.json_response({"paused_until": until.isoformat() if until else None}, headers=headers)


_iiko_resync_running = False
IIKO_CHECK_HISTORY = web.AppKey("iiko_check_history", iiko_sales_check_history.Job)


async def close_iiko_check_history(app):
    await app[IIKO_CHECK_HISTORY].stop()


@routes.get("/api/sales/iiko/checks-history")
@routes.post("/api/sales/iiko/checks-history")
@sales_required
async def sales_iiko_check_history(request: web.Request) -> web.Response:
    """Start/stop the explicitly requested, count-only backfill."""
    headers = {"Cache-Control": "no-store"}
    user = request["user"]
    if user.get("is_super_admin") is not True:
        return web.json_response({"error": "Доступ только для супер-администратора."}, status=403, headers=headers)
    job = request.app[IIKO_CHECK_HISTORY]
    if request.method == "POST":
        today = datetime.now(ZoneInfo("Europe/Moscow")).date()
        try:
            body = await request.json()
            action = body["action"]
            if action not in ("start", "stop") or (action == "stop" and set(body) != {"action"}):
                raise ValueError
            def limit(name):
                raw = body.get(name)
                if raw in (None, ""):
                    return None
                value = date.fromisoformat(raw)
                if raw != value.isoformat() or value >= today:
                    raise ValueError
                return value
            first, last = limit("start_day"), limit("end_day")
            if first and last and first > last:
                raise ValueError
            key = body.get("restaurant_key")
            if "restaurant_key" in body and (
                not isinstance(key, str) or not 1 <= len(key) <= 150
                or key.strip() != key or not key.isprintable()
                or first is None or first != last
            ):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return web.json_response({"error": "Укажи закрытые даты в правильном порядке. Для одного ресторана выбери один день."},
                                     status=400, headers=headers)
        if action == "stop":
            await job.stop()
        elif not job.start(db.get_pool(request.app), first, last, user["user_id"], restaurant_key=key):
            return web.json_response({"error": "Сейчас уже идёт загрузка или действует пауза iiko."},
                                     status=409, headers=headers)
    return web.json_response(job.progress.copy(), headers=headers)


@routes.post("/api/sales/iiko/emergency-sync")
@sales_required
async def sales_iiko_emergency_sync(request: web.Request) -> web.Response:
    global _iiko_resync_running
    headers = {"Cache-Control": "no-store"}

    def error(message, status):
        return web.json_response({"error": message}, status=status, headers=headers)

    user = request["user"]
    if user.get("is_super_admin") is not True:
        return error("Доступ только для супер-администратора.", 403)
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    try:
        body = await request.json()
        keys, value = body["restaurant_keys"], body["day"]
        day = date.fromisoformat(value)
        action = body["action"]
        version = body.get("version")
        if (not isinstance(keys, list) or not 1 <= len(keys) <= 2
                or any(not isinstance(key, str) or not 1 <= len(key) <= 120 for key in keys)
                or len(set(keys)) != len(keys) or day.isoformat() != value
                or day > today
                or action not in ("preview", "apply")
                or (action == "preview" and version is not None)
                or (action == "apply" and (not isinstance(version, str) or len(version) != 64
                    or any(ch not in "0123456789abcdef" for ch in version)))):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return error("Выберите сегодня или прошедшую дату и один или два разных ресторана.", 400)
    if _iiko_resync_running:
        return error("Экстренная синхронизация уже выполняется. Дождитесь результата.", 409)
    _iiko_resync_running = True
    try:
        result = await iiko_sales_resync.resync(
            db.get_pool(request.app), keys, day, actor_id=user["user_id"], version=version,
            save_records=_save_records, recalc_summary=_recalc_summary, live=day == today,
        )
        if result["applied"]:
            logging.info("Sales iiko manual resync actor=%s keys=%s day=%s outcomes=%s",
                         user["user_id"], sorted(keys), day, [row["status"] for row in result["rows"]])
        return web.json_response(result, headers=headers)
    except iiko_sales_resync.ResyncPaused as exc:
        return web.json_response({"error": str(exc), "paused_until": exc.until.isoformat()},
                                 status=409, headers=headers)
    except iiko_sales_resync.ResyncConflict as exc:
        return error(str(exc), 409)
    except (LockNotAvailableError, DeadlockDetectedError, QueryCanceledError):
        return error("Продажи заняты другой операцией. Сделайте новый предпросмотр.", 409)
    except (iiko_probe.ProbeError, TimeoutError):
        return error("Не удалось получить подтверждённые данные iiko. Продажи не изменены.", 502)
    finally:
        _iiko_resync_running = False


@routes.post("/api/sales/iiko/snapshot-diagnostic")
@sales_required
async def sales_iiko_snapshot_diagnostic(request: web.Request) -> web.Response:
    """Explain hourly Sales eligibility without calling iiko or changing sales."""
    headers = {"Cache-Control": "no-store"}
    if request["user"].get("is_super_admin") is not True:
        return web.json_response({"error": "Проверка доступна только супер-администратору."}, status=403, headers=headers)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError()
        key, raw_day = body["restaurant_key"], body["day"]
        if (not isinstance(key, str) or not 1 <= len(key) <= 150
                or key.strip() != key or not key.isprintable()):
            raise ValueError()
        day = date.fromisoformat(raw_day)
        now = datetime.now(ZoneInfo("Europe/Moscow"))
        today = now.date()
        if raw_day != day.isoformat() or not today - timedelta(days=31) <= day <= today:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "Выбери ресторан и дату за последние 31 день или сегодня."}, status=400, headers=headers)
    pool = db.get_pool(request.app)
    try:
        async with pool.acquire() as conn, conn.transaction(isolation="repeatable_read", readonly=True):
            hall, hall_configured = await _plan_hall_methods(conn)
            saved = await _sales_iiko_snapshot_summary(conn, key, day, hall or [])
    except UndefinedTableError:
        return web.json_response({"error": "Требуется миграция Sales."}, status=503, headers=headers)
    if saved is None:
        return web.json_response({"error": "Ресторан не найден."}, status=404, headers=headers)
    now = datetime.now(ZoneInfo("Europe/Moscow"))
    stamp = saved["stamp"].astimezone(now.tzinfo) if saved["stamp"] else None
    channels = {}
    for channel in ("all", "hall"):
        missing = saved[channel + "_missing"]
        future = saved[channel + "_future"] or []
        if channel == "hall" and not (hall_configured and hall):
            reason = "hall_not_configured"
        elif not saved["has_snapshot"]:
            reason = "no_snapshot"
        elif saved["status"] != "completed":
            reason = "import_not_completed"
        elif not saved["rows_count"]:
            reason = "no_rows"
        elif stamp is None:
            reason = "no_timestamp"
        elif stamp.date() != day:
            reason = "different_moscow_day"
        elif stamp > now:
            reason = "future_timestamp"
        elif missing:
            reason = "invalid_hour"
        elif future:
            reason = "nonzero_later_hour"
        else:
            reason = "accepted"
        channels[channel] = {"reason": reason, "invalid_hours": missing, "later_hours": future}
    return web.json_response({"success": True, "day": raw_day, "restaurant_name": saved["name"],
                              "historical": day != now.date(),
                              "snapshot_moscow": stamp.strftime("%d.%m.%Y %H:%M:%S") if stamp else None,
                              "channels": channels}, headers=headers)


async def _sales_iiko_snapshot_summary(conn, key, day, hall):
    return await conn.fetchrow("""
        WITH saved AS (
            SELECT r.name, s.import_id, i.status,
                   COALESCE(s.observed_at, i.processed_at) AS stamp
            FROM restaurants r
            LEFT JOIN sales_iiko_snapshots s ON s.restaurant_key=r.key AND s.sale_date=$2
            LEFT JOIN sales_imports i ON i.id=s.import_id
            WHERE r.key=$1
        ), rows AS (
            SELECT sr.id, sr.total_amount, sr.payment_method=ANY($3::text[]) AS in_hall,
                   CASE WHEN (sr.extra_data->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                        THEN (sr.extra_data->>'opening_hour')::int END AS hour
            FROM saved s
            JOIN sales_records sr ON sr.restaurant_key=$1 AND sr.sale_date=$2 AND sr.import_id=s.import_id
        ), checks AS (
            SELECT r.*, r.total_amount IS DISTINCT FROM 0 AND
                   r.hour > EXTRACT(HOUR FROM s.stamp AT TIME ZONE 'Europe/Moscow') AS later_with_revenue
            FROM rows r CROSS JOIN saved s
        )
        SELECT s.name, s.import_id IS NOT NULL AS has_snapshot, s.status, s.stamp,
               COUNT(c.id) AS rows_count,
               COUNT(c.id) FILTER (WHERE c.hour IS NULL) AS all_missing,
               COUNT(c.id) FILTER (WHERE c.hour IS NULL AND c.in_hall) AS hall_missing,
               ARRAY_AGG(DISTINCT c.hour ORDER BY c.hour) FILTER (WHERE c.later_with_revenue) AS all_future,
               ARRAY_AGG(DISTINCT c.hour ORDER BY c.hour) FILTER
                   (WHERE c.later_with_revenue AND c.in_hall) AS hall_future
        FROM saved s LEFT JOIN checks c ON TRUE
        GROUP BY s.name, s.import_id, s.status, s.stamp
    """, key, day, hall, timeout=5)


@routes.post("/api/sales/iiko/source-preview")
@sales_required
async def sales_iiko_source_preview(request: web.Request) -> web.Response:
    """Superadmin-only diagnostic. It does not write or approve Sales data."""
    global _iiko_next_check, _iiko_check_running
    headers = {"Cache-Control": "no-store"}
    if request["user"].get("is_super_admin") is not True:
        return web.json_response({"error": "Проверка доступна только супер-администратору."}, status=403, headers=headers)
    try:
        body = await request.json()
        breakdown = body.get("breakdown", False)
        receipt_metrics = body.get("receipt_metrics", False)
        receipt_import = body.get("receipt_import", False)
        receipt_channel_checks = body.get("receipt_channel_checks", False)
        receipt_attribution = body.get("receipt_attribution", False)
        receipt_evidence = body.get("receipt_evidence", False)
        receipt_order_evidence = body.get("receipt_order_evidence", False)
        modes = (breakdown, receipt_metrics, receipt_import, receipt_channel_checks, receipt_attribution,
                 receipt_evidence, receipt_order_evidence)
        if receipt_evidence and set(body) != {"restaurant_key", "day", "receipt_evidence"}:
            raise ValueError
        if receipt_order_evidence and set(body) != {"restaurant_key", "day", "receipt_order_evidence"}:
            raise ValueError
        if any(type(mode) is not bool for mode in modes) or sum(modes) > 1:
            raise ValueError
        raw_date = body["day"]
        key = body.get("restaurant_key")
        if (receipt_metrics or receipt_import or receipt_channel_checks or receipt_attribution or receipt_evidence or receipt_order_evidence) and key is None:
            raise ValueError
        if "restaurant_key" in body:
            if (not isinstance(key, str) or not 1 <= len(key) <= 150 or key.strip() != key
                    or not key.isprintable() or "name" in body or "code" in body):
                raise ValueError
        else:
            name, code = body["name"], body["code"]
        day = date.fromisoformat(raw_date)
        today = datetime.now(ZoneInfo("Europe/Moscow")).date()
        allowed_day = (day == today if receipt_import or receipt_attribution else
                       today - timedelta(days=7 if receipt_evidence or receipt_order_evidence else 31) <= day < today)
        if raw_date != day.isoformat() or not allowed_day:
            if receipt_evidence or receipt_order_evidence:
                return web.json_response({"error": "Выбери один закрытый день за последние 7 дней."}, status=400, headers=headers)
            raise ValueError
        if key is None and not all(isinstance(v, str) and 0 < len(v.strip()) <= n and v.isprintable()
                   for v, n in ((name, 150), (code, 40))):
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        return web.json_response({"error": "Выбери ресторан либо укажи название и код точки. Нужен закрытый день за последние 31 день."},
                                 status=400, headers=headers)
    if _iiko_check_running or time.monotonic() < _iiko_next_check:
        return web.json_response({"error": "Повтори проверку через минуту."}, status=429,
                                 headers={**headers, "Retry-After": "60"})
    meta = {}
    if key is not None:
        pool = db.get_pool(request.app)
        async with pool.acquire() as conn:
            saved = await conn.fetchrow(ACTIVE_CARD_RESTAURANTS + " AND r.key = $1", key)
            if saved is not None and (receipt_evidence or receipt_order_evidence):
                pause_until = await iiko_sales_resync.active_pause_until(conn)
                if pause_until is not None:
                    return web.json_response({"error": str(iiko_sales_resync.ResyncPaused(pause_until))}, status=429, headers=headers)
                # An unset mapping is not authority to assume the legacy channel defaults.
                try:
                    raw = await conn.fetchval("SELECT mapping FROM sales_order_type_settings WHERE id = 1")
                except UndefinedTableError:
                    raw = None
                try:
                    confirmed_mapping = json.loads(raw) if isinstance(raw, str) else raw
                except ValueError:
                    confirmed_mapping = None
                if not isinstance(confirmed_mapping, dict):
                    confirmed_mapping = {}
                confirmed_mapping = {k: v for k, v in confirmed_mapping.items()
                                     if isinstance(k, str) and isinstance(v, str) and v in _SALES_CHANNEL_TYPES.values()}
                if receipt_order_evidence:
                    # Only the existing iiko-owned point/day snapshot. Ignore
                    # foreign rows rather than comparing a mixed/Excel basis.
                    try:
                        stored_groups = await conn.fetch(f"""
                            SELECT sr.payment_method, CASE WHEN (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])
            return web.json_response({"error": "Ресторан закрыт либо его название и код iiko не настроены."},
                                     status=409, headers=headers)
        name, code = saved["iiko_name"], saved["iiko_code"]
        meta["restaurant_name"] = saved["name"]
        if _iiko_check_running or time.monotonic() < _iiko_next_check:
            return web.json_response({"error": "Повтори проверку через минуту."}, status=429,
                                     headers={**headers, "Retry-After": "60"})
    _iiko_next_check = time.monotonic() + 60
    _iiko_check_running = True
    try:
        if receipt_order_evidence:
            diagnostic = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales_order_evidence.preview, name.strip(), code.strip(), day,
                                  confirmed_mapping, stored_groups),
                timeout=58,
            )
            return web.json_response({**meta, "success": True, "day": day.isoformat(),
                                      "receipt_order_evidence": diagnostic}, headers=headers)
        if receipt_attribution or receipt_evidence:
            options = {"evidence_mapping": confirmed_mapping} if receipt_evidence else {}
            diagnostic = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales.preview_receipt_attribution, name.strip(), code.strip(), day, **options),
                timeout=58,
            )
            return web.json_response({**meta, "success": True, "day": day.isoformat(),
                                      "receipt_attribution": diagnostic}, headers=headers)
        if receipt_channel_checks:
            diagnostic = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales.preview_channel_checks, name.strip(), code.strip(), day),
                timeout=58,
            )
            return web.json_response({**meta, "success": True, "day": day.isoformat(),
                                      "receipt_channel_checks": diagnostic}, headers=headers)
        if receipt_import:
            diagnostic = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales.preview_receipt_import, name.strip(), code.strip(), day),
                timeout=58,
            )
            return web.json_response({**meta, "success": True, "day": day.isoformat(),
                                      "receipt_import": diagnostic}, headers=headers)
        if receipt_metrics:
            value = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales.preview_receipt_metrics, name.strip(), code.strip(), day),
                timeout=iiko_sales.MANUAL_PREVIEW_TIMEOUT,
            )
            async with pool.acquire() as conn:
                reference = await conn.fetch(_IIKO_EXCEL_REFERENCE, key, day)
            return web.json_response({**meta, "success": True, "day": day.isoformat(),
                                      "receipt_metrics": value,
                                      "excel_reference": iiko_sales.excel_receipt_reference(reference)},
                                     headers=headers)
        if breakdown:
            value = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales.preview_payment_revenue, name.strip(), code.strip(), day),
                timeout=iiko_sales.MANUAL_PREVIEW_TIMEOUT,
            )
            if key is not None:
                async with pool.acquire() as conn:
                    reference = await conn.fetch(_IIKO_EXCEL_REFERENCE, key, day)
                meta["excel_comparison"] = iiko_sales.compare_preview_revenue(reference, value.rows)
            return web.json_response({**meta, "success": True, "day": day.isoformat(), "department_id": value.department_id,
                                      "revenue": value.revenue, "rows": value.rows}, headers=headers)
        uid, amount = await asyncio.wait_for(
            asyncio.to_thread(iiko_sales.preview_daily_revenue, name.strip(), code.strip(), day),
            timeout=iiko_sales.MANUAL_PREVIEW_TIMEOUT,
        )
        return web.json_response({**meta, "success": True, "day": day.isoformat(), "department_id": uid, "revenue": amount},
                                 headers=headers)
    except (iiko_probe.ProbeError, TimeoutError) as error:
        return web.json_response({"error": str(error) or "iiko не ответил вовремя."}, status=502, headers=headers)
    finally:
        _iiko_check_running = False


_IIKO_EXCEL_REFERENCE = """
            SELECT sr.payment_method, sr.total_amount, sr.extra_data
              FROM sales_records sr
             WHERE sr.restaurant_key=$1 AND sr.sale_date=$2
               AND NOT EXISTS (SELECT 1 FROM sales_iiko_snapshots s WHERE s.import_id=sr.import_id)
             LIMIT 2001
            """


@routes.post("/api/sales/iiko/preview")
@sales_required
async def sales_iiko_preview(request: web.Request) -> web.Response:
    """Compare one historical daily snapshot to an existing manual Sales report."""
    global _iiko_next_check, _iiko_check_running
    headers = {"Cache-Control": "no-store"}
    if request["user"].get("is_super_admin") is not True:
        return web.json_response({"error": "Сверка доступна только супер-администратору."}, status=403, headers=headers)
    try:
        body = await request.json()
        raw_date = body["day"]
        key = body.get("restaurant_key")
        by_card = body.get("by_card", False)
        if type(by_card) is not bool or (by_card and not key):
            raise ValueError()
        if key is not None and (not isinstance(key, str) or not 1 <= len(key) <= 100
                                or key.strip() != key or not key.isprintable()):
            raise ValueError
        day = date.fromisoformat(raw_date)
        today = datetime.now(ZoneInfo("Europe/Moscow")).date()
        if raw_date != day.isoformat() or not today - timedelta(days=31) <= day < today:
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        return web.json_response({"error": "Выбери завершённый день за последние 31 день."}, status=400, headers=headers)
    pilot = None
    if not by_card:
        try:
            mappings = iiko_sales.sales_mappings(os.environ)
        except iiko_sales.SyncError as error:
            return web.json_response({"error": str(error)}, status=503, headers=headers)
        if not mappings:
            return web.json_response({"error": "Сопоставление ресторанов iiko ещё не настроено. Выбери ресторан из карточки."}, status=503, headers=headers)
        pilot = mappings[0] if key is None and len(mappings) == 1 else next(
            (mapping for mapping in mappings if mapping.restaurant_key == key), None,
        )
        if pilot is None:
            return web.json_response({"error": "Выбери ресторан с настроенным подключением iiko."}, status=400, headers=headers)
        key = pilot.restaurant_key
    now = time.monotonic()
    if _iiko_check_running or now < _iiko_next_check:
        return web.json_response({"error": "Повтори сверку через минуту."}, status=429,
                                 headers={**headers, "Retry-After": "60"})
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        saved = await conn.fetchrow(ACTIVE_CARD_RESTAURANTS + " AND r.key=$1", key) if by_card else None
        if by_card and saved is None:
            return web.json_response({"error": "Карточка ресторана закрыта или данные точки iiko не заполнены."},
                                     status=409, headers=headers)
        if not by_card and not await conn.fetchval(RESTAURANT_ACTIVE, key):
            return web.json_response({"error": "Пилотный ресторан недоступен."}, status=409, headers=headers)
        reference = await conn.fetch(_IIKO_EXCEL_REFERENCE, key, day)
        if not reference or len(reference) > 2000:
            return web.json_response({"error": "Нужен сводный Excel-отчёт Sales по этой точке и дню."}, status=409, headers=headers)
    # Re-check after the DB await; the same cooldown also covers diagnostics.
    if _iiko_check_running or time.monotonic() < _iiko_next_check:
        return web.json_response({"error": "Повтори сверку через минуту."}, status=429,
                                 headers={**headers, "Retry-After": "60"})
    _iiko_next_check = time.monotonic() + 60
    _iiko_check_running = True
    try:
        baseline = iiko_sales.reference_rows(reference)
        if by_card:
            pilot, rows = await asyncio.wait_for(asyncio.to_thread(
                iiko_sales.fetch_card_reference, key, saved["iiko_name"], saved["iiko_code"], day,
            ), timeout=58)
        else:
            rows = await asyncio.wait_for(asyncio.to_thread(iiko_sales.fetch_snapshot, pilot, day), timeout=58)
        if not rows:
            raise iiko_sales.SyncError("iiko не вернул строки. Сверка не выполнена.")
        expected, actual, matches = iiko_sales.compare_rows(baseline, rows)
        if matches:
            async with pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute("SET LOCAL lock_timeout = '5s'")
                    await conn.execute("SELECT pg_advisory_xact_lock(814726, 1)")
                    if not await conn.fetchval(RESTAURANT_ACTIVE + " FOR NO KEY UPDATE", pilot.restaurant_key):
                        return web.json_response({"error": "Ресторан больше недоступен."}, status=409, headers=headers)
                    if by_card and not await conn.fetchval(
                        CARD_IDENTITY + " FOR SHARE", key, pilot.organization_name, pilot.department_value,
                    ):
                        return web.json_response({"error": "Карточка iiko изменилась во время сверки."},
                                                 status=409, headers=headers)
                    latest = await conn.fetch(_IIKO_EXCEL_REFERENCE, key, day)
                    if not latest or len(latest) > 2000 or not iiko_sales.compare_rows(
                        iiko_sales.reference_rows(latest), rows,
                    )[2]:
                        return web.json_response({"error": "Excel изменился во время сверки."}, status=409, headers=headers)
                    await conn.execute("""
                        INSERT INTO sales_iiko_verified (restaurant_key,mapping_sha256,reference_day,card_mapping)
                        VALUES ($1,$2,$3,$4::jsonb)
                        ON CONFLICT (restaurant_key) DO UPDATE SET mapping_sha256=EXCLUDED.mapping_sha256,
                            reference_day=EXCLUDED.reference_day, verified_at=NOW(),
                            card_mapping=EXCLUDED.card_mapping
                        """, key, pilot.digest, day, json.dumps(pilot.to_mapping()) if by_card else None)
        return web.json_response({
            "success": True, "day": day.isoformat(), "matches": matches, "excel": expected, "iiko": actual,
        }, headers=headers)
    except (iiko_probe.ProbeError, TimeoutError) as error:
        return web.json_response({"error": str(error) or "iiko не ответил вовремя."}, status=502, headers=headers)
    finally:
        _iiko_check_running = False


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


def _is_sales_office(name, key=None):
    return (str(key or "").strip().casefold() == "office"
            or str(name or "").strip().casefold() == "офис")


async def _sales_restaurant_scope(request, conn=None, *, active_only=False, period=None, user=None, portal_read=False):
    """Use the Sales directory, not the presence of revenue, to choose points.

    For a past-only report preserve closed points with actual historical activity.
    Current reports never reintroduce a closed point due to stored transactions.
    """
    # The portal's read-only Sales endpoints give a server-confirmed, already
    # authorized TU the whole network. Never infer this from a filter/header,
    # and keep the legacy desktop and all write scopes unchanged.
    network_tu = (portal_read and user is not None
                  and role_for(user.get("position"), user.get("is_super_admin") is True) == Role.TERRITORY
                  and _sales_allowed(user) and _explicit_permission(user, "sales_access"))
    network_standards = portal_read and standards_sales_read_allowed(user)
    allowed = None if network_tu or network_standards else await _allowed_rests(request["admin"] if user is None else user)
    clause, params = "", []
    if active_only:
        clause = " WHERE " + active_sql("r.force_status")
    elif period is not None:
        start, end = period
        clause = " WHERE " + active_sql("r.force_status")
        if end < datetime.now(ZoneInfo("Europe/Moscow")).date():
            clause += """
                OR EXISTS (SELECT 1 FROM sales_records sr WHERE sr.restaurant_key=r.key
                           AND sr.sale_date BETWEEN $1 AND $2)
            """
            params = [start, end]
    query = "SELECT r.key, r.name FROM restaurants r" + clause
    if conn is None:
        async with db.get_pool(request.app).acquire() as connection:
            rows = await connection.fetch(query, *params)
    else:
        rows = await conn.fetch(query, *params)
    return [r["key"] for r in rows if not _is_sales_office(r["name"], r["key"])
            and (allowed is None or r["key"] in allowed)]


# Imported employee names are not reliable identifiers. Suppress exact historical
# names and logins without exposing the identity registry to Sales clients.
_SALES_EMPLOYEE_NAME = """CASE WHEN EXISTS (
    SELECT 1 FROM control_guest_identity_history g
    WHERE lower(btrim(sr.employee_name)) IN (
        NULLIF(lower(btrim(g.full_name)), ''), NULLIF(lower(btrim(g.login)), '')
    )
) THEN NULL ELSE sr.employee_name END AS employee_name"""


# Zero-day evidence is an aggregate, not a payment, check or transaction.
_SALES_ACTUAL_RECORD = "NOT (COALESCE(sr.extra_data::jsonb, '{}'::jsonb) ? 'iiko_confirmed_empty')"


def _where(conditions, params):
    return f"WHERE {' AND '.join(conditions)}" if conditions else "", params


# ==================== ПАРСЕРЫ ====================

def _optional_metric(value):
    try:
        number = float(str(value).replace(" ", "").replace("\u00a0", "").replace("\u202f", "").replace(",", ".")) if value is not None and not isinstance(value, bool) else None
        return number if number is not None and math.isfinite(number) else None
    except (ValueError, TypeError, OverflowError):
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
    i_sum = col("сумма со скидкой")
    if i_sum == -1:
        i_sum = next((i for i, h in enumerate(headers) if h == "сумма" or h.startswith("сумма,") or h.startswith("сумма продажи")), -1)
    i_chk = col("чеков", "количество чеков")
    if i_chk == -1:
        i_chk = col("кол-во чеков")
    i_hour = col("час открытия")
    i_guests = col("количество гостей", "гостей")
    i_discount = next((i for i, h in enumerate(headers) if "со скидкой" not in h and ("сумма скидки" in h or h in ("скидка", "скидки")) and "%" not in h), -1)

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

        parsed_date = _to_date(raw_date)
        if parsed_date is not None and parsed_date != cur_date:
            cur_hour = None
        cur_date = parsed_date or cur_date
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
                hour = _optional_metric(hour_text.split(':')[0])
                cur_hour = int(hour) if hour is not None and hour.is_integer() and 0 <= hour <= 23 else None
            except (ValueError, TypeError, OverflowError):
                cur_hour = None

        if raw_pay is None or raw_sum is None or cur_date is None: continue
        if "всего" in str(raw_pay).lower(): continue
        total = _optional_metric(raw_sum)
        if total is None:
            continue
        count = _optional_metric(raw_chk)
        checks = int(count) if count is not None and count.is_integer() and 0 <= count <= 2147483647 else None

        records.append({
            "sale_date": cur_date, "payment_method": str(raw_pay).strip(),
            "total_amount": total, "quantity": checks if checks is not None else 0,
            "check_count": checks,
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


async def _recalc_summary(conn, restaurant_key, *, sale_dates=None):
    """Пересчитывает только изменённые даты при автоимпорте, иначе всю историю."""
    params = [restaurant_key]
    delete_scope, record_scope = "", ""
    if sale_dates is not None:
        dates = sorted(set(sale_dates))
        if not dates:
            return
        params.append(dates)
        delete_scope = " AND summary_date = ANY($2::date[])"
        record_scope = " AND sale_date = ANY($2::date[])"
    await conn.execute("DELETE FROM sales_daily_summary WHERE restaurant_key = $1" + delete_scope, *params)
    rows = await conn.fetch(f"""
        SELECT sale_date,
            SUM(total_amount) AS total_sales, SUM(cost_amount) AS total_cost,
            SUM(profit_amount) AS total_profit,
            CASE WHEN SUM(total_amount) > 0
                 THEN ROUND(SUM(profit_amount)*100.0 / NULLIF(SUM(total_amount),0), 2)
                 ELSE 0 END AS avg_margin,
            SUM(quantity) AS total_items_sold,
            CASE WHEN COUNT(quantity) = COUNT(*) THEN COUNT(*) END AS total_transactions,
            SUM(CASE WHEN payment_method IN ('Наличные','cash') THEN total_amount ELSE 0 END) AS cash_sales,
            SUM(CASE WHEN payment_method IN ('Карта','card','ВТБ БАНК') THEN total_amount ELSE 0 END) AS card_sales,
            SUM(CASE WHEN payment_method IN ('Онлайн','online') OR payment_method LIKE 'Яндекс%' THEN total_amount ELSE 0 END) AS online_sales,
            COUNT(DISTINCT product_name) AS unique_products
        FROM sales_records WHERE restaurant_key = $1{record_scope} GROUP BY sale_date ORDER BY sale_date
    """, *params)
    batch = []
    for r in rows:
        ts = float(r["total_sales"] or 0); items = r["total_items_sold"] or 0
        transactions = r["total_transactions"]
        avg_check = None
        if transactions is not None:
            avg_check = round(ts / items, 2) if items else 0
        batch.append((restaurant_key, r["sale_date"], ts, float(r["total_cost"] or 0), float(r["total_profit"] or 0),
            float(r["avg_margin"] or 0), items, transactions, avg_check,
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
@routes.post("/api/sales/imports/delete")
@sales_required
async def retired_sales_file_action(request: web.Request) -> web.Response:
    return web.json_response({"error": "Загрузка файлов и удаление отчётов отключены. Источник продаж: iiko."},
                             status=410, headers={"Cache-Control": "no-store"})


@sales_required
async def upload_sales_file(request: web.Request) -> web.Response:
    user = request["user"]
    reader = await request.post()
    f = reader.get("file")
    if not isinstance(f, web.FileField) or not f.filename: return web.json_response({"error": "Файл не найден"}, status=400)
    key = (reader.get("restaurant_key") or "").strip()
    if not key: return web.json_response({"error": "Укажите restaurant_key"}, status=400)

    allowed = await _sales_restaurant_scope(request, active_only=True)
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
            office_keys = {restaurant["key"] for restaurant in db_rests if _is_sales_office(restaurant["name"], restaurant["key"])}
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


# Keep the persisted «Зал» identifier for legacy plans, imports and reports.
# The Sales UI displays it as «Касса»; no data migration is needed.
_SALES_CHANNEL_TYPES = {
    "hall": "Зал", "delivery": "Доставка", "app": "Приложение", "kiosk": "Киоск",
}
_SALES_ORDER_TYPES = (*_SALES_CHANNEL_TYPES.values(), "Не распределено")
_SALES_CHANNEL_KEYS = {category: key for key, category in _SALES_CHANNEL_TYPES.items()}


async def _order_type_mapping(conn):
    try:
        saved = await conn.fetchval("SELECT mapping FROM sales_order_type_settings WHERE id = 1")
    except UndefinedTableError:
        # Migration 004 is not applied yet; keep the dashboard readable.
        return dict(DEFAULT_ORDER_TYPES)
    return (json.loads(saved) if isinstance(saved, str) else dict(saved)) if saved is not None else dict(DEFAULT_ORDER_TYPES)


async def _plan_hall_methods(conn, mapping=None):
    """Separate plan basis. A stored empty list is intentional, unlike legacy NULL."""
    saved = await conn.fetchval(
        "SELECT to_jsonb(s)->'hall_methods' FROM sales_order_type_settings s WHERE id=1"
    )
    methods = json.loads(saved) if isinstance(saved, str) else saved
    if isinstance(methods, list):
        return sorted({m for m in methods if isinstance(m, str)}), True
    if mapping is None:
        mapping = await _order_type_mapping(conn)
    return sorted(m for m, channel in mapping.items() if channel == "Зал"), False


@routes.post("/api/sales/order-type-settings")
@sales_required
async def sales_order_type_settings(request: web.Request) -> web.Response:
    user = request["admin"]
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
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
                    v not in (*_SALES_ORDER_TYPES, "Касса")
                    for k, v in mapping.items())):
                return web.json_response({"error": "Некорректные настройки"}, status=400)
            hall_methods = body.get("hall_methods")
            if "hall_methods" in body and (
                type(hall_methods) is not list or len(hall_methods) > 200
                or any(type(m) is not str or m not in mapping for m in hall_methods)
                or len(set(hall_methods)) != len(hall_methods)
            ):
                return web.json_response({"error": "Некорректный состав зала"}, status=400)
            encoded = json.dumps({k: "Зал" if v == "Касса" else v for k, v in mapping.items()}, ensure_ascii=False)
            try:
                if hall_methods is None:
                    # Older clients may edit channels, but must not overwrite the hall selection.
                    await conn.execute("""
                    INSERT INTO sales_order_type_settings (id, mapping, updated_at)
                    VALUES (1, $1::jsonb, NOW())
                    ON CONFLICT (id) DO UPDATE SET mapping=EXCLUDED.mapping, updated_at=NOW()
                    """, encoded)
                else:
                    await conn.execute("""
                    INSERT INTO sales_order_type_settings (id, mapping, hall_methods, updated_at)
                    VALUES (1, $1::jsonb, $2::jsonb, NOW())
                    ON CONFLICT (id) DO UPDATE SET mapping=EXCLUDED.mapping,
                        hall_methods=EXCLUDED.hall_methods, updated_at=NOW()
                    """, encoded, json.dumps(sorted(hall_methods), ensure_ascii=False))
            except UndefinedTableError:
                return web.json_response({"error": "Требуется миграция database/004_sales_order_type_settings.sql"}, status=503)
        mapping = await _order_type_mapping(conn)
        try:
            hall_methods, hall_configured = await _plan_hall_methods(conn, mapping)
        except UndefinedTableError:
            hall_methods = sorted(m for m, v in mapping.items() if v == "Зал")
            hall_configured = False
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
    methods = sorted(set(mapping) | set(hall_methods) | {r["payment_method"] for r in rows})
    return web.json_response({"success": True, "data": {
        "mapping": mapping, "methods": methods, "hall_methods": hall_methods,
        "hall_configured": hall_configured, "can_edit": bool(user.get("is_super_admin")),
        "turnover": turnover,
    }})


@sales_required
async def delete_sales_import(request: web.Request) -> web.Response:
    """Remove an import and only the sales rows still owned by that import."""
    user = request["admin"]
    body = await request.json()
    import_id = body.get("import_id")
    if type(import_id) is not int or not 0 < import_id < 2**31:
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
    allowed = await _sales_restaurant_scope(request, period=(current, current))
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT r.key, r.name, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name "
            "FROM restaurants r LEFT JOIN users u ON u.user_id = r.territory_manager_id" +
            (" WHERE r.key = ANY($1)" if allowed is not None else "") +
            " ORDER BY r.sort NULLS FIRST, r.name", *([allowed] if allowed is not None else []))
        keys = [r["key"] for r in restaurants]
        rows = await conn.fetch("""
            SELECT restaurant_key, sale_date, payment_method,
                   SUM(total_amount) AS sales
            FROM (
                SELECT restaurant_key, sale_date, payment_method, total_amount,
                       CASE WHEN (extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (extra_data::jsonb->>'opening_hour')::int END AS hour
                FROM sales_records WHERE sale_date IN ($1, $2) AND restaurant_key = ANY($4::text[])
            ) records WHERE hour IS NOT NULL AND hour < $3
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
    allowed = await _sales_restaurant_scope(request, active_only=True)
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
    allowed = await _sales_restaurant_scope(request, period=(start, end))
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT r.key, r.name, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name "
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
    allowed = await _sales_restaurant_scope(request, period=(start, end))
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT r.key, r.name, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name "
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



def _channel_receipt_coverage(groups, mapping):
    """Report complete points and, separately, proven groups in partial points."""
    by_hour = {}
    def valid_count(value):
        return value is not None and Decimal(value).is_finite() and value >= 0 and value == int(value)
    for group in groups:
        key = (group["restaurant_key"], group.get("day"), group.get("hour"))
        if key[1] is not None and key[2] is not None:
            by_hour.setdefault(key, []).append(group)
    verified_hours = {
        key for key, items in by_hour.items()
        if all(g["payment_check_rows"] == g["row_count"] == g.get("check_rows")
               and valid_count(g["payment_checks"]) and valid_count(g.get("checks")) for g in items)
        and sum(g["payment_checks"] for g in items) == sum(g["checks"] for g in items)
    }
    by_point = {}
    for group in groups:
        name = mapping.get(group["payment_method"] or "", "Не распределено")
        if name not in _SALES_ORDER_TYPES:
            name = "Не распределено"
        key = (name, group["restaurant_key"])
        point = by_point.setdefault(key, {"complete": True, "checks": 0, "partial_checks": None})
        checks = group["payment_checks"]
        if group["payment_check_rows"] != group["row_count"] or not valid_count(checks):
            point["complete"] = False
        else:
            point["checks"] += int(checks)
            # Partial-point subtotals must never include a single reconciled
            # bucket from an hour with an incomplete independent baseline.
            if (group["restaurant_key"], group.get("day"), group.get("hour")) in verified_hours:
                point["partial_checks"] = (point["partial_checks"] or 0) + int(checks)
    result = {}
    for (name, _), point in by_point.items():
        coverage = result.setdefault(name, {"confirmed_checks": 0, "confirmed_points": 0, "points_with_rows": 0})
        coverage["points_with_rows"] += 1
        if point["complete"]:
            coverage["confirmed_checks"] += point["checks"]
            coverage["confirmed_points"] += 1
        elif point["partial_checks"] is not None:
            coverage["confirmed_partial_checks"] = coverage.get("confirmed_partial_checks", 0) + point["partial_checks"]
    for coverage in result.values():
        if not coverage["confirmed_points"]:
            coverage["confirmed_checks"] = None
    return result


def _executive_restaurant_metrics(rows, mapping):
    """Aggregate real turnover and propagate incomplete check/discount coverage."""
    result = {}
    for row in rows:
        item = result.setdefault(row["restaurant_key"], {
            "sales": 0.0, "hall": 0.0, "delivery": 0.0, "other": 0.0,
            "checks": 0.0, "discounts": 0.0,
            "hall_checks": 0.0, "delivery_checks": 0.0, "other_checks": 0.0,
            "app": 0.0, "kiosk": 0.0, "app_checks": 0.0, "kiosk_checks": 0.0,
        })
        amount = float(row["sales"] or 0)
        channel = _SALES_CHANNEL_KEYS.get(mapping.get(row["payment_method"] or ""), "other")
        item["sales"] += amount
        item[channel] += amount
        channel_checks = channel + "_checks"
        channel_count = row["payment_checks"] if "payment_checks" in row else row["checks"]
        channel_coverage = row["payment_check_rows"] if "payment_check_rows" in row else row["check_rows"]
        activity = channel + "_has_activity"
        item[activity] = (item.get(activity, False) or amount != 0 or bool(channel_count and channel_count > 0)
                          or ("payment_activity" in row and bool(row["payment_activity"])))
        if channel_coverage != row["row_count"] or channel_count is None:
            item[channel_checks] = None
        elif item[channel_checks] is not None:
            item[channel_checks] += float(channel_count)
        for metric, coverage in (("checks", "check_rows"), ("discounts", "discount_rows")):
            if row[coverage] != row["row_count"] or row[metric] is None:
                item[metric] = None
            elif item[metric] is not None:
                item[metric] += float(row[metric])
    for item in result.values():
        item["avg_check"] = item["sales"] / item["checks"] if item["checks"] else None
        for channel in (*_SALES_CHANNEL_TYPES, "other"):
            checks = item[channel + "_checks"]
            item[channel + "_avg_check"] = item[channel] / checks if checks else None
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


async def _sales_month_plan(conn, table, hall_methods, month, end, today, key, amount, user_id, body, save):
    # Training excludes the open day and all dates in or after the target month.
    cutoff = min(today, month)
    start = cutoff.replace(year=max(1, cutoff.year-3), day=1)
    sales = await conn.fetch("""
        SELECT sale_date, SUM(total_amount) AS amount
        FROM sales_records WHERE restaurant_key=$1 AND sale_date >= $2 AND sale_date < $3
          AND ($4::text[] IS NULL OR payment_method=ANY($4::text[]))
        GROUP BY sale_date ORDER BY sale_date
    """, key, start, cutoff, hall_methods)
    days, sample = allocate_month(month, int(amount * 100), [
        (r["sale_date"], Decimal(str(r["amount"]))) for r in sales if r["amount"] is not None
    ])
    old = await conn.fetch(f"""
        SELECT plan_date,amount,updated_at FROM {table}
        WHERE restaurant_key=$1 AND plan_date BETWEEN $2 AND $3 ORDER BY plan_date
    """, key, month, end)
    version = hashlib.sha256(json.dumps(
        [table, key, days, [tuple(r.values()) for r in old]], default=str
    ).encode()).hexdigest()
    if save:
        if body.get("version") != version or (old and body.get("replace") is not True):
            return web.json_response({"error": "План уже есть или данные изменились. Пересчитайте и подтвердите замену."}, status=409)
        await conn.executemany(f"""
            INSERT INTO {table}(restaurant_key,plan_date,amount,updated_by)
            VALUES ($1,$2,$3,$4) ON CONFLICT (restaurant_key,plan_date) DO UPDATE
            SET amount=EXCLUDED.amount,updated_by=EXCLUDED.updated_by,updated_at=NOW()
        """, [(key, d, Decimal(v).scaleb(-2), user_id) for d, v in days])
    return web.json_response({"success": True, "data": {
        "days": [{"date": str(d), "amount": str(Decimal(v).scaleb(-2))} for d,v in days],
        "total": str(amount), "history_days": sample, "existing_days": len(old), "version": version,
    }}, headers={"Cache-Control": "no-store"})


async def _sales_hourly_pace(conn, rows, now, methods):
    """A live cutoff comes from iiko; closed references can also use hourly iiko Excel."""
    keys = [row["key"] for row in rows]
    if not keys or methods == []:
        return {}
    day = now.date()
    ref_days = reference_dates(day)
    buckets = await conn.fetch("""
        WITH candidates AS (
            SELECT sr.restaurant_key, sr.sale_date, sr.import_id, si.status,
                   si.processed_at, sr.payment_method, sr.total_amount,
                   sr.extra_data->>'source_restaurant' AS report_restaurant,
                   CASE WHEN (sr.extra_data->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                        THEN (sr.extra_data->>'opening_hour')::int END AS hour,
                   s.import_id IS NOT NULL AS is_snapshot,
                   s.observed_at,
                   LOWER(si.filename) LIKE '%.xlsx' AS is_xlsx
            FROM sales_records sr
            JOIN sales_imports si ON si.id=sr.import_id
            LEFT JOIN sales_iiko_snapshots s ON s.restaurant_key=sr.restaurant_key
                                           AND s.sale_date=sr.sale_date AND s.import_id=sr.import_id
            WHERE sr.restaurant_key=ANY($1::text[]) AND sr.sale_date=ANY($2::date[])
        ), excel_days AS (
            SELECT restaurant_key, sale_date, MIN(import_id) AS import_id
            FROM candidates
            WHERE sale_date<>$4
            GROUP BY restaurant_key, sale_date
            HAVING COUNT(DISTINCT import_id)=1
               AND COUNT(DISTINCT hour)>=2
               AND COUNT(*)=COUNT(DISTINCT (hour,payment_method))
               AND BOOL_AND(COALESCE(NOT is_snapshot AND is_xlsx AND status='completed'
                             AND hour IS NOT NULL AND NULLIF(BTRIM(report_restaurant),'') IS NOT NULL
                             AND NULLIF(BTRIM(payment_method),'') IS NOT NULL
                             AND (processed_at AT TIME ZONE 'Europe/Moscow')::date > sale_date,FALSE))
        )
        SELECT c.restaurant_key, c.sale_date,
               COALESCE(c.observed_at,c.processed_at) AS observed_at, c.hour,
               COALESCE(SUM(c.total_amount) FILTER (WHERE $3::text[] IS NULL OR c.payment_method=ANY($3::text[])),0) AS amount,
               BOOL_OR($3::text[] IS NULL OR c.payment_method=ANY($3::text[])) AS in_scope,
               BOOL_OR(($3::text[] IS NULL OR c.payment_method=ANY($3::text[]))
                       AND c.total_amount IS DISTINCT FROM 0) AS has_nonzero_revenue,
               CASE WHEN c.is_snapshot THEN 'iiko' ELSE 'excel' END AS source
        FROM candidates c
        LEFT JOIN excel_days x ON x.restaurant_key=c.restaurant_key
                              AND x.sale_date=c.sale_date AND x.import_id=c.import_id
        WHERE (c.is_snapshot AND c.status='completed') OR x.import_id IS NOT NULL
        GROUP BY c.restaurant_key,c.sale_date,COALESCE(c.observed_at,c.processed_at),c.hour,c.is_snapshot
        ORDER BY c.restaurant_key,c.sale_date,c.hour
    """, keys, [day, *ref_days], methods, day)
    snapshots = {}
    for bucket in buckets:
        key = (bucket["restaurant_key"], bucket["sale_date"])
        snapshots.setdefault(key, []).append(bucket)
    result = {}
    for row in rows:
        key, plan = row["key"], row["plan"]
        profiles = []
        excel_days = 0
        for ref in ref_days:
            source = snapshots.get((key, ref), [])
            if not source or not source[0]["observed_at"]:
                continue
            if source[0]["observed_at"].astimezone(now.tzinfo).date() <= ref:
                continue  # An intraday snapshot doesn't prove the day was complete.
            if any(part["hour"] is None and part["in_scope"] for part in source):
                continue
            volumes = [0] * 24
            for part in source:
                if part["hour"] is not None:
                    volumes[part["hour"]] = part["amount"]
            if any(value < 0 for value in volumes) or sum(volumes) <= 0:
                continue
            profiles.append(volumes)
            excel_days += source[0]["source"] == "excel"
        goals, sample = hourly_goals(int((plan or 0) * 100), profiles)
        pace = {"history_days": sample, "history_excel_days": excel_days, "plan_to_now": None, "actual": None, "as_of": None,
                "hourly_plan": [v / 100 for v in goals] if goals is not None and plan is not None else None}
        live = snapshots.get((key, day), [])
        stamp = live[0]["observed_at"].astimezone(now.tzinfo) if live and live[0]["observed_at"] else None
        # A future-hour placeholder with zero revenue cannot change the actual.
        # Never accept missing hours or hide nonzero rows that happen to cancel out.
        if stamp and stamp.date() == day and stamp <= now and not any(
            part["in_scope"] and (part["hour"] is None or (
                part["hour"] > stamp.hour and part["has_nonzero_revenue"]
            )) for part in live
        ):
            pace["as_of"] = stamp.strftime("%H:%M")
            pace["actual"] = float(sum(part["amount"] for part in live))
            if goals is not None and plan is not None:
                pace["plan_to_now"] = goal_through(goals, stamp.hour * 60 + stamp.minute) / 100
        result[key] = pace
    return result


@routes.post("/api/sales/plans")
@sales_required
async def sales_plans(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except (ValueError, TypeError):
        body = None
    return await sales_plans_data(request, body)


async def sales_plans_data(request, body, *, portal_user=None):
    """Reuse the legacy comparison; portal callers can read only."""
    user = request["admin"] if portal_user is None else portal_user
    try:
        if not isinstance(body, dict):
            raise ValueError()
        action = body.get("action", "get")
        channel = body.get("channel", "all")
        table = {"all": "sales_daily_plans", "hall": "sales_hall_daily_plans"}[channel]
        start = date.fromisoformat(body["date_from"])
        end = date.fromisoformat(body["date_to"])
        if action not in ("get", "save", "preview_month", "save_month") or not 0 <= (end-start).days <= 366:
            raise ValueError()
        monthly = action in ("preview_month", "save_month")
        if (action == "save" and start != end) or (monthly and
            (not 2000 <= start.year <= 2100 or start.day != 1
             or end != start.replace(day=monthrange(start.year,start.month)[1]))):
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        return web.json_response({"error": "Выберите корректный день или полный календарный месяц"}, status=400)
    if action != "get" and (portal_user is not None or not user.get("is_super_admin")):
        return web.json_response({"error": "Редактирование планов доступно супер-администратору"}, status=403)
    if portal_user is None:
        allowed = await _sales_restaurant_scope(request, active_only=action != "get", period=(start, end))
    else:
        allowed = await _sales_restaurant_scope(request, user=portal_user, active_only=True, portal_read=True)
    key = body.get("restaurant_key")
    selected = body.get("restaurant_keys")
    if key is not None and (not isinstance(key, str) or not key or len(key) > 200):
        return web.json_response({"error": "Некорректный ресторан"}, status=400)
    if selected is not None and (not isinstance(selected, list) or len(selected) > 5000 or any(not isinstance(k, str) or not k for k in selected)):
        return web.json_response({"error": "Некорректный список ресторанов"}, status=400)
    if allowed is not None and ((key and key not in allowed) or (selected is not None and any(k not in allowed for k in selected))):
        return web.json_response({"error": "Forbidden"}, status=403)
    scoped = [key] if key else list(dict.fromkeys(selected)) if selected is not None else allowed
    days = (end-start).days+1
    hall_configured = False
    now = datetime.now(ZoneInfo("Europe/Moscow"))
    intraday = action == "get" and start == end == now.date()
    pace_ready = False
    pace = {}
    try:
        async with db.get_pool(request.app).acquire() as conn:
            hall = None
            if channel == "hall":
                hall, hall_configured = await _plan_hall_methods(conn)
            if action != "get":
                if not key:
                    return web.json_response({"error": "Выберите ресторан"}, status=400)
                try:
                    amount = _parse_sales_plan_amount(body.get("amount"))
                except ValueError as exc:
                    return web.json_response({"error": str(exc)}, status=400)
                today = datetime.now(ZoneInfo("Europe/Moscow")).date()
                async with conn.transaction():
                    query = "SELECT key FROM restaurants WHERE key=$1 AND " + active_sql()
                    if action != "preview_month":
                        query += " FOR NO KEY UPDATE"
                    if not await conn.fetchval(query, key):
                        return web.json_response({"error": "Активный ресторан не найден"}, status=404)
                    if monthly:
                        return await _sales_month_plan(conn, table, hall, start, end, today, key, amount,
                                                       user["user_id"], body, action == "save_month")
                    await conn.execute(f"""
                        INSERT INTO {table} (restaurant_key,plan_date,amount,updated_by)
                        VALUES ($1,$2,$3,$4)
                        ON CONFLICT (restaurant_key,plan_date) DO UPDATE
                        SET amount=EXCLUDED.amount, updated_by=EXCLUDED.updated_by, updated_at=NOW()
                    """, key, start, amount, user["user_id"])
            rows = await conn.fetch(f"""
                WITH plans AS (
                    SELECT restaurant_key, SUM(amount) AS plan, COUNT(*) AS plan_days
                    FROM {table} WHERE plan_date BETWEEN $1 AND $2
                      AND ($3::text[] IS NULL OR restaurant_key=ANY($3::text[]))
                    GROUP BY restaurant_key
                ), actual_by_day AS (
                    SELECT sr.restaurant_key, sr.sale_date,
                      CASE
                        WHEN $4::text[] IS NULL THEN SUM(sr.total_amount)
                        WHEN cardinality($4::text[]) = 0 THEN NULL
                        WHEN COUNT(*) FILTER (WHERE sr.payment_method=ANY($4::text[])) > 0
                          THEN SUM(sr.total_amount) FILTER (WHERE sr.payment_method=ANY($4::text[]))
                        -- Only a verified full iiko snapshot may establish zero for
                        -- a channel omitted from the report. Other imports can be partial.
                        WHEN BOOL_OR(s.import_id IS NOT NULL) THEN 0
                      END AS amount
                    FROM sales_records sr
                    LEFT JOIN sales_iiko_snapshots s ON s.restaurant_key=sr.restaurant_key
                            AND s.sale_date=sr.sale_date AND s.import_id=sr.import_id
                    WHERE sr.sale_date BETWEEN $1 AND $2
                      AND ($3::text[] IS NULL OR sr.restaurant_key=ANY($3::text[]))
                    GROUP BY sr.restaurant_key, sr.sale_date
                ), actual AS (
                    SELECT restaurant_key, SUM(amount) AS actual, COUNT(amount) AS actual_days
                    FROM actual_by_day GROUP BY restaurant_key
                )
                SELECT r.key,r.name,p.plan,p.plan_days,a.actual,a.actual_days
                FROM restaurants r LEFT JOIN plans p ON p.restaurant_key=r.key
                LEFT JOIN actual a ON a.restaurant_key=r.key
                WHERE ($3::text[] IS NULL OR r.key=ANY($3::text[]))
                  AND ({active_sql('r.force_status')} OR (NOT $5::boolean AND a.restaurant_key IS NOT NULL))
                ORDER BY r.name
            """, start, end, scoped, hall, end >= now.date())
            if intraday:
                pace_ready = channel == "all" or (hall_configured and bool(hall))
                if pace_ready:
                    pace = await _sales_hourly_pace(conn, rows, now, hall)
    except UndefinedTableError:
        return web.json_response({"error": "Требуется миграция планов Sales"}, status=503)
    return web.json_response({"success": True, "data": {
        "date_from": str(start), "date_to": str(end), "days": days,
        "hall_configured": hall_configured, "intraday": intraday, "pace_ready": pace_ready, "can_edit": portal_user is None and bool(user.get("is_super_admin")),
        "restaurants": [{"key": row["key"], "name": row["name"],
            "plan": float(row["plan"]) if row["plan"] is not None else None,
            "plan_days": int(row["plan_days"] or 0),
            "actual": float(row["actual"]) if row["actual"] is not None else None,
            "actual_days": int(row["actual_days"] or 0),
            **({"pace": pace.get(row["key"])} if intraday else {})} for row in rows],
    }}, headers={"Cache-Control": "no-store"})


def _sales_period_metrics(groups, sales):
    """Reuse the scoped chart aggregates without another scan of the same records."""
    rows_count = sum(row["row_count"] for row in groups)
    result = {}
    for field, coverage in (("checks", "check_rows"), ("guests", "guest_rows"), ("discounts", "discount_rows")):
        values = [row[field] for row in groups if row[field] is not None]
        if values and sum(row[coverage] for row in groups) == rows_count:
            result[field] = float(sum(values))
        else:
            result[field] = None
    result["avg_check"] = sales / result["checks"] if result["checks"] else None
    result["sales_per_guest"] = sales / result["guests"] if result["guests"] else None
    return result


def _sales_completed_hour_condition(cutoff):
    """Server-derived integer hour, never interpolate unvalidated request text."""
    if type(cutoff) is not int or not 0 <= cutoff <= 24:
        raise ValueError("Invalid cutoff")
    return (
        "CASE WHEN (sr.extra_data::jsonb->>'opening_hour') "
        "~ '^(?:[0-9]|1[0-9]|2[0-3])$' "
        "THEN (sr.extra_data::jsonb->>'opening_hour')::int END "
        f"< {cutoff}"
    )


@routes.post("/api/sales/dashboard")
@sales_required
async def sales_dashboard(request: web.Request) -> web.Response:
    return await sales_dashboard_data(request, await request.json())


async def _portal_home_sales_totals(conn, date_to, scoped_keys, cutoff, live, marker_only, confirmed_empty):
    """Minimal main-screen projection; comparison uses the same closed hours as Sales."""
    previous = date_to - timedelta(days=7)
    cutoff_sql = _sales_completed_hour_condition(cutoff)
    rows = await conn.fetch(f"""
        SELECT sr.sale_date AS day,
               CASE WHEN (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                    THEN (sr.extra_data::jsonb->>'opening_hour')::int END AS hour,
               SUM(sr.total_amount) AS turnover
          FROM sales_records sr
         WHERE sr.sale_date IN ($1, $2) AND sr.restaurant_key = ANY($3::text[])
           AND {cutoff_sql}
         GROUP BY 1, 2
    """, date_to, previous, scoped_keys)
    today = [r for r in rows if r["day"] == date_to]
    prior = [r for r in rows if r["day"] == previous]
    def by_hour(day_rows):
        return {r["hour"]: float(r["turnover"]) for r in day_rows if r["hour"] is not None}
    current_hours, previous_hours = by_hour(today), by_hour(prior)
    return web.json_response({
        "date_from": str(date_to), "date_to": str(date_to), "cutoff_hour": cutoff,
        "has_data": (bool(today) and not marker_only) or confirmed_empty,
        "turnover": float(sum(r["turnover"] for r in today)),
        "previous_date_from": str(previous), "previous_date_to": str(previous),
        "previous_turnover": float(sum(r["turnover"] for r in prior)) if prior else None,
        "timeline": [{"label": f"{h:02d}:00", "actual": current_hours.get(h),
                      "previous": previous_hours.get(h)}
                     for h in sorted(current_hours.keys() | previous_hours.keys())],
        "live_today": {key: live[key] for key in ("date", "turnover", "loaded_at", "confirmed_empty")
                       if key in live},
    })


async def sales_dashboard_data(request, body, *, portal_user=None, home_preview=False):
    """Use the same revenue, channel and completed-hour definitions in both web readers."""
    if not isinstance(body, dict):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
    channel = body.get("channel", "all")
    if channel not in ("all", *_SALES_CHANNEL_TYPES, "other"):
        return web.json_response({"error": "Некорректный канал продаж"}, status=400)
    now_moscow = datetime.now(ZoneInfo("Europe/Moscow"))
    period = body.get("period", "1d")
    mobile_summary = portal_user is not None and body.get("mobile_summary") is True
    live_turnover = body.get("live_turnover")
    if mobile_summary and period == "1d":
        live_turnover = "only" if body.get("mobile_refresh") is True else "include"
    if live_turnover is not None and (live_turnover not in ("include", "only") or period != "1d"):
        return web.json_response({"error": "Оперативный товарооборот доступен только за сегодня."}, status=400)
    key = body.get("restaurant_key")
    if key is not None and (not isinstance(key, str) or not key):
        return web.json_response({"error": "Некорректный ресторан"}, status=400)
    if portal_user is not None and period == "yesterday":
        date_from = date_to = now_moscow.date() - timedelta(days=1)
        days = 1
    elif period == "custom":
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
    if portal_user is None:
        allowed = await _sales_restaurant_scope(request, period=(date_from, date_to))
    else:
        allowed = await _sales_restaurant_scope(request, user=portal_user, active_only=True, portal_read=True)
    if allowed is not None and key and key not in allowed:
        return web.json_response({"error": "Forbidden"}, status=403)
    # An empty authorized selection must stay empty, not fall back to all points.
    scoped_keys = [key] if key else allowed
    if not key and "restaurant_keys" in body and body["restaurant_keys"] is not None:
        selected = body["restaurant_keys"]
        if not isinstance(selected, list) or any(not isinstance(k, str) or not k for k in selected):
            return web.json_response({"error": "Некорректный список ресторанов"}, status=400)
        if allowed is not None and any(k not in allowed for k in selected):
            return web.json_response({"error": "Forbidden"}, status=403)
        scoped_keys = list(dict.fromkeys(selected))
    end_exclusive = date_to + timedelta(days=1)
    conditions = ["sr.sale_date >= $1", "sr.sale_date < $2"]
    params = [date_from, end_exclusive]
    if scoped_keys is not None:
        conditions.append("sr.restaurant_key = ANY($3)")
        params.append(scoped_keys)
    cutoff = now_moscow.hour if days == 1 and date_from == now_moscow.date() else None
    # Count saved date/restaurant pairs for historical totals, not trading days.
    # No extra database query or provider request on the current-day fast path.
    historical_coverage = cutoff is None and channel == "all"
    cutoff_condition = _sales_completed_hour_condition(cutoff) if cutoff is not None else None
    if cutoff_condition is not None:
        conditions.append(cutoff_condition)
    summary_params = list(params)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        order_mapping = {} if home_preview else await _order_type_mapping(conn)
        channel_methods = None
        channel_condition = None
        if channel != "all":
            categories = {key: (value,) for key, value in _SALES_CHANNEL_TYPES.items()}
            categories["other"] = tuple(_SALES_CHANNEL_TYPES.values())
            channel_methods = [method for method, category in order_mapping.items() if category in categories[channel]]
            def method_filter(index):
                predicate = f"COALESCE(sr.payment_method, '') = ANY(${index}::text[])"
                return f"NOT ({predicate})" if channel == "other" else predicate
            channel_condition = method_filter(len(params) + 1)
            conditions.append(channel_condition)
            params.append(channel_methods)
        w, _ = _where(conditions, params)
        live_today = None
        confirmed_empty = False
        if live_turnover is not None:
            current_hour = _sales_completed_hour_condition(now_moscow.hour + 1)
            live_where, _ = _where(
                [current_hour if condition == cutoff_condition else condition for condition in conditions], params)
            mobile_empty_column = ("""BOOL_AND(COALESCE(sr.extra_data::jsonb->>'iiko_confirmed_empty' = 'true',
                                           FALSE)) AS only_empty_markers,"""
                                   if mobile_summary and channel == "all" else "")
            activity_sql = ("FALSE" if home_preview else """BOOL_OR(sr.total_amount <> 0 OR COALESCE(
                        (sr.extra_data::jsonb->>'check_count')::numeric,
                        CASE WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END, 0) > 0
                    )""")
            live_rows = await conn.fetch(f"""
                SELECT sr.payment_method AS method, SUM(sr.total_amount) AS turnover,
                    MAX(si.processed_at) AS loaded_at,
                    COUNT(*) FILTER (WHERE {cutoff_condition}) AS closed_count,
                    MAX(sr.id) FILTER (WHERE {cutoff_condition}) AS closed_latest_id,
                    {mobile_empty_column}
                    {activity_sql} AS has_activity
                FROM sales_records sr LEFT JOIN sales_imports si ON si.id = sr.import_id
                {live_where}
                GROUP BY sr.payment_method
            """, *params)
            marker_only = (mobile_summary and channel == "all" and bool(live_rows)
                           and all(r["only_empty_markers"] for r in live_rows))
            if marker_only and scoped_keys:
                # A zero placeholder is evidence for its own point only. Confirm
                # every selected point and reject mixed/nonempty rows for the day.
                confirmed_count = await conn.fetchval("""
                    SELECT COUNT(*) FROM (
                        SELECT sr.restaurant_key FROM sales_records sr
                        WHERE sr.sale_date >= $1 AND sr.sale_date < $2 AND sr.restaurant_key = ANY($3)
                        GROUP BY sr.restaurant_key
                        HAVING BOOL_AND(COALESCE(sr.extra_data::jsonb->>'iiko_confirmed_empty' = 'true', FALSE)
                                        AND sr.total_amount=0)
                    ) confirmations
                """, *summary_params)
                confirmed_empty = confirmed_count == len(scoped_keys)
            loaded = max((r["loaded_at"] for r in live_rows if r["loaded_at"]), default=None)
            if home_preview:
                live = {"date": str(date_to),
                        "turnover": (float(sum(r["turnover"] for r in live_rows))
                                     if live_rows and (not marker_only or confirmed_empty) else None),
                        "loaded_at": loaded.astimezone(ZoneInfo("Europe/Moscow")).strftime("%H:%M") if loaded else None}
                if confirmed_empty:
                    live["confirmed_empty"] = True
                return await _portal_home_sales_totals(
                    conn, date_to, scoped_keys, cutoff, live, marker_only, confirmed_empty)
            live_channels = {}
            for r in live_rows:
                category = order_mapping.get(r["method"] or "", "Не распределено")
                if category not in _SALES_ORDER_TYPES:
                    category = "Не распределено"
                item = live_channels.setdefault(category, {"sales": Decimal(0), "has_activity": False})
                item["sales"] += r["turnover"]
                item["has_activity"] = item["has_activity"] or r["has_activity"]
            # Import/repair writers replace rows rather than modifying them in place.
            # Do not let a change confined to the open hour invalidate the chart.
            # Mix in the cutoff and channel configuration because both affect the
            # closed-hour view independently of any newly written sales rows.
            closed_revision = hashlib.sha256(json.dumps([
                date_to.isoformat(), cutoff, order_mapping, sorted(scoped_keys or []),
                sorted((r["method"] or "", r["closed_count"], r["closed_latest_id"])
                       for r in live_rows if r["closed_count"]),
            ] + (["confirmed-empty"] if confirmed_empty else []), sort_keys=True).encode()).hexdigest()
            live_today = {"date": date_to.isoformat(), "closed_revision": closed_revision,
                          "turnover": (float(sum(r["turnover"] for r in live_rows))
                                       if live_rows and (not marker_only or confirmed_empty) else None),
                          "loaded_at": loaded.astimezone(ZoneInfo("Europe/Moscow")).strftime("%H:%M") if loaded else None,
                          "channels": [{"type": category, "sales": float(item["sales"]),
                                        "has_activity": item["has_activity"]}
                                       for category, item in sorted(live_channels.items())
                                       if item["has_activity"]]}
            if confirmed_empty:
                live_today["confirmed_empty"] = True
            if live_turnover == "only" and mobile_summary:
                return web.json_response({"live_today": live_today}, headers={"Cache-Control": "no-store"})
            if live_turnover == "only":
                return web.json_response({"success": True, "data": {"live_today": live_today}},
                                         headers={"Cache-Control": "no-store"})
        # iiko revenue buckets carry NULL quantities while file imports carry quantities.
        row = await conn.fetchrow(
            f"SELECT COALESCE(SUM(sr.total_amount), 0) AS s, COALESCE(SUM(sr.cost_amount), 0) AS c, "
            f"COALESCE(SUM(sr.profit_amount), 0) AS p, COALESCE(SUM(sr.quantity), 0) AS i, COUNT(*) AS row_count, "
            f"COALESCE(BOOL_OR(sr.quantity IS NULL), FALSE) AS has_iiko_revenue "
            f"FROM sales_records sr {w}", *params)
        ts, tc, tp, ti = float(row["s"]), float(row["c"]), float(row["p"]), int(row["i"])
        overview = {
            "total_sales": ts, "total_cost": tc, "total_profit": tp,
            "avg_margin": round(tp * 100 / ts, 2) if ts else 0,
            "total_items_sold": ti, "period_days": days,
            "has_data": bool(row["row_count"]), "has_iiko_revenue": row["has_iiko_revenue"],
            "cutoff_hour": cutoff, "channel": channel,
        }
        if live_today is not None:
            overview["live_today"] = live_today
        # Hour-level iiko contributions belong to total sales only; never attribute
        # them to the payment row used to store them or a Hall/Delivery selection.
        payment_checks = PAYMENT_CHECKS if mobile_summary else """CASE WHEN sr.extra_data::jsonb ? 'check_count'
              THEN (sr.extra_data::jsonb->>'check_count')::numeric
              WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END"""
        payment_discounts = "(sr.extra_data::jsonb->>'reported_discount')::numeric"
        checks_value, discounts_value = payment_checks, payment_discounts
        if channel == "all":
            checks_value = ALL_CHECKS if mobile_summary else (
                f"COALESCE({payment_checks}, (sr.extra_data::jsonb->>'iiko_hour_checks_contribution')::numeric)"
            )
            discounts_value = f"COALESCE({payment_discounts}, (sr.extra_data::jsonb->>'iiko_hour_discount_contribution')::numeric)"

        daily_trend = await conn.fetch(
            f"SELECT sr.sale_date, SUM(sr.total_amount) s, SUM(sr.cost_amount) c, "
            f"SUM(sr.profit_amount) p, SUM(sr.quantity) q "
            f"FROM sales_records sr {w} GROUP BY sr.sale_date ORDER BY sr.sale_date", *params)

        # Restrict both the LEFT JOIN and restaurant rows to the same scope.
        rest_filter = "WHERE r.key = ANY($3)" if scoped_keys is not None else ""
        join_filter = "AND sr.restaurant_key = ANY($3)" if scoped_keys is not None else ""
        if cutoff is not None:
            join_filter += " AND " + _sales_completed_hour_condition(cutoff)
        if channel_condition is not None:
            join_filter += " AND " + channel_condition
        stored_dates_sql = "COUNT(DISTINCT sr.sale_date)" if historical_coverage else "0"
        by_rest = await conn.fetch(f"""
            SELECT r.name, r.key, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id,
                   CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name, SUM(sr.total_amount) total,
                   SUM(sr.profit_amount) profit, {stored_dates_sql} AS stored_days
            FROM restaurants r LEFT JOIN users u ON u.user_id = r.territory_manager_id LEFT JOIN sales_records sr
              ON sr.restaurant_key = r.key AND sr.sale_date >= $1 AND sr.sale_date < $2 {join_filter}
            {rest_filter}
            GROUP BY r.key, r.name, r.territory_manager_id, u.position, u.full_name ORDER BY total DESC NULLS LAST, r.name""", *params)

        history_coverage = None
        if historical_coverage:
            history_coverage = {
                "requested_days": days, "selected_points": len(by_rest),
                "points_with_data": sum(r["stored_days"] > 0 for r in by_rest),
                "stored_point_days": sum(r["stored_days"] for r in by_rest),
                "requested_point_days": days * len(by_rest),
            }
            overview["history_coverage"] = history_coverage

        if portal_user is not None:
            mobile = {}
            if mobile_summary:
                # Match the completed-hour comparison used by the desktop reader.
                prev_end = date_from - timedelta(days=6) if days == 1 else date_from
                prev_start = prev_end - timedelta(days=days)
                prev_where, _ = _where(conditions, [prev_start, prev_end, *params[2:]])
                async def summary_groups(where_sql, query_args):
                    return await conn.fetch(f"""
                        SELECT sr.payment_method AS payment_method, sr.sale_date AS day,
                               CASE WHEN (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                                    THEN (sr.extra_data::jsonb->>'opening_hour')::int END AS hour,
                               SUM(sr.total_amount) AS sales,
                               COUNT(*) AS row_count, COUNT({checks_value}) AS check_rows,
                               SUM({checks_value}) AS checks,
                               COUNT({discounts_value}) AS discount_rows,
                               SUM({discounts_value}) AS discounts,
                               0 AS guest_rows, NULL AS guests, sr.restaurant_key,
                               COUNT({payment_checks}) AS payment_check_rows, SUM({payment_checks}) AS payment_checks
                        FROM sales_records sr {where_sql} GROUP BY 1, 2, 3, sr.restaurant_key
                    """, *query_args)
                current = await summary_groups(w, params)
                previous = await summary_groups(prev_where, [prev_start, prev_end, *params[2:]])
                prev_total = float(sum(group["sales"] for group in previous))
                current_metrics = _sales_period_metrics(current, ts)
                if confirmed_empty:
                    current_metrics.update(checks=0, discounts=0)
                elif mobile_summary and period == "1d" and channel == "all" and marker_only:
                    current_metrics.update(checks=None, discounts=None)
                    overview["has_data"] = False
                previous_metrics = _sales_period_metrics(previous, prev_total)
                def exposed(metrics, sales):
                    discounts = metrics["discounts"]
                    gross = sales + discounts if discounts is not None else None
                    share = discounts / gross if gross and gross > 0 else None
                    if metrics is current_metrics and confirmed_empty:
                        share = 0.0
                    return {"checks": metrics["checks"], "avg_check": metrics["avg_check"],
                            "discount_share": share}
                def buckets(groups):
                    amounts = {}
                    for group in groups:
                        label = group["hour"] if days == 1 else group["day"].isoformat()
                        if label is not None:
                            amounts[label] = amounts.get(label, 0) + float(group["sales"])
                    return amounts
                now_buckets, prev_buckets = buckets(current), buckets(previous)
                if days == 1:
                    keys = sorted(now_buckets.keys() | prev_buckets.keys())
                    timeline = [{"label": f"{h:02d}:00", "actual": now_buckets.get(h), "previous": prev_buckets.get(h)}
                                for h in keys]
                else:
                    timeline = [{"label": str(date_from + timedelta(days=i)),
                                 "previous_label": str(prev_start + timedelta(days=i)),
                                 "actual": now_buckets.get(str(date_from + timedelta(days=i))),
                                 "previous": prev_buckets.get(str(prev_start + timedelta(days=i)))}
                                for i in range(days)
                                if (str(date_from + timedelta(days=i)) in now_buckets or
                                    str(prev_start + timedelta(days=i)) in prev_buckets)]
                def breakdown(groups):
                    return _executive_restaurant_metrics(groups, order_mapping)

                def comparison_rows(now, before, *, discount_only=False):
                    def values(item, confirmed=False):
                        if confirmed:
                            return {"sales": 0.0, "checks": 0, "avg_check": None, "discount_share": 0.0}
                        if item is None:
                            return None
                        share = item["discounts"] / item["sales"] if item["sales"] > 0 and item["discounts"] is not None else None
                        if discount_only:
                            return {"discount_share": share}
                        keys = (*_SALES_CHANNEL_TYPES, "other")
                        metrics = {name: item[name] for name in ("sales", "checks", "avg_check", *keys,
                                                                 *(key + "_checks" for key in keys))}
                        if period == "1d":
                            gross = item["sales"] + item["discounts"] if item["discounts"] is not None else None
                            metrics["discount_share"] = item["discounts"] / gross if gross and gross > 0 else None
                        return metrics
                    return [{"key": row["key"], "name": row["name"],
                             "current": values(now.get(row["key"]), confirmed_empty and not discount_only)
                                        if overview["has_data"] or confirmed_empty or discount_only else None,
                             "previous": values(before.get(row["key"]))} for row in by_rest]

                now_rest, prev_rest = breakdown(current), breakdown(previous)
                def channel_totals(groups):
                    amounts, counts = {}, {}
                    for group in groups:
                        name = order_mapping.get(group["payment_method"] or "", "Не распределено")
                        if name not in _SALES_ORDER_TYPES:
                            name = "Не распределено"
                        amounts[name] = amounts.get(name, 0) + float(group["sales"])
                        # Hour totals used to complete coverage aren't attributable to a channel.
                        checks = group["payment_checks"]
                        prior = counts.get(name, 0)
                        if (prior is None or group["payment_check_rows"] != group["row_count"] or
                                checks is None or not Decimal(checks).is_finite() or checks < 0 or checks != int(checks)):
                            counts[name] = None
                        else:
                            counts[name] = prior + int(checks)
                    return amounts, counts
                totals, channel_checks_now = channel_totals(current)
                past_channels, channel_checks_before = channel_totals(previous)
                channel_coverage_now = _channel_receipt_coverage(current, order_mapping)
                # W|Sales compares the same completed days in each month, independently
                # of the other widgets' date filter. No current partial day is included.
                month_start = now_moscow.date().replace(day=1)
                last_month = month_start - timedelta(days=1)
                prior_month_start = last_month.replace(day=1)
                matched_days = min(now_moscow.day - 1, last_month.day)
                discount_month = None
                if matched_days and channel == "all":
                    today_end = month_start + timedelta(days=matched_days)
                    prior_end = prior_month_start + timedelta(days=matched_days)
                    async def monthly(first, after):
                        args = [first, after, *summary_params[2:]]
                        where, _ = _where([c for c in conditions if c != cutoff_condition], args)
                        return await summary_groups(where, args)
                    month_rows = await monthly(month_start, today_end)
                    prior_month_rows = await monthly(prior_month_start, prior_end)
                    month_rest, prior_month_rest = breakdown(month_rows), breakdown(prior_month_rows)
                    def covered(item):
                        return item is not None and item["sales"] >= 0 and item["discounts"] is not None
                    paired = [key for key, item in month_rest.items()
                              if covered(item) and covered(prior_month_rest.get(key))]
                    def paired_share(items):
                        sales = sum(items[key]["sales"] for key in paired)
                        return sum(items[key]["discounts"] for key in paired) / sales if sales > 0 else None
                    discount_month = {"start": str(month_start), "end": str(today_end - timedelta(days=1)),
                                      "previous_start": str(prior_month_start),
                                      "previous_end": str(prior_end - timedelta(days=1)),
                                      "current": paired_share(month_rest), "previous": paired_share(prior_month_rest),
                                      "matched": len(paired), "total": len(by_rest),
                                      "restaurants": comparison_rows(month_rest, prior_month_rest, discount_only=True)}
                mobile = {"metrics": exposed(current_metrics, ts),
                          "previous_metrics": exposed(previous_metrics, prev_total),
                          "previous_turnover": prev_total if previous else None,
                          "previous_date_from": str(prev_start),
                          "previous_date_to": str(prev_end - timedelta(days=1)),
                          "channels": [{"key": _SALES_CHANNEL_KEYS.get(name, "other"),
                                        "name": "Касса" if name == "Зал" else name,
                                        "turnover": totals.get(name), "previous": past_channels.get(name),
                                        "checks": channel_checks_now.get(name), "previous_checks": channel_checks_before.get(name),
                                        "checks_coverage": channel_coverage_now.get(name)}
                                       for name in _SALES_ORDER_TYPES
                                       if name in totals or name in past_channels],
                          "live_today": live_today, "timeline": timeline,
                          "comparisons": comparison_rows(now_rest, prev_rest), "discount_month": discount_month}
            return web.json_response({
                **mobile,
                "date_from": date_from.isoformat(), "date_to": date_to.isoformat(),
                "turnover": ts if not historical_coverage or overview["has_data"] else None,
                "has_data": overview["has_data"] or confirmed_empty, "cutoff_hour": cutoff,
                **({"history_coverage": history_coverage} if history_coverage is not None else {}),
                "restaurants": [{"key": row["key"], "name": row["name"],
                                 "turnover": (float(row["total"]) if row["total"] is not None else
                                              None if historical_coverage else 0)} for row in by_rest],
            })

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
                       SUM(sr.total_amount) sales,
                       CASE WHEN COUNT(COALESCE({checks_value}, sr.quantity)) = COUNT(*)
                            THEN SUM(COALESCE({checks_value}, sr.quantity)) END AS checks
                FROM sales_records sr {hour_where}
                GROUP BY 1 ORDER BY 1""", *params)

        # Previous equal-length period: turnover and Hall/Delivery comparison.
        previous_from = date_from - timedelta(days=days)
        previous_conditions = [
            "sr.sale_date >= $1",
            "sr.sale_date < $2",
        ]
        legacy_previous_from = date_from - timedelta(days=7) if days == 1 else previous_from
        previous_params = [legacy_previous_from, legacy_previous_from + timedelta(days=days)]
        if scoped_keys is not None:
            previous_conditions.append("sr.restaurant_key = ANY($3)")
            previous_params.append(scoped_keys)
        if cutoff is not None:
            previous_conditions.append(_sales_completed_hour_condition(cutoff))
        if channel_condition is not None:
            previous_conditions.append(channel_condition)
            previous_params.append(channel_methods)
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
        if channel_condition is not None:
            compare_filter += " AND " + method_filter(len(compare_args) + 1)
            compare_args.append(channel_methods)
        compare_rows = await conn.fetch(f"""
            SELECT sr.sale_date, (sr.extra_data::jsonb->>'opening_hour')::int AS opening_hour,
                   sr.payment_method AS method, SUM(sr.total_amount) AS sales
            FROM sales_records sr
            WHERE sr.sale_date IN ($1, $2)
              AND CASE WHEN (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                       THEN (sr.extra_data::jsonb->>'opening_hour')::int < $3
                       ELSE FALSE END
              {compare_filter}
            GROUP BY 1, 2, 3 ORDER BY 1, 2
        """, *compare_args)
        comparison_days_present = compare_rows
        # Time-series for the leading chart. Both windows use the same restaurant scope.
        # Today compares with the same weekday last week; longer periods compare
        # with the immediately preceding period of equal length.
        chart_previous_from = date_from - timedelta(days=7) if days == 1 else previous_from
        chart_previous_to = chart_previous_from + timedelta(days=days)
        chart_previous_params = [chart_previous_from, chart_previous_to]
        if scoped_keys is not None:
            chart_previous_params.append(scoped_keys)
        if channel_condition is not None:
            chart_previous_params.append(channel_methods)
        chart_previous_where, _ = _where(previous_conditions, chart_previous_params)
        chart_current = await conn.fetch(
            f"""SELECT sr.sale_date AS day, sr.payment_method AS method,
                       CASE WHEN sr.extra_data IS NOT NULL
                             AND (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (sr.extra_data::jsonb->>'opening_hour')::int
                            ELSE NULL END AS hour,
                       SUM(sr.total_amount) AS sales, COUNT(*) AS row_count,
                       COUNT({checks_value}) AS check_rows,
                       SUM({checks_value}) AS checks,
                       COUNT(sr.extra_data::jsonb->>'guest_count') AS guest_rows,
                       SUM((sr.extra_data::jsonb->>'guest_count')::numeric) AS guests,
                       COUNT({discounts_value}) AS discount_rows,
                       SUM({discounts_value}) AS discounts
                FROM sales_records sr {w}
                GROUP BY 1, 2, 3""", *params)
        chart_previous = await conn.fetch(
            f"""SELECT sr.sale_date AS day, sr.payment_method AS method,
                       CASE WHEN sr.extra_data IS NOT NULL
                             AND (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (sr.extra_data::jsonb->>'opening_hour')::int
                            ELSE NULL END AS hour,
                       SUM(sr.total_amount) AS sales, COUNT(*) AS row_count,
                       COUNT({checks_value}) AS check_rows,
                       SUM({checks_value}) AS checks,
                       COUNT(sr.extra_data::jsonb->>'guest_count') AS guest_rows,
                       SUM((sr.extra_data::jsonb->>'guest_count')::numeric) AS guests,
                       COUNT({discounts_value}) AS discount_rows,
                       SUM({discounts_value}) AS discounts
                FROM sales_records sr {chart_previous_where}
                GROUP BY 1, 2, 3""", *chart_previous_params)
        overview.update(_sales_period_metrics(chart_current, ts))
        prior_sales = sum(float(item["sales"] or 0) for item in chart_previous)
        prior_delivery = sum(float(item["sales"] or 0) for item in chart_previous
                             if order_mapping.get(item["method"] or "") == "Доставка")
        prior_hall = sum(float(item["sales"] or 0) for item in chart_previous
                         if order_mapping.get(item["method"] or "") == "Зал")
        overview["previous_metrics"] = {
            **_sales_period_metrics(chart_previous, prior_sales),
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
                       COUNT({checks_value}) AS check_rows,
                       SUM({checks_value}) AS checks,
                       COUNT({discounts_value}) AS discount_rows,
                       SUM({discounts_value}) AS discounts,
                       COUNT({payment_checks}) AS payment_check_rows, SUM({payment_checks}) AS payment_checks,
                       BOOL_OR(sr.total_amount <> 0 OR COALESCE({payment_checks}, 0) > 0) AS payment_activity
                FROM sales_records sr {where} GROUP BY 1, 2
            """, *args)
            return _executive_restaurant_metrics(rows, order_mapping)

        executive_current = await executive_metrics(w, params)
        executive_previous = await executive_metrics(chart_previous_where, chart_previous_params)
        executive_restaurants = [
            {"key": r["key"], "name": r["name"],
             "territory_manager_id": str(r["territory_manager_id"]) if r["territory_manager_id"] is not None else None,
             "territory_manager_name": r["territory_manager_name"],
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
                point = points.setdefault(idx, {"total": 0.0, "hall": 0.0, "delivery": 0.0, "app": 0.0, "kiosk": 0.0})
                amount = float(item["sales"] or 0)
                point["total"] += amount
                for field, coverage in (("checks", "check_rows"), ("discounts", "discount_rows")):
                    if field not in point:
                        point[field] = 0.0
                    if item[field] is None or item[coverage] != item["row_count"]:
                        point[field] = None
                    elif point[field] is not None:
                        point[field] += float(item[field])
                if category == "Зал":
                    point["hall"] += amount
                elif category == "Доставка":
                    point["delivery"] += amount
                elif category == "Приложение":
                    point["app"] += amount
                elif category == "Киоск":
                    point["kiosk"] += amount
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
                    **chart_current_points.get(i, {"total": 0.0, "hall": 0.0, "delivery": 0.0, "app": 0.0, "kiosk": 0.0}),
                    "has_data": i in chart_current_points,
                    "previous_has_data": i in chart_previous_points,
                    "previous": chart_previous_points.get(i, {"total": 0.0, "hall": 0.0, "delivery": 0.0, "app": 0.0, "kiosk": 0.0}),
                }
                for i in range(chart_length)
            ],
        }
        order_rows = await conn.fetch(
            f"""SELECT sr.payment_method method, SUM(sr.total_amount) sales,
                       CASE WHEN COUNT(sr.quantity) = COUNT(*) THEN SUM(sr.quantity) END AS checks,
                       BOOL_OR(sr.total_amount <> 0 OR COALESCE({payment_checks}, 0) > 0) AS has_activity
                FROM sales_records sr {w}
                GROUP BY sr.payment_method""", *params)
        restaurant_channels = {}
        for item in restaurant_channel_rows:
            key = item["restaurant_key"]
            category = order_mapping.get(item["payment_method"] or "", "Не распределено")
            if category not in _SALES_ORDER_TYPES:
                category = "Не распределено"
            channel_totals = restaurant_channels.setdefault(key, dict.fromkeys(_SALES_ORDER_TYPES, 0.0))
            channel_totals[category] += float(item["sales"] or 0)

        order_types = {name: {"type": name, "sales": 0.0, "checks": 0, "has_activity": False}
                       for name in _SALES_ORDER_TYPES}
        for item in order_rows:
            method = item["method"] or ""
            category = order_mapping.get(method, "Не распределено")
            if category not in order_types:
                category = "Не распределено"
            metrics = order_types[category]
            metrics["sales"] += float(item["sales"] or 0)
            metrics["has_activity"] = metrics["has_activity"] or bool(item["has_activity"])
            if item["checks"] is None:
                metrics["checks"] = None
            elif metrics["checks"] is not None:
                metrics["checks"] += int(item["checks"])

        day_comparison = {
            "date": str(comparison_day), "previous_date": str(last_week_day),
            "cutoff_hour": cutoff_hour,
            "has_current": comparison_day in {r["sale_date"] for r in comparison_days_present},
            "has_previous": last_week_day in {r["sale_date"] for r in comparison_days_present},
            "current": dict.fromkeys(_SALES_ORDER_TYPES, 0.0),
            "previous": dict.fromkeys(_SALES_ORDER_TYPES, 0.0),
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
            hourly_types.setdefault(hour, {"hour": hour, **dict.fromkeys(_SALES_ORDER_TYPES, 0.0)})
            hourly_types[hour][category] += float(item["sales"] or 0)

        by_payment = await conn.fetch(
            f"SELECT COALESCE(sr.payment_method,'Не указан') method, "
            f"SUM(sr.total_amount) total, CASE WHEN COUNT(sr.quantity) = COUNT(*) THEN COUNT(*) END AS c "
            f"FROM sales_records sr {w} AND {_SALES_ACTUAL_RECORD} GROUP BY sr.payment_method ORDER BY total DESC", *params)

        # An import may contain rows for multiple restaurants even when its
        # history record is attached to a single restaurant. Match deletion scope.
        import_filter = "WHERE si.restaurant_key = ANY($1)" if scoped_keys is not None else ""
        deletion_scope = (
            "NOT EXISTS (SELECT 1 FROM sales_records sr WHERE sr.import_id = si.id "
            "AND NOT (sr.restaurant_key = ANY($2::text[])))"
            if allowed is not None else "TRUE"
        )
        imports = await conn.fetch(f"""
            SELECT si.id, si.restaurant_key, si.upload_date, si.rows_count, si.status,
                   CASE WHEN g.private_identity THEN 'Отчёт' ELSE si.filename END AS filename,
                   CASE WHEN g.private_identity THEN NULL ELSE si.error_message END AS error_message,
                   CASE WHEN g.private_identity THEN NULL ELSE u.full_name END AS uploader_name,
                   {deletion_scope} AS can_delete
            FROM sales_imports si
            LEFT JOIN users u ON u.user_id = si.uploaded_by
            CROSS JOIN LATERAL (
                SELECT EXISTS (SELECT 1 FROM control_guest_identity_history h WHERE h.user_id=si.uploaded_by)
                    OR lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' AS private_identity
            ) g
            {import_filter} ORDER BY si.upload_date DESC LIMIT 20""",
            *([scoped_keys, allowed] if scoped_keys is not None and allowed is not None else ([scoped_keys] if scoped_keys is not None else [])))

        summary_filter = "AND restaurant_key = ANY($3)" if scoped_keys is not None else ""
        summaries = await conn.fetch(
            f"SELECT * FROM sales_daily_summary WHERE summary_date >= $1 AND summary_date < $2 {summary_filter} "
            f"ORDER BY summary_date DESC LIMIT 30", *summary_params) if channel == "all" else []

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
                            "checks": int(r["checks"]) if r["checks"] is not None else None} for r in hourly],
        "restaurant_channels": restaurant_channels,
        "executive_restaurants": executive_restaurants,
        "turnover_chart": chart_series,
        "by_restaurant": [{"key": r["key"], "name": r["name"],
                           "total_sales": float(r["total"]) if r["total"] is not None else None,
                           "profit": float(r["profit"]) if r["profit"] is not None else None} for r in by_rest],
        "by_payment": [{"method": r["method"], "total_sales": float(r["total"] or 0),
                        "count": r["c"]} for r in by_payment],
        "imports": [{"id": i["id"], "filename": i["filename"], "restaurant_key": i["restaurant_key"],
                     "upload_date": str(i["upload_date"]), "rows_count": int(i["rows_count"] or 0),
                     "status": i["status"], "can_delete": i["can_delete"], "error_message": i["error_message"],
                     "uploader_name": i["uploader_name"]} for i in imports],
        "daily_summaries": [{"date": str(s["summary_date"]), "total_sales": float(s["total_sales"] or 0),
                             "total_cost": float(s["total_cost"] or 0), "total_profit": float(s["total_profit"] or 0),
                             "avg_margin": float(s["avg_margin"] or 0), "items_sold": int(s["total_items_sold"] or 0),
                             "transactions": s["total_transactions"],
                             "avg_check": float(s["avg_check"]) if s["avg_check"] is not None else None,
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
    allowed = await _sales_restaurant_scope(request, active_only=True)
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
    allowed = await _sales_restaurant_scope(request, active_only=dt is None or df is None, period=(df, dt) if df and dt else None)

    cond, params, idx = [_SALES_ACTUAL_RECORD], [], 1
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
            f"SELECT sr.id, sr.restaurant_key, sr.sale_date, sr.category, sr.subcategory, "
            f"sr.product_name, sr.sku, sr.quantity, sr.unit_price, sr.total_amount, "
            f"sr.cost_amount, sr.profit_amount, sr.profit_margin, sr.payment_method, "
            f"sr.shift_number, sr.discount_amount, {_SALES_EMPLOYEE_NAME}, "
            f"r.name restaurant_name FROM sales_records sr "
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
            "product_name": r["product_name"], "sku": r["sku"], "quantity": r["quantity"],
            "unit_price": float(r["unit_price"] or 0), "total_amount": float(r["total_amount"] or 0),
            "cost_amount": float(r["cost_amount"] or 0), "profit_amount": float(r["profit_amount"] or 0),
            "profit_margin": float(r["profit_margin"] or 0), "payment_method": r["payment_method"],
            "shift_number": int(r["shift_number"] or 0), "employee_name": r["employee_name"],
            "discount_amount": float(r["discount_amount"]) if r["discount_amount"] is not None else None}


@routes.post("/api/sales/restaurants")
@sales_required
async def sales_restaurants(request: web.Request) -> web.Response:
    body = await request.json()
    start = end = None
    if not isinstance(body, dict):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
    directory_only = body.get("directory_only") is True
    if "date_from" in body or "date_to" in body:
        try:
            start, end = date.fromisoformat(body["date_from"]), date.fromisoformat(body["date_to"])
            if not 0 <= (end-start).days <= 366:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            return web.json_response({"error": "Некорректный период"}, status=400)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        allowed = await _sales_restaurant_scope(request, conn, active_only=start is None,
                                               period=(start, end) if start is not None else None)
        # Period filters need only the directory. Avoid three correlated,
        # all-history sales scans per restaurant unless requested by a legacy caller.
        directory_fields = """
            r.key, r.name, r.address,
            CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL
                 ELSE r.territory_manager_id END AS territory_manager_id,
            CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL
                 ELSE u.full_name END AS territory_manager_name
        """
        metrics_fields = """
            , (SELECT COUNT(*) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_records
            , (SELECT COALESCE(SUM(total_amount),0) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_sales
            , (SELECT MAX(sale_date) FROM sales_records sr WHERE sr.restaurant_key = r.key) last_sale_date
        """ if not directory_only else ""
        restriction = "WHERE r.key = ANY($1::text[])" if allowed is not None else ""
        rows = await conn.fetch(f"""
            SELECT {directory_fields} {metrics_fields}
            FROM restaurants r LEFT JOIN users u ON u.user_id = r.territory_manager_id
            {restriction} ORDER BY r.sort NULLS FIRST, r.name
        """, *([allowed] if allowed is not None else []))
    data = []
    for row in rows:
        item = {
            "key": row["key"], "name": row["name"], "address": row["address"],
            "territory_manager_id": str(row["territory_manager_id"]) if row["territory_manager_id"] is not None else None,
            "territory_manager_name": row["territory_manager_name"],
        }
        if not directory_only:
            item.update(
                total_records=int(row["total_records"] or 0),
                total_sales=float(row["total_sales"] or 0),
                last_sale_date=str(row["last_sale_date"]) if row["last_sale_date"] else None,
            )
        data.append(item)
    return web.json_response({"success": True, "data": data})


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
    allowed = await _sales_restaurant_scope(request, active_only=dt is None or df is None, period=(df, dt) if df and dt else None)

    cond, params, idx = [_SALES_ACTUAL_RECORD], [], 1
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
            f"sr.profit_amount, sr.payment_method, {_SALES_EMPLOYEE_NAME} "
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
            # Imported text must remain literal, never an executable XLSX formula.
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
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

                                   THEN (sr.extra_data::jsonb->>'opening_hour')::int END AS hour,
                                   SUM(sr.total_amount) AS sales, COUNT(*) AS row_count,
                                   COUNT({PAYMENT_CHECKS}) AS payment_check_rows, SUM({PAYMENT_CHECKS}) AS payment_checks,
                                   COUNT({ALL_CHECKS}) AS total_check_rows, SUM({ALL_CHECKS}) AS total_checks
                            FROM sales_records sr JOIN sales_iiko_snapshots s
                              ON s.restaurant_key=sr.restaurant_key AND s.sale_date=sr.sale_date AND s.import_id=sr.import_id
                            JOIN sales_imports si ON si.id=s.import_id AND si.status='completed'
                            WHERE sr.restaurant_key=$1 AND sr.sale_date=$2
                              AND NOT EXISTS (SELECT 1 FROM sales_records other
                                WHERE other.restaurant_key=$1 AND other.sale_date=$2
                                  AND other.import_id IS DISTINCT FROM sr.import_id)
                            GROUP BY 1,2 LIMIT 501
                        """, key, day)
                    except UndefinedTableError:
                        stored_groups = []
                    if len(stored_groups) > 500:
                        stored_groups = []
        if saved is None:
            return web.json_response({"error": "Ресторан закрыт либо его название и код iiko не настроены."},
                                     status=409, headers=headers)
        name, code = saved["iiko_name"], saved["iiko_code"]
        meta["restaurant_name"] = saved["name"]
        if _iiko_check_running or time.monotonic() < _iiko_next_check:
            return web.json_response({"error": "Повтори проверку через минуту."}, status=429,
                                     headers={**headers, "Retry-After": "60"})
    _iiko_next_check = time.monotonic() + 60
    _iiko_check_running = True
    try:
        if receipt_attribution or receipt_evidence:
            options = {"evidence_mapping": confirmed_mapping} if receipt_evidence else {}
            diagnostic = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales.preview_receipt_attribution, name.strip(), code.strip(), day, **options),
                timeout=58,
            )
            return web.json_response({**meta, "success": True, "day": day.isoformat(),
                                      "receipt_attribution": diagnostic}, headers=headers)
        if receipt_channel_checks:
            diagnostic = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales.preview_channel_checks, name.strip(), code.strip(), day),
                timeout=58,
            )
            return web.json_response({**meta, "success": True, "day": day.isoformat(),
                                      "receipt_channel_checks": diagnostic}, headers=headers)
        if receipt_import:
            diagnostic = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales.preview_receipt_import, name.strip(), code.strip(), day),
                timeout=58,
            )
            return web.json_response({**meta, "success": True, "day": day.isoformat(),
                                      "receipt_import": diagnostic}, headers=headers)
        if receipt_metrics:
            value = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales.preview_receipt_metrics, name.strip(), code.strip(), day),
                timeout=iiko_sales.MANUAL_PREVIEW_TIMEOUT,
            )
            async with pool.acquire() as conn:
                reference = await conn.fetch(_IIKO_EXCEL_REFERENCE, key, day)
            return web.json_response({**meta, "success": True, "day": day.isoformat(),
                                      "receipt_metrics": value,
                                      "excel_reference": iiko_sales.excel_receipt_reference(reference)},
                                     headers=headers)
        if breakdown:
            value = await asyncio.wait_for(
                asyncio.to_thread(iiko_sales.preview_payment_revenue, name.strip(), code.strip(), day),
                timeout=iiko_sales.MANUAL_PREVIEW_TIMEOUT,
            )
            if key is not None:
                async with pool.acquire() as conn:
                    reference = await conn.fetch(_IIKO_EXCEL_REFERENCE, key, day)
                meta["excel_comparison"] = iiko_sales.compare_preview_revenue(reference, value.rows)
            return web.json_response({**meta, "success": True, "day": day.isoformat(), "department_id": value.department_id,
                                      "revenue": value.revenue, "rows": value.rows}, headers=headers)
        uid, amount = await asyncio.wait_for(
            asyncio.to_thread(iiko_sales.preview_daily_revenue, name.strip(), code.strip(), day),
            timeout=iiko_sales.MANUAL_PREVIEW_TIMEOUT,
        )
        return web.json_response({**meta, "success": True, "day": day.isoformat(), "department_id": uid, "revenue": amount},
                                 headers=headers)
    except (iiko_probe.ProbeError, TimeoutError) as error:
        return web.json_response({"error": str(error) or "iiko не ответил вовремя."}, status=502, headers=headers)
    finally:
        _iiko_check_running = False


_IIKO_EXCEL_REFERENCE = """
            SELECT sr.payment_method, sr.total_amount, sr.extra_data
              FROM sales_records sr
             WHERE sr.restaurant_key=$1 AND sr.sale_date=$2
               AND NOT EXISTS (SELECT 1 FROM sales_iiko_snapshots s WHERE s.import_id=sr.import_id)
             LIMIT 2001
            """


@routes.post("/api/sales/iiko/preview")
@sales_required
async def sales_iiko_preview(request: web.Request) -> web.Response:
    """Compare one historical daily snapshot to an existing manual Sales report."""
    global _iiko_next_check, _iiko_check_running
    headers = {"Cache-Control": "no-store"}
    if request["user"].get("is_super_admin") is not True:
        return web.json_response({"error": "Сверка доступна только супер-администратору."}, status=403, headers=headers)
    try:
        body = await request.json()
        raw_date = body["day"]
        key = body.get("restaurant_key")
        by_card = body.get("by_card", False)
        if type(by_card) is not bool or (by_card and not key):
            raise ValueError()
        if key is not None and (not isinstance(key, str) or not 1 <= len(key) <= 100
                                or key.strip() != key or not key.isprintable()):
            raise ValueError
        day = date.fromisoformat(raw_date)
        today = datetime.now(ZoneInfo("Europe/Moscow")).date()
        if raw_date != day.isoformat() or not today - timedelta(days=31) <= day < today:
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        return web.json_response({"error": "Выбери завершённый день за последние 31 день."}, status=400, headers=headers)
    pilot = None
    if not by_card:
        try:
            mappings = iiko_sales.sales_mappings(os.environ)
        except iiko_sales.SyncError as error:
            return web.json_response({"error": str(error)}, status=503, headers=headers)
        if not mappings:
            return web.json_response({"error": "Сопоставление ресторанов iiko ещё не настроено. Выбери ресторан из карточки."}, status=503, headers=headers)
        pilot = mappings[0] if key is None and len(mappings) == 1 else next(
            (mapping for mapping in mappings if mapping.restaurant_key == key), None,
        )
        if pilot is None:
            return web.json_response({"error": "Выбери ресторан с настроенным подключением iiko."}, status=400, headers=headers)
        key = pilot.restaurant_key
    now = time.monotonic()
    if _iiko_check_running or now < _iiko_next_check:
        return web.json_response({"error": "Повтори сверку через минуту."}, status=429,
                                 headers={**headers, "Retry-After": "60"})
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        saved = await conn.fetchrow(ACTIVE_CARD_RESTAURANTS + " AND r.key=$1", key) if by_card else None
        if by_card and saved is None:
            return web.json_response({"error": "Карточка ресторана закрыта или данные точки iiko не заполнены."},
                                     status=409, headers=headers)
        if not by_card and not await conn.fetchval(RESTAURANT_ACTIVE, key):
            return web.json_response({"error": "Пилотный ресторан недоступен."}, status=409, headers=headers)
        reference = await conn.fetch(_IIKO_EXCEL_REFERENCE, key, day)
        if not reference or len(reference) > 2000:
            return web.json_response({"error": "Нужен сводный Excel-отчёт Sales по этой точке и дню."}, status=409, headers=headers)
    # Re-check after the DB await; the same cooldown also covers diagnostics.
    if _iiko_check_running or time.monotonic() < _iiko_next_check:
        return web.json_response({"error": "Повтори сверку через минуту."}, status=429,
                                 headers={**headers, "Retry-After": "60"})
    _iiko_next_check = time.monotonic() + 60
    _iiko_check_running = True
    try:
        baseline = iiko_sales.reference_rows(reference)
        if by_card:
            pilot, rows = await asyncio.wait_for(asyncio.to_thread(
                iiko_sales.fetch_card_reference, key, saved["iiko_name"], saved["iiko_code"], day,
            ), timeout=58)
        else:
            rows = await asyncio.wait_for(asyncio.to_thread(iiko_sales.fetch_snapshot, pilot, day), timeout=58)
        if not rows:
            raise iiko_sales.SyncError("iiko не вернул строки. Сверка не выполнена.")
        expected, actual, matches = iiko_sales.compare_rows(baseline, rows)
        if matches:
            async with pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute("SET LOCAL lock_timeout = '5s'")
                    await conn.execute("SELECT pg_advisory_xact_lock(814726, 1)")
                    if not await conn.fetchval(RESTAURANT_ACTIVE + " FOR NO KEY UPDATE", pilot.restaurant_key):
                        return web.json_response({"error": "Ресторан больше недоступен."}, status=409, headers=headers)
                    if by_card and not await conn.fetchval(
                        CARD_IDENTITY + " FOR SHARE", key, pilot.organization_name, pilot.department_value,
                    ):
                        return web.json_response({"error": "Карточка iiko изменилась во время сверки."},
                                                 status=409, headers=headers)
                    latest = await conn.fetch(_IIKO_EXCEL_REFERENCE, key, day)
                    if not latest or len(latest) > 2000 or not iiko_sales.compare_rows(
                        iiko_sales.reference_rows(latest), rows,
                    )[2]:
                        return web.json_response({"error": "Excel изменился во время сверки."}, status=409, headers=headers)
                    await conn.execute("""
                        INSERT INTO sales_iiko_verified (restaurant_key,mapping_sha256,reference_day,card_mapping)
                        VALUES ($1,$2,$3,$4::jsonb)
                        ON CONFLICT (restaurant_key) DO UPDATE SET mapping_sha256=EXCLUDED.mapping_sha256,
                            reference_day=EXCLUDED.reference_day, verified_at=NOW(),
                            card_mapping=EXCLUDED.card_mapping
                        """, key, pilot.digest, day, json.dumps(pilot.to_mapping()) if by_card else None)
        return web.json_response({
            "success": True, "day": day.isoformat(), "matches": matches, "excel": expected, "iiko": actual,
        }, headers=headers)
    except (iiko_probe.ProbeError, TimeoutError) as error:
        return web.json_response({"error": str(error) or "iiko не ответил вовремя."}, status=502, headers=headers)
    finally:
        _iiko_check_running = False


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


def _is_sales_office(name, key=None):
    return (str(key or "").strip().casefold() == "office"
            or str(name or "").strip().casefold() == "офис")


async def _sales_restaurant_scope(request, conn=None, *, active_only=False, period=None, user=None, portal_read=False):
    """Use the Sales directory, not the presence of revenue, to choose points.

    For a past-only report preserve closed points with actual historical activity.
    Current reports never reintroduce a closed point due to stored transactions.
    """
    # The portal's read-only Sales endpoints give a server-confirmed, already
    # authorized TU the whole network. Never infer this from a filter/header,
    # and keep the legacy desktop and all write scopes unchanged.
    network_tu = (portal_read and user is not None
                  and role_for(user.get("position"), user.get("is_super_admin") is True) == Role.TERRITORY
                  and _sales_allowed(user) and _explicit_permission(user, "sales_access"))
    network_standards = portal_read and standards_sales_read_allowed(user)
    allowed = None if network_tu or network_standards else await _allowed_rests(request["admin"] if user is None else user)
    clause, params = "", []
    if active_only:
        clause = " WHERE " + active_sql("r.force_status")
    elif period is not None:
        start, end = period
        clause = " WHERE " + active_sql("r.force_status")
        if end < datetime.now(ZoneInfo("Europe/Moscow")).date():
            clause += """
                OR EXISTS (SELECT 1 FROM sales_records sr WHERE sr.restaurant_key=r.key
                           AND sr.sale_date BETWEEN $1 AND $2)
            """
            params = [start, end]
    query = "SELECT r.key, r.name FROM restaurants r" + clause
    if conn is None:
        async with db.get_pool(request.app).acquire() as connection:
            rows = await connection.fetch(query, *params)
    else:
        rows = await conn.fetch(query, *params)
    return [r["key"] for r in rows if not _is_sales_office(r["name"], r["key"])
            and (allowed is None or r["key"] in allowed)]


# Imported employee names are not reliable identifiers. Suppress exact historical
# names and logins without exposing the identity registry to Sales clients.
_SALES_EMPLOYEE_NAME = """CASE WHEN EXISTS (
    SELECT 1 FROM control_guest_identity_history g
    WHERE lower(btrim(sr.employee_name)) IN (
        NULLIF(lower(btrim(g.full_name)), ''), NULLIF(lower(btrim(g.login)), '')
    )
) THEN NULL ELSE sr.employee_name END AS employee_name"""


# Zero-day evidence is an aggregate, not a payment, check or transaction.
_SALES_ACTUAL_RECORD = "NOT (COALESCE(sr.extra_data::jsonb, '{}'::jsonb) ? 'iiko_confirmed_empty')"


def _where(conditions, params):
    return f"WHERE {' AND '.join(conditions)}" if conditions else "", params


# ==================== ПАРСЕРЫ ====================

def _optional_metric(value):
    try:
        number = float(str(value).replace(" ", "").replace("\u00a0", "").replace("\u202f", "").replace(",", ".")) if value is not None and not isinstance(value, bool) else None
        return number if number is not None and math.isfinite(number) else None
    except (ValueError, TypeError, OverflowError):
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
    i_sum = col("сумма со скидкой")
    if i_sum == -1:
        i_sum = next((i for i, h in enumerate(headers) if h == "сумма" or h.startswith("сумма,") or h.startswith("сумма продажи")), -1)
    i_chk = col("чеков", "количество чеков")
    if i_chk == -1:
        i_chk = col("кол-во чеков")
    i_hour = col("час открытия")
    i_guests = col("количество гостей", "гостей")
    i_discount = next((i for i, h in enumerate(headers) if "со скидкой" not in h and ("сумма скидки" in h or h in ("скидка", "скидки")) and "%" not in h), -1)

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

        parsed_date = _to_date(raw_date)
        if parsed_date is not None and parsed_date != cur_date:
            cur_hour = None
        cur_date = parsed_date or cur_date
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
                hour = _optional_metric(hour_text.split(':')[0])
                cur_hour = int(hour) if hour is not None and hour.is_integer() and 0 <= hour <= 23 else None
            except (ValueError, TypeError, OverflowError):
                cur_hour = None

        if raw_pay is None or raw_sum is None or cur_date is None: continue
        if "всего" in str(raw_pay).lower(): continue
        total = _optional_metric(raw_sum)
        if total is None:
            continue
        count = _optional_metric(raw_chk)
        checks = int(count) if count is not None and count.is_integer() and 0 <= count <= 2147483647 else None

        records.append({
            "sale_date": cur_date, "payment_method": str(raw_pay).strip(),
            "total_amount": total, "quantity": checks if checks is not None else 0,
            "check_count": checks,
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


async def _recalc_summary(conn, restaurant_key, *, sale_dates=None):
    """Пересчитывает только изменённые даты при автоимпорте, иначе всю историю."""
    params = [restaurant_key]
    delete_scope, record_scope = "", ""
    if sale_dates is not None:
        dates = sorted(set(sale_dates))
        if not dates:
            return
        params.append(dates)
        delete_scope = " AND summary_date = ANY($2::date[])"
        record_scope = " AND sale_date = ANY($2::date[])"
    await conn.execute("DELETE FROM sales_daily_summary WHERE restaurant_key = $1" + delete_scope, *params)
    rows = await conn.fetch(f"""
        SELECT sale_date,
            SUM(total_amount) AS total_sales, SUM(cost_amount) AS total_cost,
            SUM(profit_amount) AS total_profit,
            CASE WHEN SUM(total_amount) > 0
                 THEN ROUND(SUM(profit_amount)*100.0 / NULLIF(SUM(total_amount),0), 2)
                 ELSE 0 END AS avg_margin,
            SUM(quantity) AS total_items_sold,
            CASE WHEN COUNT(quantity) = COUNT(*) THEN COUNT(*) END AS total_transactions,
            SUM(CASE WHEN payment_method IN ('Наличные','cash') THEN total_amount ELSE 0 END) AS cash_sales,
            SUM(CASE WHEN payment_method IN ('Карта','card','ВТБ БАНК') THEN total_amount ELSE 0 END) AS card_sales,
            SUM(CASE WHEN payment_method IN ('Онлайн','online') OR payment_method LIKE 'Яндекс%' THEN total_amount ELSE 0 END) AS online_sales,
            COUNT(DISTINCT product_name) AS unique_products
        FROM sales_records WHERE restaurant_key = $1{record_scope} GROUP BY sale_date ORDER BY sale_date
    """, *params)
    batch = []
    for r in rows:
        ts = float(r["total_sales"] or 0); items = r["total_items_sold"] or 0
        transactions = r["total_transactions"]
        avg_check = None
        if transactions is not None:
            avg_check = round(ts / items, 2) if items else 0
        batch.append((restaurant_key, r["sale_date"], ts, float(r["total_cost"] or 0), float(r["total_profit"] or 0),
            float(r["avg_margin"] or 0), items, transactions, avg_check,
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
@routes.post("/api/sales/imports/delete")
@sales_required
async def retired_sales_file_action(request: web.Request) -> web.Response:
    return web.json_response({"error": "Загрузка файлов и удаление отчётов отключены. Источник продаж: iiko."},
                             status=410, headers={"Cache-Control": "no-store"})


@sales_required
async def upload_sales_file(request: web.Request) -> web.Response:
    user = request["user"]
    reader = await request.post()
    f = reader.get("file")
    if not isinstance(f, web.FileField) or not f.filename: return web.json_response({"error": "Файл не найден"}, status=400)
    key = (reader.get("restaurant_key") or "").strip()
    if not key: return web.json_response({"error": "Укажите restaurant_key"}, status=400)

    allowed = await _sales_restaurant_scope(request, active_only=True)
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
            office_keys = {restaurant["key"] for restaurant in db_rests if _is_sales_office(restaurant["name"], restaurant["key"])}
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


# Keep the persisted «Зал» identifier for legacy plans, imports and reports.
# The Sales UI displays it as «Касса»; no data migration is needed.
_SALES_CHANNEL_TYPES = {
    "hall": "Зал", "delivery": "Доставка", "app": "Приложение", "kiosk": "Киоск",
}
_SALES_ORDER_TYPES = (*_SALES_CHANNEL_TYPES.values(), "Не распределено")
_SALES_CHANNEL_KEYS = {category: key for key, category in _SALES_CHANNEL_TYPES.items()}


async def _order_type_mapping(conn):
    try:
        saved = await conn.fetchval("SELECT mapping FROM sales_order_type_settings WHERE id = 1")
    except UndefinedTableError:
        # Migration 004 is not applied yet; keep the dashboard readable.
        return dict(DEFAULT_ORDER_TYPES)
    return (json.loads(saved) if isinstance(saved, str) else dict(saved)) if saved is not None else dict(DEFAULT_ORDER_TYPES)


async def _plan_hall_methods(conn, mapping=None):
    """Separate plan basis. A stored empty list is intentional, unlike legacy NULL."""
    saved = await conn.fetchval(
        "SELECT to_jsonb(s)->'hall_methods' FROM sales_order_type_settings s WHERE id=1"
    )
    methods = json.loads(saved) if isinstance(saved, str) else saved
    if isinstance(methods, list):
        return sorted({m for m in methods if isinstance(m, str)}), True
    if mapping is None:
        mapping = await _order_type_mapping(conn)
    return sorted(m for m, channel in mapping.items() if channel == "Зал"), False


@routes.post("/api/sales/order-type-settings")
@sales_required
async def sales_order_type_settings(request: web.Request) -> web.Response:
    user = request["admin"]
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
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
                    v not in (*_SALES_ORDER_TYPES, "Касса")
                    for k, v in mapping.items())):
                return web.json_response({"error": "Некорректные настройки"}, status=400)
            hall_methods = body.get("hall_methods")
            if "hall_methods" in body and (
                type(hall_methods) is not list or len(hall_methods) > 200
                or any(type(m) is not str or m not in mapping for m in hall_methods)
                or len(set(hall_methods)) != len(hall_methods)
            ):
                return web.json_response({"error": "Некорректный состав зала"}, status=400)
            encoded = json.dumps({k: "Зал" if v == "Касса" else v for k, v in mapping.items()}, ensure_ascii=False)
            try:
                if hall_methods is None:
                    # Older clients may edit channels, but must not overwrite the hall selection.
                    await conn.execute("""
                    INSERT INTO sales_order_type_settings (id, mapping, updated_at)
                    VALUES (1, $1::jsonb, NOW())
                    ON CONFLICT (id) DO UPDATE SET mapping=EXCLUDED.mapping, updated_at=NOW()
                    """, encoded)
                else:
                    await conn.execute("""
                    INSERT INTO sales_order_type_settings (id, mapping, hall_methods, updated_at)
                    VALUES (1, $1::jsonb, $2::jsonb, NOW())
                    ON CONFLICT (id) DO UPDATE SET mapping=EXCLUDED.mapping,
                        hall_methods=EXCLUDED.hall_methods, updated_at=NOW()
                    """, encoded, json.dumps(sorted(hall_methods), ensure_ascii=False))
            except UndefinedTableError:
                return web.json_response({"error": "Требуется миграция database/004_sales_order_type_settings.sql"}, status=503)
        mapping = await _order_type_mapping(conn)
        try:
            hall_methods, hall_configured = await _plan_hall_methods(conn, mapping)
        except UndefinedTableError:
            hall_methods = sorted(m for m, v in mapping.items() if v == "Зал")
            hall_configured = False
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
    methods = sorted(set(mapping) | set(hall_methods) | {r["payment_method"] for r in rows})
    return web.json_response({"success": True, "data": {
        "mapping": mapping, "methods": methods, "hall_methods": hall_methods,
        "hall_configured": hall_configured, "can_edit": bool(user.get("is_super_admin")),
        "turnover": turnover,
    }})


@sales_required
async def delete_sales_import(request: web.Request) -> web.Response:
    """Remove an import and only the sales rows still owned by that import."""
    user = request["admin"]
    body = await request.json()
    import_id = body.get("import_id")
    if type(import_id) is not int or not 0 < import_id < 2**31:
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
    allowed = await _sales_restaurant_scope(request, period=(current, current))
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT r.key, r.name, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name "
            "FROM restaurants r LEFT JOIN users u ON u.user_id = r.territory_manager_id" +
            (" WHERE r.key = ANY($1)" if allowed is not None else "") +
            " ORDER BY r.sort NULLS FIRST, r.name", *([allowed] if allowed is not None else []))
        keys = [r["key"] for r in restaurants]
        rows = await conn.fetch("""
            SELECT restaurant_key, sale_date, payment_method,
                   SUM(total_amount) AS sales
            FROM (
                SELECT restaurant_key, sale_date, payment_method, total_amount,
                       CASE WHEN (extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (extra_data::jsonb->>'opening_hour')::int END AS hour
                FROM sales_records WHERE sale_date IN ($1, $2) AND restaurant_key = ANY($4::text[])
            ) records WHERE hour IS NOT NULL AND hour < $3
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
    allowed = await _sales_restaurant_scope(request, active_only=True)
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
    allowed = await _sales_restaurant_scope(request, period=(start, end))
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT r.key, r.name, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name "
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
    allowed = await _sales_restaurant_scope(request, period=(start, end))
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT r.key, r.name, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name "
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



def _channel_receipt_coverage(groups, mapping):
    """Report complete points and, separately, proven groups in partial points."""
    by_hour = {}
    def valid_count(value):
        return value is not None and Decimal(value).is_finite() and value >= 0 and value == int(value)
    for group in groups:
        key = (group["restaurant_key"], group.get("day"), group.get("hour"))
        if key[1] is not None and key[2] is not None:
            by_hour.setdefault(key, []).append(group)
    verified_hours = {
        key for key, items in by_hour.items()
        if all(g["payment_check_rows"] == g["row_count"] == g.get("check_rows")
               and valid_count(g["payment_checks"]) and valid_count(g.get("checks")) for g in items)
        and sum(g["payment_checks"] for g in items) == sum(g["checks"] for g in items)
    }
    by_point = {}
    for group in groups:
        name = mapping.get(group["payment_method"] or "", "Не распределено")
        if name not in _SALES_ORDER_TYPES:
            name = "Не распределено"
        key = (name, group["restaurant_key"])
        point = by_point.setdefault(key, {"complete": True, "checks": 0, "partial_checks": None})
        checks = group["payment_checks"]
        if group["payment_check_rows"] != group["row_count"] or not valid_count(checks):
            point["complete"] = False
        else:
            point["checks"] += int(checks)
            # Partial-point subtotals must never include a single reconciled
            # bucket from an hour with an incomplete independent baseline.
            if (group["restaurant_key"], group.get("day"), group.get("hour")) in verified_hours:
                point["partial_checks"] = (point["partial_checks"] or 0) + int(checks)
    result = {}
    for (name, _), point in by_point.items():
        coverage = result.setdefault(name, {"confirmed_checks": 0, "confirmed_points": 0, "points_with_rows": 0})
        coverage["points_with_rows"] += 1
        if point["complete"]:
            coverage["confirmed_checks"] += point["checks"]
            coverage["confirmed_points"] += 1
        elif point["partial_checks"] is not None:
            coverage["confirmed_partial_checks"] = coverage.get("confirmed_partial_checks", 0) + point["partial_checks"]
    for coverage in result.values():
        if not coverage["confirmed_points"]:
            coverage["confirmed_checks"] = None
    return result


def _executive_restaurant_metrics(rows, mapping):
    """Aggregate real turnover and propagate incomplete check/discount coverage."""
    result = {}
    for row in rows:
        item = result.setdefault(row["restaurant_key"], {
            "sales": 0.0, "hall": 0.0, "delivery": 0.0, "other": 0.0,
            "checks": 0.0, "discounts": 0.0,
            "hall_checks": 0.0, "delivery_checks": 0.0, "other_checks": 0.0,
            "app": 0.0, "kiosk": 0.0, "app_checks": 0.0, "kiosk_checks": 0.0,
        })
        amount = float(row["sales"] or 0)
        channel = _SALES_CHANNEL_KEYS.get(mapping.get(row["payment_method"] or ""), "other")
        item["sales"] += amount
        item[channel] += amount
        channel_checks = channel + "_checks"
        channel_count = row["payment_checks"] if "payment_checks" in row else row["checks"]
        channel_coverage = row["payment_check_rows"] if "payment_check_rows" in row else row["check_rows"]
        activity = channel + "_has_activity"
        item[activity] = (item.get(activity, False) or amount != 0 or bool(channel_count and channel_count > 0)
                          or ("payment_activity" in row and bool(row["payment_activity"])))
        if channel_coverage != row["row_count"] or channel_count is None:
            item[channel_checks] = None
        elif item[channel_checks] is not None:
            item[channel_checks] += float(channel_count)
        for metric, coverage in (("checks", "check_rows"), ("discounts", "discount_rows")):
            if row[coverage] != row["row_count"] or row[metric] is None:
                item[metric] = None
            elif item[metric] is not None:
                item[metric] += float(row[metric])
    for item in result.values():
        item["avg_check"] = item["sales"] / item["checks"] if item["checks"] else None
        for channel in (*_SALES_CHANNEL_TYPES, "other"):
            checks = item[channel + "_checks"]
            item[channel + "_avg_check"] = item[channel] / checks if checks else None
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


async def _sales_month_plan(conn, table, hall_methods, month, end, today, key, amount, user_id, body, save):
    # Training excludes the open day and all dates in or after the target month.
    cutoff = min(today, month)
    start = cutoff.replace(year=max(1, cutoff.year-3), day=1)
    sales = await conn.fetch("""
        SELECT sale_date, SUM(total_amount) AS amount
        FROM sales_records WHERE restaurant_key=$1 AND sale_date >= $2 AND sale_date < $3
          AND ($4::text[] IS NULL OR payment_method=ANY($4::text[]))
        GROUP BY sale_date ORDER BY sale_date
    """, key, start, cutoff, hall_methods)
    days, sample = allocate_month(month, int(amount * 100), [
        (r["sale_date"], Decimal(str(r["amount"]))) for r in sales if r["amount"] is not None
    ])
    old = await conn.fetch(f"""
        SELECT plan_date,amount,updated_at FROM {table}
        WHERE restaurant_key=$1 AND plan_date BETWEEN $2 AND $3 ORDER BY plan_date
    """, key, month, end)
    version = hashlib.sha256(json.dumps(
        [table, key, days, [tuple(r.values()) for r in old]], default=str
    ).encode()).hexdigest()
    if save:
        if body.get("version") != version or (old and body.get("replace") is not True):
            return web.json_response({"error": "План уже есть или данные изменились. Пересчитайте и подтвердите замену."}, status=409)
        await conn.executemany(f"""
            INSERT INTO {table}(restaurant_key,plan_date,amount,updated_by)
            VALUES ($1,$2,$3,$4) ON CONFLICT (restaurant_key,plan_date) DO UPDATE
            SET amount=EXCLUDED.amount,updated_by=EXCLUDED.updated_by,updated_at=NOW()
        """, [(key, d, Decimal(v).scaleb(-2), user_id) for d, v in days])
    return web.json_response({"success": True, "data": {
        "days": [{"date": str(d), "amount": str(Decimal(v).scaleb(-2))} for d,v in days],
        "total": str(amount), "history_days": sample, "existing_days": len(old), "version": version,
    }}, headers={"Cache-Control": "no-store"})


async def _sales_hourly_pace(conn, rows, now, methods):
    """A live cutoff comes from iiko; closed references can also use hourly iiko Excel."""
    keys = [row["key"] for row in rows]
    if not keys or methods == []:
        return {}
    day = now.date()
    ref_days = reference_dates(day)
    buckets = await conn.fetch("""
        WITH candidates AS (
            SELECT sr.restaurant_key, sr.sale_date, sr.import_id, si.status,
                   si.processed_at, sr.payment_method, sr.total_amount,
                   sr.extra_data->>'source_restaurant' AS report_restaurant,
                   CASE WHEN (sr.extra_data->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                        THEN (sr.extra_data->>'opening_hour')::int END AS hour,
                   s.import_id IS NOT NULL AS is_snapshot,
                   s.observed_at,
                   LOWER(si.filename) LIKE '%.xlsx' AS is_xlsx
            FROM sales_records sr
            JOIN sales_imports si ON si.id=sr.import_id
            LEFT JOIN sales_iiko_snapshots s ON s.restaurant_key=sr.restaurant_key
                                           AND s.sale_date=sr.sale_date AND s.import_id=sr.import_id
            WHERE sr.restaurant_key=ANY($1::text[]) AND sr.sale_date=ANY($2::date[])
        ), excel_days AS (
            SELECT restaurant_key, sale_date, MIN(import_id) AS import_id
            FROM candidates
            WHERE sale_date<>$4
            GROUP BY restaurant_key, sale_date
            HAVING COUNT(DISTINCT import_id)=1
               AND COUNT(DISTINCT hour)>=2
               AND COUNT(*)=COUNT(DISTINCT (hour,payment_method))
               AND BOOL_AND(COALESCE(NOT is_snapshot AND is_xlsx AND status='completed'
                             AND hour IS NOT NULL AND NULLIF(BTRIM(report_restaurant),'') IS NOT NULL
                             AND NULLIF(BTRIM(payment_method),'') IS NOT NULL
                             AND (processed_at AT TIME ZONE 'Europe/Moscow')::date > sale_date,FALSE))
        )
        SELECT c.restaurant_key, c.sale_date,
               COALESCE(c.observed_at,c.processed_at) AS observed_at, c.hour,
               COALESCE(SUM(c.total_amount) FILTER (WHERE $3::text[] IS NULL OR c.payment_method=ANY($3::text[])),0) AS amount,
               BOOL_OR($3::text[] IS NULL OR c.payment_method=ANY($3::text[])) AS in_scope,
               BOOL_OR(($3::text[] IS NULL OR c.payment_method=ANY($3::text[]))
                       AND c.total_amount IS DISTINCT FROM 0) AS has_nonzero_revenue,
               CASE WHEN c.is_snapshot THEN 'iiko' ELSE 'excel' END AS source
        FROM candidates c
        LEFT JOIN excel_days x ON x.restaurant_key=c.restaurant_key
                              AND x.sale_date=c.sale_date AND x.import_id=c.import_id
        WHERE (c.is_snapshot AND c.status='completed') OR x.import_id IS NOT NULL
        GROUP BY c.restaurant_key,c.sale_date,COALESCE(c.observed_at,c.processed_at),c.hour,c.is_snapshot
        ORDER BY c.restaurant_key,c.sale_date,c.hour
    """, keys, [day, *ref_days], methods, day)
    snapshots = {}
    for bucket in buckets:
        key = (bucket["restaurant_key"], bucket["sale_date"])
        snapshots.setdefault(key, []).append(bucket)
    result = {}
    for row in rows:
        key, plan = row["key"], row["plan"]
        profiles = []
        excel_days = 0
        for ref in ref_days:
            source = snapshots.get((key, ref), [])
            if not source or not source[0]["observed_at"]:
                continue
            if source[0]["observed_at"].astimezone(now.tzinfo).date() <= ref:
                continue  # An intraday snapshot doesn't prove the day was complete.
            if any(part["hour"] is None and part["in_scope"] for part in source):
                continue
            volumes = [0] * 24
            for part in source:
                if part["hour"] is not None:
                    volumes[part["hour"]] = part["amount"]
            if any(value < 0 for value in volumes) or sum(volumes) <= 0:
                continue
            profiles.append(volumes)
            excel_days += source[0]["source"] == "excel"
        goals, sample = hourly_goals(int((plan or 0) * 100), profiles)
        pace = {"history_days": sample, "history_excel_days": excel_days, "plan_to_now": None, "actual": None, "as_of": None,
                "hourly_plan": [v / 100 for v in goals] if goals is not None and plan is not None else None}
        live = snapshots.get((key, day), [])
        stamp = live[0]["observed_at"].astimezone(now.tzinfo) if live and live[0]["observed_at"] else None
        # A future-hour placeholder with zero revenue cannot change the actual.
        # Never accept missing hours or hide nonzero rows that happen to cancel out.
        if stamp and stamp.date() == day and stamp <= now and not any(
            part["in_scope"] and (part["hour"] is None or (
                part["hour"] > stamp.hour and part["has_nonzero_revenue"]
            )) for part in live
        ):
            pace["as_of"] = stamp.strftime("%H:%M")
            pace["actual"] = float(sum(part["amount"] for part in live))
            if goals is not None and plan is not None:
                pace["plan_to_now"] = goal_through(goals, stamp.hour * 60 + stamp.minute) / 100
        result[key] = pace
    return result


@routes.post("/api/sales/plans")
@sales_required
async def sales_plans(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except (ValueError, TypeError):
        body = None
    return await sales_plans_data(request, body)


async def sales_plans_data(request, body, *, portal_user=None):
    """Reuse the legacy comparison; portal callers can read only."""
    user = request["admin"] if portal_user is None else portal_user
    try:
        if not isinstance(body, dict):
            raise ValueError()
        action = body.get("action", "get")
        channel = body.get("channel", "all")
        table = {"all": "sales_daily_plans", "hall": "sales_hall_daily_plans"}[channel]
        start = date.fromisoformat(body["date_from"])
        end = date.fromisoformat(body["date_to"])
        if action not in ("get", "save", "preview_month", "save_month") or not 0 <= (end-start).days <= 366:
            raise ValueError()
        monthly = action in ("preview_month", "save_month")
        if (action == "save" and start != end) or (monthly and
            (not 2000 <= start.year <= 2100 or start.day != 1
             or end != start.replace(day=monthrange(start.year,start.month)[1]))):
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        return web.json_response({"error": "Выберите корректный день или полный календарный месяц"}, status=400)
    if action != "get" and (portal_user is not None or not user.get("is_super_admin")):
        return web.json_response({"error": "Редактирование планов доступно супер-администратору"}, status=403)
    if portal_user is None:
        allowed = await _sales_restaurant_scope(request, active_only=action != "get", period=(start, end))
    else:
        allowed = await _sales_restaurant_scope(request, user=portal_user, active_only=True, portal_read=True)
    key = body.get("restaurant_key")
    selected = body.get("restaurant_keys")
    if key is not None and (not isinstance(key, str) or not key or len(key) > 200):
        return web.json_response({"error": "Некорректный ресторан"}, status=400)
    if selected is not None and (not isinstance(selected, list) or len(selected) > 5000 or any(not isinstance(k, str) or not k for k in selected)):
        return web.json_response({"error": "Некорректный список ресторанов"}, status=400)
    if allowed is not None and ((key and key not in allowed) or (selected is not None and any(k not in allowed for k in selected))):
        return web.json_response({"error": "Forbidden"}, status=403)
    scoped = [key] if key else list(dict.fromkeys(selected)) if selected is not None else allowed
    days = (end-start).days+1
    hall_configured = False
    now = datetime.now(ZoneInfo("Europe/Moscow"))
    intraday = action == "get" and start == end == now.date()
    pace_ready = False
    pace = {}
    try:
        async with db.get_pool(request.app).acquire() as conn:
            hall = None
            if channel == "hall":
                hall, hall_configured = await _plan_hall_methods(conn)
            if action != "get":
                if not key:
                    return web.json_response({"error": "Выберите ресторан"}, status=400)
                try:
                    amount = _parse_sales_plan_amount(body.get("amount"))
                except ValueError as exc:
                    return web.json_response({"error": str(exc)}, status=400)
                today = datetime.now(ZoneInfo("Europe/Moscow")).date()
                async with conn.transaction():
                    query = "SELECT key FROM restaurants WHERE key=$1 AND " + active_sql()
                    if action != "preview_month":
                        query += " FOR NO KEY UPDATE"
                    if not await conn.fetchval(query, key):
                        return web.json_response({"error": "Активный ресторан не найден"}, status=404)
                    if monthly:
                        return await _sales_month_plan(conn, table, hall, start, end, today, key, amount,
                                                       user["user_id"], body, action == "save_month")
                    await conn.execute(f"""
                        INSERT INTO {table} (restaurant_key,plan_date,amount,updated_by)
                        VALUES ($1,$2,$3,$4)
                        ON CONFLICT (restaurant_key,plan_date) DO UPDATE
                        SET amount=EXCLUDED.amount, updated_by=EXCLUDED.updated_by, updated_at=NOW()
                    """, key, start, amount, user["user_id"])
            rows = await conn.fetch(f"""
                WITH plans AS (
                    SELECT restaurant_key, SUM(amount) AS plan, COUNT(*) AS plan_days
                    FROM {table} WHERE plan_date BETWEEN $1 AND $2
                      AND ($3::text[] IS NULL OR restaurant_key=ANY($3::text[]))
                    GROUP BY restaurant_key
                ), actual_by_day AS (
                    SELECT sr.restaurant_key, sr.sale_date,
                      CASE
                        WHEN $4::text[] IS NULL THEN SUM(sr.total_amount)
                        WHEN cardinality($4::text[]) = 0 THEN NULL
                        WHEN COUNT(*) FILTER (WHERE sr.payment_method=ANY($4::text[])) > 0
                          THEN SUM(sr.total_amount) FILTER (WHERE sr.payment_method=ANY($4::text[]))
                        -- Only a verified full iiko snapshot may establish zero for
                        -- a channel omitted from the report. Other imports can be partial.
                        WHEN BOOL_OR(s.import_id IS NOT NULL) THEN 0
                      END AS amount
                    FROM sales_records sr
                    LEFT JOIN sales_iiko_snapshots s ON s.restaurant_key=sr.restaurant_key
                            AND s.sale_date=sr.sale_date AND s.import_id=sr.import_id
                    WHERE sr.sale_date BETWEEN $1 AND $2
                      AND ($3::text[] IS NULL OR sr.restaurant_key=ANY($3::text[]))
                    GROUP BY sr.restaurant_key, sr.sale_date
                ), actual AS (
                    SELECT restaurant_key, SUM(amount) AS actual, COUNT(amount) AS actual_days
                    FROM actual_by_day GROUP BY restaurant_key
                )
                SELECT r.key,r.name,p.plan,p.plan_days,a.actual,a.actual_days
                FROM restaurants r LEFT JOIN plans p ON p.restaurant_key=r.key
                LEFT JOIN actual a ON a.restaurant_key=r.key
                WHERE ($3::text[] IS NULL OR r.key=ANY($3::text[]))
                  AND ({active_sql('r.force_status')} OR (NOT $5::boolean AND a.restaurant_key IS NOT NULL))
                ORDER BY r.name
            """, start, end, scoped, hall, end >= now.date())
            if intraday:
                pace_ready = channel == "all" or (hall_configured and bool(hall))
                if pace_ready:
                    pace = await _sales_hourly_pace(conn, rows, now, hall)
    except UndefinedTableError:
        return web.json_response({"error": "Требуется миграция планов Sales"}, status=503)
    return web.json_response({"success": True, "data": {
        "date_from": str(start), "date_to": str(end), "days": days,
        "hall_configured": hall_configured, "intraday": intraday, "pace_ready": pace_ready, "can_edit": portal_user is None and bool(user.get("is_super_admin")),
        "restaurants": [{"key": row["key"], "name": row["name"],
            "plan": float(row["plan"]) if row["plan"] is not None else None,
            "plan_days": int(row["plan_days"] or 0),
            "actual": float(row["actual"]) if row["actual"] is not None else None,
            "actual_days": int(row["actual_days"] or 0),
            **({"pace": pace.get(row["key"])} if intraday else {})} for row in rows],
    }}, headers={"Cache-Control": "no-store"})


def _sales_period_metrics(groups, sales):
    """Reuse the scoped chart aggregates without another scan of the same records."""
    rows_count = sum(row["row_count"] for row in groups)
    result = {}
    for field, coverage in (("checks", "check_rows"), ("guests", "guest_rows"), ("discounts", "discount_rows")):
        values = [row[field] for row in groups if row[field] is not None]
        if values and sum(row[coverage] for row in groups) == rows_count:
            result[field] = float(sum(values))
        else:
            result[field] = None
    result["avg_check"] = sales / result["checks"] if result["checks"] else None
    result["sales_per_guest"] = sales / result["guests"] if result["guests"] else None
    return result


def _sales_completed_hour_condition(cutoff):
    """Server-derived integer hour, never interpolate unvalidated request text."""
    if type(cutoff) is not int or not 0 <= cutoff <= 24:
        raise ValueError("Invalid cutoff")
    return (
        "CASE WHEN (sr.extra_data::jsonb->>'opening_hour') "
        "~ '^(?:[0-9]|1[0-9]|2[0-3])$' "
        "THEN (sr.extra_data::jsonb->>'opening_hour')::int END "
        f"< {cutoff}"
    )


@routes.post("/api/sales/dashboard")
@sales_required
async def sales_dashboard(request: web.Request) -> web.Response:
    return await sales_dashboard_data(request, await request.json())


async def _portal_home_sales_totals(conn, date_to, scoped_keys, cutoff, live, marker_only, confirmed_empty):
    """Minimal main-screen projection; comparison uses the same closed hours as Sales."""
    previous = date_to - timedelta(days=7)
    cutoff_sql = _sales_completed_hour_condition(cutoff)
    rows = await conn.fetch(f"""
        SELECT sr.sale_date AS day,
               CASE WHEN (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                    THEN (sr.extra_data::jsonb->>'opening_hour')::int END AS hour,
               SUM(sr.total_amount) AS turnover
          FROM sales_records sr
         WHERE sr.sale_date IN ($1, $2) AND sr.restaurant_key = ANY($3::text[])
           AND {cutoff_sql}
         GROUP BY 1, 2
    """, date_to, previous, scoped_keys)
    today = [r for r in rows if r["day"] == date_to]
    prior = [r for r in rows if r["day"] == previous]
    def by_hour(day_rows):
        return {r["hour"]: float(r["turnover"]) for r in day_rows if r["hour"] is not None}
    current_hours, previous_hours = by_hour(today), by_hour(prior)
    return web.json_response({
        "date_from": str(date_to), "date_to": str(date_to), "cutoff_hour": cutoff,
        "has_data": (bool(today) and not marker_only) or confirmed_empty,
        "turnover": float(sum(r["turnover"] for r in today)),
        "previous_date_from": str(previous), "previous_date_to": str(previous),
        "previous_turnover": float(sum(r["turnover"] for r in prior)) if prior else None,
        "timeline": [{"label": f"{h:02d}:00", "actual": current_hours.get(h),
                      "previous": previous_hours.get(h)}
                     for h in sorted(current_hours.keys() | previous_hours.keys())],
        "live_today": {key: live[key] for key in ("date", "turnover", "loaded_at", "confirmed_empty")
                       if key in live},
    })


async def sales_dashboard_data(request, body, *, portal_user=None, home_preview=False):
    """Use the same revenue, channel and completed-hour definitions in both web readers."""
    if not isinstance(body, dict):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
    channel = body.get("channel", "all")
    if channel not in ("all", *_SALES_CHANNEL_TYPES, "other"):
        return web.json_response({"error": "Некорректный канал продаж"}, status=400)
    now_moscow = datetime.now(ZoneInfo("Europe/Moscow"))
    period = body.get("period", "1d")
    mobile_summary = portal_user is not None and body.get("mobile_summary") is True
    live_turnover = body.get("live_turnover")
    if mobile_summary and period == "1d":
        live_turnover = "only" if body.get("mobile_refresh") is True else "include"
    if live_turnover is not None and (live_turnover not in ("include", "only") or period != "1d"):
        return web.json_response({"error": "Оперативный товарооборот доступен только за сегодня."}, status=400)
    key = body.get("restaurant_key")
    if key is not None and (not isinstance(key, str) or not key):
        return web.json_response({"error": "Некорректный ресторан"}, status=400)
    if portal_user is not None and period == "yesterday":
        date_from = date_to = now_moscow.date() - timedelta(days=1)
        days = 1
    elif period == "custom":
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
    if portal_user is None:
        allowed = await _sales_restaurant_scope(request, period=(date_from, date_to))
    else:
        allowed = await _sales_restaurant_scope(request, user=portal_user, active_only=True, portal_read=True)
    if allowed is not None and key and key not in allowed:
        return web.json_response({"error": "Forbidden"}, status=403)
    # An empty authorized selection must stay empty, not fall back to all points.
    scoped_keys = [key] if key else allowed
    if not key and "restaurant_keys" in body and body["restaurant_keys"] is not None:
        selected = body["restaurant_keys"]
        if not isinstance(selected, list) or any(not isinstance(k, str) or not k for k in selected):
            return web.json_response({"error": "Некорректный список ресторанов"}, status=400)
        if allowed is not None and any(k not in allowed for k in selected):
            return web.json_response({"error": "Forbidden"}, status=403)
        scoped_keys = list(dict.fromkeys(selected))
    end_exclusive = date_to + timedelta(days=1)
    conditions = ["sr.sale_date >= $1", "sr.sale_date < $2"]
    params = [date_from, end_exclusive]
    if scoped_keys is not None:
        conditions.append("sr.restaurant_key = ANY($3)")
        params.append(scoped_keys)
    cutoff = now_moscow.hour if days == 1 and date_from == now_moscow.date() else None
    # Count saved date/restaurant pairs for historical totals, not trading days.
    # No extra database query or provider request on the current-day fast path.
    historical_coverage = cutoff is None and channel == "all"
    cutoff_condition = _sales_completed_hour_condition(cutoff) if cutoff is not None else None
    if cutoff_condition is not None:
        conditions.append(cutoff_condition)
    summary_params = list(params)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        order_mapping = {} if home_preview else await _order_type_mapping(conn)
        channel_methods = None
        channel_condition = None
        if channel != "all":
            categories = {key: (value,) for key, value in _SALES_CHANNEL_TYPES.items()}
            categories["other"] = tuple(_SALES_CHANNEL_TYPES.values())
            channel_methods = [method for method, category in order_mapping.items() if category in categories[channel]]
            def method_filter(index):
                predicate = f"COALESCE(sr.payment_method, '') = ANY(${index}::text[])"
                return f"NOT ({predicate})" if channel == "other" else predicate
            channel_condition = method_filter(len(params) + 1)
            conditions.append(channel_condition)
            params.append(channel_methods)
        w, _ = _where(conditions, params)
        live_today = None
        confirmed_empty = False
        if live_turnover is not None:
            current_hour = _sales_completed_hour_condition(now_moscow.hour + 1)
            live_where, _ = _where(
                [current_hour if condition == cutoff_condition else condition for condition in conditions], params)
            mobile_empty_column = ("""BOOL_AND(COALESCE(sr.extra_data::jsonb->>'iiko_confirmed_empty' = 'true',
                                           FALSE)) AS only_empty_markers,"""
                                   if mobile_summary and channel == "all" else "")
            activity_sql = ("FALSE" if home_preview else """BOOL_OR(sr.total_amount <> 0 OR COALESCE(
                        (sr.extra_data::jsonb->>'check_count')::numeric,
                        CASE WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END, 0) > 0
                    )""")
            live_rows = await conn.fetch(f"""
                SELECT sr.payment_method AS method, SUM(sr.total_amount) AS turnover,
                    MAX(si.processed_at) AS loaded_at,
                    COUNT(*) FILTER (WHERE {cutoff_condition}) AS closed_count,
                    MAX(sr.id) FILTER (WHERE {cutoff_condition}) AS closed_latest_id,
                    {mobile_empty_column}
                    {activity_sql} AS has_activity
                FROM sales_records sr LEFT JOIN sales_imports si ON si.id = sr.import_id
                {live_where}
                GROUP BY sr.payment_method
            """, *params)
            marker_only = (mobile_summary and channel == "all" and bool(live_rows)
                           and all(r["only_empty_markers"] for r in live_rows))
            if marker_only and scoped_keys:
                # A zero placeholder is evidence for its own point only. Confirm
                # every selected point and reject mixed/nonempty rows for the day.
                confirmed_count = await conn.fetchval("""
                    SELECT COUNT(*) FROM (
                        SELECT sr.restaurant_key FROM sales_records sr
                        WHERE sr.sale_date >= $1 AND sr.sale_date < $2 AND sr.restaurant_key = ANY($3)
                        GROUP BY sr.restaurant_key
                        HAVING BOOL_AND(COALESCE(sr.extra_data::jsonb->>'iiko_confirmed_empty' = 'true', FALSE)
                                        AND sr.total_amount=0)
                    ) confirmations
                """, *summary_params)
                confirmed_empty = confirmed_count == len(scoped_keys)
            loaded = max((r["loaded_at"] for r in live_rows if r["loaded_at"]), default=None)
            if home_preview:
                live = {"date": str(date_to),
                        "turnover": (float(sum(r["turnover"] for r in live_rows))
                                     if live_rows and (not marker_only or confirmed_empty) else None),
                        "loaded_at": loaded.astimezone(ZoneInfo("Europe/Moscow")).strftime("%H:%M") if loaded else None}
                if confirmed_empty:
                    live["confirmed_empty"] = True
                return await _portal_home_sales_totals(
                    conn, date_to, scoped_keys, cutoff, live, marker_only, confirmed_empty)
            live_channels = {}
            for r in live_rows:
                category = order_mapping.get(r["method"] or "", "Не распределено")
                if category not in _SALES_ORDER_TYPES:
                    category = "Не распределено"
                item = live_channels.setdefault(category, {"sales": Decimal(0), "has_activity": False})
                item["sales"] += r["turnover"]
                item["has_activity"] = item["has_activity"] or r["has_activity"]
            # Import/repair writers replace rows rather than modifying them in place.
            # Do not let a change confined to the open hour invalidate the chart.
            # Mix in the cutoff and channel configuration because both affect the
            # closed-hour view independently of any newly written sales rows.
            closed_revision = hashlib.sha256(json.dumps([
                date_to.isoformat(), cutoff, order_mapping, sorted(scoped_keys or []),
                sorted((r["method"] or "", r["closed_count"], r["closed_latest_id"])
                       for r in live_rows if r["closed_count"]),
            ] + (["confirmed-empty"] if confirmed_empty else []), sort_keys=True).encode()).hexdigest()
            live_today = {"date": date_to.isoformat(), "closed_revision": closed_revision,
                          "turnover": (float(sum(r["turnover"] for r in live_rows))
                                       if live_rows and (not marker_only or confirmed_empty) else None),
                          "loaded_at": loaded.astimezone(ZoneInfo("Europe/Moscow")).strftime("%H:%M") if loaded else None,
                          "channels": [{"type": category, "sales": float(item["sales"]),
                                        "has_activity": item["has_activity"]}
                                       for category, item in sorted(live_channels.items())
                                       if item["has_activity"]]}
            if confirmed_empty:
                live_today["confirmed_empty"] = True
            if live_turnover == "only" and mobile_summary:
                return web.json_response({"live_today": live_today}, headers={"Cache-Control": "no-store"})
            if live_turnover == "only":
                return web.json_response({"success": True, "data": {"live_today": live_today}},
                                         headers={"Cache-Control": "no-store"})
        # iiko revenue buckets carry NULL quantities while file imports carry quantities.
        row = await conn.fetchrow(
            f"SELECT COALESCE(SUM(sr.total_amount), 0) AS s, COALESCE(SUM(sr.cost_amount), 0) AS c, "
            f"COALESCE(SUM(sr.profit_amount), 0) AS p, COALESCE(SUM(sr.quantity), 0) AS i, COUNT(*) AS row_count, "
            f"COALESCE(BOOL_OR(sr.quantity IS NULL), FALSE) AS has_iiko_revenue "
            f"FROM sales_records sr {w}", *params)
        ts, tc, tp, ti = float(row["s"]), float(row["c"]), float(row["p"]), int(row["i"])
        overview = {
            "total_sales": ts, "total_cost": tc, "total_profit": tp,
            "avg_margin": round(tp * 100 / ts, 2) if ts else 0,
            "total_items_sold": ti, "period_days": days,
            "has_data": bool(row["row_count"]), "has_iiko_revenue": row["has_iiko_revenue"],
            "cutoff_hour": cutoff, "channel": channel,
        }
        if live_today is not None:
            overview["live_today"] = live_today
        # Hour-level iiko contributions belong to total sales only; never attribute
        # them to the payment row used to store them or a Hall/Delivery selection.
        payment_checks = PAYMENT_CHECKS if mobile_summary else """CASE WHEN sr.extra_data::jsonb ? 'check_count'
              THEN (sr.extra_data::jsonb->>'check_count')::numeric
              WHEN sr.extra_data::jsonb ? 'source_restaurant' THEN sr.quantity END"""
        payment_discounts = "(sr.extra_data::jsonb->>'reported_discount')::numeric"
        checks_value, discounts_value = payment_checks, payment_discounts
        if channel == "all":
            checks_value = ALL_CHECKS if mobile_summary else (
                f"COALESCE({payment_checks}, (sr.extra_data::jsonb->>'iiko_hour_checks_contribution')::numeric)"
            )
            discounts_value = f"COALESCE({payment_discounts}, (sr.extra_data::jsonb->>'iiko_hour_discount_contribution')::numeric)"

        daily_trend = await conn.fetch(
            f"SELECT sr.sale_date, SUM(sr.total_amount) s, SUM(sr.cost_amount) c, "
            f"SUM(sr.profit_amount) p, SUM(sr.quantity) q "
            f"FROM sales_records sr {w} GROUP BY sr.sale_date ORDER BY sr.sale_date", *params)

        # Restrict both the LEFT JOIN and restaurant rows to the same scope.
        rest_filter = "WHERE r.key = ANY($3)" if scoped_keys is not None else ""
        join_filter = "AND sr.restaurant_key = ANY($3)" if scoped_keys is not None else ""
        if cutoff is not None:
            join_filter += " AND " + _sales_completed_hour_condition(cutoff)
        if channel_condition is not None:
            join_filter += " AND " + channel_condition
        stored_dates_sql = "COUNT(DISTINCT sr.sale_date)" if historical_coverage else "0"
        by_rest = await conn.fetch(f"""
            SELECT r.name, r.key, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id,
                   CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name, SUM(sr.total_amount) total,
                   SUM(sr.profit_amount) profit, {stored_dates_sql} AS stored_days
            FROM restaurants r LEFT JOIN users u ON u.user_id = r.territory_manager_id LEFT JOIN sales_records sr
              ON sr.restaurant_key = r.key AND sr.sale_date >= $1 AND sr.sale_date < $2 {join_filter}
            {rest_filter}
            GROUP BY r.key, r.name, r.territory_manager_id, u.position, u.full_name ORDER BY total DESC NULLS LAST, r.name""", *params)

        history_coverage = None
        if historical_coverage:
            history_coverage = {
                "requested_days": days, "selected_points": len(by_rest),
                "points_with_data": sum(r["stored_days"] > 0 for r in by_rest),
                "stored_point_days": sum(r["stored_days"] for r in by_rest),
                "requested_point_days": days * len(by_rest),
            }
            overview["history_coverage"] = history_coverage

        if portal_user is not None:
            mobile = {}
            if mobile_summary:
                # Match the completed-hour comparison used by the desktop reader.
                prev_end = date_from - timedelta(days=6) if days == 1 else date_from
                prev_start = prev_end - timedelta(days=days)
                prev_where, _ = _where(conditions, [prev_start, prev_end, *params[2:]])
                async def summary_groups(where_sql, query_args):
                    return await conn.fetch(f"""
                        SELECT sr.payment_method AS payment_method, sr.sale_date AS day,
                               CASE WHEN (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                                    THEN (sr.extra_data::jsonb->>'opening_hour')::int END AS hour,
                               SUM(sr.total_amount) AS sales,
                               COUNT(*) AS row_count, COUNT({checks_value}) AS check_rows,
                               SUM({checks_value}) AS checks,
                               COUNT({discounts_value}) AS discount_rows,
                               SUM({discounts_value}) AS discounts,
                               0 AS guest_rows, NULL AS guests, sr.restaurant_key,
                               COUNT({payment_checks}) AS payment_check_rows, SUM({payment_checks}) AS payment_checks
                        FROM sales_records sr {where_sql} GROUP BY 1, 2, 3, sr.restaurant_key
                    """, *query_args)
                current = await summary_groups(w, params)
                previous = await summary_groups(prev_where, [prev_start, prev_end, *params[2:]])
                prev_total = float(sum(group["sales"] for group in previous))
                current_metrics = _sales_period_metrics(current, ts)
                if confirmed_empty:
                    current_metrics.update(checks=0, discounts=0)
                elif mobile_summary and period == "1d" and channel == "all" and marker_only:
                    current_metrics.update(checks=None, discounts=None)
                    overview["has_data"] = False
                previous_metrics = _sales_period_metrics(previous, prev_total)
                def exposed(metrics, sales):
                    discounts = metrics["discounts"]
                    gross = sales + discounts if discounts is not None else None
                    share = discounts / gross if gross and gross > 0 else None
                    if metrics is current_metrics and confirmed_empty:
                        share = 0.0
                    return {"checks": metrics["checks"], "avg_check": metrics["avg_check"],
                            "discount_share": share}
                def buckets(groups):
                    amounts = {}
                    for group in groups:
                        label = group["hour"] if days == 1 else group["day"].isoformat()
                        if label is not None:
                            amounts[label] = amounts.get(label, 0) + float(group["sales"])
                    return amounts
                now_buckets, prev_buckets = buckets(current), buckets(previous)
                if days == 1:
                    keys = sorted(now_buckets.keys() | prev_buckets.keys())
                    timeline = [{"label": f"{h:02d}:00", "actual": now_buckets.get(h), "previous": prev_buckets.get(h)}
                                for h in keys]
                else:
                    timeline = [{"label": str(date_from + timedelta(days=i)),
                                 "previous_label": str(prev_start + timedelta(days=i)),
                                 "actual": now_buckets.get(str(date_from + timedelta(days=i))),
                                 "previous": prev_buckets.get(str(prev_start + timedelta(days=i)))}
                                for i in range(days)
                                if (str(date_from + timedelta(days=i)) in now_buckets or
                                    str(prev_start + timedelta(days=i)) in prev_buckets)]
                def breakdown(groups):
                    return _executive_restaurant_metrics(groups, order_mapping)

                def comparison_rows(now, before, *, discount_only=False):
                    def values(item, confirmed=False):
                        if confirmed:
                            return {"sales": 0.0, "checks": 0, "avg_check": None, "discount_share": 0.0}
                        if item is None:
                            return None
                        share = item["discounts"] / item["sales"] if item["sales"] > 0 and item["discounts"] is not None else None
                        if discount_only:
                            return {"discount_share": share}
                        keys = (*_SALES_CHANNEL_TYPES, "other")
                        metrics = {name: item[name] for name in ("sales", "checks", "avg_check", *keys,
                                                                 *(key + "_checks" for key in keys))}
                        if period == "1d":
                            gross = item["sales"] + item["discounts"] if item["discounts"] is not None else None
                            metrics["discount_share"] = item["discounts"] / gross if gross and gross > 0 else None
                        return metrics
                    return [{"key": row["key"], "name": row["name"],
                             "current": values(now.get(row["key"]), confirmed_empty and not discount_only)
                                        if overview["has_data"] or confirmed_empty or discount_only else None,
                             "previous": values(before.get(row["key"]))} for row in by_rest]

                now_rest, prev_rest = breakdown(current), breakdown(previous)
                def channel_totals(groups):
                    amounts, counts = {}, {}
                    for group in groups:
                        name = order_mapping.get(group["payment_method"] or "", "Не распределено")
                        if name not in _SALES_ORDER_TYPES:
                            name = "Не распределено"
                        amounts[name] = amounts.get(name, 0) + float(group["sales"])
                        # Hour totals used to complete coverage aren't attributable to a channel.
                        checks = group["payment_checks"]
                        prior = counts.get(name, 0)
                        if (prior is None or group["payment_check_rows"] != group["row_count"] or
                                checks is None or not Decimal(checks).is_finite() or checks < 0 or checks != int(checks)):
                            counts[name] = None
                        else:
                            counts[name] = prior + int(checks)
                    return amounts, counts
                totals, channel_checks_now = channel_totals(current)
                past_channels, channel_checks_before = channel_totals(previous)
                channel_coverage_now = _channel_receipt_coverage(current, order_mapping)
                # W|Sales compares the same completed days in each month, independently
                # of the other widgets' date filter. No current partial day is included.
                month_start = now_moscow.date().replace(day=1)
                last_month = month_start - timedelta(days=1)
                prior_month_start = last_month.replace(day=1)
                matched_days = min(now_moscow.day - 1, last_month.day)
                discount_month = None
                if matched_days and channel == "all":
                    today_end = month_start + timedelta(days=matched_days)
                    prior_end = prior_month_start + timedelta(days=matched_days)
                    async def monthly(first, after):
                        args = [first, after, *summary_params[2:]]
                        where, _ = _where([c for c in conditions if c != cutoff_condition], args)
                        return await summary_groups(where, args)
                    month_rows = await monthly(month_start, today_end)
                    prior_month_rows = await monthly(prior_month_start, prior_end)
                    month_rest, prior_month_rest = breakdown(month_rows), breakdown(prior_month_rows)
                    def covered(item):
                        return item is not None and item["sales"] >= 0 and item["discounts"] is not None
                    paired = [key for key, item in month_rest.items()
                              if covered(item) and covered(prior_month_rest.get(key))]
                    def paired_share(items):
                        sales = sum(items[key]["sales"] for key in paired)
                        return sum(items[key]["discounts"] for key in paired) / sales if sales > 0 else None
                    discount_month = {"start": str(month_start), "end": str(today_end - timedelta(days=1)),
                                      "previous_start": str(prior_month_start),
                                      "previous_end": str(prior_end - timedelta(days=1)),
                                      "current": paired_share(month_rest), "previous": paired_share(prior_month_rest),
                                      "matched": len(paired), "total": len(by_rest),
                                      "restaurants": comparison_rows(month_rest, prior_month_rest, discount_only=True)}
                mobile = {"metrics": exposed(current_metrics, ts),
                          "previous_metrics": exposed(previous_metrics, prev_total),
                          "previous_turnover": prev_total if previous else None,
                          "previous_date_from": str(prev_start),
                          "previous_date_to": str(prev_end - timedelta(days=1)),
                          "channels": [{"key": _SALES_CHANNEL_KEYS.get(name, "other"),
                                        "name": "Касса" if name == "Зал" else name,
                                        "turnover": totals.get(name), "previous": past_channels.get(name),
                                        "checks": channel_checks_now.get(name), "previous_checks": channel_checks_before.get(name),
                                        "checks_coverage": channel_coverage_now.get(name)}
                                       for name in _SALES_ORDER_TYPES
                                       if name in totals or name in past_channels],
                          "live_today": live_today, "timeline": timeline,
                          "comparisons": comparison_rows(now_rest, prev_rest), "discount_month": discount_month}
            return web.json_response({
                **mobile,
                "date_from": date_from.isoformat(), "date_to": date_to.isoformat(),
                "turnover": ts if not historical_coverage or overview["has_data"] else None,
                "has_data": overview["has_data"] or confirmed_empty, "cutoff_hour": cutoff,
                **({"history_coverage": history_coverage} if history_coverage is not None else {}),
                "restaurants": [{"key": row["key"], "name": row["name"],
                                 "turnover": (float(row["total"]) if row["total"] is not None else
                                              None if historical_coverage else 0)} for row in by_rest],
            })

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
                       SUM(sr.total_amount) sales,
                       CASE WHEN COUNT(COALESCE({checks_value}, sr.quantity)) = COUNT(*)
                            THEN SUM(COALESCE({checks_value}, sr.quantity)) END AS checks
                FROM sales_records sr {hour_where}
                GROUP BY 1 ORDER BY 1""", *params)

        # Previous equal-length period: turnover and Hall/Delivery comparison.
        previous_from = date_from - timedelta(days=days)
        previous_conditions = [
            "sr.sale_date >= $1",
            "sr.sale_date < $2",
        ]
        legacy_previous_from = date_from - timedelta(days=7) if days == 1 else previous_from
        previous_params = [legacy_previous_from, legacy_previous_from + timedelta(days=days)]
        if scoped_keys is not None:
            previous_conditions.append("sr.restaurant_key = ANY($3)")
            previous_params.append(scoped_keys)
        if cutoff is not None:
            previous_conditions.append(_sales_completed_hour_condition(cutoff))
        if channel_condition is not None:
            previous_conditions.append(channel_condition)
            previous_params.append(channel_methods)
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
        if channel_condition is not None:
            compare_filter += " AND " + method_filter(len(compare_args) + 1)
            compare_args.append(channel_methods)
        compare_rows = await conn.fetch(f"""
            SELECT sr.sale_date, (sr.extra_data::jsonb->>'opening_hour')::int AS opening_hour,
                   sr.payment_method AS method, SUM(sr.total_amount) AS sales
            FROM sales_records sr
            WHERE sr.sale_date IN ($1, $2)
              AND CASE WHEN (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                       THEN (sr.extra_data::jsonb->>'opening_hour')::int < $3
                       ELSE FALSE END
              {compare_filter}
            GROUP BY 1, 2, 3 ORDER BY 1, 2
        """, *compare_args)
        comparison_days_present = compare_rows
        # Time-series for the leading chart. Both windows use the same restaurant scope.
        # Today compares with the same weekday last week; longer periods compare
        # with the immediately preceding period of equal length.
        chart_previous_from = date_from - timedelta(days=7) if days == 1 else previous_from
        chart_previous_to = chart_previous_from + timedelta(days=days)
        chart_previous_params = [chart_previous_from, chart_previous_to]
        if scoped_keys is not None:
            chart_previous_params.append(scoped_keys)
        if channel_condition is not None:
            chart_previous_params.append(channel_methods)
        chart_previous_where, _ = _where(previous_conditions, chart_previous_params)
        chart_current = await conn.fetch(
            f"""SELECT sr.sale_date AS day, sr.payment_method AS method,
                       CASE WHEN sr.extra_data IS NOT NULL
                             AND (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (sr.extra_data::jsonb->>'opening_hour')::int
                            ELSE NULL END AS hour,
                       SUM(sr.total_amount) AS sales, COUNT(*) AS row_count,
                       COUNT({checks_value}) AS check_rows,
                       SUM({checks_value}) AS checks,
                       COUNT(sr.extra_data::jsonb->>'guest_count') AS guest_rows,
                       SUM((sr.extra_data::jsonb->>'guest_count')::numeric) AS guests,
                       COUNT({discounts_value}) AS discount_rows,
                       SUM({discounts_value}) AS discounts
                FROM sales_records sr {w}
                GROUP BY 1, 2, 3""", *params)
        chart_previous = await conn.fetch(
            f"""SELECT sr.sale_date AS day, sr.payment_method AS method,
                       CASE WHEN sr.extra_data IS NOT NULL
                             AND (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (sr.extra_data::jsonb->>'opening_hour')::int
                            ELSE NULL END AS hour,
                       SUM(sr.total_amount) AS sales, COUNT(*) AS row_count,
                       COUNT({checks_value}) AS check_rows,
                       SUM({checks_value}) AS checks,
                       COUNT(sr.extra_data::jsonb->>'guest_count') AS guest_rows,
                       SUM((sr.extra_data::jsonb->>'guest_count')::numeric) AS guests,
                       COUNT({discounts_value}) AS discount_rows,
                       SUM({discounts_value}) AS discounts
                FROM sales_records sr {chart_previous_where}
                GROUP BY 1, 2, 3""", *chart_previous_params)
        overview.update(_sales_period_metrics(chart_current, ts))
        prior_sales = sum(float(item["sales"] or 0) for item in chart_previous)
        prior_delivery = sum(float(item["sales"] or 0) for item in chart_previous
                             if order_mapping.get(item["method"] or "") == "Доставка")
        prior_hall = sum(float(item["sales"] or 0) for item in chart_previous
                         if order_mapping.get(item["method"] or "") == "Зал")
        overview["previous_metrics"] = {
            **_sales_period_metrics(chart_previous, prior_sales),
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
                       COUNT({checks_value}) AS check_rows,
                       SUM({checks_value}) AS checks,
                       COUNT({discounts_value}) AS discount_rows,
                       SUM({discounts_value}) AS discounts,
                       COUNT({payment_checks}) AS payment_check_rows, SUM({payment_checks}) AS payment_checks,
                       BOOL_OR(sr.total_amount <> 0 OR COALESCE({payment_checks}, 0) > 0) AS payment_activity
                FROM sales_records sr {where} GROUP BY 1, 2
            """, *args)
            return _executive_restaurant_metrics(rows, order_mapping)

        executive_current = await executive_metrics(w, params)
        executive_previous = await executive_metrics(chart_previous_where, chart_previous_params)
        executive_restaurants = [
            {"key": r["key"], "name": r["name"],
             "territory_manager_id": str(r["territory_manager_id"]) if r["territory_manager_id"] is not None else None,
             "territory_manager_name": r["territory_manager_name"],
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
                point = points.setdefault(idx, {"total": 0.0, "hall": 0.0, "delivery": 0.0, "app": 0.0, "kiosk": 0.0})
                amount = float(item["sales"] or 0)
                point["total"] += amount
                for field, coverage in (("checks", "check_rows"), ("discounts", "discount_rows")):
                    if field not in point:
                        point[field] = 0.0
                    if item[field] is None or item[coverage] != item["row_count"]:
                        point[field] = None
                    elif point[field] is not None:
                        point[field] += float(item[field])
                if category == "Зал":
                    point["hall"] += amount
                elif category == "Доставка":
                    point["delivery"] += amount
                elif category == "Приложение":
                    point["app"] += amount
                elif category == "Киоск":
                    point["kiosk"] += amount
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
                    **chart_current_points.get(i, {"total": 0.0, "hall": 0.0, "delivery": 0.0, "app": 0.0, "kiosk": 0.0}),
                    "has_data": i in chart_current_points,
                    "previous_has_data": i in chart_previous_points,
                    "previous": chart_previous_points.get(i, {"total": 0.0, "hall": 0.0, "delivery": 0.0, "app": 0.0, "kiosk": 0.0}),
                }
                for i in range(chart_length)
            ],
        }
        order_rows = await conn.fetch(
            f"""SELECT sr.payment_method method, SUM(sr.total_amount) sales,
                       CASE WHEN COUNT(sr.quantity) = COUNT(*) THEN SUM(sr.quantity) END AS checks,
                       BOOL_OR(sr.total_amount <> 0 OR COALESCE({payment_checks}, 0) > 0) AS has_activity
                FROM sales_records sr {w}
                GROUP BY sr.payment_method""", *params)
        restaurant_channels = {}
        for item in restaurant_channel_rows:
            key = item["restaurant_key"]
            category = order_mapping.get(item["payment_method"] or "", "Не распределено")
            if category not in _SALES_ORDER_TYPES:
                category = "Не распределено"
            channel_totals = restaurant_channels.setdefault(key, dict.fromkeys(_SALES_ORDER_TYPES, 0.0))
            channel_totals[category] += float(item["sales"] or 0)

        order_types = {name: {"type": name, "sales": 0.0, "checks": 0, "has_activity": False}
                       for name in _SALES_ORDER_TYPES}
        for item in order_rows:
            method = item["method"] or ""
            category = order_mapping.get(method, "Не распределено")
            if category not in order_types:
                category = "Не распределено"
            metrics = order_types[category]
            metrics["sales"] += float(item["sales"] or 0)
            metrics["has_activity"] = metrics["has_activity"] or bool(item["has_activity"])
            if item["checks"] is None:
                metrics["checks"] = None
            elif metrics["checks"] is not None:
                metrics["checks"] += int(item["checks"])

        day_comparison = {
            "date": str(comparison_day), "previous_date": str(last_week_day),
            "cutoff_hour": cutoff_hour,
            "has_current": comparison_day in {r["sale_date"] for r in comparison_days_present},
            "has_previous": last_week_day in {r["sale_date"] for r in comparison_days_present},
            "current": dict.fromkeys(_SALES_ORDER_TYPES, 0.0),
            "previous": dict.fromkeys(_SALES_ORDER_TYPES, 0.0),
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
            hourly_types.setdefault(hour, {"hour": hour, **dict.fromkeys(_SALES_ORDER_TYPES, 0.0)})
            hourly_types[hour][category] += float(item["sales"] or 0)

        by_payment = await conn.fetch(
            f"SELECT COALESCE(sr.payment_method,'Не указан') method, "
            f"SUM(sr.total_amount) total, CASE WHEN COUNT(sr.quantity) = COUNT(*) THEN COUNT(*) END AS c "
            f"FROM sales_records sr {w} AND {_SALES_ACTUAL_RECORD} GROUP BY sr.payment_method ORDER BY total DESC", *params)

        # An import may contain rows for multiple restaurants even when its
        # history record is attached to a single restaurant. Match deletion scope.
        import_filter = "WHERE si.restaurant_key = ANY($1)" if scoped_keys is not None else ""
        deletion_scope = (
            "NOT EXISTS (SELECT 1 FROM sales_records sr WHERE sr.import_id = si.id "
            "AND NOT (sr.restaurant_key = ANY($2::text[])))"
            if allowed is not None else "TRUE"
        )
        imports = await conn.fetch(f"""
            SELECT si.id, si.restaurant_key, si.upload_date, si.rows_count, si.status,
                   CASE WHEN g.private_identity THEN 'Отчёт' ELSE si.filename END AS filename,
                   CASE WHEN g.private_identity THEN NULL ELSE si.error_message END AS error_message,
                   CASE WHEN g.private_identity THEN NULL ELSE u.full_name END AS uploader_name,
                   {deletion_scope} AS can_delete
            FROM sales_imports si
            LEFT JOIN users u ON u.user_id = si.uploaded_by
            CROSS JOIN LATERAL (
                SELECT EXISTS (SELECT 1 FROM control_guest_identity_history h WHERE h.user_id=si.uploaded_by)
                    OR lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' AS private_identity
            ) g
            {import_filter} ORDER BY si.upload_date DESC LIMIT 20""",
            *([scoped_keys, allowed] if scoped_keys is not None and allowed is not None else ([scoped_keys] if scoped_keys is not None else [])))

        summary_filter = "AND restaurant_key = ANY($3)" if scoped_keys is not None else ""
        summaries = await conn.fetch(
            f"SELECT * FROM sales_daily_summary WHERE summary_date >= $1 AND summary_date < $2 {summary_filter} "
            f"ORDER BY summary_date DESC LIMIT 30", *summary_params) if channel == "all" else []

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
                            "checks": int(r["checks"]) if r["checks"] is not None else None} for r in hourly],
        "restaurant_channels": restaurant_channels,
        "executive_restaurants": executive_restaurants,
        "turnover_chart": chart_series,
        "by_restaurant": [{"key": r["key"], "name": r["name"],
                           "total_sales": float(r["total"]) if r["total"] is not None else None,
                           "profit": float(r["profit"]) if r["profit"] is not None else None} for r in by_rest],
        "by_payment": [{"method": r["method"], "total_sales": float(r["total"] or 0),
                        "count": r["c"]} for r in by_payment],
        "imports": [{"id": i["id"], "filename": i["filename"], "restaurant_key": i["restaurant_key"],
                     "upload_date": str(i["upload_date"]), "rows_count": int(i["rows_count"] or 0),
                     "status": i["status"], "can_delete": i["can_delete"], "error_message": i["error_message"],
                     "uploader_name": i["uploader_name"]} for i in imports],
        "daily_summaries": [{"date": str(s["summary_date"]), "total_sales": float(s["total_sales"] or 0),
                             "total_cost": float(s["total_cost"] or 0), "total_profit": float(s["total_profit"] or 0),
                             "avg_margin": float(s["avg_margin"] or 0), "items_sold": int(s["total_items_sold"] or 0),
                             "transactions": s["total_transactions"],
                             "avg_check": float(s["avg_check"]) if s["avg_check"] is not None else None,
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
    allowed = await _sales_restaurant_scope(request, active_only=True)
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
    allowed = await _sales_restaurant_scope(request, active_only=dt is None or df is None, period=(df, dt) if df and dt else None)

    cond, params, idx = [_SALES_ACTUAL_RECORD], [], 1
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
            f"SELECT sr.id, sr.restaurant_key, sr.sale_date, sr.category, sr.subcategory, "
            f"sr.product_name, sr.sku, sr.quantity, sr.unit_price, sr.total_amount, "
            f"sr.cost_amount, sr.profit_amount, sr.profit_margin, sr.payment_method, "
            f"sr.shift_number, sr.discount_amount, {_SALES_EMPLOYEE_NAME}, "
            f"r.name restaurant_name FROM sales_records sr "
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
            "product_name": r["product_name"], "sku": r["sku"], "quantity": r["quantity"],
            "unit_price": float(r["unit_price"] or 0), "total_amount": float(r["total_amount"] or 0),
            "cost_amount": float(r["cost_amount"] or 0), "profit_amount": float(r["profit_amount"] or 0),
            "profit_margin": float(r["profit_margin"] or 0), "payment_method": r["payment_method"],
            "shift_number": int(r["shift_number"] or 0), "employee_name": r["employee_name"],
            "discount_amount": float(r["discount_amount"]) if r["discount_amount"] is not None else None}


@routes.post("/api/sales/restaurants")
@sales_required
async def sales_restaurants(request: web.Request) -> web.Response:
    body = await request.json()
    start = end = None
    if not isinstance(body, dict):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
    directory_only = body.get("directory_only") is True
    if "date_from" in body or "date_to" in body:
        try:
            start, end = date.fromisoformat(body["date_from"]), date.fromisoformat(body["date_to"])
            if not 0 <= (end-start).days <= 366:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            return web.json_response({"error": "Некорректный период"}, status=400)
    pool = db.get_pool(request.app)
    async with pool.acquire() as conn:
        allowed = await _sales_restaurant_scope(request, conn, active_only=start is None,
                                               period=(start, end) if start is not None else None)
        # Period filters need only the directory. Avoid three correlated,
        # all-history sales scans per restaurant unless requested by a legacy caller.
        directory_fields = """
            r.key, r.name, r.address,
            CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL
                 ELSE r.territory_manager_id END AS territory_manager_id,
            CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL
                 ELSE u.full_name END AS territory_manager_name
        """
        metrics_fields = """
            , (SELECT COUNT(*) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_records
            , (SELECT COALESCE(SUM(total_amount),0) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_sales
            , (SELECT MAX(sale_date) FROM sales_records sr WHERE sr.restaurant_key = r.key) last_sale_date
        """ if not directory_only else ""
        restriction = "WHERE r.key = ANY($1::text[])" if allowed is not None else ""
        rows = await conn.fetch(f"""
            SELECT {directory_fields} {metrics_fields}
            FROM restaurants r LEFT JOIN users u ON u.user_id = r.territory_manager_id
            {restriction} ORDER BY r.sort NULLS FIRST, r.name
        """, *([allowed] if allowed is not None else []))
    data = []
    for row in rows:
        item = {
            "key": row["key"], "name": row["name"], "address": row["address"],
            "territory_manager_id": str(row["territory_manager_id"]) if row["territory_manager_id"] is not None else None,
            "territory_manager_name": row["territory_manager_name"],
        }
        if not directory_only:
            item.update(
                total_records=int(row["total_records"] or 0),
                total_sales=float(row["total_sales"] or 0),
                last_sale_date=str(row["last_sale_date"]) if row["last_sale_date"] else None,
            )
        data.append(item)
    return web.json_response({"success": True, "data": data})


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
    allowed = await _sales_restaurant_scope(request, active_only=dt is None or df is None, period=(df, dt) if df and dt else None)

    cond, params, idx = [_SALES_ACTUAL_RECORD], [], 1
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
            f"sr.profit_amount, sr.payment_method, {_SALES_EMPLOYEE_NAME} "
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
            # Imported text must remain literal, never an executable XLSX formula.
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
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
