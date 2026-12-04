"""Network hall turnover email. No live iiko requests or production-side defaults."""
import asyncio
import logging
import os
from datetime import datetime, timedelta
from decimal import Decimal
from email.headerregistry import Address
from email.message import EmailMessage
from html import escape
from pathlib import Path
from string import Template
from zoneinfo import ZoneInfo

from asyncpg.exceptions import SerializationError

from routes.control_email import send_mail

CLOCK = ZoneInfo("Europe/Moscow")
SENDER = "reports@wokkeruser.ru"
SENDER_NAME = "WOKKER Sales"
SCHEDULE = "10:00"
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
TEMPLATE = Template((Path(__file__).parent / "templates" / "sales_daily_email.html").read_text(encoding="utf-8"))


def configured_smtp():
    host = os.getenv("SALES_SMTP_HOST", "").strip()
    password = os.getenv("SALES_SMTP_PASSWORD", "")
    if not host or not password:
        return None
    return (host, 465, SENDER, password, SENDER, "ssl")


def smtp_enabled():
    return os.getenv("SALES_DAILY_REPORT_ENABLED", "").strip().lower() == "true" and bool(configured_smtp())


def report_date(now):
    now = now.astimezone(CLOCK)
    return now.date() - timedelta(days=1) if now.hour == 10 else None


async def load_rows(conn, day):
    # Reuse the same Sales mapping as Plan / Fact, rather than a separate payment list.
    from routes.sales import _order_type_mapping

    mapping = await _order_type_mapping(conn)
    hall_methods = [key for key, value in mapping.items() if value == "Зал"]
    return await conn.fetch("""
        WITH actual AS (
            SELECT restaurant_key, SUM(total_amount) AS actual
            FROM sales_records WHERE sale_date=$1 AND payment_method=ANY($2::text[])
            GROUP BY restaurant_key
        )
        SELECT r.name, r.key, a.actual, p.amount AS plan
        FROM restaurants r
        LEFT JOIN actual a ON a.restaurant_key=r.key
        LEFT JOIN sales_hall_daily_plans p ON p.restaurant_key=r.key AND p.plan_date=$1
        WHERE (COALESCE(r.force_status, 'open') <> 'closed' OR a.restaurant_key IS NOT NULL)
          AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
        ORDER BY a.actual DESC NULLS LAST, r.name, r.key
    """, day, hall_methods)


def rubles(value):
    if value is None:
        return "Нет данных"
    precision = ",.0f" if value == value.to_integral_value() else ",.2f"
    return format(value, precision).replace(",", " ").replace(".", ",") + " ₽"


def difference(value):
    if value is None:
        return "—"
    return ("+" if value > 0 else "−" if value < 0 else "") + rubles(abs(value))


def ratio(actual, plan):
    return f"{actual * 100 / plan:.1f}".replace(".", ",") + "%" if actual is not None and plan else "—"


def render(day, rows, *, preview=False):
    """Use Decimal for comparisons and keep missing figures distinct from genuine zeros."""
    ordered = sorted(rows, key=lambda row: (
        row["actual"] is None, -(Decimal(str(row["actual"])) if row["actual"] is not None else 0),
        row["name"].casefold(), row["key"],
    ))
    cells, lines = [], []
    actuals, plans = [], []
    for row in ordered:
        actual = Decimal(str(row["actual"])) if row["actual"] is not None else None
        plan = Decimal(str(row["plan"])) if row["plan"] is not None else None
        if actual is not None:
            actuals.append(actual)
        if plan is not None:
            plans.append(plan)
        delta = actual - plan if actual is not None and plan is not None else None
        tint, bg = ("#99132a", "#f9e9eb") if delta is not None and delta < 0 else (
            ("#22563c", "#eaf4ed") if delta is not None and delta > 0 else ("#51474b", "#f6f1ef"))
        plan_text = "План не задан" if plan is None else "план " + rubles(plan)
        cells.append(
            f'<tr class="restaurant"><th scope="row" width="36%" style="text-align:left;padding:10px 4px;'
            f'border-bottom:1px solid #eeebee;font-size:14px;overflow-wrap:anywhere">{escape(row["name"])}</th>'
            f'<td align="right" width="35%" style="padding:8px 4px;border-bottom:1px solid #eeebee;font-size:13px">'
            f'<b>{rubles(actual)}</b><br><span style="font-size:11px;color:#57535b">{plan_text}</span></td>'
            f'<td align="right" width="29%" style="padding:8px 4px;border-bottom:1px solid #eeebee;font-size:12px;'
            f'color:{tint}"><b>{difference(delta)}</b><br><span style="color:{tint};background:{bg};'
            f'font-size:11px;display:inline-block;padding:2px 4px;border-radius:4px">{ratio(actual, plan)}</span></td></tr>')
        lines.append(f'{row["name"]}: {rubles(actual)}; {plan_text}; {difference(delta)} ({ratio(actual, plan)})')
    actual = sum(actuals) if actuals else None
    plan = sum(plans) if plans and len(plans) == len(ordered) else None
    complete = bool(ordered) and len(actuals) == len(ordered) and plan is not None
    coverage = ("" if complete else f" Данные по факту: {len(actuals)} из {len(ordered)}. "
                f"План задан для {len(plans)} из {len(ordered)}. Сравнение по сети не рассчитано.")
    delta = actual - plan if complete else None
    network_percent = ratio(actual, plan) if complete else "—"
    date_label = f"{day.day} {MONTHS[day.month - 1]} {day.year}"
    count = len(ordered)
    suffix = "ов" if count % 100 in range(11, 15) or count % 10 == 0 or count % 10 > 4 else (
        "" if count % 10 == 1 else "а")
    subject = f"WOKKER Sales | Товарооборот за {date_label}"
    actual_label = rubles(actual)
    if actuals and len(actuals) < count:
        actual_label += " (частично)"
    plain = "\n".join([subject, f"Факт сети: {actual_label}", f"План сети: {rubles(plan)}",
                       f"К плану: {difference(delta)} ({network_percent})",
                       "План и факт относятся к выручке в зале." + coverage, "", *lines,
                       "", "https://wokkeruser.ru/sales"])
    html = TEMPLATE.substitute(label="Предпросмотр" if preview else "Итоги дня", date=date_label,
                               restaurants=f"{count} ресторан{suffix}", actual=rubles(actual),
                               plan=rubles(plan) if plan is not None else "Не задан",
                               percent=network_percent, delta=difference(delta),
                               rows="".join(cells), coverage=coverage)
    if actuals and len(actuals) < count:
        html = html.replace(">Факт сети</div>", ">Факт сети · неполные данные</div>", 1)
    return subject, plain, html


def message(recipient, rendered):
    subject, plain, html = rendered
    msg = EmailMessage()
    msg["From"] = Address(display_name=SENDER_NAME, addr_spec=SENDER)
    msg["To"] = Address(addr_spec=recipient)
    msg["Subject"] = subject
    msg.set_content(plain)
    msg.add_alternative(html, subtype="html")
    return msg


async def dispatch(pool, now, config, send=send_mail):
    day = report_date(now)
    if day is None:
        return False

    from routes.sales_daily_report import _parse_recipients

    try:
        async with pool.acquire() as conn:
            async with conn.transaction(isolation="repeatable_read"):
                if not await conn.fetchval("SELECT pg_try_advisory_xact_lock(814726, 42)"):
                    return False
                if await conn.fetchval("SELECT 1 FROM sales_daily_report_dispatch WHERE report_date=$1", day):
                    return False
                recipients = _parse_recipients(await conn.fetchval(
                    "SELECT recipients FROM sales_daily_report_settings WHERE id=1"
                ) or [])
                if not recipients:
                    return False
                rows = await load_rows(conn, day)
                if not any(row["actual"] is not None for row in rows):
                    return False
                rendered = render(day, rows)
                # Prepare every envelope before the durable claim; no writes for invalid inputs.
                envelopes = [(recipient, message(recipient, rendered)) for recipient in recipients]
                claimed = await conn.fetchval("""
                    INSERT INTO sales_daily_report_dispatch (report_date,status,recipient_count)
                    VALUES ($1,'sending',$2) ON CONFLICT DO NOTHING RETURNING TRUE
                """, day, len(envelopes))
    except SerializationError:
        # A concurrent worker may have committed between this transaction's snapshot and claim.
        return False
    if not claimed:
        return False

    accepted = 0
    unknown = False
    for recipient, envelope in envelopes:
        try:
            status, _ = await asyncio.to_thread(send, config, envelope, recipient)
            if status == "sent":
                accepted += 1
            unknown = unknown or status == "unknown"
        except Exception:
            # Never log SMTP messages, recipient addresses or configuration.
            unknown = True
            logging.warning("Sales daily report: delivery outcome unknown")
    status = ("unconfirmed" if unknown else "sent" if accepted == len(envelopes)
              else "partial" if accepted else "failed")
    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE sales_daily_report_dispatch SET status=$2,accepted_count=$3,updated_at=NOW()
            WHERE report_date=$1
        """, day, status, accepted)
    logging.info("Sales daily report: date=%s status=%s accepted=%d", day, status, accepted)
    return True


async def worker(pool):
    config = configured_smtp()
    if not smtp_enabled() or config is None:
        return
    while True:
        try:
            await dispatch(pool, datetime.now(CLOCK), config)
        except Exception as exc:
            logging.warning("Sales daily report: processing error (%s)", type(exc).__name__)
        await asyncio.sleep(30)
