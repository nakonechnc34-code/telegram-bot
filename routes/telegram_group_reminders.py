"""Telegram Mini App: no group-chat commands and no shared Sales session."""
import hashlib
import hmac
import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qsl
from uuid import UUID, uuid4

from aiohttp import web

import db
from utils import telegram_group_reminders as reminders

routes = web.RouteTableDef()
ROOT = Path(__file__).resolve().parents[1] / "frontend"
PREFIX = "/telegram/reminders"


def authenticate(raw, token, now):
    if type(raw) is not str or not 1 <= len(raw) <= 8192:
        raise ValueError
    items = parse_qsl(raw, keep_blank_values=True, strict_parsing=True, max_num_fields=24)
    fields = dict(items)
    if len(fields) != len(items) or any(not re.fullmatch(r"[a-z_]+", key) or any(
            c in value for c in "\r\n") for key, value in items):
        raise ValueError
    digest = fields.pop("hash", "")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError
    check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = hmac.digest(b"WebAppData", token.encode(), hashlib.sha256)
    if not hmac.compare_digest(digest, hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()):
        raise ValueError
    issued = fields.get("auth_date", "")
    if not re.fullmatch(r"[0-9]{1,14}", issued) or not -30 <= now - int(issued) <= 1800:
        raise ValueError
    if fields.get("chat_type", "private") not in {"private", "sender"} or "receiver" in fields:
        raise ValueError
    user = json.loads(fields.get("user", "null"))
    if type(user) is not dict or type(user.get("id")) is not int or user.get("is_bot") is True:
        raise ValueError
    return reminders.telegram_id(user["id"])


def reply(data, status=200):
    return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})


@routes.get(PREFIX)
async def landing(_request):
    if not reminders.config():
        raise web.HTTPNotFound()
    return web.FileResponse(ROOT / "telegram-reminders.html",
                            headers={"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"})


@routes.get(PREFIX + "/app.js")
async def javascript(_request):
    if not reminders.config():
        raise web.HTTPNotFound()
    return web.FileResponse(ROOT / "telegram-reminders.js", headers={"Content-Type": "text/javascript; charset=utf-8"})


async def limited_json(request):
    if request.content_type != "application/json":
        raise ValueError
    raw = bytearray()
    async for chunk in request.content.iter_chunked(1024):
        raw.extend(chunk)
        if len(raw) > 16000:
            raise ValueError
    body = json.loads(raw)
    if type(body) is not dict:
        raise ValueError
    return body


@routes.get("/api/telegram/reminders")
@routes.post("/api/telegram/reminders")
async def settings(request):
    config = reminders.config()
    if not config:
        raise web.HTTPNotFound()
    owner, territory, token = config
    header = request.headers.get("Authorization", "")
    try:
        if not header.startswith("tma "):
            raise ValueError
        actor = authenticate(header[4:], token, int(time.time()))
    except (ValueError, TypeError, RecursionError):
        return reply({"error": "Открой напоминания в личке с ботом."}, 403)
    try:
        submitted = await limited_json(request) if request.method == "POST" else None
    except (ValueError, RecursionError):
        return reply({"error": "Проверь данные напоминания."}, 400)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            # Serialize owner edits and permission checks, including revoke versus save.
            await conn.execute("SELECT pg_advisory_xact_lock($1::bigint)", -owner)
            if actor != owner and not await conn.fetchval("""
                SELECT 1 FROM telegram_reminder_editors WHERE owner_id=$1 AND telegram_id=$2
            """, owner, actor):
                return reply({"error": "Нет доступа к напоминаниям."}, 403)
            group = await reminders.target_chat(conn, territory)
            if request.method == "GET":
                rows = await conn.fetch("""
                    SELECT id,title,body,weekdays,at_time,topic_id,topic_link,enabled_at IS NOT NULL AS enabled
                    FROM telegram_group_reminders WHERE owner_id=$1 ORDER BY title,id
                """, owner)
                editors = await conn.fetch("""
                    SELECT telegram_id FROM telegram_reminder_editors WHERE owner_id=$1 ORDER BY telegram_id
                """, owner) if actor == owner else []
                return reply({
                    "owner": actor == owner, "connected": group is not None,
                    "editors": [str(row["telegram_id"]) for row in editors],
                    "rules": [{**dict(row), "id": str(row["id"])} for row in rows],
                })
            try:
                data = submitted
                action = data.get("action")
                if action in ("grant", "revoke") and set(data) == {"action", "telegram_id"}:
                    if actor != owner:
                        return reply({"error": "Доступом управляет только владелец."}, 403)
                    editor = reminders.telegram_id(data["telegram_id"])
                    if editor == owner:
                        raise ValueError
                    if action == "grant":
                        if await conn.fetchval("SELECT count(*) FROM telegram_reminder_editors WHERE owner_id=$1",
                                               owner) >= reminders.MAX_EDITORS:
                            return reply({"error": "Достигнут лимит редакторов."}, 409)
                        await conn.execute("""
                            INSERT INTO telegram_reminder_editors(owner_id,telegram_id) VALUES($1,$2)
                            ON CONFLICT DO NOTHING
                        """, owner, editor)
                    else:
                        await conn.execute("DELETE FROM telegram_reminder_editors WHERE owner_id=$1 AND telegram_id=$2",
                                           owner, editor)
                    return reply({"success": True})
                if action == "save" and set(data) == {"action", "id", "rule"}:
                    if group is None:
                        return reply({"error": "Сначала проверь тему рабочей группы в Sales."}, 409)
                    title, body, days, at_time, topic = reminders.parse_rule(data["rule"], group)
                    if data["id"] is None:
                        if await conn.fetchval("SELECT count(*) FROM telegram_group_reminders WHERE owner_id=$1",
                                               owner) >= reminders.MAX_RULES:
                            return reply({"error": "Достигнут лимит напоминаний."}, 409)
                        rule_id = uuid4()
                        await conn.execute("""
                            INSERT INTO telegram_group_reminders
                                (id,owner_id,chat_id,topic_id,title,body,weekdays,at_time,created_by,changed_by,topic_link)
                            VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$9,$10)
                        """, rule_id, owner, group, topic, title, body, days, at_time, actor,
                            data["rule"]["topic"].strip())
                    else:
                        rule_id = UUID(data["id"])
                        updated = await conn.fetchval("""
                            UPDATE telegram_group_reminders SET chat_id=$3,topic_id=$4,title=$5,body=$6,
                              weekdays=$7,at_time=$8,changed_by=$9,changed_at=clock_timestamp(),enabled_at=NULL,topic_link=$10
                            WHERE id=$1 AND owner_id=$2 RETURNING TRUE
                        """, rule_id, owner, group, topic, title, body, days, at_time, actor,
                            data["rule"]["topic"].strip())
                        if not updated:
                            return reply({"error": "Напоминание не найдено."}, 404)
                    return reply({"success": True, "id": str(rule_id)})
                if action in ("enable", "disable") and set(data) == {"action", "id"}:
                    rule_id = UUID(data["id"])
                    updated = await conn.fetchval("""
                        UPDATE telegram_group_reminders SET
                          enabled_at=CASE WHEN $3 THEN COALESCE(enabled_at,clock_timestamp()) ELSE NULL END,
                          changed_by=$4,changed_at=clock_timestamp()
                        WHERE id=$1 AND owner_id=$2 AND (NOT $3 OR chat_id=$5) RETURNING TRUE
                    """, rule_id, owner, action == "enable", actor, group)
                    if not updated:
                        return reply({"error": "Напоминание не найдено или группа изменилась."}, 409)
                    return reply({"success": True})
                raise ValueError
            except (TypeError, ValueError, AttributeError, RecursionError):
                return reply({"error": "Проверь время, дни, текст и ссылку на сообщение в теме рабочей группы."}, 400)
