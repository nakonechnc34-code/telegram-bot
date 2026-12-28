"""Read-only mobile completed archive. Never increases execution/evidence scope."""
import asyncio
from datetime import date, datetime
from io import BytesIO
import json
import math
import re
from zoneinfo import ZoneInfo
from aiohttp import web
from utils.portal_staff_orders_policy import role_for
from utils.portal_policy import Role
from utils.sales_restaurant_status import active_sql

BASE = "/api/control/checks/archive/"
PATHS = frozenset(BASE + p for p in ("list", "detail", "download"))
MSK = ZoneInfo("Europe/Moscow")
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff"}


def policy(user):
    from routes.control import control_allowed, control_permission, is_auditor, is_mystery_guest
    if not user or user.get("control_client_kind") != "mobile" or not control_allowed(user):
        return None
    role = role_for(user.get("position"), user.get("is_super_admin") is True)
    if role in (Role.OWNER, Role.HR, Role.PROJECT):
        return "network", "all"
    pos = " ".join((user.get("position") or "").casefold().split())
    if role is Role.TERRITORY or is_auditor(user) or is_mystery_guest(user) or pos == "специалист по стандартам":
        return "network", "none"
    if pos in ("администратор", "админ") and user.get("is_admin") is True and control_permission(user, "control_access"):
        scope = "network" if control_permission(user, "control_view_all") else "own"
        if user.get("control_portal_execution_kind") == "own":
            scope = "own"
        return scope, "ordinary"
    return None


def err(code, status):
    return web.json_response({"error": code}, status=status, headers=HEADERS)


VISIBLE = f"{active_sql('r.force_status')} AND lower(btrim(r.key)) <> 'office' AND lower(translate(btrim(r.name),'ОФИС','офис')) <> 'офис'"
COMPLETE = """c.completed_at IS NOT NULL AND c.report_state='active'
             AND v.definition->>'category' IN ('audit','checklist','mystery_guest')"""
GUEST = "(c.guest_id IS NOT NULL OR v.definition->>'category'='mystery_guest')"


def number(value):
    if value is None:
        return None
    try:
        n = float(value)
        return n if math.isfinite(n) and 0 <= n <= 100 else None
    except (ValueError, TypeError, OverflowError):
        return None


def summary(row, directory):
    rest = directory[row["restaurant_key"]]
    return {"id": str(row["id"]), "restaurant_key": row["restaurant_key"],
            "restaurant_name": rest["name"], "territory": rest["territory"],
            "kind": "guest" if row["guest"] else "op",
            "completed_at": row["completed_at"].isoformat(), "score": number(row["score"])}


async def directory_for(conn, user, scope):
    if scope == "own" and not user.get("restaurant_key"):
        return {}
    rows = await conn.fetch(f"""SELECT r.key,r.name,r.territory_manager_id FROM restaurants r
        WHERE {VISIBLE} AND ($1::text IS NULL OR r.key=$1) ORDER BY lower(r.name),r.key""",
                            user["restaurant_key"] if scope == "own" else None)
    # No person IDs or names in catalog: groups use their first public restaurant.
    groups, result = {}, {}
    for row in rows:
        group = row["territory_manager_id"]
        label = "Без территории" if group is None else groups.setdefault(group, f"Территория {len(groups)+1} · {row['name']}")
        result[row["key"]] = {"key": row["key"], "name": row["name"], "territory": label}
    return result


def validated_list(body):
    if not isinstance(body, dict) or set(body) - {"kind", "restaurant", "territory", "from", "to", "offset"}:
        raise ValueError()
    k = body.get("kind", "all")
    if k not in ("all", "guest", "op"):
        raise ValueError()
    rest, region = body.get("restaurant", ""), body.get("territory", "")
    if any(not isinstance(x, str) or len(x) > 400 or "\x00" in x for x in (rest, region)):
        raise ValueError()
    def parse(value):
        if value == "":
            return None
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError()
        return date.fromisoformat(value)
    start, end = parse(body.get("from", "")), parse(body.get("to", ""))
    offset = body.get("offset", 0)
    if (start and end and start > end) or type(offset) is not int or not 0 <= offset <= 10000:
        raise ValueError()
    return k, rest, region, start, end, offset


async def list_archive(conn, user, access, body):
    k, rest, region, start, end, offset = validated_list(body)
    directory = await directory_for(conn, user, access[0])
    keys = [x["key"] for x in directory.values()
            if (not rest or x["key"] == rest) and (not region or x["territory"] == region)]
    rows = await conn.fetch(f"""SELECT c.id,c.restaurant_key,c.completed_at,c.score,{GUEST} AS guest
        FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id
        JOIN restaurants r ON r.key=c.restaurant_key
        WHERE {VISIBLE} AND {COMPLETE} AND c.restaurant_key=ANY($1::text[])
        AND ($2::text='all' OR ($2::text='guest')={GUEST})
        AND ($3::date IS NULL OR (c.completed_at AT TIME ZONE 'Europe/Moscow')::date >= $3)
        AND ($4::date IS NULL OR (c.completed_at AT TIME ZONE 'Europe/Moscow')::date <= $4)
        ORDER BY c.completed_at DESC,c.id DESC LIMIT 51 OFFSET $5""", keys, k, start, end, offset)
    return {"items": [summary(r, directory) for r in rows[:50]],
            "restaurants": list(directory.values()), "more": len(rows) > 50}


async def detail_archive(conn, user, access, cid):
    directory = await directory_for(conn, user, access[0])
    row = await conn.fetchrow(f"""SELECT c.id,c.restaurant_key,c.completed_at,c.score,c.answers,
        {GUEST} AS guest,v.definition,
        CASE WHEN $3::text='all' OR ($3::text='ordinary' AND NOT {GUEST}
            AND NOT EXISTS(SELECT 1 FROM control_guest_identity_history h WHERE h.user_id=c.completed_by)
            AND COALESCE(lower(translate(btrim(u.position),'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ','абвгдеёжзийклмнопрстуфхцчшщъыьэюя')), '') <> 'тайный гость')
            THEN u.full_name ELSE NULL END AS author,
        ARRAY(SELECT DISTINCT p.question_key FROM control_check_photos p WHERE p.check_id=c.id) AS evidence
        FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id
        JOIN restaurants r ON r.key=c.restaurant_key LEFT JOIN users u ON u.user_id=c.completed_by
        WHERE {VISIBLE} AND {COMPLETE} AND c.id=$1 AND c.restaurant_key=ANY($2::text[])""",
                             cid, list(directory), access[1])
    if row is None:
        return None
    out = summary(row, directory)
    if row["author"]:
        out["author"] = row["author"]
    # Numeric facts only. Custom text, evidence IDs and image bytes are never
    # returned by this scope. Malformed old templates remain summary-only.
    from routes.control import report_sections
    def decoded(v):
        return json.loads(v) if isinstance(v, str) else v
    out["sections"] = []
    try:
        sections = report_sections(decoded(row["definition"]), decoded(row["answers"]) or {},
                                   dict.fromkeys(row["evidence"], True))
        out["sections"] = [{"number": i+1, "score": number(sec["score"]),
                            "passed": sec["passed"], "failed": sec["failed"]} for i, sec in enumerate(sections)]
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError):
        pass
    return out


def render_pdf(report):
    """Fixed metadata, safe projection, no links, evidence or attachments."""
    from reportlab.pdfgen import canvas
    from reportlab.lib.colors import HexColor
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    from xml.sax.saxutils import escape
    from routes.control_operational_pdf import register_fonts
    register_fonts()
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=(595.28, 841.89), invariant=True, pageCompression=1)
    c.setTitle("WOKKER CONTROL")
    c.setAuthor("WOKKER CONTROL")
    c.setCreator("WOKKER CONTROL")
    c.setSubject("Итоги завершённой проверки")
    c.setKeywords("")
    y = 0
    def newpage():
        nonlocal y
        c.setFillColor(HexColor("#bb1937"))
        c.setFont("OpB", 18); c.drawString(40, 793, "WOKKER CONTROL")
        c.setFillColor(HexColor("#3a353a"))
        c.setFont("OpR", 10); c.drawString(40, 770, "Архив • Итоговая сводка")
        y = 740
    def text(value, size=13, bold=False):
        nonlocal y
        p = Paragraph(escape(str(value)), ParagraphStyle("archive", fontName="OpB" if bold else "OpR",
                        fontSize=size, leading=size*1.35, textColor=HexColor("#242024"), splitLongWords=True))
        _, h = p.wrap(515, 760)
        if y-h < 45:
            c.showPage(); newpage()
        p.drawOn(c, 40, y-h); y -= h + 13
    newpage()
    text(report["restaurant_name"], 21, True)
    text("Гостевой визит" if report["kind"]=="guest" else "Операционное совершенствование", 14)
    text(datetime.fromisoformat(report["completed_at"]).astimezone(MSK).strftime("%d.%m.%Y %H:%M МСК"))
    text("Итоговая оценка: " + ("Без оценки" if report["score"] is None else f'{report["score"]:g}%'), 17, True)
    text("Проверку провёл: " + report.get("author", "Скрыто"))
    text("Фото, комментарии, тексты вопросов и другие идентифицирующие материалы не входят в архивную сводку.", 10)
    if report["sections"]:
        text("Результаты по разделам", 15, True)
        for sec in report["sections"]:
            val = "Без оценки" if sec["score"] is None else f'{sec["score"]:g}%'
            text(f'Раздел {sec["number"]}: {val} · соответствуют {sec["passed"]} · нарушения {sec["failed"]}', 12)
    c.showPage(); c.save()
    return buffer.getvalue()


async def handler(request):
    from routes.control import control_user, native_pdf_session, receipt_id, valid_control_id
    from routes.portal_control_mobile import API_HEADER, bound_user
    import db
    op = request.path[len(BASE):]
    if op not in ("list", "detail", "download"):
        return err("not_found", 404)
    if request.query_string:
        return err("invalid_request", 400)
    if op == "download":
        # Native form: scoped HttpOnly cookie + hint. No URL credential.
        if (request.content_type != "application/x-www-form-urlencoded"
                or not 0 < (request.content_length or 0) <= 1024):
            return err("forbidden", 403)
        try:
            form = await request.post()
            if len(form) != 3 or set(form) != {"id","kind","session_hint"}:
                return err("forbidden", 403)
            if form["kind"] == API_HEADER:
                user = await bound_user(request, form["session_hint"])
                cid = receipt_id(form["id"])
            else:
                digest, session_kind, cid = await native_pdf_session(request)
                if not digest or session_kind != "mobile":
                    return err("forbidden", 403)
                user = await control_user(request, session_digest=digest)
            body = {"id": cid}
        except (ValueError, TypeError):
            return err("invalid_request", 400)
    else:
        user = await control_user(request)
        if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 8192:
            return err("invalid_request", 400)
        try:
            body = await request.json()
        except (ValueError, TypeError, RecursionError):
            return err("invalid_request", 400)
    access = policy(user)
    if access is None:
        return err("forbidden", 403)
    try:
        async with db.get_pool(request.app).acquire() as conn:
            async with conn.transaction(isolation="repeatable_read", readonly=True):
                if op == "list":
                    return web.json_response(await list_archive(conn, user, access, body), headers=HEADERS)
                if not isinstance(body, dict) or set(body) != {"id"}:
                    raise ValueError()
                cid = receipt_id(body["id"])
                if not valid_control_id(cid):
                    raise ValueError()
                report = await detail_archive(conn, user, access, cid)
    except (ValueError, TypeError, RecursionError):
        return err("invalid_request", 400)
    if report is None:
        return err("not_found", 404)
    if op == "detail":
        return web.json_response({"report": report}, headers=HEADERS)
    binary = await asyncio.to_thread(render_pdf, report)
    return web.Response(body=binary, content_type="application/pdf",
                        headers={**HEADERS,"Content-Disposition":f'attachment; filename="WOKKER-Control-{cid}.pdf"'})
