"""Superadmin-only schedule settings; a successful group test precedes activation."""
import asyncio
import json
import re
from uuid import UUID, uuid4

from aiohttp import web
from asyncpg.exceptions import UniqueViolationError

import db
from scripts.sales_telegram_demo import DemoError
from utils import sales_telegram_schedule as dispatch


def reply(data, status=200):
    return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})


async def settings(request):
    user = request["user"]
    if user.get("is_super_admin") is not True:
        return reply({"error": "Расписание доступно только суперадминистратору."}, 403)
    pool = db.get_pool(request.app)
    if request.method == "GET":
        async with pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT t.user_id, t.full_name, s.topic_link, s.chat_title, s.topic_id, s.slots,
                    s.enabled, s.test_state, s.revision FROM (""" + dispatch.TERRITORIES + """) t
                LEFT JOIN sales_telegram_schedules s ON s.territory_id=t.user_id
                ORDER BY t.full_name,t.user_id
            """)
        return reply({"territories": [{
            **dict(row), "user_id": str(row["user_id"]),
            "revision": str(row["revision"]) if row["revision"] else None,
        } for row in rows]})
    if request.content_type != "application/json":
        return reply({"error": "Ожидается JSON."}, 415)
    raw = bytearray()
    async for part in request.content.iter_chunked(512):
        if len(raw) + len(part) > 2048:
            return reply({"error": "Запрос слишком большой."}, 413)
        raw.extend(part)
    try:
        data = json.loads(raw)
        action = data["action"]
        raw_id = data["territory_id"]
        if not isinstance(raw_id, str) or not re.fullmatch(r"[1-9][0-9]{0,17}", raw_id):
            raise ValueError
        territory_id = int(raw_id)
        keys = {"action", "territory_id", "revision"}
        if action == "save":
            if set(data) != keys | {"link", "slots"}:
                raise ValueError
            target, topic = dispatch.parse_link(data["link"])
            slots = dispatch.parse_slots(data["slots"])
        elif action not in ("test", "enable", "disable") or set(data) != keys:
            raise ValueError
        previous = UUID(data["revision"]) if data["revision"] is not None else None
        if previous is None and action != "save":
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return reply({"error": "Проверь территорию, время и ссылку на сообщение внутри отдельной темы Telegram."}, 400)
    try:
        async with pool.acquire() as conn:
            valid = await conn.fetchval("SELECT EXISTS(SELECT 1 FROM (" + dispatch.TERRITORIES +
                                        ") t WHERE user_id=$1)", territory_id)
        if not valid:
            return reply({"error": "Территория больше недоступна."}, 409)
        if action == "save":
            group = await asyncio.to_thread(dispatch.verify_group, dispatch.api(), target)
            revision = uuid4()
            async with pool.acquire() as conn:
                args = (territory_id, group["id"], topic, str(group.get("title") or "")[:255],
                        data["link"].strip(), slots, revision, user["user_id"])
                if previous is None:
                    changed = await conn.fetchval("""
                        INSERT INTO sales_telegram_schedules
                        (territory_id, chat_id, topic_id, chat_title, topic_link, slots, revision, changed_by)
                        VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT (territory_id) DO NOTHING
                        RETURNING TRUE
                    """, *args)
                else:
                    changed = await conn.fetchval("""
                        UPDATE sales_telegram_schedules SET chat_id=$2,topic_id=$3,chat_title=$4,topic_link=$5,
                        slots=$6,revision=$7,changed_by=$8,changed_at=now(),enabled=FALSE,
                        enabled_at=NULL,test_state='pending'
                        WHERE territory_id=$1 AND revision=$9 RETURNING TRUE
                    """, *args, previous)
        elif action == "test":
            async with pool.acquire() as conn:
                claimed = await conn.fetchval("""
                    UPDATE sales_telegram_schedules SET test_state='attempted',changed_by=$3,changed_at=now()
                    WHERE territory_id=$1 AND revision=$2 AND test_state='pending' AND NOT enabled
                    RETURNING TRUE
                """, territory_id, previous, user["user_id"])
                changed = False
                if claimed:
                    async with conn.transaction():
                        row = await conn.fetchrow("""
                            SELECT chat_id,topic_id FROM sales_telegram_schedules
                            WHERE territory_id=$1 AND revision=$2 AND test_state='attempted' FOR UPDATE
                        """, territory_id, previous)
                        if row:
                            client = dispatch.api()
                            await asyncio.to_thread(dispatch.verify_group, client, row["chat_id"])
                            await asyncio.to_thread(dispatch.send, client, row["chat_id"], row["topic_id"],
                                                    "<b>WOKKER Sales</b>\nПроверка темы. Рабочих данных нет.")
                            changed = await conn.fetchval("""
                                UPDATE sales_telegram_schedules SET test_state='sent'
                                WHERE territory_id=$1 AND revision=$2 RETURNING TRUE
                            """, territory_id, previous)
        else:
            async with pool.acquire() as conn:
                changed = await conn.fetchval("""
                    UPDATE sales_telegram_schedules SET enabled=$3, changed_by=$4, changed_at=now(),
                        enabled_at=CASE WHEN $3 THEN COALESCE(enabled_at,now()) ELSE NULL END
                    WHERE territory_id=$1 AND revision=$2 AND (NOT $3 OR test_state='sent')
                    RETURNING TRUE
                """, territory_id, previous, action == "enable", user["user_id"])
        if not changed:
            return reply({"error": "Настройка изменилась или тест уже запускался. Обнови страницу."}, 409)
        return reply({"success": True})
    except UniqueViolationError:
        return reply({"error": "Эта тема уже привязана к другой территории."}, 409)
    except DemoError as exc:
        return reply({"error": str(exc)}, 409)
