"""Opt-in territory reports, sourced only from the same cached cash ratings as Sales."""
import asyncio
import html
import logging
import os
import re
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

from routes.sales_rating_board import summarize
from utils.sales_restaurant_status import active_sql
from scripts.sales_telegram_demo import BOT, DemoError, Telegram
from utils import iiko_rating_worker as facts
from utils.iiko_sales_worker import ACTIVE_CARD_RESTAURANTS, CLOCK
from utils.sales_product_rating import CATEGORIES


logger = logging.getLogger(__name__)
# Outdated or mismapped facts are never presented as zero or as current.
MAX_AGE = timedelta(minutes=90)
PREFLIGHT_RETRY = timedelta(minutes=1)
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня",
          "июля", "августа", "сентября", "октября", "ноября", "декабря")
CATEGORY_ORDER = ("топпинг", "допы", "закуски", "лимонады")
TERRITORIES = f"""
 SELECT u.user_id, u.full_name FROM users u WHERE NOT COALESCE(u.is_fired, FALSE)
 AND lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость'
 AND EXISTS (SELECT 1 FROM restaurants r WHERE r.territory_manager_id=u.user_id
  AND {active_sql('r.force_status')}
  AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис')
"""


def parse_link(value):
    if type(value) is not str or len(value) > 250:
        raise ValueError
    url = urlsplit(value.strip())
    if url.scheme != "https" or url.netloc != "t.me" or url.fragment:
        raise ValueError
    parts = url.path.strip("/").split("/")
    if parts[0] == "c" and len(parts) >= 3 and re.fullmatch(r"[1-9][0-9]{0,15}", parts[1]):
        chat, ids = -int("100" + parts[1]), parts[2:]
    elif re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", parts[0]) and parts[0].lower() not in {"joinchat", "addlist"}:
        chat, ids = "@" + parts[0], parts[1:]
    else:
        raise ValueError
    if len(ids) not in (1, 2) or not all(re.fullmatch(r"[1-9][0-9]{0,9}", n) and int(n) < 2**31 for n in ids):
        raise ValueError
    query = parse_qs(url.query, keep_blank_values=True, max_num_fields=4)
    if set(query) - {"thread", "single"}:
        raise ValueError
    thread = query.get("thread", [])
    if thread and (len(thread) != 1 or len(ids) != 1 or not re.fullmatch(r"[1-9][0-9]{0,9}", thread[0])
                   or int(thread[0]) >= 2**31):
        raise ValueError
    topic = int(ids[0]) if len(ids) == 2 else int(thread[0]) if thread else None
    if topic is None or topic <= 1:
        raise ValueError
    return chat, topic


def parse_slots(slots):
    if (type(slots) is not list or not 1 <= len(slots) <= 12 or
            any(type(x) is not str or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", x) for x in slots)
            or len(set(slots)) != len(slots)):
        raise ValueError
    return sorted(slots)


def api():
    return Telegram(os.getenv("BOT_TOKEN", "").strip())


def verify_group(client, target):
    identity = client.call("getMe")
    if not isinstance(identity, dict) or str(identity.get("username", "")).casefold() != BOT.casefold():
        raise DemoError(f"BOT_TOKEN относится не к @{BOT}.")
    group = client.call("getChat", chat_id=target)
    if (not isinstance(group, dict) or group.get("type") != "supergroup"
            or group.get("is_forum") is not True or type(group.get("id")) is not int
            or group["id"] >= 0 or (type(target) is int and group["id"] != target)):
        raise DemoError("Укажи ссылку из группы с темами.")
    member = client.call("getChatMember", chat_id=group["id"], user_id=identity["id"])
    if (not isinstance(member, dict) or member.get("status") not in {"administrator", "member", "restricted"}
            or (member["status"] == "restricted" and not (member.get("is_member") and member.get("can_send_messages")))
            or (member["status"] == "member" and group.get("permissions", {}).get("can_send_messages") is False)):
        raise DemoError("Добавь бота в группу и разреши ему писать.")
    return group


def send(client, chat_id, topic_id, message):
    if type(topic_id) is not int or topic_id <= 1 or type(chat_id) is not int or chat_id >= 0:
        raise DemoError("Не задана отдельная тема группы.", diagnostic="invalid_target")
    args = {"chat_id": chat_id, "text": message, "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True}}
    args["message_thread_id"] = topic_id
    sent = client.call("sendMessage", **args)
    if not isinstance(sent, dict) or not sent.get("message_id"):
        raise DemoError("Telegram не подтвердил отправку.", diagnostic="missing_confirmation")
    chat = sent.get("chat") or {}
    thread = sent.get("message_thread_id")
    if (chat.get("id") != chat_id or chat.get("type") != "supergroup"
            or thread != topic_id):
        raise DemoError("Telegram не подтвердил точную тему.", diagnostic="unexpected_topic")
    return sent["message_id"]


def due_slot(slots, now):
    """Select only the latest scheduled Moscow time today; never replay a backlog."""
    now = now.astimezone(CLOCK)
    for slot in sorted(slots, reverse=True):
        hour, minute = map(int, slot.split(":"))
        at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if at <= now:
            return at
    return None


def _status(quantity, goal):
    if quantity is None or quantity == 0:
        return "🆘 "
    if goal is not None and goal > 0 and quantity >= goal - 1:
        return "✅ "
    return "🟡 " if quantity > 0 and goal is not None and goal > 0 else ""


def render(scheduled_at, summary):
    at = scheduled_at.astimezone(CLOCK)
    lines = ["<b>WOKKER · Рейтинг продаж</b>",
             f"{at.day} {MONTHS[at.month - 1]} · сводка на {at:%H:%M} МСК"]
    order = {label: i for i, label in enumerate(CATEGORY_ORDER)}
    has_partial = False
    for label, goal, rows in sorted(summary, key=lambda group: order.get(group[0].casefold(), len(order))):
        plan = f"план {goal}" if goal is not None else "план не задан"
        lines.extend(("", f"<b>{html.escape(label.upper())}</b> · {plan}"))
        for row in rows:
            n, name = row["quantity"], " ".join(row["name"].split())
            if name.casefold() in {"city", "сити", "москва-сити", "москва сити"}:
                name = "Москва Сити"
            confirmed = row.get("confirmed_quantity")
            if n is None and type(confirmed) is int:
                has_partial = True
                icon = "🆘 " if confirmed == 0 else "⚠️ "
                lines.append(f"{icon}{html.escape(name)} — <b>{confirmed}*</b>")
            else:
                value = "Нет данных" if n is None else str(n)
                lines.append(f"{_status(n, goal)}{html.escape(name)} — <b>{value}</b>")
    if has_partial:
        lines.extend(("", "* Неполные данные: только подтверждённые продажи."))
    msg = "\n".join(lines)
    if len(msg.encode("utf-16-le")) // 2 > 4096:
        raise DemoError("Отчёт не помещается в одно сообщение Telegram.")
    return msg


async def report(conn, territory_id, at, now):
    valid = await conn.fetchval("SELECT EXISTS(SELECT 1 FROM (" + TERRITORIES + ") t WHERE user_id=$1)", territory_id)
    if not valid:
        return None
    rows = await conn.fetch(f"""
        SELECT key,name FROM restaurants WHERE territory_manager_id=$1
        AND {active_sql()}
        AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'
    """, territory_id)
    directory = {r["key"]: r["name"] for r in rows}
    if not directory:
        return None
    mapping, groups = await facts.configuration(conn)
    cards = await conn.fetch(ACTIVE_CARD_RESTAURANTS + " AND r.key=ANY($1::text[])", list(directory))
    versions = {r["key"]: facts.fingerprint(r, mapping, groups) for r in cards}
    snapshots = await conn.fetch("""
        SELECT restaurant_key,sale_date,fingerprint,quantities,checked_at
        FROM sales_rating_daily_facts WHERE restaurant_key=ANY($1::text[])
        AND sale_date=$2 AND checked_at BETWEEN $3 AND $4
        AND (last_attempt_at IS NULL OR last_attempt_at <= checked_at)
    """, list(directory), at.date(), max(now - MAX_AGE, at.replace(hour=0, minute=0)), now)
    goals = await conn.fetchrow("SELECT * FROM sales_rating_goal_versions WHERE effective_from <= $1 "
                                "ORDER BY effective_from DESC LIMIT 1", at.date())
    summary = []
    for key, label in CATEGORIES:
        eligible = snapshots if key in groups and "Зал" in mapping.values() else ()
        summary.append((label, goals[key] if goals else None,
                        summarize(directory, eligible, versions, key, [at.date()])))
    return render(at, summary)


_TELEGRAM_DIAGNOSTICS = frozenset({
    "http_error", "timeout", "network_error", "invalid_json", "api_rejected",
    "invalid_target", "missing_confirmation", "unexpected_topic",
})


def _delivery_diagnostic(exc):
    """Fixed labels and bounded HTTP code only; never log exception text/body."""
    if isinstance(exc, DemoError):
        code = getattr(exc, "diagnostic", None)
        reason = code if isinstance(code, str) and code in _TELEGRAM_DIAGNOSTICS else "unclassified"
        status = getattr(exc, "http_status", None)
        if reason == "http_error" and type(status) is int and 100 <= status <= 599:
            return reason, status
        return reason, "-"
    if isinstance(exc, TimeoutError):
        return "timeout", "-"
    return "unclassified", "-"


async def tick(pool, now, retry_after=None):
    if retry_after is None:
        retry_after = {}
    for key, until in tuple(retry_after.items()):
        if until <= now:
            del retry_after[key]
    async with pool.acquire() as conn:
        schedules = await conn.fetch("SELECT * FROM sales_telegram_schedules WHERE enabled ORDER BY territory_id")
    for s in schedules:
        at = due_slot(s["slots"], now)
        if at is None or s["enabled_at"] is None or s["enabled_at"] > at:
            continue
        args = s["chat_id"], s["topic_id"], at, s["territory_id"]
        key = (*args, s["revision"])
        if key in retry_after:
            continue
        async with pool.acquire() as conn:
            # Match both durable uniqueness constraints. A territory may have
            # changed topic after an earlier claim; that slot is still consumed.
            # Do not generate/report/verify a destination that cannot be claimed.
            exists = await conn.fetchval("""
                SELECT EXISTS(SELECT 1 FROM sales_telegram_dispatches
                              WHERE scheduled_at=$3 AND (
                                  (chat_id=$1 AND topic_id=$2) OR territory_id=$4
                              ))
            """, *args)
        if exists:
            continue
        try:
            async with pool.acquire() as conn:
                async with conn.transaction(isolation="repeatable_read", readonly=True):
                    message = await report(conn, s["territory_id"], at, now)
            if message is None:
                retry_after[key] = now + PREFLIGHT_RETRY
                logger.info("Sales Telegram not ready: slot=%s reason=no_eligible_territory",
                            at.strftime("%H:%M"))
                continue
            client = api()
            await asyncio.to_thread(verify_group, client, s["chat_id"])
        except Exception as exc:
            # Nothing has been published, so the latest eligible slot can be retried.
            retry_after[key] = now + PREFLIGHT_RETRY
            logger.warning("Sales Telegram preflight failed: slot=%s type=%s",
                           at.strftime("%H:%M"), type(exc).__name__)
            continue
        async with pool.acquire() as conn:
            # Durable claim before send: another replica or a restart cannot send a duplicate.
            claimed = await conn.fetchval("""
                INSERT INTO sales_telegram_dispatches (chat_id,topic_id,scheduled_at,territory_id,state)
                VALUES ($1,$2,$3,$4,'attempted') ON CONFLICT DO NOTHING RETURNING TRUE
            """, *args)
            if not claimed:
                continue
            stage = "schedule_revalidate"
            send_confirmed = False
            try:
                async with conn.transaction(isolation="repeatable_read"):
                    active = await conn.fetchval("""
                        SELECT enabled FROM sales_telegram_schedules
                        WHERE territory_id=$1 AND revision=$2 FOR UPDATE
                    """, s["territory_id"], s["revision"])
                    if active:
                        stage = "telegram_send"
                        await asyncio.to_thread(send, client, s["chat_id"], s["topic_id"], message)
                        send_confirmed = True
                    stage = "transaction_commit"
                result = "sent" if active else "skipped"
            except Exception as exc:
                # An ambiguous network response must not cause another publication.
                reason, http_status = _delivery_diagnostic(exc)
                logger.warning("Sales Telegram delivery unconfirmed: slot=%s stage=%s reason=%s http_status=%s send_confirmed=%s type=%s",
                               at.strftime("%H:%M"), stage, reason, http_status, send_confirmed, type(exc).__name__)
                result = "unconfirmed"
            try:
                await conn.execute("""
                    UPDATE sales_telegram_dispatches SET state=$4
                    WHERE chat_id=$1 AND topic_id=$2 AND scheduled_at=$3
                """, *args[:3], result)
            except Exception as exc:
                logger.warning("Sales Telegram finalization unconfirmed: slot=%s intended_state=%s send_confirmed=%s type=%s",
                               at.strftime("%H:%M"), result, send_confirmed, type(exc).__name__)
                raise
            logger.info("Sales Telegram dispatch: slot=%s state=%s", at.strftime("%H:%M"), result)


async def worker(pool):
    retry_after = {}
    while True:
        try:
            await tick(pool, datetime.now(CLOCK), retry_after)
        except Exception as exc:
            logger.warning("Sales Telegram schedule failed: %s", type(exc).__name__)
        await asyncio.sleep(15)
