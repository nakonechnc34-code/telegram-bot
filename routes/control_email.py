"""Opt-in CONTROL audit email. No live mail without configured TLS SMTP and enabled rules."""
import asyncio
import html
import json
import logging
import time
import os
import re
import smtplib
import ssl
import unicodedata
from datetime import datetime
from email.message import EmailMessage
from zoneinfo import ZoneInfo
from aiohttp import web
import db

routes = web.RouteTableDef()
NO_STORE = {"Cache-Control": "no-store"}
MAX_PDF = 15 * 1024 * 1024
MAX_ATTEMPTS = 5
EMAIL_RE = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_\x60{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}", re.ASCII)


def email_address(value):
    if not isinstance(value, str) or not 3 <= len(value) <= 254 or not EMAIL_RE.fullmatch(value):
        raise ValueError("invalid_email")
    local, domain = value.rsplit("@", 1)
    if len(local) > 64 or local.startswith(".") or local.endswith(".") or ".." in value or any(
        not label or len(label) > 63 or label.startswith("-") or label.endswith("-") for label in domain.split(".")
    ):
        raise ValueError("invalid_email")
    return local + '@' + domain.lower()


def smtp_config():
    host = os.getenv("CONTROL_SMTP_HOST", "").strip()
    username = os.getenv("CONTROL_SMTP_USER", "").strip()
    password = os.getenv("CONTROL_SMTP_PASSWORD", "")
    mode = os.getenv("CONTROL_SMTP_MODE", "ssl").strip().lower()
    try:
        sender = email_address(os.getenv("CONTROL_SMTP_FROM", "").strip())
        port = int(os.getenv("CONTROL_SMTP_PORT", "465" if mode == "ssl" else "587"))
        if not host or not username or not password or mode not in ("ssl", "starttls") or not 1 <= port <= 65535:
            return None
    except ValueError:
        return None
    return (host, port, username, password, sender, mode)


async def manager(request):
    from routes.control import control_user, report_manager
    user = await control_user(request)
    return user if user and report_manager(user) else None


def settings_json(row):
    rules = row["rules"]
    return {"enabled": row["enabled"], "resubmit": row["resubmit"],
            "revision": row["revision"], "rules": json.loads(rules) if isinstance(rules, str) else rules,
            "smtp_configured": smtp_config() is not None}


def validate_settings(body):
    if not isinstance(body, dict) or set(body) != {"enabled", "resubmit", "revision", "rules", "acknowledged"}:
        raise ValueError("invalid_settings")
    if type(body["enabled"]) is not bool or type(body["resubmit"]) is not bool or type(body["revision"]) is not int or not 0 <= body["revision"] < 2**53-1:
        raise ValueError("invalid_settings")
    if body["acknowledged"] is not True:
        raise ValueError("acknowledgement_required")
    rules = body["rules"]
    if not isinstance(rules, list) or len(rules) > 100 or (body["enabled"] and not rules):
        raise ValueError("invalid_rules")
    normalized = []
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {"email","scope","restaurant_key","manager_id","category"}:
            raise ValueError("invalid_rule")
        scope, category = rule["scope"], rule["category"]
        if scope not in ("all","restaurant","territory") or category not in ("all","audit","checklist","mystery_guest"):
            raise ValueError("invalid_rule")
        key, uid = rule["restaurant_key"], rule["manager_id"]
        if scope == "restaurant" and (not isinstance(key,str) or not key or len(key)>200):
            raise ValueError("invalid_restaurant")
        if scope == "territory" and (not isinstance(uid,str) or not uid.isascii() or not uid.isdecimal() or len(uid)>19 or not 0<int(uid)<2**63):
            raise ValueError("invalid_territory")
        item = {"email":email_address(rule["email"]), "scope":scope, "category":category,
                "restaurant_key":key if scope=="restaurant" else "", "manager_id":str(int(uid)) if scope=="territory" else ""}
        if item not in normalized:
            normalized.append(item)
    return normalized


@routes.post("/api/control/email/settings")
async def get_settings(request):
    if not await manager(request):
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        row=await conn.fetchrow("SELECT * FROM control_email_settings WHERE id=1")
        restaurants=await conn.fetch("""SELECT key,name FROM restaurants
            WHERE COALESCE(force_status,'open') <> 'closed' AND lower(btrim(key)) <> 'office'
            AND lower(btrim(name)) <> 'офис' ORDER BY name""")
        managers=await conn.fetch("""SELECT DISTINCT u.user_id::text AS id,u.full_name AS name
            FROM restaurants r JOIN users u ON u.user_id=r.territory_manager_id
            WHERE COALESCE(r.force_status,'open') <> 'closed' AND lower(btrim(r.key)) <> 'office'
            AND lower(btrim(r.name)) <> 'офис' AND NOT COALESCE(u.is_fired,FALSE) ORDER BY u.full_name""")
        jobs=await conn.fetch("""SELECT o.id::text,o.check_id::text,o.report_revision,o.recipient,o.status,o.attempts,
            o.created_at,o.sent_at,o.error_code,r.name AS restaurant_name,v.definition->>'title' AS title
            FROM control_email_outbox o JOIN control_checks c ON c.id=o.check_id
            JOIN restaurants r ON r.key=c.restaurant_key
            JOIN control_template_versions v ON v.id=c.version_id
            WHERE COALESCE(r.force_status,'open') <> 'closed' AND lower(btrim(r.key)) <> 'office'
            AND lower(btrim(r.name)) <> 'офис' ORDER BY o.id DESC LIMIT 100""")
    from routes.control import journal_json
    return web.json_response({**settings_json(row),"restaurants":[dict(r) for r in restaurants],
        "managers":[dict(r) for r in managers],"history":[journal_json(r) for r in jobs]},headers=NO_STORE)


@routes.post("/api/control/email/settings/save")
async def save_settings(request):
    user=await manager(request)
    if not user:
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        rules=validate_settings(body)
    except (ValueError,TypeError):
        return web.json_response({"error":"invalid_settings"},status=400,headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            for rule in rules:
                if rule["scope"]=="restaurant" and not await conn.fetchval("""SELECT EXISTS(SELECT 1 FROM restaurants
                    WHERE key=$1 AND COALESCE(force_status,'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис')""",rule["restaurant_key"]):
                    return web.json_response({"error":"invalid_restaurant"},status=400,headers=NO_STORE)
                if rule["scope"]=="territory" and not await conn.fetchval("""SELECT EXISTS(SELECT 1 FROM restaurants r JOIN users u ON u.user_id=r.territory_manager_id
                    WHERE u.user_id=$1 AND NOT COALESCE(u.is_fired,FALSE) AND COALESCE(r.force_status,'open') <> 'closed'
                    AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис')""",int(rule["manager_id"])):
                    return web.json_response({"error":"invalid_territory"},status=400,headers=NO_STORE)
            row=await conn.fetchrow("""UPDATE control_email_settings SET enabled=$1,resubmit=$2,rules=$3::jsonb,
                revision=revision+1,updated_by=$4,updated_at=NOW() WHERE id=1 AND revision=$5 RETURNING *""",
                body["enabled"],body["resubmit"],json.dumps(rules,ensure_ascii=False),user["user_id"],body["revision"])
            if not row:
                return web.json_response({"error":"settings_conflict"},status=409,headers=NO_STORE)
            # Do not revive old queued deliveries when a removed recipient is re-added.
            await conn.execute("""UPDATE control_email_outbox o SET status='cancelled',
                error_code='scope_or_revision_changed',updated_at=NOW()
                WHERE o.status IN ('pending','retry') AND NOT EXISTS(
                  SELECT 1 FROM control_checks c CROSS JOIN LATERAL control_email_recipients(c,o.resubmitted) r
                  WHERE c.id=o.check_id AND c.report_revision=o.report_revision
                    AND c.completed_at IS NOT NULL AND c.report_state='active' AND r.recipient=o.recipient)""")
    return web.json_response(settings_json(row),headers=NO_STORE)


def filename(report):
    def part(value):
        value=unicodedata.normalize("NFC",str(value))
        value="".join(ch if not unicodedata.category(ch).startswith("C") and ch not in '<>:"/\\|?*' else " " for ch in value)
        return value.strip(" .")[:60].strip(" .") or "Отчёт"
    at=datetime.fromisoformat(report["completed_at"]).astimezone(ZoneInfo("Europe/Moscow"))
    return f'WOKKER — {part(report["restaurant_name"])} — {part(report["title"])} — {at:%Y-%m-%d} — {report["id"]}.pdf'


def make_message(report, pdf, recipient, sender, job):
    if not pdf.startswith(b"%PDF-") or len(pdf)>MAX_PDF:
        raise ValueError("pdf_size_or_format")
    recipient=email_address(recipient)
    sender=email_address(sender)
    title=" ".join(report["title"].split())
    restaurant=" ".join(report["restaurant_name"].split())
    at=datetime.fromisoformat(report["completed_at"]).astimezone(ZoneInfo("Europe/Moscow"))
    score="Без оценки" if report["score"] is None else f'{report["score"]:g}%'
    event="Проверка повторно завершена" if job["resubmitted"] else "Проверка завершена"
    summary=report["summary"]
    metrics=[("Соответствует",summary["passed"]),("Нарушения",summary["failed"]),("Критические",report["critical_count"])]
    url="https://wokkeruser.ru/control/operational#id="+str(int(report["id"]))
    msg=EmailMessage()
    msg["From"]=f"WOKKER CONTROL <{sender}>"
    msg["To"]=recipient
    msg["Subject"]=f"WOKKER CONTROL | {title} | {restaurant} | {score}"
    msg["Message-ID"]=f'<control-report-{job["id"]}@wokkeruser.ru>'
    msg.set_content(f"{event}\n\nДобрый день!\nРесторан: {restaurant}\nПроверка: {title}\nДата: {at:%d.%m.%Y %H:%M} МСК\nОценка: {score}\n"+
        "\n".join(f"{label}: {value}" for label,value in metrics)+f"\n\nPDF во вложении. Защищённый отчёт: {url}\nПисьмо сформировано автоматически.")
    esc=html.escape
    cells="".join(f'<td style="padding:12px;border:1px solid #e1e6ed"><strong style="font-size:21px">{value}</strong><br><span style="font-size:12px;color:#526174">{esc(label)}</span></td>' for label,value in metrics)
    msg.add_alternative(f"""<!doctype html><html lang="ru"><body style="margin:0;background:#f3f5f8;font-family:Arial,sans-serif;color:#18232f">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" style="padding:24px 12px">
    <table role="presentation" width="100%" style="max-width:620px;background:white;border-radius:12px" cellpadding="24"><tr><td>
    <div style="font-size:20px;font-weight:bold;color:#c91e2b">ВОККЕР CONTROL</div><div style="font-size:12px;color:#526174">Система операционного контроля</div>
    <h1 style="font-size:24px">{esc(event)}</h1><p>Добрый день!</p><p>В ресторане «{esc(restaurant)}» завершена проверка «{esc(title)}».</p>
    <div style="background:#18232f;color:#fff;padding:22px;border-radius:10px"><span style="font-size:12px;color:#d4dce6">ИТОГОВАЯ ОЦЕНКА</span><br><strong style="font-size:36px">{esc(score)}</strong></div>
    <table role="presentation" width="100%" cellspacing="0" style="margin:14px 0">{'<tr>'+cells+'</tr>'}</table>
    <p>Дата проверки: {at:%d.%m.%Y %H:%M} МСК<br>Отчёт № {esc(str(report['id']))} · редакция {job['report_revision']}</p>
    <p style="margin:24px 0"><a href="{esc(url,quote=True)}" style="display:inline-block;background:#c91e2b;color:white;padding:13px 20px;text-decoration:none;border-radius:7px">Посмотреть отчёт</a></p>
    <p style="font-size:13px">Полный PDF во вложении. Для просмотра онлайн требуется собственный доступ.</p>
    <hr style="border:0;border-top:1px solid #e1e6ed"><p style="font-size:12px;color:#526174">Письмо сформировано автоматически WOKKER CONTROL. Отвечать не требуется.</p>
    </td></tr></table></td></tr></table></body></html>""",subtype="html")
    msg.add_attachment(pdf,maintype="application",subtype="pdf",filename=filename(report))
    return msg


async def build_mail_report(conn,row):
    from routes.control import report_sections, group_report_photos, hide_unreviewed_report_evidence
    from routes.control_operational import build_report, compare_repeats
    definition=row["definition"]
    answers=row["answers"]
    if isinstance(definition,str): definition=json.loads(definition)
    if isinstance(answers,str): answers=json.loads(answers)
    photos=await conn.fetch("""SELECT id,question_key,octet_length(content) AS size FROM control_check_photos
        WHERE check_id=$1 ORDER BY gallery_slot,id""",row["id"])
    if len(photos)>200 or sum(p["size"] or 0 for p in photos)>40*1024*1024:
        raise ValueError("photo_limit")
    sections=report_sections(definition,answers or {},group_report_photos(photos))
    history=await conn.fetch("""SELECT c.completed_at,c.score,c.answers,
        ARRAY(SELECT p.question_key FROM control_check_photos p WHERE p.check_id=c.id) AS photo_keys
        FROM control_checks c WHERE c.report_state='active' AND c.restaurant_key=$1 AND c.version_id=$2
        AND (c.completed_at,c.id)<=($3,$4) AND c.completed_at IS NOT NULL
        ORDER BY c.completed_at DESC,c.id DESC LIMIT 5""",row["restaurant_key"],row["version_id"],row["completed_at"],row["id"])
    pending=not row["evidence_public"]
    evidence={}
    if pending:
        hide_unreviewed_report_evidence(sections)
    else:
        # One bounded query instead of a network round trip per photo.
        blobs=await conn.fetch("SELECT id,content FROM control_check_photos WHERE check_id=$1 AND id=ANY($2::bigint[])",row["id"],[p["id"] for p in photos])
        evidence={("before",str(p["id"])):bytes(p["content"]) for p in blobs}
    repeats=compare_repeats(definition,sections,history,report_sections)
    report=build_report(row,definition,sections,history,[],await conn.fetchval("SELECT NOW()"),None,repeats,include_correction_summary=False)
    report["privacy_pending"]=pending
    report["report_revision"]=row["report_revision"]
    if pending: report["photo_count"]=len(photos)
    return report,evidence


def send_mail(config,msg,recipient):
    """Retry explicit transient failures only; uncertain acceptance never auto-resends."""
    host,port,username,password,sender,mode=config
    context=ssl.create_default_context()
    client=None
    started=False
    try:
        if mode=="ssl":
            client=smtplib.SMTP_SSL(host,port,timeout=12,context=context)
        else:
            client=smtplib.SMTP(host,port,timeout=12)
            client.ehlo()
            client.starttls(context=context)
            client.ehlo()
        client.login(username,password)
        started=True
        refused=client.send_message(msg,from_addr=sender,to_addrs=[recipient])
        if refused:
            code=next(iter(refused.values()))[0]
            return ("retry" if 400<=code<500 else "failed","smtp_rejected")
        return "sent",None
    except smtplib.SMTPRecipientsRefused as exc:
        code=next(iter(exc.recipients.values()))[0]
        return ("retry" if 400<=code<500 else "failed","smtp_rejected")
    except smtplib.SMTPResponseException as exc:
        return ("retry" if 400<=exc.smtp_code<500 else "failed","smtp_rejected")
    except (OSError,smtplib.SMTPException):
        return ("unknown","smtp_acceptance_unknown") if started else ("retry","smtp_connection")
    finally:
        if client:
            try: client.close()
            except OSError: pass


async def claim(conn):
    # A worker crash after acceptance is ambiguous; never silently resend it.
    await conn.execute("""UPDATE control_email_outbox SET status='unknown',error_code='worker_interrupted',updated_at=NOW()
        WHERE status='sending' AND updated_at<NOW()-INTERVAL '10 minutes'""")
    return await conn.fetchrow("""WITH candidate AS (
        SELECT id FROM control_email_outbox WHERE status IN ('pending','retry') AND next_attempt_at<=NOW()
        ORDER BY next_attempt_at,id FOR UPDATE SKIP LOCKED LIMIT 1)
        UPDATE control_email_outbox o SET status='sending',attempts=attempts+1,updated_at=NOW()
        FROM candidate WHERE o.id=candidate.id RETURNING o.*""")


async def process_one(app,config):
    from routes.control_operational_pdf import render_operational_pdf
    from utils import wokker_staff_provider_drain as provider_drain
    if not provider_drain.smtp_can_claim():
        return False
    async with db.get_pool(app).acquire() as conn:
        async with conn.transaction():
            job=await claim(conn)
        if not job: return False
        async with conn.transaction():
            # Recheck current report, restaurant and settings immediately before send.
            # Locks serialize revocation/rework with the external delivery.
            row=await conn.fetchrow("""SELECT c.*,v.definition,v.version,r.name AS restaurant_name,
                control_guest_evidence_public(c) AS evidence_public FROM control_checks c
                JOIN restaurants r ON r.key=c.restaurant_key JOIN control_template_versions v ON v.id=c.version_id
                WHERE c.id=$1 AND c.report_state='active' AND c.completed_at IS NOT NULL
                AND c.report_revision=$2 AND COALESCE(r.force_status,'open') <> 'closed'
                AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис' FOR SHARE OF c,r""",job["check_id"],job["report_revision"])
            await conn.fetchrow("SELECT id FROM control_email_settings WHERE id=1 FOR SHARE")
            current=await conn.fetchrow("SELECT status FROM control_email_outbox WHERE id=$1 FOR UPDATE",job["id"])
            if not current or current["status"]!="sending": return True
            allowed=row and await conn.fetchval("""SELECT EXISTS(SELECT 1 FROM control_checks c
                CROSS JOIN LATERAL control_email_recipients(c,$2) r WHERE c.id=$1 AND r.recipient=$3)""",job["check_id"],job["resubmitted"],job["recipient"])
            if not allowed:
                status,error="cancelled","scope_or_revision_changed"
            else:
                try:
                    started=time.monotonic()
                    report,evidence=await build_mail_report(conn,row)
                    read_ms=round((time.monotonic()-started)*1000)
                    pdf=await asyncio.to_thread(render_operational_pdf,report,evidence)
                    message=await asyncio.to_thread(make_message,report,pdf,job["recipient"],config[4],job)
                    logging.info('CONTROL email preparation: read_ms=%d total_ms=%d',read_ms,round((time.monotonic()-started)*1000))
                except (ValueError,TypeError,KeyError):
                    status,error="failed","pdf_generation"
                else:
                    send_started=time.monotonic()
                    status,error=await provider_drain.smtp_call(
                        lambda: asyncio.to_thread(send_mail,config,message,job["recipient"]))
                    logging.info('CONTROL email SMTP: status=%s elapsed_ms=%d',status,round((time.monotonic()-send_started)*1000))
            if status=="retry" and job["attempts"]>=MAX_ATTEMPTS:
                status,error="failed","attempt_limit"
            try:
                await conn.execute("""UPDATE control_email_outbox SET status=$2,error_code=$3,updated_at=NOW(),
                    sent_at=CASE WHEN $2='sent' THEN NOW() ELSE sent_at END,
                    next_attempt_at=NOW()+($4::integer*INTERVAL '1 second') WHERE id=$1""",
                    job["id"],status,error,min(3600,30*2**job["attempts"]))
            except BaseException:
                provider_drain.smtp_uncertain_finish()
                raise
    return True


async def email_worker(app):
    from utils import wokker_staff_provider_drain as provider_drain
    while True:
        try:
            config=smtp_config()
            processed=await process_one(app,config) if config else False
        except asyncio.CancelledError:
            provider_drain.smtp_uncertain_finish()
            raise
        except Exception:
            provider_drain.smtp_uncertain_finish()
            # Do not log recipients, credentials, SMTP response text or PDF bytes.
            logging.error("CONTROL email worker failed; interrupted deliveries require review")
            processed=False
        await asyncio.sleep(0.5 if processed else 2)
