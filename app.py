import os
import asyncio
import signal
import logging
import gzip
import re
import traceback
import json
import time
from datetime import datetime, date
from decimal import Decimal
from email.utils import formatdate
from pathlib import Path
from aiohttp import web

import config
from db import init_pool, close_pool, get_conn, get_pool, init_async_pool, close_async_pool
from middleware.cache import clear_cache
from utils.auth_helpers import _sync_get_session_user, _sync_get_user
from utils.security import hash_password
from utils import employee_auth_pool
from utils.wokker_favicon import with_favicon_source
from utils.wokker_fcm_preflight import firebase_preflight_context
from utils.wokker_owner_news_server_test import owner_news_test_context
from utils.wokker_notification_db_preflight import news_db_preflight_context
from utils.wokker_notification_startup import notification_startup
from utils import wokker_staff_provider_drain as staff_provider_drain
from utils.wokker_notification_schedule_startup import schedule_notification_startup
from utils.wokker_notification_ios_runtime import ios_notification_startup

# ============= START TIME =============
START_TIME = time.time()

# ============= SENTRY INIT =============
if config.SENTRY_DSN:
    import sentry_sdk
    sentry_sdk.init(
        dsn=config.SENTRY_DSN,
        traces_sample_rate=0.1,
        environment=config.APP_ENV,
        release="app@1.2.0",
        send_default_pii=False,
        max_request_body_size="never",
        include_local_variables=False,
    )
    logging.info("📡 Sentry initialized")


# ============= JSON SERIALIZER FIX =============
def _json_default(obj):
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _json_dumps(data):
    return json.dumps(data, ensure_ascii=False, default=_json_default)


_orig_json_response = web.json_response


def _safe_json_response(data=None, *args, **kwargs):
    kwargs.setdefault("dumps", _json_dumps)
    return _orig_json_response(data, *args, **kwargs)


web.json_response = _safe_json_response

# ============= ИМПОРТ ВСЕХ РОУТОВ =============
from routes.auth import routes as auth_routes
from routes.users import routes as users_routes
from routes.iiko_identity_review import register_iiko_identity_review
from routes.employee_first_login import routes as employee_first_login_routes
from routes.medbooks import routes as medbooks_routes
from routes.mobile_medbook_grants import routes as mobile_medbook_grant_routes
from routes.timesheet import routes as timesheet_routes
from routes.timesheet_payments import routes as timesheet_payment_routes
from routes.content import routes as content_routes
from routes.core import routes as core_routes
from routes.notification_positions import routes as notification_position_routes
from routes.stoplists_draft import routes as stoplists_draft_routes
from routes.academy import routes as academy_routes
from routes.sales import _recalc_summary as sales_recalc_summary, _save_records as sales_save_records
from routes.sales import routes as sales_routes, IIKO_CHECK_HISTORY, close_iiko_check_history
from routes.sales_rating_products import init_catalogue
from utils import iiko_rating_worker, iiko_sales, iiko_sales_check_history, iiko_sales_worker, sales_telegram_schedule, telegram_group_reminders
from routes import telegram_group_reminders as telegram_reminder_routes
from routes import vendor_reviews as vendor_review_routes
from routes import yandex_ratings as yandex_rating_routes
from routes import yandex_collector as yandex_collector_routes
from utils import vendor_review_worker, yandex_db
from routes.control import (
    GUEST_WORKSPACE_PATH, portal_guest_document_allowed, routes as control_routes, schedule_worker,
)
from routes.control_email import routes as control_email_routes, email_worker
from routes.schedule import routes as schedule_routes
from routes.procurement import routes as procurement_routes
from routes.portal_pilot import primary_portal_page, register_portal_pilot
from routes.wokker_native import register_wokker_native
from routes.portal_original import SALES_WORKSPACE, SALES_WORKSPACE_RETURN, employee_document, original_document, retire_pilot_documents
from routes.portal_launch import browser_portal_gate, launch_module, return_from_sales

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")


# ============= МИГРАЦИИ БАЗЫ ДАННЫХ =============
def run_migrations():
    """Автоматически добавляет нужные колонки в БД при старте и создает папку uploads."""
    try:
        base_dir = "/data" if os.path.exists("/data") else os.path.dirname(os.path.abspath(__file__))
        upload_dir = os.path.join(base_dir, "uploads")
        os.makedirs(upload_dir, exist_ok=True)
        logging.info(f"✅ Папка для загрузок проверена/создана: {upload_dir}")

        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", (764250931,))
                migrations = Path(__file__).resolve().parent / "database"
                cur.execute((migrations / "000_create_core_tables.sql").read_text(encoding="utf-8"))
                # Timesheet
                cur.execute("ALTER TABLE timesheet_records ADD COLUMN IF NOT EXISTS restaurant_key TEXT;")
                cur.execute("ALTER TABLE timesheet_records ADD COLUMN IF NOT EXISTS start_time TIME;")
                cur.execute("ALTER TABLE timesheet_records ADD COLUMN IF NOT EXISTS end_time TIME;")
                
                # Users
                cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS personnel_number VARCHAR(50);")
                
                # News & Standards (колонки, которых не хватало)
                cur.execute("ALTER TABLE news ADD COLUMN IF NOT EXISTS author_id BIGINT REFERENCES users(user_id);")
                cur.execute("ALTER TABLE news ADD COLUMN IF NOT EXISTS level TEXT DEFAULT 'normal';")
                cur.execute("ALTER TABLE news ADD COLUMN IF NOT EXISTS publish_at TIMESTAMPTZ;")
                
                cur.execute("ALTER TABLE standards ADD COLUMN IF NOT EXISTS author_id BIGINT REFERENCES users(user_id);")
                cur.execute("ALTER TABLE standards ADD COLUMN IF NOT EXISTS number TEXT;")
                cur.execute("ALTER TABLE standards ADD COLUMN IF NOT EXISTS group_name TEXT;")
                cur.execute("ALTER TABLE standards ADD COLUMN IF NOT EXISTS content_type TEXT DEFAULT 'text';")
                cur.execute("ALTER TABLE standards ADD COLUMN IF NOT EXISTS content_data JSONB;")
                cur.execute("ALTER TABLE standards ADD COLUMN IF NOT EXISTS image_url TEXT;")
                cur.execute("ALTER TABLE standards ADD COLUMN IF NOT EXISTS file_name TEXT;")

                # Compatibility with pre-existing news, standards and certification tables.
                cur.execute((migrations / "003_content_schema_compat.sql").read_text(encoding="utf-8"))

                # Payments
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS payments (
                        id SERIAL PRIMARY KEY,
                        user_id BIGINT REFERENCES users(user_id) ON DELETE CASCADE,
                        amount NUMERIC(10,2) NOT NULL,
                        comment TEXT NOT NULL,
                        payment_date DATE DEFAULT CURRENT_DATE,
                        created_at TIMESTAMPTZ DEFAULT NOW(),
                        created_by BIGINT,
                        record_type TEXT DEFAULT 'payout',
                        status TEXT DEFAULT 'approved',
                        proposed_by_name TEXT,
                        approved_by_name TEXT
                    )
                """)
                cur.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS record_type TEXT DEFAULT 'payout';")
                cur.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'approved';")
                cur.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS proposed_by_name TEXT;")
                cur.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS approved_by_name TEXT;")

                # Position rates
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS position_rates (
                        position_name TEXT PRIMARY KEY,
                        rate NUMERIC DEFAULT 0
                    )
                """)

                # Индексы
                cur.execute("CREATE INDEX IF NOT EXISTS idx_web_sessions_token ON web_sessions(token);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_users_login ON users(LOWER(login));")
                cur.execute("DROP INDEX IF EXISTS idx_timesheet_records_date;")
                cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_timesheet_records_uniq ON timesheet_records(user_id, work_date);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_news_status ON news(status);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_standards_status ON standards(status);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_payments_date ON payments(payment_date, status);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_payments_user_date ON payments(user_id, payment_date);")
                
                cur.execute((migrations / "002_create_sales_tables.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "004_sales_order_type_settings.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "005_sales_sessions.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "006_timesheet_sessions.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "007_attendance_imports.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "008_timesheet_approval.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "009_timesheet_approval_locks.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "010_timesheet_accrual_snapshots.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "011_timesheet_rounding_settings.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "012_timesheet_individual_rates.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "013_timesheet_daily_snapshots.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "014_timesheet_rate_backfill.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "015_attendance_matching.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "016_attendance_partial_reports.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "017_attendance_archive_lookup.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "018_timesheet_kol.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "019_timesheet_payment_registers.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "020_timesheet_legacy_payout_periods.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "021_timesheet_cell_edits.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "022_timesheet_payment_policy_hold.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "024_timesheet_tu_approval.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "025_timesheet_supplement_workflow.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "026_timesheet_finance_directories.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "027_timesheet_workspace_settings.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "007_control_sessions.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "008_control_templates.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "009_control_checks.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "010_control_task_history.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "011_control_haccp.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "012_control_schedules.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "013_control_documents.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "014_control_photos.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "015_control_task_photos.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "016_control_guest.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "017_control_notifications.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "018_control_guest_identity_history.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "019_control_query_indexes.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "020_control_check_drafts.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "020_control_mobile_sessions.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "021_control_check_drafts.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "022_control_session_revocation.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "023_control_private_drafts.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "024_control_guest_report_review.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "025_control_immediate_evidence.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "026_control_photo_gallery.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "027_control_report_management.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "028_control_self_start.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "029_control_receipts.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "030_control_email.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "031_control_draft_receipts.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "032_control_receipt_uploads.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "023_sales_daily_plans.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "033_admin_platform_grants.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "034_medbook_test_rules.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "035_control_photo_gallery_capacity.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "036_sales_iiko_pilot.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "037_restaurant_integrations.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "038_sales_daily_report_settings.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "039_sales_iiko_card_profiles.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "040_sales_iiko_unknown_metrics.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "041_sales_hall_plans.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "042_sales_iiko_replaced_records.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "043_schedule.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "044_sales_rating_goals.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "045_sales_rating_products.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "046_sales_rating_facts.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "047_sales_telegram_demo.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "048_sales_telegram_schedule.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "049_sales_plan_hall_methods.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "050_telegram_group_reminders.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "051_sales_rating_attempt.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "052_admin_office_employee.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "053_sales_manual_turnover.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "054_supplier_orders.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "055_procurement_item_blocks.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "057_procurement_dispatch.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "058_mobile_staff_assignment.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "059_procurement_admin_workspace.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "060_procurement_territory_matrix.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "061_procurement_order_cancellation.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "062_procurement_replacement_orders.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "063_mobile_medbooks_audit.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "064_mobile_medbook_grants.sql").read_text(encoding="utf-8"))
                cur.execute((migrations / "066_mobile_medbook_flagged_specialist.sql").read_text(encoding="utf-8"))
                cur.execute("SELECT 1 FROM users LIMIT 1")
                if cur.fetchone() is None:
                    if not config.LOGIN_RE.fullmatch(config.ADMIN_LOGIN):
                        raise ValueError("Некорректный формат ADMIN_LOGIN")
                    cur.execute(
                        "INSERT INTO users (login, password_hash, full_name, is_admin, is_super_admin) "
                        "VALUES (%s, %s, %s, TRUE, TRUE)",
                        (config.ADMIN_LOGIN, hash_password(config.ADMIN_PASSWORD), "Администратор"),
                    )
        logging.info("Миграции БД завершены")
    except Exception:
        logging.exception("Ошибка миграции БД")
        raise


# ============= MIDDLEWARES =============

@web.middleware
async def error_middleware(request, handler):
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except employee_auth_pool.Unavailable:
        return web.json_response({"error": "login_temporarily_unavailable"}, status=503,
                                 headers={"Cache-Control": "no-store"})
    except Exception as e:
        if config.APP_ENV == "production":
            log_production_failure(request, e)
        else:
            logging.error(
                "Unhandled %s %s: %s\n%s",
                request.method, request.path, type(e).__name__, traceback.format_exc()
            )
        detail = str(e)[:200] if config.APP_ENV != "production" else "Internal Server Error"
        return web.json_response({"error": "internal", "detail": detail}, status=500)


_GZIP_TYPES = (
    "application/json", "text/plain", "text/html", "text/css",
    "application/javascript", "image/svg+xml",
)


def _accepts_gzip(request):
    """Honor explicit exclusions and exact content-coding names (RFC qvalues)."""
    qualities = {}
    for value in request.headers.getall("Accept-Encoding", []):
        for item in value.split(","):
            coding, *parameters = (part.strip().lower() for part in item.split(";"))
            if coding not in ("gzip", "*"):
                continue
            quality = 1.0
            if parameters:
                # A malformed or ambiguous weight must not enable an encoding.
                weight = parameters[0].partition("=")
                q = weight[2].strip()
                if (len(parameters) != 1 or weight[0].strip() != "q"
                        or weight[1] != "=" or not re.fullmatch(r"(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)", q)):
                    quality = 0.0
                else:
                    quality = float(q)
            qualities[coding] = min(qualities.get(coding, 1.0), quality)
    return qualities.get("gzip", qualities.get("*", 0.0)) > 0


def _vary_accept_encoding(response):
    vary = response.headers.getall("Vary", [])
    tokens = {part.strip().casefold() for value in vary for part in value.split(",")}
    if "*" not in tokens and "accept-encoding" not in tokens:
        if vary:
            response.headers["Vary"] = ", ".join([*vary, "Accept-Encoding"])
        else:
            response.headers["Vary"] = "Accept-Encoding"


@web.middleware
async def gzip_middleware(request, handler):
    response = await handler(request)
    body = getattr(response, "body", None)
    if (body is not None and len(body) > 500
            and not response.headers.get("Content-Encoding")
            and response.content_type in _GZIP_TYPES):
        # Both the identity and encoded representations vary. Preserve Cookie,
        # User-Agent and any other selectors declared by the endpoint.
        _vary_accept_encoding(response)
        if not _accepts_gzip(request):
            return response

        body_bytes = body.encode('utf-8') if isinstance(body, str) else body
        try:
            compressed = gzip.compress(body_bytes, compresslevel=6)
            if len(compressed) < len(body_bytes):
                response.body = compressed
                response.headers["Content-Encoding"] = "gzip"
                if "Content-Length" in response.headers:
                    del response.headers["Content-Length"]
        except Exception as e:
            if config.APP_ENV == "production":
                log_production_compression_failure(request, e)
            else:
                logging.warning(f"Gzip compression failed: {e}")
    return response


@web.middleware
async def security_headers_middleware(request, handler):
    response = await handler(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    csp = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: https://images.unsplash.com; "
        "connect-src 'self' https://fonts.googleapis.com; "
        "frame-ancestors 'none'; child-src 'none';"
    )
    if request.path == "/":
        csp += " worker-src 'self';"
    if request.path == SALES_WORKSPACE and response.status == 200:
        response.headers["Referrer-Policy"] = "same-origin"
    if request.path in ("/control/mobile", "/control/mobile/", GUEST_WORKSPACE_PATH):
        # Authenticated evidence is rendered from same-document object URLs.
        csp = csp.replace("img-src 'self' data:", "img-src 'self' data: blob:")
    if request.path in ("/control/operational", "/orders", "/orders/", "/portal-pilot/orders"):
        csp = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; "
               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self';")
        response.headers["Referrer-Policy"] = "no-referrer"
    if request.path in ("/first-login", "/first-login/change"):
        csp = ("default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; "
               "frame-ancestors 'none'; base-uri 'none'; form-action 'self';")
        response.headers["Referrer-Policy"] = "no-referrer"
    if request.path in {"/mobile/medbooks", "/medbooks"}:
        csp = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
               "frame-ancestors 'none'; base-uri 'none'; form-action 'none';")
    if (request.path in {"/mobile/medbooks", "/medbooks"}
            or request.path.startswith(("/api/portal/employee/medbooks/", "/api/portal/employee/mobile/medbooks/",
                                        "/api/wokker/native/v1/medbooks/"))):
        response.headers["Referrer-Policy"] = "no-referrer"
    if request.path == "/telegram/reminders":
        # Telegram Web may embed the Mini App. Only this public shell allows those origins.
        response.headers.pop("X-Frame-Options", None)
        csp = ("default-src 'none'; script-src 'self' https://telegram.org; "
               "style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; "
               "form-action 'none'; frame-ancestors https://web.telegram.org;")
    if request.path not in {"/", "/mobile", "/mobile/team", "/mobile/news", "/mobile/standards", "/mobile/directory", "/mobile/profile", "/mobile/control", "/portal-pilot", "/portal-pilot/sales", "/portal-pilot/control", "/sales/mobile"} or "Content-Security-Policy" not in response.headers:
        response.headers["Content-Security-Policy"] = csp
    if response.content_type == "text/html":
        response.headers["Content-Security-Policy"] = with_favicon_source(response.headers["Content-Security-Policy"])
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


from middleware.logging_middleware import (
    log_production_compression_failure, log_production_failure, request_logging_middleware,
)
from middleware.rate_limit import api_rate_middleware

# ============= STATIC FILE SERVING =============
_INDEX_CACHE = {"data": None, "mtime": 0.0}
_ADMIN_CACHE = {"data": None, "mtime": 0.0}
_ACADEMY_CACHE = {"data": None, "mtime": 0.0}
_TIMESHEET_CACHE = {"data": None, "mtime": 0.0}
_SALES_CACHE = {"data": None, "mtime": 0.0}
_STATIC_FILES_CACHE = {}


def _serve_file(name, cache):
    """Ищет файл сначала в frontend/, потом в корне проекта."""
    base = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(base, "frontend", name),
        os.path.join(base, name),
    ]
    p = None
    for c in candidates:
        if os.path.exists(c):
            p = c
            break
    if not p:
        return None, 0
    try:
        mtime = os.stat(p).st_mtime
        if cache["data"] is None or cache["mtime"] != mtime:
            with open(p, "rb") as f:
                cache["data"] = f.read()
            cache["mtime"] = mtime
        return cache["data"], mtime
    except OSError:
        return None, 0


async def _handle_html(name, cache):
    data, mtime = _serve_file(name, cache)
    if not data:
        return web.Response(text=f"{name} not found", status=404)
    return web.Response(
        body=data,
        content_type="text/html",
        charset="utf-8",
        headers={"Last-Modified": formatdate(mtime, usegmt=True)},
    )


async def handle_index(request):
    portal_page = primary_portal_page(request)
    if portal_page is not None:
        return portal_page
    return await _handle_html("index.html", _INDEX_CACHE)


async def handle_admin_page(request):
    original = await original_document(request, "admin")
    if original is not None:
        return original
    return await _handle_html("admin.html", _ADMIN_CACHE)


async def handle_academy_page(request):
    original = await original_document(request, "academy")
    if original is not None:
        return original
    return await _handle_html("academy.html", _ACADEMY_CACHE)


async def handle_timesheet_page(request):
    original = await original_document(request, "time")
    if original is not None:
        return original
    return await _handle_html("timesheet.html", _TIMESHEET_CACHE)


async def handle_sales_page(request):
    original = await original_document(request, "sales")
    if original is not None:
        return original
    return await _handle_html("sales.html", _SALES_CACHE)


async def handle_admin_css(request):
    data, mtime = _serve_file(
        "admin.css",
        _STATIC_FILES_CACHE.setdefault("admin.css", {"data": None, "mtime": 0.0})
    )
    if not data:
        return web.Response(text="admin.css not found", status=404)
    return web.Response(
        body=data,
        content_type="text/css",
        charset="utf-8",
        headers={
            "Cache-Control": "public, max-age=31536000",
            "Last-Modified": formatdate(mtime, usegmt=True),
        }
    )


async def handle_admin_js(request):
    data, mtime = _serve_file(
        "admin.js",
        _STATIC_FILES_CACHE.setdefault("admin.js", {"data": None, "mtime": 0.0})
    )
    if not data:
        return web.Response(text="admin.js not found", status=404)
    return web.Response(
        body=data,
        content_type="application/javascript",
        charset="utf-8",
        headers={
            "Cache-Control": "public, max-age=3600",
            "Last-Modified": formatdate(mtime, usegmt=True),
        }
    )


async def handle_admin_stoplists_draft_js(request):
    return await _send_static_file("admin-stoplists-draft.js", "application/javascript")


async def handle_admin_soft_depth_css(request):
    return await _send_static_file("admin-soft-depth.css", "text/css")


async def handle_admin_dashboard_soft_depth_js(request):
    return await _send_static_file("admin-dashboard-soft-depth.js", "application/javascript")


async def handle_admin_iiko_same_point_js(request):
    return await _send_static_file("admin-iiko-same-point-review.js", "application/javascript")


async def handle_admin_iiko_identity_js(request):
    return await _send_static_file("admin-iiko-identity-review.js", "application/javascript")


async def handle_sales_css(request):
    data, mtime = _serve_file(
        "sales.css",
        _STATIC_FILES_CACHE.setdefault("sales.css", {"data": None, "mtime": 0.0})
    )
    if not data:
        return web.Response(text="sales.css not found", status=404)
    return web.Response(
        body=data,
        content_type="text/css",
        charset="utf-8",
        headers={
            "Cache-Control": "public, max-age=31536000",
            "Last-Modified": formatdate(mtime, usegmt=True),
        }
    )


async def handle_sales_js(request):
    data, mtime = _serve_file(
        "sales.js",
        _STATIC_FILES_CACHE.setdefault("sales.js", {"data": None, "mtime": 0.0})
    )
    if not data:
        return web.Response(text="sales.js not found", status=404)
    return web.Response(
        body=data,
        content_type="application/javascript",
        charset="utf-8",
        headers={
            "Cache-Control": "public, max-age=3600",
            "Last-Modified": formatdate(mtime, usegmt=True),
        }
    )


async def _send_static_file(name, content_type):
    if name not in _STATIC_FILES_CACHE:
        _STATIC_FILES_CACHE[name] = {"data": None, "mtime": 0.0}
    data, mtime = _serve_file(name, _STATIC_FILES_CACHE[name])
    if not data:
        return web.Response(status=404)
    kwargs = {"body": data, "content_type": content_type}
    if content_type.startswith("text/") or content_type in ("application/javascript", "application/manifest+json"):
        kwargs["charset"] = "utf-8"
    kwargs["headers"] = {"Last-Modified": formatdate(mtime, usegmt=True)}
    return web.Response(**kwargs)


async def handle_sales_v47_css(request):
    return await _send_static_file("sales-v47.css", "text/css")


async def handle_timesheet_js(request):
    return await _send_static_file("timesheet.js", "application/javascript")


async def handle_portal_icon(request):
    return await _send_static_file(request.match_info["filename"], "image/png")


async def handle_portal_mobile_manifest(request):
    return await _send_static_file("portal-mobile.webmanifest", "application/manifest+json")


async def handle_manifest(request):
    return await _send_static_file("manifest.json", "application/manifest+json")


async def handle_sw(request):
    response = await _send_static_file("sw.js", "application/javascript")
    response.headers["Cache-Control"] = "no-cache"
    return response


async def handle_icon192(request):
    return await _send_static_file("icon-192.svg", "image/svg+xml")


async def handle_icon512(request):
    return await _send_static_file("icon-512.svg", "image/svg+xml")


async def handle_icon192_png(request):
    return await _send_static_file("icon-192.png", "image/png")


async def handle_icon512_png(request):
    return await _send_static_file("icon-512.png", "image/png")


async def handle_screenshot(request):
    return await _send_static_file("screenshot1.png", "image/png")


async def handle_assetlinks(request):
    return await _send_static_file(".well-known/assetlinks.json", "application/json")


async def handle_favicon(request):
    return await _send_static_file("wokker-winter-favicon.ico", "image/x-icon")


# ============= HEALTH CHECK =============
async def handle_health(request):
    db_status = "ok"
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
    except Exception as e:
        db_status = f"error: {str(e)[:100]}"

    status = "healthy" if db_status == "ok" else "degraded"
    return web.json_response({
        "status": status,
        "database": db_status,
        "uptime": round(time.time() - START_TIME, 1),
        "version": "1.2.0",
        "env": config.APP_ENV,
    })


async def handle_readiness(request):
    """Bounded HTTP/async PostgreSQL readiness; not worker/provider readiness."""
    pool = get_pool(request.app)
    ready = False
    if pool is not None and staff_provider_drain.readiness_ok():
        try:
            # Pool release inherits the acquisition timeout. Avoid blocking
            # the event loop (the legacy /api/health contract is unchanged).
            async with pool.acquire(timeout=0.75) as conn:
                ready = await conn.fetchval("SELECT 1", timeout=0.75) == 1
        except Exception:
            # No exception, DB address or credentials in the public probe.
            ready = False
    ready = ready and staff_provider_drain.readiness_ok()
    return web.json_response({"status": "ready" if ready else "not_ready"},
                             status=200 if ready else 503,
                             headers={"Cache-Control": "no-store"})


# ============= СКАЧИВАНИЕ ФАЙЛОВ (API) =============
async def handle_download(request):
    token = (
        request.query.get('webToken')
        or request.query.get('token')
        or ''
    )
    if not token:
        auth_header = request.headers.get('Authorization')
        if auth_header and auth_header.startswith('Bearer '):
            token = auth_header.split(' ', 1)[1]
        if not token:
            token = request.headers.get('X-Token') or ''

    if not token:
        return web.Response(status=401, text="Unauthorized: No token provided")

    user_id = await asyncio.to_thread(_sync_get_session_user, token)
    if not user_id:
        return web.Response(status=401, text="Unauthorized: invalid token")

    user = await asyncio.to_thread(_sync_get_user, user_id)
    if not user or user.get("is_fired"):
        return web.Response(status=403, text="Forbidden")

    filename = request.match_info.get('filename')
    safe_filename = os.path.basename(filename)

    base_dir = "/data" if os.path.exists("/data") else os.path.dirname(os.path.abspath(__file__))
    upload_dir = os.path.join(base_dir, "uploads")
    filepath = os.path.join(upload_dir, safe_filename)

    real_upload_dir = os.path.realpath(upload_dir)
    real_filepath = os.path.realpath(filepath)
    if not real_filepath.startswith(real_upload_dir + os.sep):
        logging.warning(f"Path traversal attempt: {filename}")
        return web.Response(status=403, text="Forbidden")

    if not os.path.exists(filepath):
        return web.Response(status=404, text="File not found")

    return web.FileResponse(filepath)


# ============= APP SETUP =============
app = web.Application(
    middlewares=[
        error_middleware,
        request_logging_middleware,
        api_rate_middleware,
        gzip_middleware,
        security_headers_middleware,
        browser_portal_gate,
        retire_pilot_documents,
    ],
    client_max_size=20 * 1024 * 1024,
)

app.add_routes(auth_routes)
app.add_routes(users_routes)
register_iiko_identity_review(app)
app.add_routes(employee_first_login_routes)
app.add_routes(medbooks_routes)
app.add_routes(mobile_medbook_grant_routes)
app.add_routes(timesheet_routes)
app.add_routes(timesheet_payment_routes)
app.add_routes(content_routes)
app.add_routes(core_routes)
app.add_routes(notification_position_routes)
app.add_routes(stoplists_draft_routes)
app.add_routes(academy_routes)
init_catalogue(app)
app[IIKO_CHECK_HISTORY] = iiko_sales_check_history.Job()
app.cleanup_ctx.append(firebase_preflight_context())
app.cleanup_ctx.append(owner_news_test_context())
app.cleanup_ctx.append(news_db_preflight_context())
app.cleanup_ctx.append(staff_provider_drain.cleanup_context)
app.on_shutdown.append(staff_provider_drain.begin_shutdown)
app.cleanup_ctx.append(notification_startup())
app.cleanup_ctx.append(schedule_notification_startup())
app.cleanup_ctx.append(ios_notification_startup())
from routes.schedule_iiko_network import roster_warm_context
app.cleanup_ctx.append(roster_warm_context)
from utils.iiko_gate_provision_once import provision_once_context
app.cleanup_ctx.append(provision_once_context)
app.on_cleanup.append(close_iiko_check_history)
app.cleanup_ctx.append(employee_auth_pool.context)
app.add_routes(sales_routes)
app.add_routes(telegram_reminder_routes.routes)
app.add_routes(vendor_review_routes.routes)
if os.getenv("WOKKER_VENDOR_V1_EXCEPTION_ADMIN") == "1":
    from routes import vendor_exceptions_v1
    vendor_exceptions_v1.mount(app)
app.add_routes(yandex_rating_routes.routes)
app.add_routes(yandex_collector_routes.routes)
app.add_routes(control_routes)
app.add_routes(control_email_routes)
app.add_routes(schedule_routes)
app.add_routes(procurement_routes)

register_portal_pilot(app)
register_wokker_native(app)
app.router.add_post('/api/portal/launch', launch_module)

app.router.add_get("/", handle_index)
app.router.add_get("/employer", employee_document)
app.router.add_get("/employer/", employee_document)
async def handle_schedule_page(request):
    original = await original_document(request, "schedule")
    if original is not None:
        return original
    return await _handle_html("schedule.html", _STATIC_FILES_CACHE.setdefault("schedule.html", {"data": None, "mtime": 0.0}))


async def handle_schedule_css(request):
    response = await _send_static_file("schedule.css", "text/css")
    response.headers["Cache-Control"] = "no-store"
    return response


async def handle_schedule_js(request):
    response = await _send_static_file("schedule.js", "application/javascript")
    response.headers["Cache-Control"] = "no-store"
    return response


async def handle_orders_page(request):
    original = await original_document(request, "orders")
    if original is not None:
        return original
    return await _handle_html("procurement.html", _STATIC_FILES_CACHE.setdefault("procurement.html", {"data": None, "mtime": 0.0}))


async def handle_orders_asset(request):
    asset = request.match_info["asset"]
    mime = {"css": "text/css", "js": "application/javascript"}[asset]
    response = await _send_static_file(f"procurement.{asset}", mime)
    response.headers["Cache-Control"] = "no-store"
    return response


app.router.add_get("/orders", handle_orders_page)
app.router.add_get("/orders/", handle_orders_page)
app.router.add_get(r"/orders.{asset:css|js}", handle_orders_asset)

app.router.add_get("/schedule", handle_schedule_page)
app.router.add_get("/schedule/", handle_schedule_page)
app.router.add_get("/schedule.css", handle_schedule_css)
app.router.add_get("/schedule.js", handle_schedule_js)

app.router.add_get("/admin", handle_admin_page)
app.router.add_get("/admin/", handle_admin_page)
app.router.add_get("/admin.css", handle_admin_css)
app.router.add_get("/admin.js", handle_admin_js)
app.router.add_get("/admin-stoplists-draft.js", handle_admin_stoplists_draft_js)
app.router.add_get("/admin-soft-depth.css", handle_admin_soft_depth_css)
app.router.add_get("/admin-dashboard-soft-depth.js", handle_admin_dashboard_soft_depth_js)
app.router.add_get("/admin-iiko-same-point-review.js", handle_admin_iiko_same_point_js, allow_head=False)
app.router.add_get("/admin-iiko-identity-review.js", handle_admin_iiko_identity_js, allow_head=False)
app.router.add_get("/academy", handle_academy_page)
app.router.add_get("/academy/", handle_academy_page)
app.router.add_get("/timesheet", handle_timesheet_page)
app.router.add_get("/timesheet/", handle_timesheet_page)
app.router.add_get("/timesheet.js", handle_timesheet_js)
async def handle_control_page(request):
    original = await original_document(request, "control")
    if original is not None:
        return original
    return await _handle_html("control.html", _STATIC_FILES_CACHE.setdefault("control.html", {"data": None, "mtime": 0.0}))

async def handle_control_css(request):
    return await _send_static_file("control.css", "text/css")

async def handle_control_js(request):
    return await _send_static_file("control.js", "application/javascript")

app.router.add_get("/control.css", handle_control_css)
async def handle_control_mobile_js(request):
    return await _send_static_file("control-mobile.js", "application/javascript")

app.router.add_get("/control-mobile.js", handle_control_mobile_js)
app.router.add_get("/control.js", handle_control_js)
app.router.add_get("/control", handle_control_page)
app.router.add_get("/control/", handle_control_page)

async def handle_control_mobile_page(request):
    response = await _handle_html("control-mobile-v3.html", _STATIC_FILES_CACHE.setdefault("control-mobile-v3.html", {"data": None, "mtime": 0.0}))
    response.headers["Cache-Control"] = "no-store"
    return response

async def handle_control_guest_workspace(request):
    if not await portal_guest_document_allowed(request):
        return web.Response(status=303, headers={"Location": "/", "Cache-Control": "no-store"})
    response = await handle_control_mobile_page(request)
    if response.status != 200:
        return response
    response.body = response.body.replace(b"<body>", b"<body data-control-guest-entry>", 1).replace(
        b"control-mobile-v3.js?v=wokker-control-journal-3",
        b"control-mobile-v3.js?v=wokker-control-guest-entry-2", 1,
    )
    return response


async def handle_control_mobile_v3_css(request):
    return await _send_static_file("control-mobile-v3.css", "text/css")

async def handle_control_mobile_v3_js(request):
    response = await _send_static_file("control-mobile-v3.js", "application/javascript")
    response.headers["Cache-Control"] = "no-store"
    return response

app.router.add_get(GUEST_WORKSPACE_PATH, handle_control_guest_workspace, allow_head=False)
app.router.add_get("/control/mobile", handle_control_mobile_page)
app.router.add_get("/control/mobile/", handle_control_mobile_page)
app.router.add_get("/control-mobile-v3.css", handle_control_mobile_v3_css)
app.router.add_get("/control-mobile-v3.js", handle_control_mobile_v3_js)

async def handle_control_mobile_manifest(request):
    return await _send_static_file("control-mobile.webmanifest", "application/manifest+json")

async def handle_control_mobile_sw(request):
    response = await _send_static_file("control-mobile-sw.js", "application/javascript")
    response.headers["Cache-Control"] = "no-cache"
    return response

async def handle_control_mobile_pwa_js(request):
    return await _send_static_file("control-mobile-pwa.js", "application/javascript")

async def handle_control_icon192(request):
    return await _send_static_file("control-icon-192.png", "image/png")

async def handle_control_icon512(request):
    return await _send_static_file("control-icon-512.png", "image/png")

app.router.add_get("/control-mobile.webmanifest", handle_control_mobile_manifest)
app.router.add_get("/control-mobile-sw.js", handle_control_mobile_sw)
app.router.add_get("/control-mobile-pwa.js", handle_control_mobile_pwa_js)
app.router.add_get("/control-icon-192.png", handle_control_icon192)
app.router.add_get("/control-icon-512.png", handle_control_icon512)

async def handle_control_report_js(request):
    return await _send_static_file("control-report-v3.js", "application/javascript")

async def handle_control_report_css(request):
    return await _send_static_file("control-report-v3.css", "text/css")

app.router.add_get("/control-report-v3.js", handle_control_report_js)
app.router.add_get("/control-report-v3.css", handle_control_report_css)

async def handle_control_operational_page(request):
    response = await _handle_html("control-operational.html", _STATIC_FILES_CACHE.setdefault("control-operational.html", {"data": None, "mtime": 0.0}))
    response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    return response

async def handle_control_operational_js(request):
    return await _send_static_file("control-operational.js", "application/javascript")

async def handle_control_operational_css(request):
    return await _send_static_file("control-operational.css", "text/css")

app.router.add_get("/control/operational", handle_control_operational_page)
app.router.add_get("/control-operational.js", handle_control_operational_js)
app.router.add_get("/control-operational.css", handle_control_operational_css)


app.router.add_get("/sales", handle_sales_page)
app.router.add_get("/sales/", handle_sales_page)
app.router.add_get(SALES_WORKSPACE, handle_sales_page, allow_head=False)
app.router.add_post(SALES_WORKSPACE_RETURN, return_from_sales)
app.router.add_get("/sales.css", handle_sales_css)
app.router.add_get("/sales-v47.css", handle_sales_v47_css)
app.router.add_get("/sales.js", handle_sales_js)
app.router.add_get("/favicon.ico", handle_favicon)
app.router.add_get("/api/health", handle_health)
app.router.add_get("/readyz", handle_readiness)
app.router.add_get("/manifest.json", handle_manifest)
app.router.add_get("/portal-mobile.webmanifest", handle_portal_mobile_manifest)
app.router.add_get("/{filename:portal-icon-(?:192|512|maskable-512)\\.png}", handle_portal_icon)
app.router.add_get("/sw.js", handle_sw)
app.router.add_get("/static/icon-192.svg", handle_icon192)
app.router.add_get("/static/icon-512.svg", handle_icon512)
app.router.add_get("/static/icon-192.png", handle_icon192_png)
app.router.add_get("/static/icon-512.png", handle_icon512_png)
app.router.add_get("/static/screenshot1.png", handle_screenshot)
app.router.add_get("/.well-known/assetlinks.json", handle_assetlinks)

app.router.add_get("/api/download/{filename:.*}", handle_download)
app.router.add_get("/uploads/{filename:.*}", handle_download)


# ============= MAIN =============
async def main():
    port = int(os.getenv("PORT", 8080))

    logging.info("⏳ Инициализация пулов БД...")
    await asyncio.to_thread(init_pool)
    await init_async_pool()

    if os.getenv("RUN_MIGRATIONS", "true").lower() == "true":
        logging.info("⏳ Запуск миграций БД и проверки папок...")
        await asyncio.to_thread(run_migrations)
    else:
        logging.info("⏳ Миграции пропущены (RUN_MIGRATIONS=false)")

    runner = web.AppRunner(app, access_log=None)
    stop_requested = asyncio.Event()
    loop = asyncio.get_running_loop()
    signal_registered = False
    workers = []
    try:
        # Docker/Kubernetes normally stop a healthy replica with SIGTERM.
        # Let the normal shutdown path run instead of exiting abruptly.
        try:
            loop.add_signal_handler(signal.SIGTERM, stop_requested.set)
            signal_registered = True
        except NotImplementedError:
            # Preserve the existing cancellation path on Windows.
            pass
        await runner.setup()
        if stop_requested.is_set():
            return
        site = web.TCPSite(runner, "0.0.0.0", port)
        await site.start()

        logging.info(f"✅ Server on port {port}")
        logging.info(f"👤 Admin: {config.ADMIN_LOGIN}")
        if not stop_requested.is_set():
            await _run_workers(stop_requested, workers)
    finally:
        logging.info("🛑 Завершение работы сервера...")
        for worker in workers:
            worker.cancel()
        try:
            # Stop accepting new connections before draining existing handlers.
            for listener in tuple(runner.sites):
                await listener.stop()
            await asyncio.gather(*workers, return_exceptions=True)
        finally:
            try:
                await runner.cleanup()
            finally:
                try:
                    await close_async_pool()
                finally:
                    try:
                        await asyncio.to_thread(close_pool)
                    finally:
                        if signal_registered:
                            loop.remove_signal_handler(signal.SIGTERM)


async def _run_workers(stop_requested, workers):
    workers.append(asyncio.create_task(schedule_worker(app)))
    workers.append(asyncio.create_task(email_worker(app)))
    workers.append(asyncio.create_task(sales_telegram_schedule.worker(get_pool(app))))
    from utils import vendor_local_preflight
    if vendor_local_preflight.run_id():
        workers.append(asyncio.create_task(vendor_local_preflight.run()))
    from utils import vendor_kernel_probe
    if vendor_kernel_probe.run_id():
        workers.append(asyncio.create_task(vendor_kernel_probe.run()))
    from utils import vendor_reverse_tls_probe
    if vendor_reverse_tls_probe.run_id():
        workers.append(asyncio.create_task(vendor_reverse_tls_probe.run()))
    from utils import vendor_reverse_snapshot_worker
    if vendor_reverse_snapshot_worker.run_id():
        workers.append(asyncio.create_task(vendor_reverse_snapshot_worker.run()))
    from utils import vendor_periodic_receiver
    if os.getenv(vendor_periodic_receiver.PREFIX+"HEALTH_MONITOR")=="1":
        workers.append(asyncio.create_task(vendor_periodic_receiver.monitor()))
    from utils import vendor_worker_runtime
    if vendor_worker_runtime.inline_enabled() and os.getenv(vendor_periodic_receiver.PREFIX+"AUTO_PREPARE")=="1":
        from utils import vendor_periodic_intake
        workers.append(asyncio.create_task(vendor_periodic_intake.run()))
    from utils import web_core_probe
    if web_core_probe.run_id():
        workers.append(asyncio.create_task(web_core_probe.run()))
    if web_core_probe.flow_run_id():
        workers.append(asyncio.create_task(web_core_probe.run_flow()))
    from utils import employee_password_preflight
    if employee_password_preflight.run_id():
        workers.append(asyncio.create_task(employee_password_preflight.run(get_pool(app))))
    from utils import wokker_notification_pool_audit
    if wokker_notification_pool_audit.run_id():
        workers.append(asyncio.create_task(wokker_notification_pool_audit.run(get_pool(app))))
    if telegram_group_reminders.config():
        workers.append(asyncio.create_task(telegram_group_reminders.worker(get_pool(app))))
    if yandex_db.enabled() and yandex_rating_routes.worker_enabled():
        workers.append(asyncio.create_task(yandex_rating_routes.worker()))
    # Observe proof config even when alert worker is OFF. Missing manually
    # installed schema is a no-op; identical config preserves source baseline.
    if yandex_db.enabled():
        try:
            await asyncio.to_thread(vendor_review_routes.observe_proof_gates)
        except Exception:
            logging.warning("Yandex review proof observation unavailable")
    if stop_requested.is_set():
        return
    if yandex_db.enabled() and vendor_review_worker.worker_enabled():
        workers.append(asyncio.create_task(vendor_review_worker.worker()))
    network_configured = bool(os.getenv(iiko_sales.MAPPINGS_ENV, "").strip())
    enable_iiko = "IIKO_SALES_ENABLE_NETWORK" if network_configured else "IIKO_SALES_ENABLE_PILOT"
    card_sync = os.getenv(iiko_sales.CARD_SYNC_ENV, "").lower() == "true"
    card_import = os.getenv(iiko_sales.CARD_IMPORT_ENV, "").lower() == "true"
    legacy_configured = network_configured or bool(os.getenv(iiko_sales.PRESET_ENV, "").strip())
    if (card_sync or card_import) and (legacy_configured or (card_sync and card_import)):
        logging.warning("Sales iiko: conflicting import modes; worker not started")
    elif card_sync or card_import:
        workers.append(asyncio.create_task(iiko_sales_worker.worker(
            get_pool(app), (), card_sync=card_sync, card_import=card_import,
            save_records=sales_save_records, recalc_summary=sales_recalc_summary,
        )))
        if card_import and os.getenv("IIKO_SALES_RATING_SYNC", "true").strip().lower() == "true":
            workers.append(asyncio.create_task(iiko_rating_worker.worker(get_pool(app))))
    elif os.getenv(enable_iiko, "").lower() == "true":
        try:
            mappings = iiko_sales.sales_mappings(os.environ)
            if not mappings:
                logging.warning("Sales iiko pilot: restaurant mapping is missing; worker not started")
            else:
                workers.append(asyncio.create_task(iiko_sales_worker.worker(
                    get_pool(app), mappings, save_records=sales_save_records, recalc_summary=sales_recalc_summary,
                )))
        except iiko_sales.SyncError:
            logging.warning("Sales iiko pilot: invalid restaurant mapping; worker not started")
    await stop_requested.wait()


if __name__ == "__main__":
    asyncio.run(main())

