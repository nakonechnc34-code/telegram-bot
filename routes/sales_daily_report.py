"""Настройки адресатов и безопасный предпросмотр письма Sales."""

import json
import re
from datetime import datetime, timedelta

from utils import sales_daily_email

from aiohttp import web
from asyncpg.exceptions import UndefinedTableError

import db

MAX_RECIPIENTS = 20
MAX_BODY_BYTES = 8192
NO_STORE = {"Cache-Control": "no-store"}
_LOCAL = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*\Z")
_DOMAIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")


def _error(error, status):
    return web.json_response({"error": error}, status=status, headers=NO_STORE)


def _parse_recipients(values):
    if not isinstance(values, list) or len(values) > MAX_RECIPIENTS:
        raise ValueError(f"Укажи список: не больше {MAX_RECIPIENTS} адресов")
    recipients = []
    seen = set()
    for index, value in enumerate(values, 1):
        if isinstance(value, str) and value.isascii() and all(32 <= ord(ch) < 127 for ch in value):
            value = value.strip()
            local, sep, domain = value.partition("@")
            labels = domain.split(".")
            if (sep and len(value) <= 254 and len(local) <= 64 and _LOCAL.fullmatch(local)
                    and len(labels) >= 2 and all(_DOMAIN.fullmatch(label) for label in labels)
                    and not labels[-1].isdigit()):
                normalized = f"{local}@{domain.lower()}"
                if normalized not in seen:
                    seen.add(normalized)
                    recipients.append(normalized)
                continue
        raise ValueError(f"Проверь адрес №{index}: нужен адрес вида name@example.ru")
    return recipients


async def settings(request: web.Request) -> web.Response:
    if not request["admin"].get("is_super_admin"):
        return _error("Настройка доступна только супер-администратору", 403)
    recipients = None
    if request.method == "PUT":
        if request.content_type != "application/json":
            return _error("Ожидается запрос в формате JSON", 415)
        content_length = request.content_length
        if content_length is not None and content_length > MAX_BODY_BYTES:
            return _error("Список адресов слишком большой", 413)
        raw = bytearray()
        async for chunk in request.content.iter_chunked(4096):
            if len(raw) + len(chunk) > MAX_BODY_BYTES:
                return _error("Список адресов слишком большой", 413)
            raw.extend(chunk)
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            return _error("Некорректный запрос", 400)
        if not isinstance(body, dict) or set(body) != {"recipients"}:
            return _error("Укажи только список адресатов", 400)
        try:
            recipients = _parse_recipients(body["recipients"])
        except ValueError as exc:
            return _error(str(exc), 400)

    pool = db.get_pool(request.app)
    try:
        async with pool.acquire() as conn:
            if recipients is None:
                recipients = await conn.fetchval(
                    "SELECT recipients FROM sales_daily_report_settings WHERE id = 1"
                ) or []
            else:
                await conn.execute("""
                    INSERT INTO sales_daily_report_settings (id, recipients) VALUES (1, $1)
                    ON CONFLICT (id) DO UPDATE SET recipients = EXCLUDED.recipients, updated_at = NOW()
                    WHERE sales_daily_report_settings.recipients IS DISTINCT FROM EXCLUDED.recipients
                """, recipients)
    except UndefinedTableError:
        return _error("Хранилище адресатов пока недоступно", 503)
    return web.json_response({
        "ok": True,
        "recipients": recipients,
        "delivery_enabled": sales_daily_email.smtp_enabled() and bool(recipients),
        "schedule": sales_daily_email.SCHEDULE,
        "timezone": "Europe/Moscow",
    }, headers=NO_STORE)


async def preview(request: web.Request) -> web.Response:
    if not request["admin"].get("is_super_admin"):
        return _error("Настройка доступна только супер-администратору", 403)
    day = datetime.now(sales_daily_email.CLOCK).date() - timedelta(days=1)
    try:
        async with db.get_pool(request.app).acquire() as conn:
            async with conn.transaction(isolation="repeatable_read", readonly=True):
                rows = await sales_daily_email.load_rows(conn, day)
    except UndefinedTableError:
        return _error("Отчёт пока недоступен", 503)
    return web.Response(
        text=sales_daily_email.render(day, rows, preview=True)[2],
        content_type="text/html",
        headers={**NO_STORE, "Content-Security-Policy":
                 "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"},
    )
