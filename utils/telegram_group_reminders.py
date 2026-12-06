"""Private, explicitly configured Telegram reminder rules; independent of Sales dispatches."""
import asyncio
import html
import logging
import os
import re
from datetime import datetime, timedelta

from utils.sales_telegram_schedule import CLOCK, api, parse_link, send, verify_group

logger = logging.getLogger(__name__)
MAX_RULES = 30
MAX_EDITORS = 10
WINDOW = timedelta(minutes=5)


def telegram_id(raw):
    if type(raw) not in (str, int) or not re.fullmatch(r"[1-9][0-9]{0,15}", str(raw)):
        raise ValueError
    value = int(raw)
    if value >= 2 ** 52:
        raise ValueError
    return value


def config():
    if os.getenv("TELEGRAM_REMINDERS_ENABLED", "").lower() != "true":
        return None
    try:
        owner = telegram_id(os.getenv("TELEGRAM_REMINDERS_OWNER_ID", ""))
        territory = telegram_id(os.getenv("TELEGRAM_REMINDERS_TERRITORY_ID", ""))
        token = os.environ["BOT_TOKEN"].strip()
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            return None
        return owner, territory, token
    except (ValueError, KeyError):
        return None


async def target_chat(conn, territory, *, lock=False):
    return await conn.fetchval(
        "SELECT chat_id FROM sales_telegram_schedules WHERE territory_id=$1 AND test_state='sent'"
        + (" FOR SHARE" if lock else ""), territory)



def parse_rule(payload, chat_id):
    keys = {"title", "body", "weekdays", "time", "topic"}
    if type(payload) is not dict or set(payload) != keys:
        raise ValueError
    title, body, days, time, topic = (payload[k] for k in ("title", "body", "weekdays", "time", "topic"))
    if (type(title) is not str or type(body) is not str or not 1 <= len(title.strip()) <= 80
            or not title.strip().isprintable() or not 1 <= len(body.strip()) <= 2500
            or any(not (c.isprintable() or c in "\n\r") for c in body)
            or len(body.encode("utf-16-le")) // 2 > 3000):
        raise ValueError
    if (type(days) is not list or not 1 <= len(days) <= 7
            or any(type(day) is not int or not 1 <= day <= 7 for day in days)
            or len(set(days)) != len(days) or type(time) is not str
            or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", time)):
        raise ValueError
    chat, topic_id = parse_link(topic)
    if type(chat) is not int or chat != chat_id:
        raise ValueError
    return title.strip(), body.strip().replace("\r\n", "\n").replace("\r", "\n"), sorted(days), time, topic_id


def occurrence(rule, now):
    now = now.astimezone(CLOCK)
    if now.isoweekday() not in rule["weekdays"] or rule["enabled_at"] is None:
        return None
    hour, minute = map(int, rule["at_time"].split(":"))
    at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return at if rule["enabled_at"] <= at <= now < at + WINDOW else None


async def tick(pool, now, backoff=None):
    settings = config()
    if not settings:
        return
    owner, territory, _ = settings
    async with pool.acquire() as conn:
        chat_id = await target_chat(conn, territory)
        rules = await conn.fetch("""
            SELECT * FROM telegram_group_reminders WHERE owner_id=$1 AND chat_id=$2
            AND enabled_at IS NOT NULL ORDER BY changed_at,id
        """, owner, chat_id)
    client = None
    for rule in rules:
        at = occurrence(rule, now)
        if at is None:
            continue
        async with pool.acquire() as conn:
            if await conn.fetchval("""
                SELECT 1 FROM telegram_reminder_dispatches WHERE reminder_id=$1 AND scheduled_at=$2
            """, rule["id"], at):
                continue
        if client is None:
            if backoff and backoff.get(chat_id, now) > now:
                return
            try:
                client = api()
                await asyncio.to_thread(verify_group, client, chat_id)
            except Exception:
                if backoff is not None:
                    backoff.clear()
                    backoff[chat_id] = now + timedelta(minutes=1)
                logger.warning("Telegram group reminder preflight failed: slot=%s", at.strftime("%H:%M"))
                return
        async with pool.acquire() as conn:
            claimed = await conn.fetchval("""
                INSERT INTO telegram_reminder_dispatches(reminder_id,scheduled_at,state)
                VALUES($1,$2,'attempted') ON CONFLICT DO NOTHING RETURNING TRUE
            """, rule["id"], at)
            if not claimed:
                continue
            try:
                async with conn.transaction():
                    live = await conn.fetchrow("""
                        SELECT * FROM telegram_group_reminders
                        WHERE id=$1 AND owner_id=$2 FOR UPDATE
                    """, rule["id"], owner)
                    if (live is None or live["changed_at"] != rule["changed_at"]
                            or occurrence(live, datetime.now(CLOCK)) != at
                            or await target_chat(conn, territory, lock=True) != live["chat_id"]):
                        state = "skipped"
                    else:
                        await asyncio.to_thread(send, client, live["chat_id"], live["topic_id"],
                                                html.escape(live["body"]))
                        state = "sent"
            except Exception:
                # A crash or uncertain reply must never cause a duplicate staff notification.
                state = "unconfirmed"
            await conn.execute("""
                UPDATE telegram_reminder_dispatches SET state=$3 WHERE reminder_id=$1 AND scheduled_at=$2
            """, rule["id"], at, state)
            logger.info("Telegram group reminder dispatch: slot=%s state=%s", at.strftime("%H:%M"), state)


async def worker(pool):
    backoff = {}
    while True:
        try:
            await tick(pool, datetime.now(CLOCK), backoff)
        except Exception as exc:
            logger.warning("Telegram group reminder worker: type=%s", type(exc).__name__)
        await asyncio.sleep(15)
