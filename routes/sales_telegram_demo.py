"""Superadmin-only, opt-in private preview. No group, live data or scheduler."""
import asyncio
import os
import secrets
import time

from aiohttp import web

import db
from utils.sales_restaurant_status import active_sql
from scripts import sales_telegram_demo as demo


def _reply(data, status=200):
    return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})


async def private_preview(request):
    user = request["user"]
    if user.get("is_super_admin") is not True:
        return _reply({"error": "Тест доступен только суперадминистратору."}, 403)
    try:
        body = await request.json()
        action = body.get("action") if isinstance(body, dict) else None
    except ValueError:
        action = None
    if action not in ("prepare", "send"):
        return _reply({"error": "Неизвестное действие."}, 400)
    try:
        api = demo.Telegram(os.environ.get("BOT_TOKEN", "").strip())
        await asyncio.to_thread(api.verify)
        pool = db.get_pool(request.app)
        user_id = user["user_id"]
        now = int(time.time())
        if action == "prepare":
            async with pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute("""
                        INSERT INTO sales_telegram_demo_attempts (user_id, nonce, issued_epoch)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (user_id) DO UPDATE SET nonce=EXCLUDED.nonce,
                            issued_epoch=EXCLUDED.issued_epoch, attempted=FALSE
                        WHERE sales_telegram_demo_attempts.issued_epoch < $4
                    """, user_id, secrets.token_urlsafe(24), now, now - demo.TTL)
                    state = await conn.fetchrow("""
                        SELECT nonce, attempted FROM sales_telegram_demo_attempts WHERE user_id=$1
                    """, user_id)
            if state["attempted"]:
                return _reply({"error": "Этот тест уже отправлялся. Проверь личку в Telegram."}, 409)
            return _reply({"success": True, "url": f"https://t.me/{demo.BOT}?start={state['nonce']}"})
        async with pool.acquire() as conn:
            state = await conn.fetchrow("""
                SELECT nonce, issued_epoch, attempted FROM sales_telegram_demo_attempts WHERE user_id=$1
            """, user_id)
        if not state or not 0 <= now - state["issued_epoch"] <= demo.TTL:
            return _reply({"error": "Ссылка истекла. Подготовь новый тест."}, 409)
        if state["attempted"]:
            return _reply({"error": "Попытка уже была. Проверь личку, повторной отправки не будет."}, 409)
        updates = await asyncio.to_thread(api.call, "getUpdates", timeout=0, limit=100)
        recipient = demo.find_recipient(updates, state["nonce"], state["issued_epoch"], int(time.time()))
        async with pool.acquire() as conn:
            restaurants = await conn.fetch(f"""
                SELECT name FROM restaurants
                WHERE {active_sql()}
                  AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'
                  AND btrim(name) <> ''
                ORDER BY CASE lower(btrim(name))
                  WHEN 'москва сити' THEN 0 WHEN 'москва-сити' THEN 0 WHEN 'сити' THEN 0 WHEN 'city' THEN 0
                  WHEN 'мега белая дача' THEN 1 WHEN 'щёлковская' THEN 2 WHEN 'кузьминки' THEN 3 ELSE 4 END,
                  name, key
                LIMIT 12
            """)
            report = demo.render_report(demo.example_names(row["name"] for row in restaurants))
            claim = await conn.fetchval("""
                UPDATE sales_telegram_demo_attempts SET attempted=TRUE
                WHERE user_id=$1 AND nonce=$2 AND attempted=FALSE AND issued_epoch >= $3
                RETURNING user_id
            """, user_id, state["nonce"], int(time.time()) - demo.TTL)
        if claim is None:
            return _reply({"error": "Тест уже отправлялся или срок ссылки истёк."}, 409)
        sent = await asyncio.to_thread(api.call, "sendMessage", chat_id=recipient,
                                       text=report, parse_mode="HTML")
        if (not isinstance(sent, dict) or sent.get("chat", {}).get("id") != recipient
                or sent.get("chat", {}).get("type") != "private" or not sent.get("message_id")):
            return _reply({"error": "Не удалось подтвердить отправку. Проверь личку перед новым тестом."}, 502)
        return _reply({"success": True})
    except demo.DemoError as exc:
        return _reply({"error": str(exc)}, 409)
