"""Independent CONTROL authentication and scoped restaurant directory."""
import asyncio
import hashlib
import hmac
import logging
import time
import os
import json
import secrets
from aiohttp import web
from urllib.parse import urlsplit, quote
from zoneinfo import ZoneInfo
import re
import unicodedata
import db
from middleware.rate_limit import get_client_ip
from utils import employee_first_login as first
from utils import employee_auth_pool
from utils.security import validate_login_data, verify_password, _check_rate_limit, _reset_rate_limit
from utils import login_shared_limit as shared_limit
from routes.auth import _sync_get_user_by_login
from utils.auth_helpers import _is_tu, _sync_get_tu_rests, _is_hr_or_super, operations_admin

routes = web.RouteTableDef()
NO_STORE = {"Cache-Control": "no-store"}
SESSION_COOKIE_PATH = "/api/control"
GUEST_WORKSPACE_PATH = "/api/control/guest/workspace"
SESSION_COOKIE_NAMES = {"desktop": "wokker_control_resume_desktop", "mobile": "wokker_control_resume_mobile"}


def browser_session_kind(request):
    """Cookie recovery is opt-in and only accessible to same-origin browser JS."""
    from deploy.control_full_off.native_authority import is_private
    if is_private(request):
        return None
    if "X-Wokker-Portal" in request.headers:
        return None  # Portal requests never mint or resume a legacy Control session.
    kind = request.headers.get("X-Control-Session")
    if kind not in SESSION_COOKIE_NAMES:
        return None
    if request.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
        return None
    origin = request.headers.get("Origin")
    if origin:
        try:
            parsed = urlsplit(origin)
            if origin != "https://wokkeruser.ru" and (parsed.scheme not in ("http", "https")
                    or parsed.netloc != getattr(request, "host", None)):
                return None
        except ValueError:
            return None
    return kind


def set_resume_cookie(response, kind, token):
    response.set_cookie(SESSION_COOKIE_NAMES[kind], token, max_age=12 * 60 * 60,
                        path=SESSION_COOKIE_PATH, secure=True, httponly=True, samesite="Strict")
    return response


def clear_resume_cookie(response, kind):
    response.set_cookie(SESSION_COOKIE_NAMES[kind], "", max_age=0,
                        path=SESSION_COOKIE_PATH, secure=True, httponly=True, samesite="Strict")
    return response


def is_mystery_guest(user):
    return (user.get("position") or "").strip().casefold()=="тайный гость" and not user.get("is_super_admin")

def is_auditor(user):
    return (user.get("position") or "").strip().casefold() == "аудитор"


def portal_audit_only(user):
    return bool(user and user.get("control_portal_bound") is True
                and user.get("control_portal_audit_only") is True)


def control_allowed(user):
    if not user or user.get("is_fired"):
        return False
    if portal_audit_only(user):
        return True  # authorized, purpose-bound session; never a legacy bearer grant
    if operations_admin(user):
        return True
    perms = user.get("permissions")
    if isinstance(perms, str):
        try:
            perms = json.loads(perms)
        except (ValueError, TypeError):
            return False
    return (isinstance(perms, dict) and perms.get("control_access") is True
            and bool(user.get("is_admin") or _is_tu(user) or control_is_us(user) or is_mystery_guest(user)
                     or is_auditor(user) or perms.get("control_view_all") is True or perms.get("control_manage") is True))

def receipt_id(value):
    if isinstance(value,str) and value.isascii() and value.isdecimal() and len(value)<=19:
        value=int(value)
    if not valid_control_id(value):
        raise ValueError("invalid_id")
    return value


def receipt_required(definition):
    return definition.get('receipt_required') is True


def receipt_viewer(user):
    if not control_allowed(user) or is_mystery_guest(user) or not desktop_session(user):
        return False
    if operations_admin(user):
        return True
    perms = user.get("permissions")
    if isinstance(perms, str):
        try:
            perms = json.loads(perms)
        except (ValueError, TypeError):
            return False
    return isinstance(perms, dict) and perms.get("control_receipts_view") is True


def receipt_manager(user):
    # Ordinary receipt viewers remain read-only.
    return bool(receipt_viewer(user) and (_is_hr_or_super(user) or _is_tu(user)))



def token_hash(request):
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth[7:].strip()
    if not 32 <= len(token) <= 256:
        return None
    return hashlib.sha256(token.encode()).hexdigest()

from routes.control_mobile_archive import PATHS as MOBILE_ARCHIVE_PATHS

MOBILE_PATHS = frozenset({
    "/api/control/me", "/api/control/checks", "/api/control/checks/complete",
    "/api/control/checks/photo", "/api/control/checks/report", "/api/control/checks/report/photo", "/api/control/checks/operational", "/api/control/checks/operational/pdf", "/api/control/checks/operational/download", "/api/control/checks/operational/evidence",
    "/api/control/assignment-catalog", "/api/control/guests", "/api/control/checks/assign",
    "/api/control/checks/self-catalog", "/api/control/checks/self-start",
    "/api/control/tasks", "/api/control/tasks/change", "/api/control/tasks/evidence", "/api/control/tasks/evidence/photo",
    "/api/control/checks/draft", "/api/control/checks/draft/save", "/api/control/checks/draft/photo", "/api/control/checks/draft/photo/delete",
    "/api/control/checks/draft/receipt",
}) | MOBILE_ARCHIVE_PATHS


EXECUTION_PATHS = frozenset({
    "/api/control/checks/complete", "/api/control/checks/photo",
    "/api/control/checks/self-catalog", "/api/control/checks/self-start",
    "/api/control/checks/draft", "/api/control/checks/draft/save", "/api/control/checks/draft/photo", "/api/control/checks/draft/photo/delete",
    "/api/control/checks/draft/receipt",
})


def mobile_session(user):
    return user.get("control_client_kind") == "mobile"


def desktop_session(user):
    return user.get("control_client_kind") == "desktop"


def portal_control_desktop_allowed(user):
    """Admit only network-wide Control roles already eligible for guest records.

    The legacy Control territory role sees the network. Until the scope of every
    desktop operation is verified, never grant that workspace through the portal
    to territory managers, project leads or auditors. HR still needs its explicit
    platform grant, whereas the owner retains the original owner exception.
    """
    from routes.portal_access import role_for
    from utils.portal_policy import Role

    if not control_allowed(user) or (user.get("position") or "").strip().casefold() == "тайный гость":
        return False
    if user.get("is_super_admin") is True:
        return True
    return (user.get("is_admin") is True and role_for(user.get("position")) is Role.HR
            and _is_hr_or_super(user) and control_permission(user, "control_access"))


async def portal_control_user(request):
    from routes.portal_pilot import primary_enabled
    from routes.portal_session import get_portal_session_user
    if (request.headers.getall("X-Wokker-Portal", []) != ["control"]
            or not request.path.startswith("/api/control/")
            or request.path in EXECUTION_PATHS
            or not primary_enabled(request)):
        return None
    user = await get_portal_session_user(request)
    if not portal_control_desktop_allowed(user):
        return None
    return {**user, "control_client_kind": "desktop"}


async def control_user(request, *, session_digest=None):
    from deploy.control_full_off.native_authority import is_private, private_user
    if is_private(request):
        return private_user(request, session_digest)
    if "X-Wokker-Portal" in request.headers:
        from routes.portal_control_mobile import API_HEADER, CONTEXT_HEADER, bound_user
        if request.headers.getall("X-Wokker-Portal", []) == [API_HEADER]:
            context = request.headers.getall(CONTEXT_HEADER, [])
            if session_digest is not None or request.path not in MOBILE_PATHS or len(context) != 1:
                return None
            return await bound_user(request, context[0])
        if session_digest is not None:
            return None
        return await portal_control_user(request)
    digest = session_digest if session_digest is not None else token_hash(request)
    if not digest:
        return None
    async with db.get_pool(request.app).acquire() as conn:
        row = await conn.fetchrow("""SELECT u.*, s.client_kind AS control_client_kind FROM control_sessions s
            JOIN users u ON u.user_id=s.user_id
            WHERE s.token_hash=$1 AND s.expires_at>NOW()""", digest)
    user = dict(row) if row else None
    if not control_allowed(user):
        return None
    if mobile_session(user) and request.path not in MOBILE_PATHS:
        return None
    if desktop_session(user) and request.path in EXECUTION_PATHS:
        return None
    if is_mystery_guest(user) and request.path not in MOBILE_ARCHIVE_PATHS and request.path not in (
        "/api/control/me","/api/control/checks","/api/control/checks/complete","/api/control/checks/photo",
        "/api/control/checks/self-catalog","/api/control/checks/self-start",
        "/api/control/checks/report", "/api/control/checks/report/photo", "/api/control/checks/operational", "/api/control/checks/operational/pdf", "/api/control/checks/operational/download", "/api/control/checks/draft", "/api/control/checks/draft/save", "/api/control/checks/draft/photo", "/api/control/checks/draft/photo/delete", "/api/control/checks/draft/receipt"
    ):
        return None
    return user

async def issue_portal_guest_session(request, user):
    """Use only the existing mobile Control session, never a staff portal session."""
    if not is_mystery_guest(user) or not control_allowed(user):
        return None
    token = secrets.token_urlsafe(48)
    async with employee_auth_pool.async_connection(db.get_pool(request.app)) as conn:
        async with conn.transaction():
            projection = ", ".join(employee_auth_pool.USER_AUTH_COLUMNS) if first.campaign_enabled() else "*"
            current = await conn.fetchrow(f"SELECT {projection} FROM users WHERE user_id=$1 FOR UPDATE", user["user_id"])
            if (not current or not is_mystery_guest(current) or not control_allowed(dict(current))
                    or current["password_hash"] != user.get("password_hash")
                    or current["login"] != user.get("login")
                    or await first.campaign_pending_async_locked(conn, user["user_id"])):
                return None
            await conn.execute(
                "INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,'mobile')",
                hashlib.sha256(token.encode()).hexdigest(), user["user_id"],
            )
    return token


async def portal_guest_user(request):
    from deploy.control_full_off.native_authority import is_private
    if is_private(request):
        return False
    from routes.portal_pilot import primary_enabled
    if not primary_enabled(request) or request.query_string:
        return False
    token = request.cookies.get(SESSION_COOKIE_NAMES["mobile"], "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{64}", token):
        return False
    digest = hashlib.sha256(token.encode("ascii")).hexdigest()
    async with db.get_pool(request.app).acquire() as conn:
        row = await conn.fetchrow("""SELECT u.* FROM control_sessions s
            JOIN users u ON u.user_id=s.user_id WHERE s.token_hash=$1
            AND s.client_kind='mobile' AND s.expires_at>NOW()""", digest)
    return dict(row, control_client_kind="mobile") if row and is_mystery_guest(row) and control_allowed(dict(row)) else None


async def portal_guest_document_allowed(request):
    return bool(await portal_guest_user(request))


@routes.get("/api/control/guest/data/profile", allow_head=False)
async def portal_guest_profile(request):
    guest = await portal_guest_user(request)
    if not guest:
        return web.json_response({"error": "unauthorized"}, status=401, headers=NO_STORE)
    return web.json_response({"profile": {"full_name": guest.get("full_name") or "",
                                         "position": "Тайный гость"}}, headers=NO_STORE)


@routes.get("/api/control/guest/data/directory", allow_head=False)
async def portal_guest_directory(request):
    from utils.restaurant_directory import DIRECTORY_SQL, public_directory

    if not await portal_guest_user(request):
        return web.json_response({"error": "unauthorized"}, status=401, headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        rows = await conn.fetch(DIRECTORY_SQL)
    return web.json_response({"items": public_directory(rows)}, headers=NO_STORE)


@routes.get("/api/control/guest/home", allow_head=False)
async def portal_guest_home(request):
    if not await portal_guest_document_allowed(request):
        return web.json_response({"error": "unauthorized"}, status=401, headers=NO_STORE)
    return web.json_response({"workdesk_role": "secret_guest"}, headers=NO_STORE)


@routes.post("/api/control/guest/logout")
async def portal_guest_logout(request):
    from routes.portal_session import is_portal_same_origin
    if not is_portal_same_origin(request):
        return web.json_response({"error": "forbidden"}, status=403, headers=NO_STORE)
    if await portal_guest_document_allowed(request):
        digest = hashlib.sha256(request.cookies[SESSION_COOKIE_NAMES["mobile"]].encode("ascii")).hexdigest()
        async with db.get_pool(request.app).acquire() as conn:
            await conn.execute("DELETE FROM control_sessions WHERE token_hash=$1", digest)
    return clear_resume_cookie(web.json_response({"ok": True}, headers=NO_STORE), "mobile")


@routes.post("/api/control/login")
@routes.post("/api/control/mobile/login")
async def login(request):
    if "X-Wokker-Portal" in getattr(request, "headers", {}):
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError()
    except (ValueError, TypeError):
        return web.json_response({"error": "Некорректный запрос"}, status=400, headers=NO_STORE)
    data, err = validate_login_data(body)
    if err:
        return web.json_response({"error": "Некорректные данные"}, status=400, headers=NO_STORE)
    ip = get_client_ip(request)
    allowed, reservation, unavailable = await shared_limit.admit(ip, _check_rate_limit)
    if unavailable:
        return web.json_response({"error": "login_temporarily_unavailable"}, status=503, headers=NO_STORE)
    if not allowed:
        return web.json_response({"error": "Слишком много попыток"}, status=429, headers=NO_STORE)
    user = await db._run(_sync_get_user_by_login, data["login"])
    if (first.enabled() and user and user.get("password_hash") == first.PENDING_PASSWORD
            and await db._run(first.matches, user, data["password"])):
        return web.json_response({"error":"first_login_required"},status=409,headers=NO_STORE)
    if not user or not verify_password(data["password"], user.get("password_hash") or "") or not control_allowed(user):
        return web.json_response({"error": "Неверные данные или доступ не назначен"}, status=401, headers=NO_STORE)
    if first.campaign_enabled() and await db._run(first.campaign_required, user):
        return web.json_response({"error":"first_login_required"},status=409,headers=NO_STORE)
    token = secrets.token_urlsafe(48)
    async with employee_auth_pool.async_connection(db.get_pool(request.app)) as conn:
        async with conn.transaction():
            # Serialize issuance with changes that revoke the user's sessions.
            projection = ", ".join(employee_auth_pool.USER_AUTH_COLUMNS) if first.campaign_enabled() else "*"
            current = await conn.fetchrow(f"SELECT {projection} FROM users WHERE user_id=$1 FOR UPDATE", user["user_id"])
            if not current or not control_allowed(dict(current)) or current["password_hash"] != user.get("password_hash") or current["login"] != user.get("login"):
                return web.json_response({"error": "Данные учётной записи изменились. Войдите повторно."}, status=401, headers=NO_STORE)
            if await first.campaign_pending_async_locked(conn, user["user_id"]):
                return web.json_response({"error":"first_login_required"},status=409,headers=NO_STORE)
            kind = "mobile" if is_mystery_guest(dict(current)) or (is_auditor(dict(current)) and not _is_hr_or_super(dict(current)) and not task_manager(dict(current))) or getattr(request, "path", "") == "/api/control/mobile/login" else "desktop"
            await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,$3)",
                               hashlib.sha256(token.encode()).hexdigest(), user["user_id"], kind)
    if reservation is None:
        _reset_rate_limit(ip)
    await shared_limit.succeeded(reservation)
    response = web.json_response({"token": token, "client_kind": kind}, headers=NO_STORE)
    if browser_session_kind(request):
        set_resume_cookie(response, kind, token)
    return response


@routes.post("/api/control/session/resume")
async def resume_session(request):
    kind = browser_session_kind(request)
    if not kind:
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    token = request.cookies.get(SESSION_COOKIE_NAMES[kind], "")
    if not 32 <= len(token) <= 256:
        return web.json_response({"error": "Сессия отсутствует"}, status=401, headers=NO_STORE)
    digest = hashlib.sha256(token.encode()).hexdigest()
    async with db.get_pool(request.app).acquire() as conn:
        row = await conn.fetchrow("""SELECT u.*, s.client_kind AS control_client_kind FROM control_sessions s
            JOIN users u ON u.user_id=s.user_id WHERE s.token_hash=$1 AND s.expires_at>NOW()
            AND s.client_kind=$2""", digest, kind)
    if not row or not control_allowed(dict(row)):
        return clear_resume_cookie(web.json_response({"error": "Сессия завершена"},
            status=401, headers=NO_STORE), kind)
    return web.json_response({"token": token, "client_kind": kind}, headers=NO_STORE)


@routes.post("/api/control/logout")
async def logout(request):
    if "X-Wokker-Portal" in request.headers:
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    digest = token_hash(request)
    if digest:
        async with db.get_pool(request.app).acquire() as conn:
            await conn.execute("DELETE FROM control_sessions WHERE token_hash=$1", digest)
    response = web.json_response({"ok": True}, headers=NO_STORE)
    kind = browser_session_kind(request)
    if kind:
        clear_resume_cookie(response, kind)
    return response

@routes.post("/api/control/checks/archive/list")
@routes.post("/api/control/checks/archive/detail")
@routes.post("/api/control/checks/archive/download")
async def mobile_archive(request):
    from routes.control_mobile_archive import handler
    return await handler(request)


@routes.post("/api/control/me")
async def me(request):
    user = await control_user(request)
    if not user:
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    from routes.control_mobile_archive import policy as mobile_archive_policy
    archive_access = mobile_archive_policy(user)
    response = web.json_response({**({"mobile_archive": True, "mobile_archive_network": archive_access[0] == "network"} if archive_access else {}), "full_name": "Тайный гость" if is_mystery_guest(user) else user.get("full_name"), "position": user.get("position"), "template_editor":control_template_edit(user) and not mobile_session(user),"mystery_guest":is_mystery_guest(user), "can_assign":task_manager(user), "client_kind":user.get("control_client_kind","desktop"),"can_manage_reports":report_manager(user),"can_self_start":can_self_start(user),"can_view_receipts":receipt_viewer(user),"can_delete_receipts":receipt_manager(user)}, headers=NO_STORE)
    if browser_session_kind(request):
        kind = user["control_client_kind"]
        token = request.headers["Authorization"][7:].strip()
        set_resume_cookie(response, kind, token)
    return response

@routes.post("/api/control/settings")
async def control_settings(request):
    user = await control_user(request)
    if not user or mobile_session(user) or is_mystery_guest(user):
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    scope = await restaurant_scope(user)
    return web.json_response({
        "position": user.get("position") or "",
        "scope": "network" if scope is None else "restaurant" if scope else "none",
        "capabilities": {
            "network_view": control_network_view(user),
            "template_edit": control_template_edit(user),
            "assign_checks": task_manager(user),
            "review_corrections": task_manager(user),
        },
        "rating_weights": RATING_WEIGHTS,
        "timezone": "Europe/Moscow",
        "learning_basis": "in_development",
    }, headers=NO_STORE)


@routes.post("/api/control/restaurants")
async def restaurants(request):
    user = await control_user(request)
    if not user:
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    allowed = await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        rows = await conn.fetch("SELECT key,name FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис' ORDER BY name")
    return web.json_response({"restaurants": [dict(r) for r in rows if allowed is None or r["key"] in allowed]}, headers=NO_STORE)


def validate_template(body):
    if not isinstance(body, dict):
        raise ValueError("invalid_template")
    title = body.get("title")
    sections = body.get("sections")
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        raise ValueError("invalid_title")
    if not isinstance(sections, list) or not 1 <= len(sections) <= 50:
        raise ValueError("invalid_sections")
    total = 0
    for section in sections:
        if not isinstance(section, dict) or not isinstance(section.get("title"), str) or not section["title"].strip() or len(section["title"]) > 200:
            raise ValueError("invalid_section")
        questions = section.get("questions")
        if not isinstance(questions, list) or not questions:
            raise ValueError("invalid_questions")
        total += len(questions)
        for q in questions:
            if not isinstance(q, dict) or not isinstance(q.get("text"), str) or not q["text"].strip() or len(q["text"]) > 1000:
                raise ValueError("invalid_question")
            if q.get("type") not in ("yes_no_na", "number", "temperature", "text", "photo"):
                raise ValueError("invalid_type")
            if type(q.get("weight")) is not int or not 0 <= q["weight"] <= 100:
                raise ValueError("invalid_weight")
            for flag in ("required", "critical", "photo_required", "comment_required", "create_task"):
                if type(q.get(flag, False)) is not bool:
                    raise ValueError("invalid_flag")
    if total > 500:
        raise ValueError("too_many_questions")
    category=body.get("category","checklist")
    if category not in ("checklist","audit","mystery_guest"):
        raise ValueError("invalid_category")
    if type(body.get("receipt_required", False)) is not bool:
        raise ValueError("invalid_receipt_required")
    return {"title": title.strip(), "sections": sections,"category":category,
            "receipt_required":body.get("receipt_required",False)}

async def template_editor(request):
    user = await control_user(request)
    if not user:
        return None
    return user if control_template_edit(user) else None

@routes.post("/api/control/templates")
async def templates(request):
    user=await control_user(request)
    if not user or not (task_manager(user) or control_template_edit(user)):
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        rows = await conn.fetch("""SELECT t.id,t.title,v.version,v.definition
            FROM control_templates t JOIN LATERAL
            (SELECT version,definition FROM control_template_versions WHERE template_id=t.id ORDER BY version DESC LIMIT 1) v ON TRUE
            WHERE t.archived_at IS NULL
            ORDER BY t.id DESC LIMIT 200""")
    items = []
    for row in rows:
        item = dict(row)
        if isinstance(item["definition"], str):
            item["definition"] = json.loads(item["definition"])
        items.append(item)
    return web.json_response({"templates": items}, headers=NO_STORE)

def question_executable(q):
    kind = q.get("type")
    if kind == "yes_no_na":
        return True
    if kind in ("number", "temperature"):
        try:
            return reading_number(q.get("lower")) <= reading_number(q.get("upper"))
        except ValueError:
            return False
    if kind in ("text", "photo"):
        # Evidence-only questions must not silently affect a compliance score.
        return q.get("weight") == 0 and not q.get("critical") and not q.get("create_task")
    return False


def executable_template(definition):
    return all(question_executable(q) for section in definition["sections"] for q in section["questions"])


@routes.post("/api/control/assignment-catalog")
async def assignment_catalog(request):
    user = await control_user(request)
    if not user or not task_manager(user):
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    scope = await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        restaurants = await conn.fetch(
            "SELECT key,name FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис' AND ($1::text[] IS NULL OR key=ANY($1)) ORDER BY name,key",
            scope)
        rows = await conn.fetch("""SELECT t.id,t.title,v.version,v.definition
            FROM control_templates t JOIN LATERAL
            (SELECT version,definition FROM control_template_versions WHERE template_id=t.id ORDER BY version DESC LIMIT 1) v ON TRUE
            WHERE t.archived_at IS NULL
            ORDER BY t.title,t.id""")
    items = []
    for row in rows:
        definition = json.loads(row["definition"]) if isinstance(row["definition"], str) else row["definition"]
        if executable_template(definition):
            items.append({"id": row["id"], "title": row["title"], "version": row["version"],
                          "category": definition.get("category", "checklist"),
                          "question_count": sum(len(section["questions"]) for section in definition["sections"])})
    return web.json_response({"restaurants": [dict(row) for row in restaurants], "templates": items},
                             headers=NO_STORE)


@routes.post("/api/control/templates/save")
async def save_template(request):
    user = await template_editor(request)
    if not user:
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    try:
        body = await request.json()
        definition = validate_template(body)
        if not executable_template(definition):
            raise ValueError("unsupported_template")
        tid = body.get("id")
        if tid is not None and (not valid_control_id(tid) or tid <= 0):
            raise ValueError("invalid_id")
        expected = body.get("version")
        if tid is not None and (not valid_control_id(expected) or expected <= 0):
            raise ValueError("invalid_version")
    except (ValueError, TypeError) as exc:
        return web.json_response({"error": str(exc)[:100]}, status=400, headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            if tid is None:
                tid = await conn.fetchval("INSERT INTO control_templates(title,created_by) VALUES($1,$2) RETURNING id", definition["title"], user["user_id"])
                version = 1
            else:
                if not await conn.fetchval("SELECT id FROM control_templates WHERE id=$1 AND archived_at IS NULL FOR UPDATE", tid):
                    return web.json_response({"error": "not_found"}, status=404, headers=NO_STORE)
                current = await conn.fetchval("SELECT MAX(version) FROM control_template_versions WHERE template_id=$1", tid)
                if current != expected:
                    return web.json_response({"error": "version_conflict"}, status=409, headers=NO_STORE)
                version = current + 1
                await conn.execute("UPDATE control_templates SET title=$1 WHERE id=$2", definition["title"], tid)
            await conn.execute("INSERT INTO control_template_versions(template_id,version,definition) VALUES($1,$2,$3::jsonb)", tid, version, json.dumps(definition, ensure_ascii=False))
    return web.json_response({"id": tid, "version": version}, headers=NO_STORE)


@routes.post("/api/control/templates/delete")
async def delete_template(request):
    user = await control_user(request)
    if not user or not report_manager(user):
        return report_error("forbidden", 403)
    try:
        body = await request.json()
        if not isinstance(body, dict) or set(body) != {"id", "version"} or not valid_control_id(body["id"]) or not valid_control_id(body["version"]):
            raise ValueError()
    except (ValueError, TypeError):
        return report_error("invalid_request")
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            tid = body["id"]
            row = await conn.fetchrow("SELECT id,archived_at FROM control_templates WHERE id=$1 FOR UPDATE", tid)
            if not row:
                return report_error("not_found", 404)
            if row["archived_at"] is not None:
                return web.json_response({"ok": True}, headers=NO_STORE)
            version = await conn.fetchval("SELECT MAX(version) FROM control_template_versions WHERE template_id=$1", tid)
            if version != body["version"]:
                return report_error("version_conflict", 409)
            await conn.execute("UPDATE control_templates SET archived_at=NOW(),archived_by=$2 WHERE id=$1", tid, user["user_id"])
            await conn.execute("""UPDATE control_schedules SET active=FALSE
                WHERE active AND version_id IN (SELECT id FROM control_template_versions WHERE template_id=$1)""", tid)
    return web.json_response({"ok": True}, headers=NO_STORE)


def valid_control_id(value):
    return type(value) is int and 0 < value < 2**63


def control_permission(user,key):
    perms=user.get("permissions")
    if isinstance(perms,str):
        try:
            perms=json.loads(perms)
        except (ValueError,TypeError):
            return False
    return isinstance(perms,dict) and perms.get(key) is True

def control_is_us(user):
    return (user.get("position") or "").strip().lower() in ("ус","управляющий смены","управляющий сменой","управляющий сменой ресторана")

def control_network_view(user):
    if not control_allowed(user) or is_mystery_guest(user):
        return False
    if operations_admin(user):
        return True
    if control_is_us(user):
        return False
    return bool(_is_tu(user) or control_permission(user,"control_view_all"))

def control_template_edit(user):
    return bool(control_allowed(user) and not is_mystery_guest(user) and (user.get("is_super_admin") or (user.get("is_admin") and not control_is_us(user))))

async def restaurant_scope(user):
    if portal_audit_only(user):
        return user["control_portal_execution_scope"]
    if not control_allowed(user) or is_mystery_guest(user):
        return []
    if control_network_view(user):
        return None
    return [user["restaurant_key"]] if user.get("restaurant_key") else []


async def completed_report_scope(user):
    """HR may read completed reports network-wide without gaining management scope."""
    if portal_audit_only(user):
        return await restaurant_scope(user)
    if control_allowed(user) and not is_mystery_guest(user) and _is_hr_or_super(user):
        return None
    return await restaurant_scope(user)


def completed_report_task_view(user):
    if portal_audit_only(user):
        return False
    return bool(control_allowed(user) and not is_mystery_guest(user) and
                (_is_hr_or_super(user) or (task_manager(user) and not mobile_session(user))))


def guest_report_pending(user, row, definition):
    guest_audit = row.get("is_guest_audit", definition.get("category") == "mystery_guest")
    return bool(guest_audit and not row.get("evidence_public", False)
                and not _is_hr_or_super(user) and not is_mystery_guest(user))


def hide_unreviewed_report_evidence(sections):
    """Keep already calculated scores/statuses; remove free text and all photo locators."""
    for section in sections:
        for item in section["items"]:
            item["comment"] = ""
            item["photo_id"] = None
            item["photo_ids"] = []
            if item["type"] != "yes_no_na" or item["status"] in ("unknown","unanswered") or item["value"] not in ("yes","no","na"):
                item["value"] = None


async def guest_review_material(conn, cid):
    before = await conn.fetch("SELECT id::text AS photo_id FROM control_check_photos WHERE check_id=$1 ORDER BY id LIMIT 201",cid)
    after = await conn.fetch("""SELECT p.id::text AS photo_id,t.id::text AS task_id FROM control_task_photos p
        JOIN control_tasks t ON t.id=p.task_id WHERE t.check_id=$1 ORDER BY p.id LIMIT 201""",cid)
    comments = await conn.fetch("""SELECT h.details->>'comment' AS comment FROM control_task_history h
        JOIN control_tasks t ON t.id=h.task_id WHERE t.check_id=$1 AND COALESCE(h.details->>'comment','')<>'' ORDER BY h.id LIMIT 501""",cid)
    return {"before":[dict(p) for p in before[:200]],"after":[dict(p) for p in after[:200]],
            "comments":[r["comment"] for r in comments[:500]],
            "complete":len(before)+len(after)<=200 and len(comments)<=500}


def score_check(definition, answers, photo_keys=()):
    if not isinstance(answers, dict):
        raise ValueError("invalid_answers")
    questions = {f"{i}:{j}": q for i, section in enumerate(definition["sections"]) for j,q in enumerate(section["questions"])}
    if set(answers) - set(questions):
        raise ValueError("unknown_question")
    earned = possible = 0
    violations = []
    for key, q in questions.items():
        if not question_executable(q):
            raise ValueError("unsupported_answer")
        if key not in answers:
            if q.get("required") or q.get("critical"):
                raise ValueError("required_answer")
            continue
        raw = answers[key]
        if isinstance(raw, dict):
            if set(raw) - {"value", "comment"} or "value" not in raw:
                raise ValueError("invalid_answers")
            value = raw["value"]
            comment = raw.get("comment", "")
            if not isinstance(comment, str) or len(comment) > 4000:
                raise ValueError("invalid_comment")
        else:
            # Backward compatibility: existing clients and stored yes/no answers.
            value, comment = raw, ""
            if q["type"] != "yes_no_na":
                raise ValueError("unsupported_answer")
        kind = q["type"]
        if kind == "yes_no_na":
            if not isinstance(value, str) or value not in ("yes", "no", "na"):
                raise ValueError("unsupported_answer")
            if value == "na":
                if q.get("critical"):
                    raise ValueError("critical_na")
                continue
            passed = value == "yes"
        elif kind in ("number", "temperature"):
            if isinstance(value, str) and len(value) > 64:
                raise ValueError("invalid_number")
            number = reading_number(value)
            passed = reading_number(q["lower"]) <= number <= reading_number(q["upper"])
        elif kind == "text":
            if not isinstance(value, str) or not value.strip() or len(value) > 4000:
                raise ValueError("invalid_text")
            passed = None
        else:
            if value != "photo":
                raise ValueError("unsupported_answer")
            passed = None
        if (q.get("photo_required") or kind == "photo") and key not in photo_keys:
            raise ValueError("photo_required")
        if q.get("comment_required") and not comment.strip():
            raise ValueError("comment_required")
        if passed is not None:
            possible += q["weight"]
            if passed:
                earned += q["weight"]
            else:
                violations.append((key, q))
    return (round(100*earned/possible, 2) if possible else None), violations


def guest_alias(user_id):
    secret = os.environ.get("CONTROL_GUEST_ALIAS_SECRET")
    if not secret:
        raise web.HTTPServiceUnavailable(text="Guest alias configuration required")
    return hmac.new(secret.encode(), str(user_id).encode(), hashlib.sha256).hexdigest()


@routes.post("/api/control/guests")
async def list_guests(request):
    user = await control_user(request)
    if not user or not task_manager(user) or is_mystery_guest(user):
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        rows = await conn.fetch("SELECT user_id, full_name, position, is_fired, is_super_admin, permissions FROM users WHERE lower(btrim(position)) = $1 ORDER BY full_name, user_id", "тайный гость")
    guests = []
    for row in rows:
        if not is_mystery_guest(dict(row)) or not control_allowed(dict(row)):
            continue
        if _is_hr_or_super(user):
            guests.append({"id": str(row["user_id"]), "name": row["full_name"] or "Тайный гость"})
        else:
            guests.append({"id": guest_alias(row["user_id"]), "name": "Тайный гость " + guest_alias(row["user_id"])[:10]})
    guests.sort(key=lambda item: item["name"])
    return web.json_response({"guests": guests}, headers=NO_STORE)


@routes.post("/api/control/checks/assign")
async def assign_check(request):
    user=await control_user(request)
    if not user or not task_manager(user):
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    from datetime import datetime
    try:
        body = await request.json()
        if not isinstance(body,dict):
            raise ValueError()
        key, tid, version = body["restaurant_key"],body["template_id"],body["version"]
        due = datetime.fromisoformat(body["due_at"])
        if not isinstance(key,str) or not valid_control_id(tid) or not valid_control_id(version) or due.tzinfo is None:
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return web.json_response({"error":"invalid_assignment"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    if scope is not None and key not in scope:
        return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            if not await conn.fetchval("SELECT id FROM control_templates WHERE id=$1 AND archived_at IS NULL FOR SHARE", tid):
                return report_error("not_found",404)
            row = await conn.fetchrow("SELECT id,definition FROM control_template_versions WHERE template_id=$1 AND version=$2",tid,version)
            if not row or not await conn.fetchval("SELECT 1 FROM restaurants WHERE key=$1 AND COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'",key):
                return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
            definition = json.loads(row["definition"]) if isinstance(row["definition"],str) else row["definition"]
            if not executable_template(definition):
                return web.json_response({"error":"Шаблон требует ещё не реализованных типов ответов или доказательств"},status=400,headers=NO_STORE)
            if definition.get("category")=="mystery_guest":
                guest=body.get("guest_id")
                if not _is_hr_or_super(user):
                    if not isinstance(guest, str) or len(guest) != 64 or any(ch not in "0123456789abcdef" for ch in guest):
                        return web.json_response({"error":"Выберите тайного гостя"},status=400,headers=NO_STORE)
                    candidates = await conn.fetch("SELECT user_id FROM users WHERE lower(btrim(position)) = $1", "тайный гость")
                    guest = next((r["user_id"] for r in candidates if hmac.compare_digest(guest_alias(r["user_id"]), guest)), None)
                if isinstance(guest, str) and 1 <= len(guest) <= 19 and guest.isascii() and guest.isdecimal():
                    guest = int(guest)
                if type(guest) is not int or not 0<guest<2**63:
                    return web.json_response({"error":"Укажите ID тайного гостя"},status=400,headers=NO_STORE)
                target=await conn.fetchrow("SELECT * FROM users WHERE user_id=$1",guest)
                if not target or not is_mystery_guest(dict(target)) or not control_allowed(dict(target)):
                    return web.json_response({"error":"Недоступный тайный гость"},status=400,headers=NO_STORE)
            else:
                guest=None
            cid = await conn.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at,guest_id)
                VALUES($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING RETURNING id""",key,row["id"],user["user_id"],due,guest)
    return web.json_response({"id":cid},status=201 if cid else 409,headers=NO_STORE)

@routes.post("/api/control/checks")
async def list_checks(request):
    user = await control_user(request)
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    scope = await restaurant_scope(user)
    guard, args = portal_audit_guard(user, 5, "list")
    async with db.get_pool(request.app).acquire() as conn:
        rows = await conn.fetch("""SELECT c.id,c.restaurant_key,c.due_at,c.completed_at,c.score,v.definition,
            r.name AS restaurant_name, (($2::bigint IS NOT NULL OR c.guest_id IS NULL) AND (c.self_started_by IS NULL OR c.self_started_by=$4)) AS can_complete,
            c.report_state, CASE WHEN c.report_state='rework' AND c.rework_by=$4 THEN
              (SELECT h.reason FROM control_report_versions h WHERE h.check_id=c.id AND h.action='rework' ORDER BY h.revision DESC LIMIT 1) END AS rework_reason
            FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id
            JOIN restaurants r ON r.key=c.restaurant_key AND COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
            WHERE (c.report_state='active' OR (c.report_state='rework' AND c.rework_by=$4)) AND (c.completed_at IS NOT NULL OR c.self_started_by IS NULL OR c.self_started_by=$4) AND (CASE WHEN $2::bigint IS NOT NULL THEN c.guest_id=$2 AND v.definition->>'category'='mystery_guest' ELSE ($1::text[] IS NULL OR c.restaurant_key=ANY($1) OR ($3::boolean AND c.completed_at IS NOT NULL)) END)""" + guard + " ORDER BY c.due_at DESC LIMIT 200",scope,user['user_id'] if is_mystery_guest(user) else None,_is_hr_or_super(user) and not is_mystery_guest(user) and not portal_audit_only(user),user["user_id"],*args)
    items=[]
    for row in rows:
        item=dict(row)
        for key in ("due_at","completed_at"):
            item[key]=item[key].isoformat() if item[key] else None
        item["score"]=float(item["score"]) if item["score"] is not None else None
        if isinstance(item["definition"],str):
            item["definition"]=json.loads(item["definition"])
        items.append(item)
    return web.json_response({"checks":items},headers=NO_STORE)

def group_report_photos(rows):
    grouped = {}
    for row in rows:
        grouped.setdefault(row["question_key"], []).append(str(row["id"]))
    return grouped


def report_sections(definition, answers, photos):
    """Describe the frozen template and answers; never overwrite the persisted total."""
    sections = []
    for i, section in enumerate(definition["sections"]):
        earned = possible = passed = failed = excluded = evidence = unanswered = unknown = 0
        items = []
        for j, q in enumerate(section["questions"]):
            key = f"{i}:{j}"
            raw = answers.get(key)
            value = raw.get("value") if isinstance(raw, dict) else raw
            comment = raw.get("comment", "") if isinstance(raw, dict) else ""
            weight = q.get("weight", 0)
            status = "unknown"
            if raw is None:
                status = "unanswered"
                unanswered += 1
            else:
                try:
                    score, violations = score_check({"sections": [{"questions": [q]}]},
                        {"0:0": raw}, {"0:0"} if key in photos else set())
                    if q["type"] == "yes_no_na" and value == "na":
                        status = "excluded"
                        excluded += 1
                    elif q["type"] in ("text", "photo"):
                        status = "evidence"
                        evidence += 1
                    else:
                        status = "failed" if violations else "passed"
                        possible += weight
                        if violations:
                            failed += 1
                        else:
                            passed += 1
                            earned += weight
                except (ValueError, KeyError, TypeError):
                    unknown += 1
            photo_ids = photos.get(key) or []
            if not isinstance(photo_ids, (list, tuple)):
                photo_ids = [photo_ids]
            items.append({"key": key, "text": q["text"], "type": q["type"], "weight": weight,
                          "critical": bool(q.get("critical")), "value": value, "comment": comment,
                          "status": status, "photo_id": photo_ids[0] if photo_ids else None,
                          "photo_ids": list(photo_ids),
                          "lower": q.get("lower"), "upper": q.get("upper")})
        sections.append({"title": section["title"], "earned": earned, "possible": possible,
                         "score": round(100 * earned / possible, 2) if possible and not unknown else None,
                         "passed": passed, "failed": failed, "excluded": excluded,
                         "evidence": evidence, "unanswered": unanswered, "unknown": unknown, "items": items})
    return sections


@routes.post("/api/control/checks/report")
async def check_report(request):
    user = await control_user(request)
    if not user:
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    try:
        body = await request.json()
        if not isinstance(body, dict) or not valid_control_id(body.get("id")):
            raise ValueError()
    except (ValueError, TypeError):
        return web.json_response({"error": "invalid_id"}, status=400, headers=NO_STORE)
    scope = await completed_report_scope(user)
    guest_id = user["user_id"] if is_mystery_guest(user) else None
    guard, args = portal_audit_guard(user, 4, "report")
    async with db.get_pool(request.app).acquire() as conn:
        row = await conn.fetchrow("""SELECT c.id,r.name AS restaurant_name,c.due_at,c.completed_at,c.score,c.answers,c.report_revision,
            v.definition,v.version, (c.guest_id IS NOT NULL OR COALESCE(v.definition->>'category'='mystery_guest',FALSE)) AS is_guest_audit,
            control_guest_evidence_public(c) AS evidence_public FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id
            JOIN restaurants r ON r.key=c.restaurant_key AND COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
            WHERE c.id=$1 AND c.report_state='active' AND c.completed_at IS NOT NULL AND
            (CASE WHEN $3::bigint IS NOT NULL THEN c.guest_id=$3 AND v.definition->>'category'='mystery_guest'
             ELSE ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) END)""" + guard, body["id"], scope, guest_id,*args)
        if not row:
            return web.json_response({"error": "not_found"}, status=404, headers=NO_STORE)
        photo_rows = await conn.fetch("SELECT id,question_key FROM control_check_photos WHERE check_id=$1 ORDER BY gallery_slot,id", row["id"])
    result = dict(row)
    for key in ("definition", "answers"):
        if isinstance(result[key], str):
            result[key] = json.loads(result[key])
    result["completed_at"] = result["completed_at"].isoformat()
    result["due_at"] = result["due_at"].isoformat()
    result["score"] = float(result["score"]) if result["score"] is not None else None
    result["sections"] = report_sections(result["definition"], result["answers"] or {},
                                        group_report_photos(photo_rows))
    result["privacy_pending"] = guest_report_pending(user,row,result["definition"])
    result["review_required"] = bool(row.get("is_guest_audit",result["definition"].get("category")=="mystery_guest") and not row.get("evidence_public",False))
    result.pop("is_guest_audit",None)
    result.pop("evidence_public",None)
    if result["privacy_pending"]:
        hide_unreviewed_report_evidence(result["sections"])
        result["answers"] = {}
    result["summary"] = {key: sum(section[key] for section in result["sections"])
                         for key in ("earned", "possible", "passed", "failed", "excluded", "evidence", "unanswered", "unknown")}
    return web.json_response({"report": result}, headers=NO_STORE)


def pdf_content_disposition(row, definition):
    """Readable UTF-8 filename plus an ASCII fallback for older browsers."""
    def part(value):
        value = unicodedata.normalize("NFC", str(value or "Отчёт"))
        value = "".join(ch if not unicodedata.category(ch).startswith("C") else " " for ch in value)
        return re.sub(r'[<>:"/\\|?*]+', " ", value).strip(" .")[:60].strip(" .") or "Отчёт"
    day = row["completed_at"].astimezone(ZoneInfo("Europe/Moscow")).strftime("%Y-%m-%d")
    name = f'WOKKER — {part(row["restaurant_name"])} — {part(definition.get("title"))} — {day} — {row["id"]}.pdf'
    return f'attachment; filename="WOKKER-Report-{row["id"]}.pdf"; filename*=UTF-8\'\'{quote(name, safe="")}'


async def native_pdf_session(request):
    """Native POST download: use only the scoped HttpOnly cookie, never a URL credential.
    The non-authenticating session hint prevents a different tab's cookie from
    silently switching the account. All report authorization remains server-side.
    """
    from deploy.control_full_off.native_authority import is_private, private_form
    if is_private(request):
        return await private_form(request) or (None, None, None)
    if request.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
        return None, None, None
    origin = request.headers.get("Origin")
    if origin and origin != "null":
        try:
            parsed = urlsplit(origin)
            if origin != "https://wokkeruser.ru" and (parsed.scheme not in ("http", "https")
                    or parsed.netloc != getattr(request, "host", None)):
                return None, None, None
        except ValueError:
            return None, None, None
    if request.content_type != "application/x-www-form-urlencoded" or (request.content_length or 0) > 1024:
        return None, None, None
    try:
        form = await request.post()
        if len(form) != 3 or set(form) != {"id", "kind", "session_hint"}:
            return None, None, None
        kind = form["kind"]
        if kind not in SESSION_COOKIE_NAMES:
            return None, None, None
        token = request.cookies.get(SESSION_COOKIE_NAMES[kind], "")
        hint = form["session_hint"]
        if not (32 <= len(token) <= 256 and isinstance(hint, str) and len(hint) == 16
                and hint.isascii() and hmac.compare_digest(token[-16:], hint)):
            return None, None, None
        return hashlib.sha256(token.encode()).hexdigest(), kind, receipt_id(form["id"])
    except (ValueError, TypeError, KeyError):
        return None, None, None


@routes.post("/api/control/checks/operational")
@routes.post("/api/control/checks/operational/pdf")
@routes.post("/api/control/checks/operational/download")
async def operational_report(request):
    """Read-only report and authenticated native PDF attachment."""
    from routes.control_operational import build_report, compare_network, compare_repeats
    native = request.path.endswith("/download")
    pdf = native or request.path.endswith("/pdf")
    if native:
        from routes.portal_control_mobile import API_HEADER, bound_user
        form = None
        if request.content_type == "application/x-www-form-urlencoded" and 0 < (request.content_length or 0) <= 1024:
            try:
                form = await request.post()
            except (ValueError, TypeError):
                return report_error("forbidden", 403)
        if form is not None and form.get("kind") == API_HEADER:
            if (set(form) != {"id", "kind", "session_hint"} or len(form) != 3
                    or form.getall("kind") != [API_HEADER]):
                return report_error("forbidden", 403)
            user = await bound_user(request, form["session_hint"])
            try:
                body = {"id": receipt_id(form["id"])}
            except (ValueError, TypeError):
                return report_error("invalid_id", 400)
        else:
            digest, kind, cid = await native_pdf_session(request)
            if not digest:
                return web.json_response({"error": "forbidden"}, status=403, headers=NO_STORE)
            user = await control_user(request, session_digest=digest)
            if user and user.get("control_client_kind") != kind:
                user = None
            body = {"id": cid}
    else:
        user = await control_user(request)
    if not user:
        return web.json_response({"error": "forbidden"}, status=403, headers=NO_STORE)
    if not native:
        try:
            body = await request.json()
            if not isinstance(body, dict) or not valid_control_id(body.get("id")):
                raise ValueError()
        except (ValueError, TypeError):
            return web.json_response({"error": "invalid_id"}, status=400, headers=NO_STORE)
    scope = await completed_report_scope(user)
    guest_id = user["user_id"] if is_mystery_guest(user) else None
    guard, args = portal_audit_guard(user, 4, "report")
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            row = await conn.fetchrow("""SELECT c.id,c.restaurant_key,r.name AS restaurant_name,
                c.version_id,c.due_at,c.completed_at,c.score,c.answers,v.definition,v.version,c.report_revision,
                (c.guest_id IS NOT NULL OR COALESCE(v.definition->>'category'='mystery_guest',FALSE)) AS is_guest_audit,
                control_guest_evidence_public(c) AS evidence_public,c.guest_evidence_revision
                FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id
                JOIN restaurants r ON r.key=c.restaurant_key AND COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
                WHERE c.id=$1 AND c.report_state='active' AND c.completed_at IS NOT NULL AND
                (CASE WHEN $3::bigint IS NOT NULL THEN c.guest_id=$3 AND v.definition->>'category'='mystery_guest'
                 ELSE ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) END)""" + guard,
                body["id"], scope, guest_id,*args)
            if not row:
                return web.json_response({"error": "not_found"}, status=404, headers=NO_STORE)
            definition = json.loads(row["definition"]) if isinstance(row["definition"],str) else row["definition"]
            guest_audit = row.get("is_guest_audit",definition.get("category")=="mystery_guest")
            review_required = bool(guest_audit and not row.get("evidence_public",False))
            pending = guest_report_pending(user,row,definition) or (pdf and review_required)
            photo_rows = await conn.fetch("SELECT id,question_key FROM control_check_photos WHERE check_id=$1 ORDER BY gallery_slot,id", row["id"])
            history = await conn.fetch("""SELECT c.completed_at,c.score,c.answers,
                ARRAY(SELECT p.question_key FROM control_check_photos p WHERE p.check_id=c.id) AS photo_keys
                FROM control_checks c
                WHERE c.report_state='active' AND c.restaurant_key=$1 AND c.version_id=$2 AND
                (c.completed_at,c.id)<=($3,$4) AND c.completed_at IS NOT NULL
                AND ($5::bigint IS NULL OR c.guest_id=$5)
                """ + (" AND c.guest_id IS NULL AND (c.self_started_by=$6 OR c.completed_by=$6)" if portal_audit_only(user) else "") + """
                ORDER BY c.completed_at DESC,c.id DESC LIMIT 5""",
                row["restaurant_key"], row["version_id"], row["completed_at"],row["id"],guest_id,
                *((user["user_id"],) if portal_audit_only(user) else ()))
            tasks = []
            if guest_id is None and not pdf:
                tasks = await conn.fetch("""SELECT t.id,t.question_key,t.status,t.due_at,
                    COALESCE(t.due_at<NOW() AND t.status!='closed',FALSE) AS overdue,
                    ARRAY(SELECT p.id::text FROM control_task_photos p WHERE p.task_id=t.id
                          ORDER BY p.id DESC LIMIT 100) AS after_photo_ids
                    FROM control_tasks t WHERE t.check_id=$1 AND t.report_active AND ($2::boolean OR t.assignee_id=$3)
                    ORDER BY t.id""", row["id"],completed_report_task_view(user),user["user_id"])
            if pending:
                tasks = [dict(t,after_photo_ids=[]) for t in tasks]
            network_rows = None
            if guest_id is None and scope is None and not portal_audit_only(user):
                # The cutoff is the audit time, not PDF download time. A later audit
                # or a different template version must not change this comparison.
                network_rows = await conn.fetch("""WITH latest AS (
                    SELECT DISTINCT ON (c.restaurant_key) c.id,c.restaurant_key,c.score,c.answers
                    FROM control_checks c WHERE c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND c.version_id=$1
                    AND c.completed_at >= $2::timestamptz-INTERVAL '90 days'
                    AND (c.completed_at,c.id)<=($2,$3)
                    ORDER BY c.restaurant_key,c.completed_at DESC,c.id DESC
                )
                SELECT latest.score,latest.answers,
                    ARRAY(SELECT p.question_key FROM control_check_photos p
                          WHERE p.check_id=latest.id) AS photo_keys FROM latest""",
                    row["version_id"],row["completed_at"],row["id"])
            evidence = {}
            if pdf and not pending:
                # PDF contains original audit evidence only. Correction evidence remains online.
                before_ids = [p["id"] for p in photo_rows]
                if len(before_ids)>200:
                    return web.json_response({"error":"report_photo_limit"},status=413,headers=NO_STORE)
                before_meta = await conn.fetch("""SELECT id,octet_length(content) AS size
                    FROM control_check_photos WHERE check_id=$1 AND id=ANY($2::bigint[])""",
                    row["id"],before_ids)
                if sum(p["size"] or 0 for p in before_meta)>40*1024*1024:
                    return web.json_response({"error":"report_photo_limit"},status=413,headers=NO_STORE)
                for p in before_meta:
                    raw = await conn.fetchval("SELECT content FROM control_check_photos WHERE id=$1 AND check_id=$2",p["id"],row["id"])
                    if raw is not None:
                        evidence[("before",str(p["id"]))] = bytes(raw)
            generated_at = await conn.fetchval("SELECT NOW()")
    definition = json.loads(row["definition"]) if isinstance(row["definition"],str) else row["definition"]
    answers = json.loads(row["answers"]) if isinstance(row["answers"],str) else row["answers"]
    sections = report_sections(definition,answers or {},group_report_photos(photo_rows))
    network = compare_network(row,definition,network_rows,report_sections) if network_rows is not None else None
    repeats = compare_repeats(definition,sections,history,report_sections) if guest_id is None else None
    if pending:
        hide_unreviewed_report_evidence(sections)
    result = build_report(row,definition,sections,history,tasks,generated_at,network,repeats,
                          include_correction_summary=not pdf)
    result["privacy_pending"] = pending
    result["report_revision"] = row.get("report_revision",0)
    result["review_required"] = review_required
    if pending:
        result["photo_count"] = len(photo_rows)
    if pdf:
        from routes.control_operational_pdf import render_operational_pdf
        data = await asyncio.to_thread(render_operational_pdf,result,evidence)
        return web.Response(body=data,content_type="application/pdf",headers={
            **NO_STORE,"X-Content-Type-Options":"nosniff",
            "Content-Disposition":pdf_content_disposition(row,definition)})
    response = web.json_response({"report":result},headers=NO_STORE)
    if getattr(request, "headers", {}).get("X-Control-Session") and browser_session_kind(request) and user.get("control_client_kind") in SESSION_COOKIE_NAMES:
        set_resume_cookie(response,user["control_client_kind"],request.headers["Authorization"][7:].strip())
    return response


@routes.post("/api/control/checks/operational/review")
async def review_guest_report(request):
    """Legacy review endpoint retired; completed reports publish automatically."""
    user = await control_user(request)
    if not user or not _is_hr_or_super(user) or is_mystery_guest(user) or mobile_session(user):
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    return web.json_response({"error":"review_retired"},status=410,headers=NO_STORE)


@routes.post("/api/control/checks/report/photo")
async def report_photo(request):
    user = await control_user(request)
    if not user:
        return web.Response(status=403, headers=NO_STORE)
    try:
        body = await request.json()
        cid = body["id"]
        raw = body["photo_id"]
        if not valid_control_id(cid) or not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal() or len(raw) > 19 or not valid_control_id(int(raw)):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.Response(status=400, headers=NO_STORE)
    scope = await completed_report_scope(user)
    guest_id = user["user_id"] if is_mystery_guest(user) else None
    guard, args = portal_audit_guard(user, 6, "report")
    async with db.get_pool(request.app).acquire() as conn:
        row = await conn.fetchrow("""SELECT p.content FROM control_check_photos p
            JOIN control_checks c ON c.id=p.check_id JOIN control_template_versions v ON v.id=c.version_id
            WHERE c.id=$1 AND p.id=$2 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND c.completed_at IS NOT NULL AND
            (CASE WHEN $4::bigint IS NOT NULL THEN c.guest_id=$4 AND v.definition->>'category'='mystery_guest'
             ELSE ($3::text[] IS NULL OR c.restaurant_key=ANY($3)) END) AND ($5::boolean OR $4::bigint IS NOT NULL OR control_guest_evidence_public(c))""" + guard, cid, int(raw), scope, guest_id,_is_hr_or_super(user),*args)
    if not row:
        return web.Response(status=404, headers=NO_STORE)
    return await safe_photo_response(row["content"])


def valid_draft_revision(value):
    return type(value) is int and 0 <= value < 2**53 - 1


def validate_check_draft(definition, draft):
    if not isinstance(draft, dict) or set(draft) != {"answers", "comments", "index"}:
        raise ValueError("invalid_draft")
    questions = {f"{i}:{j}": q for i, section in enumerate(definition["sections"])
                 for j, q in enumerate(section["questions"])}
    answers, comments, index = draft["answers"], draft["comments"], draft["index"]
    if not isinstance(answers, dict) or not isinstance(comments, dict):
        raise ValueError("invalid_draft")
    if set(answers) - questions.keys() or set(comments) - questions.keys():
        raise ValueError("unknown_question")
    if type(index) is not int or not 0 <= index < len(questions):
        raise ValueError("invalid_draft")
    for key, comment in comments.items():
        if not isinstance(comment, str) or len(comment) > 4000:
            raise ValueError("invalid_comment")
    for key, answer in answers.items():
        if not isinstance(answer, dict) or set(answer) != {"value", "comment"}:
            raise ValueError("invalid_draft")
        if answer["comment"] != comments.get(key, ""):
            raise ValueError("invalid_comment")
        value = answer["value"]
        kind = questions[key]["type"]
        # Incomplete text/numeric input is allowed in a draft, not in a final report.
        if not isinstance(value, str) or len(value) > (64 if kind in ("number", "temperature") else 4000):
            raise ValueError("invalid_draft")
        if kind == "yes_no_na" and value not in ("yes", "no", "na"):
            raise ValueError("invalid_draft")
        if kind == "photo" and value != "photo":
            raise ValueError("invalid_draft")
    return draft


def portal_audit_guard(user, index, mode="execute"):
    """Own ordinary audits only for newly admitted portal executors."""
    if not portal_audit_only(user):
        return "", ()
    from utils.sales_restaurant_status import active_sql
    own = (f"(c.self_started_by=${index} OR c.completed_by=${index})" if mode == "report"
           else f"(c.self_started_by=${index} OR (c.report_state='rework' AND c.rework_by=${index}))")
    if mode == "list":
        own = f"(c.self_started_by=${index} OR c.completed_by=${index} OR (c.report_state='rework' AND c.rework_by=${index}))"
    return (f" AND c.guest_id IS NULL AND v.definition->>'category' IN ('audit','checklist') AND {own}"
            f" AND EXISTS (SELECT 1 FROM restaurants ar WHERE ar.key=c.restaurant_key AND {active_sql('ar.force_status')})",
            (user["user_id"],))


async def refresh_portal_auditor(conn, user, cid=None):
    if not portal_audit_only(user):
        return user
    from routes.portal_control_mobile import execution_account
    row = await conn.fetchrow("SELECT * FROM users WHERE user_id=$1 FOR SHARE", user["user_id"])
    current = await execution_account(conn, dict(row), lock_scope=True) if row else None
    if not portal_audit_only(current) or current["control_portal_execution_kind"] != user["control_portal_execution_kind"]:
        return None
    if cid is not None:
        # Keep the selected restaurant's current status/territory stable through the write.
        from utils.sales_restaurant_status import active_sql
        restaurant = await conn.fetchval(f"""SELECT r.key FROM restaurants r JOIN control_checks c ON c.restaurant_key=r.key
            WHERE c.id=$1 AND {active_sql('r.force_status')}
            AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
            AND ($2::text[] IS NULL OR r.key=ANY($2)) FOR SHARE OF r""",
            cid, current["control_portal_execution_scope"])
        if restaurant is None:
            return None
    return current


async def locked_check_draft(conn, cid, scope, user):
    if portal_audit_only(user):
        user = await refresh_portal_auditor(conn, user, cid)
        if user is None:
            return None
        scope = await restaurant_scope(user)
    guard, args = portal_audit_guard(user, 5)
    return await conn.fetchrow("""SELECT c.id,c.completed_at,c.draft_payload,c.draft_revision,c.report_state,v.definition
        FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id
        WHERE c.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND (c.self_started_by IS NULL OR c.self_started_by=$4) AND (c.report_state='active' OR (c.report_state='rework' AND c.rework_by=$4)) AND (CASE WHEN $3::bigint IS NOT NULL
            THEN c.guest_id=$3 AND v.definition->>'category'='mystery_guest'
            ELSE c.guest_id IS NULL AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) END)
        """ + guard + " FOR UPDATE OF c", cid, scope, user["user_id"] if is_mystery_guest(user) else None,user["user_id"], *args)


async def private_check_draft(conn, cid, uid):
    row = await conn.fetchrow("""SELECT answers,draft_payload FROM control_check_drafts
        WHERE check_id=$1 AND user_id=$2""", cid, uid)
    if not row:
        return None
    payload = row["draft_payload"]
    if payload is not None:
        return json.loads(payload) if isinstance(payload,str) else payload
    # CONTROL 2.0 stored only yes/no/NA values, separately for every employee.
    answers = json.loads(row["answers"]) if isinstance(row["answers"],str) else row["answers"]
    return {"answers": {key: {"value": value, "comment": ""} for key,value in answers.items()
                        if value in ("yes","no","na")}, "comments": {}, "index": 0}


@routes.post("/api/control/checks/draft")
@routes.post("/api/control/checks/draft/save")
async def check_draft(request):
    user = await control_user(request)
    if not user:
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    save = request.path.endswith("/save")
    try:
        body = await request.json()
        if not isinstance(body, dict) or not valid_control_id(body.get("id")):
            raise ValueError("invalid_id")
        if save and not valid_draft_revision(body.get("revision")):
            raise ValueError("invalid_revision")
    except (ValueError, TypeError) as exc:
        return web.json_response({"error": str(exc)}, status=400, headers=NO_STORE)
    scope = await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            row = await locked_check_draft(conn, body["id"], scope, user)
            if not row:
                return web.json_response({"error": "not_found"}, status=404, headers=NO_STORE)
            if row["completed_at"]:
                return web.json_response({"error": "already_completed"}, status=409, headers=NO_STORE)
            revision = row["draft_revision"]
            if save:
                if body["revision"] != revision:
                    return web.json_response({"error": "draft_conflict"}, status=409, headers=NO_STORE)
                definition = json.loads(row["definition"]) if isinstance(row["definition"], str) else row["definition"]
                try:
                    draft = validate_check_draft(definition, body.get("draft"))
                except ValueError as exc:
                    return web.json_response({"error": str(exc)}, status=400, headers=NO_STORE)
                revision = await conn.fetchval("""UPDATE control_checks
                    SET draft_revision=draft_revision+1 WHERE id=$1
                    RETURNING draft_revision""", row["id"])
                await conn.execute("""INSERT INTO control_check_drafts(check_id,user_id,answers,revision,draft_payload)
                    VALUES($1,$2,\'{}\'::jsonb,$3,$4::jsonb) ON CONFLICT(check_id,user_id) DO UPDATE SET
                    revision=EXCLUDED.revision,draft_payload=EXCLUDED.draft_payload,updated_at=NOW()""",
                    row["id"],user["user_id"],revision,json.dumps(draft,ensure_ascii=False))
                return web.json_response({"revision": revision}, headers=NO_STORE)
            draft = await private_check_draft(conn,row["id"],user["user_id"])
            photos = await conn.fetch("SELECT id,question_key,gallery_slot,uploaded_by FROM control_check_photos WHERE check_id=$1 ORDER BY question_key,gallery_slot", row["id"])
            retained_receipt = row.get("report_state") == "rework" and await conn.fetchval("SELECT EXISTS(SELECT 1 FROM control_check_receipts WHERE check_id=$1)",row["id"])
            staged_key = None
            definition = json.loads(row["definition"]) if isinstance(row["definition"], str) else row["definition"]
            if receipt_required(definition) and not retained_receipt:
                staged_key = await conn.fetchval("SELECT receipt_key FROM control_draft_receipts WHERE check_id=$1 AND user_id=$2",row["id"],user["user_id"])
            return web.json_response({"revision": revision, "draft": draft, **({"retained_receipt": True} if retained_receipt else {}),
                                      **({"receipt_key": staged_key} if staged_key else {}),
                                      "photo_keys": list(dict.fromkeys(p["question_key"] for p in photos)),
                                      "photos": [{"id": str(p["id"]), "question_key": p["question_key"], "gallery_slot": p["gallery_slot"], "can_delete": p["uploaded_by"] == user["user_id"]} for p in photos]}, headers=NO_STORE)


def valid_receipt_key(value):
    return isinstance(value,str) and re.fullmatch(r"[a-f0-9]{32}",value) is not None


def decode_receipt(encoded):
    import base64
    if not isinstance(encoded,str) or not encoded or len(encoded)>6990510:
        raise ValueError("invalid_receipt")
    return sanitize_photo(base64.b64decode(encoded,validate=True))


RECEIPT_CHUNK_BYTES = 512 * 1024
RECEIPT_MAX_BYTES = 5 * 1024 * 1024


def receipt_upload_error(code, status):
    return web.json_response({"error":code},status=status,headers=NO_STORE)


async def receipt_upload_access(conn, cid, scope, user):
    row=await locked_check_draft(conn,cid,scope,user)
    if not row:
        return None,receipt_upload_error("not_found",404)
    if row["completed_at"]:
        return None,receipt_upload_error("already_completed",409)
    definition=json.loads(row["definition"]) if isinstance(row["definition"],str) else row["definition"]
    if not receipt_required(definition) or (row["report_state"]=="rework" and await conn.fetchval(
            "SELECT EXISTS(SELECT 1 FROM control_check_receipts WHERE check_id=$1)",cid)):
        return None,receipt_upload_error("invalid_receipt",400)
    return row,None


async def receive_receipt_chunk(request,user):
    """Persist acknowledged byte ranges privately; replay never appends twice."""
    started=time.monotonic()
    try:
        raw=[request.headers.get(h,"") for h in ("X-Control-Check-Id","X-Control-Chunk-Offset","X-Control-Upload-Length")]
        if any(not v.isascii() or not v.isdecimal() or len(v)>19 for v in raw):
            raise ValueError()
        cid,offset,total=map(int,raw)
        key=request.headers.get("X-Control-Receipt-Key")
        expected=request.headers.get("X-Control-Expected-Key") or None
        replace=request.headers.get("X-Control-Replace-Upload")=="1"
        finalize=request.headers.get("X-Control-Finalize-Upload")=="1"
        if not valid_control_id(cid) or not valid_receipt_key(key) or (expected is not None and not valid_receipt_key(expected)):
            raise ValueError()
        if not 0<total<=RECEIPT_MAX_BYTES or not 0<=offset<total or offset%RECEIPT_CHUNK_BYTES:
            raise ValueError()
        length=min(RECEIPT_CHUNK_BYTES,total-offset)
        if finalize and offset+length!=total:
            raise ValueError()
        if request.content_length is not None and request.content_length!=length:
            raise ValueError()
        data=await request.read()
        if len(data)!=length:
            raise ValueError()
    except ConnectionError:
        logging.info("CONTROL receipt chunk interrupted")
        return receipt_upload_error("upload_interrupted",408)
    except (ValueError,TypeError):
        return receipt_upload_error("invalid_receipt",400)
    logging.info("CONTROL receipt chunk read: offset=%d bytes=%d total_bytes=%d elapsed_ms=%d",offset,length,total,round((time.monotonic()-started)*1000))
    uid=user["user_id"]
    user=await control_user(request)
    if not user or user["user_id"]!=uid:
        return receipt_upload_error("forbidden",403)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            _,error=await receipt_upload_access(conn,cid,scope,user)
            if error is not None:
                return error
            previous=await conn.fetchval("SELECT receipt_key FROM control_draft_receipts WHERE check_id=$1 AND user_id=$2",cid,uid)
            if previous==key:
                return web.json_response({"offset":total,"receipt_key":key},headers=NO_STORE)
            if previous!=expected:
                return receipt_upload_error("receipt_conflict",409)
            await conn.execute("DELETE FROM control_receipt_uploads WHERE check_id=$1 AND user_id=$2 AND updated_at<NOW()-INTERVAL '1 day'",cid,uid)
            upload=await conn.fetchrow("""SELECT receipt_key,expected_key,total_bytes,octet_length(content) AS received
                FROM control_receipt_uploads WHERE check_id=$1 AND user_id=$2""",cid,uid)
            if not upload or upload["receipt_key"]!=key:
                if offset!=0 or (upload and not replace):
                    return receipt_upload_error("upload_conflict",409)
                await conn.execute("""INSERT INTO control_receipt_uploads(check_id,user_id,receipt_key,expected_key,total_bytes,content)
                    VALUES($1,$2,$3,$4,$5,$6) ON CONFLICT(check_id,user_id) DO UPDATE SET
                    receipt_key=EXCLUDED.receipt_key,expected_key=EXCLUDED.expected_key,total_bytes=EXCLUDED.total_bytes,
                    content=EXCLUDED.content,updated_at=NOW()""",cid,uid,key,expected,total,data)
                received=length
            else:
                if upload["expected_key"]!=expected or upload["total_bytes"]!=total:
                    return receipt_upload_error("upload_conflict",409)
                received=upload["received"]
                if offset<received:
                    existing=await conn.fetchval("SELECT substring(content from $3 for $4) FROM control_receipt_uploads WHERE check_id=$1 AND user_id=$2",cid,uid,offset+1,length)
                    if offset+length>received or existing!=data:
                        return receipt_upload_error("upload_conflict",409)
                elif offset==received:
                    await conn.execute("UPDATE control_receipt_uploads SET content=content||$3::bytea,updated_at=NOW() WHERE check_id=$1 AND user_id=$2",cid,uid,data)
                    received+=length
                else:
                    return receipt_upload_error("upload_conflict",409)
    logging.info("CONTROL receipt chunk acknowledged: offset=%d total_bytes=%d elapsed_ms=%d",received,total,round((time.monotonic()-started)*1000))
    if finalize:
        # The last chunk is already durable. Replays can finalize without
        # resending prior chunks, and older clients can still finalize separately.
        result=await finish_receipt_upload(request,user,{"id":cid,"receipt_key":key,"expected_key":expected,"upload_length":total})
        if result.status!=200:
            return result
        return web.json_response({"offset":received,"receipt_key":key},headers=NO_STORE)
    return web.json_response({"offset":received},headers=NO_STORE)


async def finish_receipt_upload(request,user,body):
    cid,key,expected,total=body["id"],body["receipt_key"],body["expected_key"],body["upload_length"]
    if not valid_control_id(cid) or not valid_receipt_key(key) or (expected is not None and not valid_receipt_key(expected)) or type(total) is not int or not 0<total<=RECEIPT_MAX_BYTES:
        return receipt_upload_error("invalid_receipt",400)
    scope=await restaurant_scope(user)
    uid=user["user_id"]
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            _,error=await receipt_upload_access(conn,cid,scope,user)
            if error is not None:
                return error
            previous=await conn.fetchval("SELECT receipt_key FROM control_draft_receipts WHERE check_id=$1 AND user_id=$2",cid,uid)
            if previous==key:
                return web.json_response({"receipt_key":key},headers=NO_STORE)
            if previous!=expected:
                return receipt_upload_error("receipt_conflict",409)
            upload=await conn.fetchrow("""SELECT content,updated_at FROM control_receipt_uploads
                WHERE check_id=$1 AND user_id=$2 AND receipt_key=$3 AND expected_key IS NOT DISTINCT FROM $4
                AND total_bytes=$5 AND octet_length(content)=$5 AND updated_at>=NOW()-INTERVAL '1 day'""",cid,uid,key,expected,total)
            if not upload:
                return receipt_upload_error("upload_incomplete",409)
    try:
        content,mime=await asyncio.to_thread(sanitize_photo,upload["content"])
    except (ValueError,TypeError):
        return receipt_upload_error("invalid_receipt",400)
    # Revalidate session, permissions and immutable transfer after decoding.
    user=await control_user(request)
    if not user or user["user_id"]!=uid:
        return receipt_upload_error("forbidden",403)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            _,error=await receipt_upload_access(conn,cid,scope,user)
            if error is not None:
                return error
            previous=await conn.fetchval("SELECT receipt_key FROM control_draft_receipts WHERE check_id=$1 AND user_id=$2",cid,uid)
            if previous==key:
                return web.json_response({"receipt_key":key},headers=NO_STORE)
            if previous!=expected:
                return receipt_upload_error("receipt_conflict",409)
            matches=await conn.fetchval("""SELECT EXISTS(SELECT 1 FROM control_receipt_uploads
                WHERE check_id=$1 AND user_id=$2 AND receipt_key=$3 AND expected_key IS NOT DISTINCT FROM $4
                AND total_bytes=$5 AND content=$6 AND updated_at>=NOW()-INTERVAL '1 day')""",cid,uid,key,expected,total,upload["content"])
            if not matches:
                return receipt_upload_error("upload_conflict",409)
            await conn.execute("""INSERT INTO control_draft_receipts(check_id,user_id,receipt_key,content_type,content)
                VALUES($1,$2,$3,$4,$5) ON CONFLICT(check_id,user_id) DO UPDATE SET
                receipt_key=EXCLUDED.receipt_key,content_type=EXCLUDED.content_type,content=EXCLUDED.content,updated_at=NOW()""",cid,uid,key,mime,content)
            await conn.execute("DELETE FROM control_receipt_uploads WHERE check_id=$1 AND user_id=$2",cid,uid)
    return web.json_response({"receipt_key":key},headers=NO_STORE)


@routes.post("/api/control/checks/draft/receipt")
async def draft_receipt(request):
    """Stage private evidence for the current executor. Never publish until completion."""
    started=time.monotonic()
    def phase(name):
        logging.info("CONTROL receipt phase=%s elapsed_ms=%d",name,round((time.monotonic()-started)*1000))
    phase("start")
    user = await control_user(request)
    phase("authenticated")
    if not user:
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        binary=request.content_type=="application/octet-stream"
        if binary and "X-Control-Chunk-Offset" in request.headers:
            return await receive_receipt_chunk(request,user)
        if binary:
            raw_id=request.headers.get("X-Control-Check-Id","")
            if not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id)>19:
                raise ValueError()
            body={"id":int(raw_id),"expected_key":request.headers.get("X-Control-Expected-Key") or None,
                  "receipt_key":request.headers.get("X-Control-Receipt-Key"),"receipt":await request.read()}
        else:
            body=await request.json()
            if isinstance(body,dict) and set(body)=={"id","expected_key","receipt_key","upload_length"}:
                return await finish_receipt_upload(request,user,body)
        phase("body_read")
        if not isinstance(body,dict) or not valid_control_id(body.get("id")):
            raise ValueError()
        expected=body.get("expected_key")
        if expected is not None and not valid_receipt_key(expected):
            raise ValueError()
        key=body.get("receipt_key")
        if key is not None and not valid_receipt_key(key):
            raise ValueError()
        if set(body)!={"id","expected_key","receipt_key"} | ({"receipt"} if key is not None else set()):
            raise ValueError()
        if binary:
            if key is None or not 0<len(body["receipt"])<=5*1024*1024:
                raise ValueError()
        elif key is not None and (not isinstance(body["receipt"],str) or not body["receipt"] or len(body["receipt"])>6990510):
            raise ValueError()
    except ConnectionError:
        logging.info("CONTROL receipt body interrupted")
        return receipt_upload_error("upload_interrupted",408)
    except (ValueError,TypeError):
        return web.json_response({"error":"invalid_receipt"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    phase("scope_resolved")
    # Decode outside the write transaction; authorization and optimistic key are
    # checked again under the row lock before any evidence is stored.
    if key is not None:
        try:
            content,mime=await asyncio.to_thread(sanitize_photo if binary else decode_receipt,body["receipt"])
            phase("decoded")
        except (ValueError,TypeError):
            return web.json_response({"error":"invalid_receipt"},status=400,headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            phase("lock_start")
            row=await locked_check_draft(conn,body["id"],scope,user)
            phase("locked")
            if not row:
                return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
            if row["completed_at"]:
                return web.json_response({"error":"already_completed"},status=409,headers=NO_STORE)
            definition=json.loads(row["definition"]) if isinstance(row["definition"],str) else row["definition"]
            if not receipt_required(definition) or (row["report_state"]=="rework" and await conn.fetchval(
                "SELECT EXISTS(SELECT 1 FROM control_check_receipts WHERE check_id=$1)",row["id"])):
                return web.json_response({"error":"invalid_receipt"},status=400,headers=NO_STORE)
            previous=await conn.fetchval("SELECT receipt_key FROM control_draft_receipts WHERE check_id=$1 AND user_id=$2",row["id"],user["user_id"])
            phase("previous_read")
            if key is not None and previous==key:
                # A replay of an already committed upload does not rewrite evidence.
                return web.json_response({"receipt_key":key},headers=NO_STORE)
            if previous!=expected:
                # The client must reload the current draft before retrying stale changes.
                return web.json_response({"error":"receipt_conflict"},status=409,headers=NO_STORE)
            await conn.execute("DELETE FROM control_receipt_uploads WHERE check_id=$1 AND user_id=$2",row["id"],user["user_id"])
            if key is None:
                await conn.execute("DELETE FROM control_draft_receipts WHERE check_id=$1 AND user_id=$2",row["id"],user["user_id"])
            else:
                await conn.execute("""INSERT INTO control_draft_receipts(check_id,user_id,receipt_key,content_type,content)
                    VALUES($1,$2,$3,$4,$5) ON CONFLICT(check_id,user_id) DO UPDATE SET
                    receipt_key=EXCLUDED.receipt_key,content_type=EXCLUDED.content_type,content=EXCLUDED.content,updated_at=NOW()""",
                    row["id"],user["user_id"],key,mime,content)
                phase("stored")
    phase("committed")
    return web.json_response({"receipt_key":key},headers=NO_STORE)


@routes.post("/api/control/checks/complete")
async def complete_check(request):
    started=time.monotonic()
    def phase(name):
        logging.info("CONTROL completion phase=%s elapsed_ms=%d",name,round((time.monotonic()-started)*1000))
    phase("start")
    user = await control_user(request)
    phase("authenticated")
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        if not isinstance(body,dict) or not valid_control_id(body.get("id")):
            raise ValueError()
    except (ValueError,TypeError):
        return web.json_response({"error":"invalid_check"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    phase("acquire_pool")
    async with db.get_pool(request.app).acquire() as conn:
        phase("pool_acquired")
        async with conn.transaction():
            phase("lock_check")
            if portal_audit_only(user):
                user = await refresh_portal_auditor(conn, user, body["id"])
                if user is None:
                    return report_error("not_found",404)
                scope = await restaurant_scope(user)
            guard, args = portal_audit_guard(user, 5)
            row=await conn.fetchrow("""SELECT c.*,v.definition FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id
                WHERE c.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND (c.self_started_by IS NULL OR c.self_started_by=$4) AND (c.report_state='active' OR (c.report_state='rework' AND c.rework_by=$4)) AND (CASE WHEN $3::bigint IS NOT NULL THEN c.guest_id=$3 AND v.definition->>'category'='mystery_guest' ELSE c.guest_id IS NULL AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) END)""" + guard + " FOR UPDATE OF c",body["id"],scope,user['user_id'] if is_mystery_guest(user) else None,user["user_id"],*args)
            phase("check_locked")
            if not row:
                return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
            if row["completed_at"]:
                return web.json_response({"error":"already_completed"},status=409,headers=NO_STORE)
            if mobile_session(user) or row.get("draft_revision", 0):
                if not valid_draft_revision(body.get("revision")) or body["revision"] != row.get("draft_revision", 0):
                    return web.json_response({"error":"draft_conflict"},status=409,headers=NO_STORE)
            if mobile_session(user) or row.get("draft_revision",0):
                saved = await private_check_draft(conn,row["id"],user["user_id"])
                if body.get("answers") != (saved["answers"] if saved else {}):
                    return web.json_response({"error":"draft_conflict"},status=409,headers=NO_STORE)
            definition=json.loads(row["definition"]) if isinstance(row["definition"],str) else row["definition"]
            try:
                photos=await conn.fetch("SELECT question_key FROM control_check_photos WHERE check_id=$1",row["id"])
                score,violations=score_check(definition,body.get("answers"),{p["question_key"] for p in photos})
            except ValueError as exc:
                return web.json_response({"error":str(exc)},status=400,headers=NO_STORE)
            phase("answers_validated")
            retained_receipt = row.get("report_state") == "rework" and await conn.fetchval("SELECT EXISTS(SELECT 1 FROM control_check_receipts WHERE check_id=$1)",row["id"])
            if receipt_required(definition) and not retained_receipt:
                key=body.get("receipt_key")
                if key is not None:
                    if not valid_receipt_key(key) or "receipt" in body:
                        return web.json_response({"error":"invalid_receipt"},status=400,headers=NO_STORE)
                    # Copy inside PostgreSQL: no image transfer or decoding on completion.
                    stored=await conn.fetchval("""INSERT INTO control_check_receipts(check_id,content_type,content)
                        SELECT check_id,content_type,content FROM control_draft_receipts
                        WHERE check_id=$1 AND user_id=$2 AND receipt_key=$3
                        ON CONFLICT(check_id) DO UPDATE SET content_type=EXCLUDED.content_type,
                        content=EXCLUDED.content,created_at=NOW() RETURNING check_id""",row["id"],user["user_id"],key)
                    if stored is None:
                        return web.json_response({"error":"receipt_conflict"},status=409,headers=NO_STORE)
                else:
                    # Compatibility for older mobile shells already open during rollout.
                    if not body.get("receipt"):
                        return web.json_response({"error":"receipt_required"},status=400,headers=NO_STORE)
                    try:
                        content,mime=await asyncio.to_thread(decode_receipt,body["receipt"])
                    except (ValueError,TypeError):
                        return web.json_response({"error":"invalid_receipt"},status=400,headers=NO_STORE)
                    await conn.execute("""INSERT INTO control_check_receipts(check_id,content_type,content)
                        VALUES($1,$2,$3) ON CONFLICT(check_id) DO UPDATE SET
                        content_type=EXCLUDED.content_type,content=EXCLUDED.content,created_at=NOW()""",row["id"],mime,content)
            phase("receipt_ready")
            if row.get("report_state")=="rework":
                report_revision=await snapshot_report(conn,row,user["user_id"],"resubmit","Повторное завершение проверки", "active",body["answers"],score)
                await conn.execute("""UPDATE control_checks SET completed_at=COALESCE(original_completed_at,NOW()),
                    completed_by=$1,answers=$2::jsonb,score=$3,draft_payload=NULL,report_state='active',
                    rework_by=NULL,original_completed_at=NULL,report_revision=$5 WHERE id=$4""",
                    user["user_id"],json.dumps(body["answers"]),score,row["id"],report_revision)
                await sync_report_tasks(conn,row["id"],violations)
            else:
                await conn.execute("UPDATE control_checks SET completed_at=NOW(),completed_by=$1,answers=$2::jsonb,score=$3,draft_payload=NULL WHERE id=$4",user["user_id"],json.dumps(body["answers"]),score,row["id"])
                tasks=[(key,q["text"],bool(q.get("critical"))) for key,q in violations
                       if q.get("create_task") or q.get("critical")]
                if tasks:
                    await conn.execute("""INSERT INTO control_tasks(check_id,question_key,description,critical)
                        SELECT $1,t.question_key,t.description,t.critical
                        FROM unnest($2::text[],$3::text[],$4::boolean[]) AS t(question_key,description,critical)""",
                        row["id"],[t[0] for t in tasks],[t[1] for t in tasks],[t[2] for t in tasks])
            phase("report_and_tasks_written")
            if receipt_required(definition):
                await conn.execute("DELETE FROM control_draft_receipts WHERE check_id=$1",row["id"])
                await conn.execute("DELETE FROM control_receipt_uploads WHERE check_id=$1",row["id"])
            phase("commit_transaction")
        phase("transaction_committed")
    logging.info("CONTROL completion committed: elapsed_ms=%d staged_receipt=%s",round((time.monotonic()-started)*1000),bool(body.get("receipt_key")))
    return web.json_response({"score":score,"violations":len(violations)},headers=NO_STORE)


@routes.post("/api/control/receipts")
async def list_receipts(request):
    user = await control_user(request)
    if not receipt_viewer(user):
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        body = await request.json()
        before = body.get("before") if isinstance(body,dict) else None
        if before is not None:
            before=receipt_id(before)
    except (ValueError,TypeError):
        return web.json_response({"error":"invalid_id"},status=400,headers=NO_STORE)
    scope = await completed_report_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        rows = await conn.fetch("""SELECT c.id::text AS id, c.completed_at, r.name AS restaurant_name,
            v.definition->>'title' AS title, p.created_at,
            CASE WHEN NOT $3::boolean AND (c.guest_id IS NOT NULL OR v.definition->>'category'='mystery_guest'
                OR lower(btrim(COALESCE(u.position,'')))='тайный гость'
                OR EXISTS(SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=c.completed_by))
                THEN 'Тайный гость' ELSE u.full_name END AS auditor_name
            FROM control_check_receipts p JOIN control_checks c ON c.id=p.check_id
            JOIN restaurants r ON r.key=c.restaurant_key AND COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
            JOIN control_template_versions v ON v.id=c.version_id
            LEFT JOIN users u ON u.user_id=c.completed_by
            WHERE c.completed_at IS NOT NULL AND c.report_state='active'
            AND ($1::text[] IS NULL OR c.restaurant_key=ANY($1))
            AND ($2::bigint IS NULL OR c.id<$2)
            ORDER BY c.id DESC LIMIT 101""",scope,int(before) if before is not None else None,_is_hr_or_super(user))
    items=[{"id":r["id"],"restaurant_name":r["restaurant_name"],"title":r["title"],
            "completed_at":r["completed_at"].isoformat(),"created_at":r["created_at"].isoformat(),
            "auditor_name":r["auditor_name"]} for r in rows[:100]]
    return web.json_response({"receipts":items,"more":len(rows)>100},headers=NO_STORE)


@routes.post("/api/control/receipts/file")
async def receipt_file(request):
    user = await control_user(request)
    if not receipt_viewer(user):
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        cid=receipt_id(body.get("id"))
    except (ValueError,TypeError,AttributeError):
        return web.json_response({"error":"invalid_id"},status=400,headers=NO_STORE)
    scope=await completed_report_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        data=await conn.fetchval("""SELECT p.content FROM control_check_receipts p
            JOIN control_checks c ON c.id=p.check_id WHERE c.id=$1 AND c.completed_at IS NOT NULL
            AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис')
            AND c.report_state='active' AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2))""",int(cid),scope)
    if data is None:
        return web.Response(status=404,headers=NO_STORE)
    return await safe_photo_response(data)


@routes.post("/api/control/receipts/delete")
async def delete_receipt(request):
    user=await control_user(request)
    if not receipt_manager(user):
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        cid=receipt_id(body.get("id"))
        from datetime import datetime
        created=datetime.fromisoformat(body["created_at"])
        if created.tzinfo is None:
            raise ValueError()
    except (ValueError,TypeError,AttributeError,KeyError):
        return web.json_response({"error":"invalid_id"},status=400,headers=NO_STORE)
    scope=await completed_report_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            check=await conn.fetchval("""SELECT c.id FROM control_checks c WHERE c.id=$1
                AND c.completed_at IS NOT NULL AND c.report_state='active'
                AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status,'open') <> 'closed'
                    AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис')
                AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) FOR UPDATE""",cid,scope)
            if check is None:
                return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
            deleted=await conn.fetchval("""DELETE FROM control_check_receipts
                WHERE check_id=$1 AND created_at=$2 RETURNING check_id""",cid,created)
            if deleted is None:
                return web.json_response({"error":"receipt_changed"},status=409,headers=NO_STORE)
            await conn.execute("""INSERT INTO control_receipt_deletions(check_id,actor_id,receipt_created_at)
                VALUES($1,$2,$3)""",cid,user["user_id"],created)
    return web.json_response({"ok":True},headers=NO_STORE)


def task_manager(user):
    if portal_audit_only(user):
        return False
    if not control_allowed(user) or is_mystery_guest(user):
        return False
    if operations_admin(user) or _is_tu(user):
        return True
    perms=user.get("permissions")
    if isinstance(perms,str):
        try:
            perms=json.loads(perms)
        except (ValueError,TypeError):
            return False
    return isinstance(perms,dict) and perms.get("control_manage") is True

def task_transition(status, action, manager, assigned, comment):
    if action == "start" and status == "new" and assigned:
        return "in_progress"
    if action == "submit" and status == "in_progress" and assigned and comment:
        return "review"
    if action == "approve" and status == "review" and manager and not assigned:
        return "closed"
    if action == "return" and status == "review" and manager and not assigned and comment:
        return "in_progress"
    raise ValueError("invalid_transition")

@routes.post("/api/control/tasks")
async def list_tasks(request):
    user = await control_user(request)
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    scope = await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        rows = await conn.fetch("""SELECT t.id,t.check_id,t.question_key,t.description,t.critical,t.status,t.created_at,t.due_at,c.restaurant_key,r.name AS restaurant_name, CASE WHEN $4::boolean OR NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=t.assignee_id) THEN t.assignee_id ELSE NULL END AS assignee_id,
            (t.due_at<NOW() AND t.status!='closed') AS overdue
            FROM control_tasks t JOIN control_checks c ON c.id=t.check_id JOIN restaurants r ON r.key=c.restaurant_key AND COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
            WHERE c.report_state='active' AND t.report_active AND ($1::text[] IS NULL OR c.restaurant_key=ANY($1))
            AND ($2::boolean OR t.assignee_id=$3)
            ORDER BY t.critical DESC,t.id DESC LIMIT 200""",scope,task_manager(user) and not mobile_session(user),user["user_id"],_is_hr_or_super(user))
    items=[]
    for row in rows:
        item=dict(row)
        for key in ("created_at","due_at"):
            item[key]=item[key].isoformat() if item[key] else None
        items.append(item)
    return web.json_response({"tasks":items,"manager":task_manager(user) and not mobile_session(user),"user_id":user["user_id"]},headers=NO_STORE)

@routes.post("/api/control/tasks/assignees")
async def task_assignees(request):
    user = await control_user(request)
    if not user or not task_manager(user) or mobile_session(user):
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    try:
        body = await request.json()
        cid = body["id"]
        if not valid_control_id(cid):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.json_response({"error": "invalid_id"}, status=400, headers=NO_STORE)
    scope = await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        task = await conn.fetchrow("""SELECT c.restaurant_key FROM control_tasks t JOIN control_checks c ON c.id=t.check_id
            WHERE t.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND t.report_active AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2))""", cid, scope)
        if not task:
            return web.json_response({"error": "not_found"}, status=404, headers=NO_STORE)
        rows = await conn.fetch("""SELECT u.user_id,u.full_name,u.position,u.is_super_admin,u.is_admin,u.is_fired,u.permissions
            FROM users u WHERE u.restaurant_key=$1 AND NOT EXISTS
            (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
            ORDER BY u.full_name,u.user_id""", task["restaurant_key"])
    return web.json_response({"assignees": [{"id": str(r["user_id"]), "name": r["full_name"] or "Без имени",
        "position": r["position"] or ""} for r in rows if control_allowed(dict(r)) and not is_mystery_guest(dict(r))]}, headers=NO_STORE)


@routes.post("/api/control/tasks/evidence")
async def task_evidence(request):
    user = await control_user(request)
    if not user or is_mystery_guest(user):
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    try:
        body = await request.json()
        tid = body["id"]
        if not valid_control_id(tid):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.json_response({"error": "invalid_id"}, status=400, headers=NO_STORE)
    scope = await restaurant_scope(user)
    manager = task_manager(user) and not mobile_session(user)
    async with db.get_pool(request.app).acquire() as conn:
        task = await conn.fetchrow("""SELECT t.check_id,t.question_key FROM control_tasks t JOIN control_checks c ON c.id=t.check_id
            WHERE t.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND t.report_active AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) AND ($3::boolean OR t.assignee_id=$4)""",
            tid, scope, manager, user["user_id"])
        if not task:
            return web.json_response({"error": "not_found"}, status=404, headers=NO_STORE)
        before = await conn.fetch("SELECT p.id,p.created_at FROM control_check_photos p JOIN control_checks c ON c.id=p.check_id WHERE p.check_id=$1 AND p.question_key=$2 AND ($3::boolean OR control_guest_evidence_public(c)) ORDER BY p.gallery_slot,p.id",
            task["check_id"], task["question_key"],_is_hr_or_super(user))
        after = await conn.fetch("SELECT p.id,p.created_at FROM control_task_photos p JOIN control_tasks t ON t.id=p.task_id JOIN control_checks c ON c.id=t.check_id WHERE p.task_id=$1 AND ($2::boolean OR control_guest_evidence_public(c)) ORDER BY p.id DESC LIMIT 100", tid,_is_hr_or_super(user))
        history = await conn.fetch("""SELECT h.action,CASE WHEN $2::boolean OR control_guest_evidence_public(c) THEN h.details->>'comment' ELSE NULL END AS comment,h.created_at
            FROM control_task_history h JOIN control_tasks t ON t.id=h.task_id JOIN control_checks c ON c.id=t.check_id WHERE h.task_id=$1 ORDER BY h.id DESC LIMIT 100""", tid,_is_hr_or_super(user))
    def photo(r):
        return {"id": str(r["id"]), "created_at": r["created_at"].isoformat()}
    return web.json_response({"before": photo(before[0]) if before else None, "before_photos": [photo(r) for r in before],
        "after": [photo(r) for r in after], "history": [{"action": r["action"], "comment": r["comment"] or "",
        "created_at": r["created_at"].isoformat()} for r in history]}, headers=NO_STORE)


@routes.post("/api/control/tasks/evidence/photo")
async def task_evidence_photo(request):
    user = await control_user(request)
    if not user or is_mystery_guest(user):
        return web.Response(status=403, headers=NO_STORE)
    try:
        body = await request.json()
        tid, kind, raw = body["id"], body["kind"], body["photo_id"]
        if not valid_control_id(tid) or kind not in ("before", "after") or not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal() or len(raw)>19 or not valid_control_id(int(raw)):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.Response(status=400, headers=NO_STORE)
    scope = await restaurant_scope(user)
    manager = task_manager(user) and not mobile_session(user)
    # Both variants bind the evidence to the exact authorized task.
    join = ("JOIN control_check_photos p ON p.check_id=t.check_id AND p.question_key=t.question_key"
            if kind == "before" else "JOIN control_task_photos p ON p.task_id=t.id")
    async with db.get_pool(request.app).acquire() as conn:
        row = await conn.fetchrow("""SELECT p.content FROM control_tasks t JOIN control_checks c ON c.id=t.check_id
            """ + join + """ WHERE t.id=$1 AND p.id=$2 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND t.report_active AND ($3::text[] IS NULL OR c.restaurant_key=ANY($3))
            AND ($4::boolean OR t.assignee_id=$5) AND ($6::boolean OR control_guest_evidence_public(c))""", tid, int(raw), scope, manager, user["user_id"],_is_hr_or_super(user))
    if not row:
        return web.Response(status=404, headers=NO_STORE)
    return await safe_photo_response(row["content"])


@routes.post("/api/control/checks/operational/evidence")
async def operational_evidence_photo(request):
    user = await control_user(request)
    if not user or is_mystery_guest(user):
        return web.Response(status=403, headers=NO_STORE)
    try:
        body = await request.json()
        tid, kind, raw = body["id"], body["kind"], body["photo_id"]
        if not valid_control_id(tid) or kind not in ("before", "after") or not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal() or len(raw)>19 or not valid_control_id(int(raw)):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.Response(status=400, headers=NO_STORE)
    scope = await completed_report_scope(user)
    manager = completed_report_task_view(user)
    # Both variants bind the evidence to the exact authorized task.
    join = ("JOIN control_check_photos p ON p.check_id=t.check_id AND p.question_key=t.question_key"
            if kind == "before" else "JOIN control_task_photos p ON p.task_id=t.id")
    async with db.get_pool(request.app).acquire() as conn:
        row = await conn.fetchrow("""SELECT p.content FROM control_tasks t JOIN control_checks c ON c.id=t.check_id
            """ + join + """ WHERE t.id=$1 AND p.id=$2 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND t.report_active AND c.completed_at IS NOT NULL AND ($3::text[] IS NULL OR c.restaurant_key=ANY($3))
            AND ($4::boolean OR t.assignee_id=$5) AND ($6::boolean OR control_guest_evidence_public(c))""", tid, int(raw), scope, manager, user["user_id"],_is_hr_or_super(user))
    if not row:
        return web.Response(status=404, headers=NO_STORE)
    return await safe_photo_response(row["content"])


@routes.post("/api/control/tasks/change")
async def change_task(request):
    from datetime import datetime
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        if not isinstance(body,dict) or not valid_control_id(body.get("id")):
            raise ValueError()
        action=body.get("action")
        comment=body.get("comment","")
        if not isinstance(comment,str) or len(comment)>4000:
            raise ValueError()
        comment=comment.strip()
    except (ValueError,TypeError):
        return web.json_response({"error":"invalid_request"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    if (mobile_session(user) and action not in ("start", "submit")) or (desktop_session(user) and action in ("start", "submit")):
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    manager=task_manager(user) and not mobile_session(user)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            row=await conn.fetchrow("""SELECT t.*,c.restaurant_key FROM control_tasks t
                JOIN control_checks c ON c.id=t.check_id WHERE t.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис')
                AND c.report_state='active' AND t.report_active AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) FOR UPDATE OF c,t""",body["id"],scope)
            if not row or (not manager and row["assignee_id"]!=user["user_id"]):
                return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
            details={"comment":comment,"previous_status":row["status"]}
            if action=="assign":
                if not manager or row["status"] not in ("new","in_progress"):
                    return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
                try:
                    assignee=body["assignee_id"]
                    if isinstance(assignee,str) and assignee.isascii() and assignee.isdecimal() and len(assignee)<=19:
                        assignee=int(assignee)
                    due=datetime.fromisoformat(body["due_at"])
                    if not valid_control_id(assignee) or due.tzinfo is None:
                        raise ValueError()
                except (ValueError,TypeError,KeyError):
                    return web.json_response({"error":"invalid_assignment"},status=400,headers=NO_STORE)
                target=await conn.fetchrow("""SELECT * FROM users u WHERE user_id=$1 AND restaurant_key=$2
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)""",assignee,row["restaurant_key"])
                if not target or is_mystery_guest(dict(target)) or not control_allowed(dict(target)):
                    return web.json_response({"error":"invalid_assignee"},status=400,headers=NO_STORE)
                await conn.execute("UPDATE control_tasks SET assignee_id=$1,due_at=$2 WHERE id=$3",assignee,due,row["id"])
                details.update({"assignee_id":assignee,"due_at":due.isoformat(),"previous_assignee_id":row["assignee_id"]})
                status=row["status"]
            else:
                try:
                    status=task_transition(row["status"],action,manager,row["assignee_id"]==user["user_id"],comment)
                except ValueError as exc:
                    return web.json_response({"error":str(exc)},status=409,headers=NO_STORE)
                if action=="submit":
                    import base64
                    try:
                        encoded=body.get("photo")
                        if not isinstance(encoded,str) or len(encoded)>6990510:
                            raise ValueError()
                        data=base64.b64decode(encoded,validate=True)
                        data,mime=await asyncio.to_thread(sanitize_photo,data)
                    except (ValueError,TypeError):
                        return web.json_response({"error":"Требуется фото устранения JPG или PNG до 5 МБ"},status=400,headers=NO_STORE)
                    pid=await conn.fetchval("""INSERT INTO control_task_photos(task_id,uploaded_by,content_type,content)
                        VALUES($1,$2,$3,$4) RETURNING id""",row["id"],user["user_id"],mime,data)
                    details["photo_id"]=pid
                await conn.execute("UPDATE control_tasks SET status=$1 WHERE id=$2",status,row["id"])
            details["status"]=status
            await conn.execute("INSERT INTO control_task_history(task_id,actor_id,action,details) VALUES($1,$2,$3,$4::jsonb)",row["id"],user["user_id"],action,json.dumps(details,ensure_ascii=False))
    return web.json_response({"status":status},headers=NO_STORE)

@routes.post("/api/control/tasks/history")
async def task_history(request):
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        if not isinstance(body,dict) or not valid_control_id(body.get("id")):
            raise ValueError()
    except (ValueError,TypeError):
        return web.json_response({"error":"invalid_request"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        rows=await conn.fetch("""SELECT CASE WHEN $5::boolean OR NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=h.actor_id) THEN h.actor_id ELSE NULL END AS actor_id,h.action,
            CASE WHEN $5::boolean THEN h.details WHEN control_guest_evidence_public(c) THEN h.details::jsonb - 'assignee_id' - 'previous_assignee_id' ELSE h.details::jsonb - 'assignee_id' - 'previous_assignee_id' - 'comment' END AS details,h.created_at FROM control_task_history h
            JOIN control_tasks t ON t.id=h.task_id JOIN control_checks c ON c.id=t.check_id
            WHERE t.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND t.report_active AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2))
            AND ($3::boolean OR t.assignee_id=$4) ORDER BY h.id""",body["id"],scope,task_manager(user),user["user_id"],_is_hr_or_super(user))
    return web.json_response({"history":[{"actor_id":r["actor_id"],"action":r["action"],"details":json.loads(r["details"]) if isinstance(r["details"],str) else r["details"],"created_at":r["created_at"].isoformat()} for r in rows]},headers=NO_STORE)


HACCP_KINDS = {"fridge":"°C","freezer":"°C","food_temperature":"°C","fryer_oil":"%","equipment":"ед."}

def reading_number(value):
    from decimal import Decimal, InvalidOperation
    if type(value) not in (int,float,str):
        raise ValueError("invalid_number")
    try:
        number=Decimal(str(value))
        if not number.is_finite() or abs(number)>1000000 or number.as_tuple().exponent < -4:
            raise ValueError("invalid_number")
        return number
    except InvalidOperation:
        raise ValueError("invalid_number")

def reading_deviation(value, lower, upper):
    return not lower <= value <= upper

def journal_json(row):
    from decimal import Decimal
    from datetime import datetime
    return {k: str(v) if isinstance(v,Decimal) else v.isoformat() if isinstance(v,datetime) else v for k,v in dict(row).items()}

@routes.post("/api/control/haccp/equipment")
async def haccp_equipment(request):
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        rows=await conn.fetch("""SELECT e.id,e.restaurant_key,e.name,e.kind,e.unit,e.lower_limit,e.upper_limit,r.value AS last_value,r.recorded_at AS last_recorded_at,r.deviation AS last_deviation
            FROM control_equipment e LEFT JOIN LATERAL
            (SELECT value,recorded_at,deviation FROM control_readings WHERE equipment_id=e.id ORDER BY id DESC LIMIT 1) r ON TRUE
            WHERE e.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND ($1::text[] IS NULL OR e.restaurant_key=ANY($1)) ORDER BY e.restaurant_key,e.name LIMIT 500""",scope)
    return web.json_response({"equipment":[journal_json(r) for r in rows],"manager":task_manager(user),"kinds":HACCP_KINDS},headers=NO_STORE)

@routes.post("/api/control/haccp/equipment/save")
async def haccp_save_equipment(request):
    user=await control_user(request)
    if not user or not task_manager(user):
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        key,name,kind=body["restaurant_key"],body["name"],body["kind"]
        if not all(isinstance(x,str) for x in (key,name,kind)) or not name.strip() or len(name)>200 or kind not in HACCP_KINDS:
            raise ValueError()
        lower,upper=reading_number(body["lower_limit"]),reading_number(body["upper_limit"])
        if lower>upper:
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return web.json_response({"error":"invalid_equipment"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    if scope is not None and key not in scope:
        return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        if not await conn.fetchval("SELECT 1 FROM restaurants WHERE key=$1 AND COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'",key):
            return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
        eid=await conn.fetchval("""INSERT INTO control_equipment(restaurant_key,name,kind,unit,lower_limit,upper_limit,created_by)
            VALUES($1,$2,$3,$4,$5,$6,$7) RETURNING id""",key,name.strip(),kind,HACCP_KINDS[kind],lower,upper,user["user_id"])
    return web.json_response({"id":eid},status=201,headers=NO_STORE)

@routes.post("/api/control/haccp/readings/add")
async def haccp_add_reading(request):
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        eid=body["equipment_id"]
        value=reading_number(body["value"])
        comment=body.get("comment","")
        if not valid_control_id(eid) or not isinstance(comment,str) or len(comment)>4000:
            raise ValueError()
    except (ValueError,TypeError,KeyError,AttributeError):
        return web.json_response({"error":"invalid_reading"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            e=await conn.fetchrow("SELECT * FROM control_equipment WHERE id=$1 AND restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND ($2::text[] IS NULL OR restaurant_key=ANY($2)) FOR SHARE",eid,scope)
            if not e:
                return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
            deviation=reading_deviation(value,e["lower_limit"],e["upper_limit"])
            if deviation and not comment.strip():
                return web.json_response({"error":"Укажите комментарий к отклонению"},status=400,headers=NO_STORE)
            rid=await conn.fetchval("""INSERT INTO control_readings(equipment_id,value,lower_limit,upper_limit,deviation,comment,recorded_by)
                VALUES($1,$2,$3,$4,$5,$6,$7) RETURNING id""",eid,value,e["lower_limit"],e["upper_limit"],deviation,comment.strip(),user["user_id"])
    return web.json_response({"id":rid,"deviation":deviation},status=201,headers=NO_STORE)

@routes.post("/api/control/haccp/readings")
async def haccp_readings(request):
    from datetime import date,timedelta
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        eid=body["equipment_id"]
        start,end=date.fromisoformat(body["start"]),date.fromisoformat(body["end"])
        if not valid_control_id(eid) or not 0 <= (end-start).days <= 366:
            raise ValueError()
        exclusive=end+timedelta(days=1)
    except (ValueError,TypeError,KeyError,OverflowError):
        return web.json_response({"error":"invalid_period"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        rows=await conn.fetch("""SELECT r.id,r.equipment_id,r.value,r.lower_limit,r.upper_limit,r.deviation,r.comment,r.recorded_at FROM control_readings r JOIN control_equipment e ON e.id=r.equipment_id
            WHERE e.id=$1 AND e.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND ($2::text[] IS NULL OR e.restaurant_key=ANY($2))
            AND r.recorded_at >= ($3::date::timestamp AT TIME ZONE 'Europe/Moscow')
            AND r.recorded_at < ($4::date::timestamp AT TIME ZONE 'Europe/Moscow')
            ORDER BY r.id DESC LIMIT 1001""",eid,scope,start,exclusive)
    return web.json_response({"readings":[journal_json(r) for r in rows[:1000]],"truncated":len(rows)>1000},headers=NO_STORE)


def next_schedule_due(due, frequency, anchor_day):
    from datetime import timedelta
    from calendar import monthrange
    from zoneinfo import ZoneInfo
    local=due.astimezone(ZoneInfo("Europe/Moscow"))
    if frequency in ("daily","weekly"):
        return local+timedelta(days=1 if frequency=="daily" else 7)
    if frequency!="monthly":
        raise ValueError("invalid_frequency")
    year,month=local.year+(local.month==12),local.month%12+1
    return local.replace(year=year,month=month,day=min(anchor_day,monthrange(year,month)[1]))

async def generate_scheduled_checks(app):
    async with db.get_pool(app).acquire() as conn:
        async with conn.transaction():
            rows=await conn.fetch("""SELECT * FROM control_schedules WHERE active AND restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND next_due<=NOW()+INTERVAL '24 hours'
                ORDER BY next_due LIMIT 100 FOR UPDATE SKIP LOCKED""")
            for row in rows:
                if not await conn.fetchval("""SELECT t.id FROM control_templates t JOIN control_template_versions v ON v.template_id=t.id
                    WHERE v.id=$1 AND t.archived_at IS NULL FOR SHARE OF t SKIP LOCKED""", row["version_id"]):
                    continue
                due=row["next_due"]
                await conn.execute("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at)
                    VALUES($1,$2,$3,$4) ON CONFLICT DO NOTHING""",row["restaurant_key"],row["version_id"],row["created_by"],due)
                await conn.execute("UPDATE control_schedules SET next_due=$1 WHERE id=$2",
                    next_schedule_due(due,row["frequency"],row["anchor_day"]),row["id"])

async def schedule_worker(app):
    import asyncio,logging
    next_receipt_cleanup=0
    while True:
        try:
            await generate_scheduled_checks(app)
        except Exception:
            logging.exception("CONTROL schedule generation failed")
        if time.monotonic()>=next_receipt_cleanup:
            try:
                async with db.get_pool(app).acquire() as conn:
                    await conn.execute("""DELETE FROM control_receipt_uploads WHERE (check_id,user_id) IN (
                        SELECT check_id,user_id FROM control_receipt_uploads
                        WHERE updated_at<NOW()-INTERVAL '1 day' ORDER BY updated_at LIMIT 100 FOR UPDATE SKIP LOCKED)""")
            except Exception:
                logging.exception("CONTROL expired receipt upload cleanup failed")
            next_receipt_cleanup=time.monotonic()+3600
        await asyncio.sleep(60)

@routes.post("/api/control/schedules")
async def list_schedules(request):
    user=await control_user(request)
    if not user or not task_manager(user):
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        rows=await conn.fetch("""SELECT s.id,s.restaurant_key,s.version_id,s.frequency,s.next_due,s.anchor_day,s.active,t.title FROM control_schedules s
            JOIN control_template_versions v ON v.id=s.version_id JOIN control_templates t ON t.id=v.template_id
            WHERE s.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND ($1::text[] IS NULL OR s.restaurant_key=ANY($1)) ORDER BY s.next_due LIMIT 500""",scope)
    return web.json_response({"schedules":[journal_json(r) for r in rows]},headers=NO_STORE)

@routes.post("/api/control/schedules/save")
async def save_schedule(request):
    from datetime import datetime,timezone
    from zoneinfo import ZoneInfo
    user=await control_user(request)
    if not user or not task_manager(user):
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        b=await request.json()
        key,tid,version,freq=b["restaurant_key"],b["template_id"],b["version"],b["frequency"]
        due=datetime.fromisoformat(b["next_due"])
        if not isinstance(key,str) or not valid_control_id(tid) or not valid_control_id(version) or freq not in ("daily","weekly","monthly") or due.tzinfo is None or due<=datetime.now(timezone.utc):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return web.json_response({"error":"invalid_schedule"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    if scope is not None and key not in scope:
        return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            if not await conn.fetchval("SELECT id FROM control_templates WHERE id=$1 AND archived_at IS NULL FOR SHARE", tid):
                return report_error("not_found",404)
            row=await conn.fetchrow("SELECT id,definition FROM control_template_versions WHERE template_id=$1 AND version=$2",tid,version)
            if not row or not await conn.fetchval("SELECT 1 FROM restaurants WHERE key=$1 AND COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'",key):
                return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
            definition=json.loads(row["definition"]) if isinstance(row["definition"],str) else row["definition"]
            if not executable_template(definition):
                return web.json_response({"error":"unsupported_template"},status=400,headers=NO_STORE)
            if definition.get("category")=="mystery_guest":
                return web.json_response({"error":"Назначьте тайного гостя вручную"},status=400,headers=NO_STORE)
            sid=await conn.fetchval("""INSERT INTO control_schedules(restaurant_key,version_id,created_by,frequency,next_due,anchor_day)
                VALUES($1,$2,$3,$4,$5,$6) RETURNING id""",key,row["id"],user["user_id"],freq,due,due.astimezone(ZoneInfo("Europe/Moscow")).day)
    return web.json_response({"id":sid},status=201,headers=NO_STORE)

@routes.post("/api/control/schedules/pause")
async def pause_schedule(request):
    user=await control_user(request)
    if not user or not task_manager(user):
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        b=await request.json()
        if not valid_control_id(b.get("id")):
            raise ValueError()
    except (ValueError,TypeError,AttributeError):
        return web.json_response({"error":"invalid_id"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        sid=await conn.fetchval("UPDATE control_schedules SET active=FALSE WHERE id=$1 AND restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND ($2::text[] IS NULL OR restaurant_key=ANY($2)) RETURNING id",b["id"],scope)
    return web.json_response({"ok":bool(sid)},status=200 if sid else 404,headers=NO_STORE)


@routes.post("/api/control/academy/statistics")
async def academy_statistics(request):
    user=await control_user(request)
    if not user or not task_manager(user):
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        if not isinstance(body,dict):
            raise ValueError()
        key=body.get("restaurant_key")
        if key is not None and (not isinstance(key,str) or not key or len(key)>200):
            raise ValueError()
    except (ValueError,TypeError):
        return web.json_response({"error":"invalid_filter"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    if key is not None:
        if scope is not None and key not in scope:
            return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
        scope=[key]
    async with db.get_pool(request.app).acquire() as conn:
        rows=await conn.fetch("""SELECT u.user_id,u.full_name,u.restaurant_key,
            COUNT(DISTINCT r.course_id) AS attempted_courses,
            COUNT(DISTINCT r.course_id) FILTER (WHERE r.passed) AS passed_courses,
            COUNT(r.course_id) AS attempts
            FROM users u LEFT JOIN academy_test_results r ON r.user_id=u.user_id
            WHERE NOT COALESCE(u.is_fired,FALSE)
            AND lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость'
            AND ($1::text[] IS NULL OR u.restaurant_key=ANY($1))
            GROUP BY u.user_id,u.full_name,u.restaurant_key
            ORDER BY u.restaurant_key,u.full_name,u.user_id LIMIT 1001""",scope)
        courses=await conn.fetchval("SELECT COUNT(*) FROM academy_courses WHERE COALESCE(is_published,TRUE)")
    return web.json_response({"employees":[dict(r) for r in rows[:1000]],"published_courses":courses,"truncated":len(rows)>1000},headers=NO_STORE)


DOCUMENT_CATEGORIES=("standards","instructions","technology","sanitation","equipment","other")

def validate_document(body):
    if not isinstance(body,dict):
        raise ValueError("invalid_document")
    title,content,category=body.get("title"),body.get("content"),body.get("category")
    if not isinstance(title,str) or not title.strip() or len(title)>200:
        raise ValueError("invalid_title")
    if not isinstance(content,str) or not content.strip() or len(content)>100000:
        raise ValueError("invalid_content")
    if category not in DOCUMENT_CATEGORIES:
        raise ValueError("invalid_category")
    key=body.get("restaurant_key")
    if key is not None and (not isinstance(key,str) or not key or len(key)>200):
        raise ValueError("invalid_restaurant")
    return title.strip(),content.strip(),category,key

@routes.post("/api/control/documents")
async def documents(request):
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        rows=await conn.fetch("""SELECT d.id,d.category,d.restaurant_key,v.id AS version_id,v.version,v.title,v.published_at,
            a.acknowledged_at FROM control_documents d JOIN LATERAL
            (SELECT * FROM control_document_versions WHERE document_id=d.id ORDER BY version DESC LIMIT 1) v ON TRUE
            LEFT JOIN control_acknowledgements a ON a.version_id=v.id AND a.user_id=$2
            WHERE NOT d.archived AND (d.restaurant_key IS NULL OR d.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис')) AND (d.restaurant_key IS NULL OR $1::text[] IS NULL OR d.restaurant_key=ANY($1))
            ORDER BY v.published_at DESC LIMIT 501""",scope,user["user_id"])
    return web.json_response({"documents":[journal_json(r) for r in rows[:500]],"truncated":len(rows)>500,"editor":bool(user.get("is_super_admin"))},headers=NO_STORE)

@routes.post("/api/control/documents/save")
async def save_document(request):
    user=await control_user(request)
    if not user or not user.get("is_super_admin"):
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        b=await request.json()
        title,content,category,key=validate_document(b)
        did=b.get("id")
        expected=b.get("version")
        if did is not None and (not valid_control_id(did) or did<=0 or not valid_control_id(expected) or expected<=0):
            raise ValueError("invalid_version")
    except (ValueError,TypeError) as exc:
        return web.json_response({"error":str(exc)[:100]},status=400,headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            if did is None:
                if key is not None and not await conn.fetchval("SELECT 1 FROM restaurants WHERE key=$1 AND COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'",key):
                    return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
                did=await conn.fetchval("INSERT INTO control_documents(category,restaurant_key,created_by) VALUES($1,$2,$3) RETURNING id",category,key,user["user_id"])
                version=1
            else:
                row=await conn.fetchrow("SELECT * FROM control_documents WHERE id=$1 AND NOT archived FOR UPDATE",did)
                if not row:
                    return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
                if row["restaurant_key"]!=key or row["category"]!=category:
                    return web.json_response({"error":"immutable_scope"},status=409,headers=NO_STORE)
                current=await conn.fetchval("SELECT MAX(version) FROM control_document_versions WHERE document_id=$1",did)
                if current!=expected:
                    return web.json_response({"error":"version_conflict"},status=409,headers=NO_STORE)
                version=current+1
            vid=await conn.fetchval("INSERT INTO control_document_versions(document_id,version,title,content,published_by) VALUES($1,$2,$3,$4,$5) RETURNING id",did,version,title,content,user["user_id"])
    return web.json_response({"id":did,"version":version,"version_id":vid},status=201,headers=NO_STORE)

@routes.post("/api/control/documents/read")
async def read_document(request):
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        b=await request.json()
        vid=b["version_id"]
        if not valid_control_id(vid):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return web.json_response({"error":"invalid_id"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        row=await conn.fetchrow("""SELECT v.id,v.document_id,v.version,v.title,v.content,v.published_at,d.category,d.restaurant_key FROM control_document_versions v JOIN control_documents d ON d.id=v.document_id
            WHERE v.id=$1 AND NOT d.archived AND (d.restaurant_key IS NULL OR d.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис')) AND (d.restaurant_key IS NULL OR $2::text[] IS NULL OR d.restaurant_key=ANY($2))""",vid,scope)
    if not row:
        return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
    return web.json_response({"document":journal_json(row)},headers=NO_STORE)

@routes.post("/api/control/documents/acknowledge")
async def acknowledge_document(request):
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        b=await request.json()
        vid=b["version_id"]
        if not valid_control_id(vid):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return web.json_response({"error":"invalid_id"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            row=await conn.fetchrow("""SELECT d.id FROM control_documents d JOIN control_document_versions v ON v.document_id=d.id
                WHERE v.id=$1 AND NOT d.archived AND (d.restaurant_key IS NULL OR d.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис')) AND (d.restaurant_key IS NULL OR $2::text[] IS NULL OR d.restaurant_key=ANY($2)) FOR SHARE OF d""",vid,scope)
            if not row:
                return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
            latest=await conn.fetchval("SELECT id FROM control_document_versions WHERE document_id=$1 ORDER BY version DESC LIMIT 1",row["id"])
            if latest!=vid:
                return web.json_response({"error":"version_changed"},status=409,headers=NO_STORE)
            await conn.execute("INSERT INTO control_acknowledgements(version_id,user_id) VALUES($1,$2) ON CONFLICT DO NOTHING",vid,user["user_id"])
    return web.json_response({"ok":True},headers=NO_STORE)

def photo_content_type(data):
    if not 0 < len(data) <= 5*1024*1024:
        raise ValueError("invalid_photo_size")
    if data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82"):
        return "image/png"
    raise ValueError("invalid_photo_type")

def sanitize_photo(data, *, thumbnail=False):
    from io import BytesIO
    from PIL import Image, ImageOps
    mime = photo_content_type(data)
    expected = "JPEG" if mime == "image/jpeg" else "PNG"
    try:
        with Image.open(BytesIO(data), formats=(expected,)) as source:
            if source.format != expected or source.width * source.height > 20_000_000 or getattr(source, "n_frames", 1) != 1:
                raise ValueError("invalid_photo")
            if thumbnail and expected == "JPEG":
                source.draft("RGB", (240, 240))
            source.load()
            oriented = ImageOps.exif_transpose(source).convert("RGB")
            if thumbnail:
                oriented.thumbnail((240, 240), Image.Resampling.LANCZOS)
            clean = Image.new("RGB", oriented.size)
            clean.paste(oriented)
            output = BytesIO()
            clean.save(output, format=expected, **({"quality": 88} if expected == "JPEG" else {}))
            result = output.getvalue()
            photo_content_type(result)
            return result, mime
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("invalid_photo") from exc

async def safe_photo_response(data, *, thumbnail=False):
    try:
        clean, mime = await asyncio.to_thread(sanitize_photo, bytes(data), thumbnail=thumbnail)
    except (ValueError, TypeError):
        return web.Response(status=404, headers=NO_STORE)
    return web.Response(body=clean, content_type=mime,
                        headers={**NO_STORE, "X-Content-Type-Options": "nosniff"})

@routes.post("/api/control/checks/draft/photo")
async def draft_check_photo(request):
    user = await control_user(request)
    if not user:
        return web.Response(status=403, headers=NO_STORE)
    try:
        body = await request.json()
        cid = body["id"]
        raw = body["photo_id"]
        thumbnail = body.get("thumbnail", False)
        if type(thumbnail) is not bool:
            raise ValueError()
        if not valid_control_id(cid) or not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal() or len(raw)>19 or not valid_control_id(int(raw)):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.Response(status=400, headers=NO_STORE)
    scope = await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            check = await locked_check_draft(conn, cid, scope, user)
            if not check or check["completed_at"]:
                return web.Response(status=404, headers=NO_STORE)
            photo = await conn.fetchrow("SELECT content FROM control_check_photos WHERE check_id=$1 AND id=$2", cid, int(raw))
    if not photo:
        return web.Response(status=404, headers=NO_STORE)
    return await safe_photo_response(photo["content"], thumbnail=thumbnail)


@routes.post("/api/control/checks/draft/photo/delete")
async def delete_draft_check_photo(request):
    user = await control_user(request)
    if not user:
        return web.json_response({"error": "forbidden"}, status=403, headers=NO_STORE)
    try:
        body = await request.json()
        cid, raw, revision = body["id"], body["photo_id"], body["revision"]
        if not valid_control_id(cid) or not valid_draft_revision(revision) or not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal() or len(raw)>19 or not valid_control_id(int(raw)):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.json_response({"error": "invalid_photo"}, status=400, headers=NO_STORE)
    scope = await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            check = await locked_check_draft(conn, cid, scope, user)
            if not check:
                return web.json_response({"error": "not_found"}, status=404, headers=NO_STORE)
            if check["completed_at"]:
                return web.json_response({"error": "already_completed"}, status=409, headers=NO_STORE)
            if revision != check["draft_revision"]:
                return web.json_response({"error": "draft_conflict"}, status=409, headers=NO_STORE)
            removed = await conn.fetchval("DELETE FROM control_check_photos WHERE check_id=$1 AND id=$2 AND uploaded_by=$3 RETURNING question_key", cid, int(raw), user["user_id"])
            if removed is None:
                return web.json_response({"error": "not_found"}, status=404, headers=NO_STORE)
            remaining = await conn.fetchval("SELECT count(*) FROM control_check_photos WHERE check_id=$1 AND question_key=$2", cid, removed)
            revision = await conn.fetchval("UPDATE control_checks SET draft_revision=draft_revision+1 WHERE id=$1 RETURNING draft_revision", cid)
    return web.json_response({"revision": revision, "question_key": removed, "remaining": remaining}, headers=NO_STORE)


def valid_photo_slot(value):
    # Gallery and historical versions store slots as PostgreSQL SMALLINT.
    return type(value) is int and 0 <= value <= 32767


@routes.post("/api/control/checks/photo")
async def upload_check_photo(request):
    import base64
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        binary=getattr(request,"content_type",None)=="application/octet-stream"
        if binary:
            fields={"id":"X-Control-Check-Id","revision":"X-Control-Revision","gallery_slot":"X-Control-Gallery-Slot"}
            integers={key:request.headers.get(header,"") for key,header in fields.items()}
            if any(not value.isascii() or not value.isdecimal() or len(value)>19 for value in integers.values()):
                raise ValueError("invalid_photo")
            body={name:int(value) for name,value in integers.items()}
            body.update(question_key=request.headers.get("X-Control-Question-Key"),request_id=request.headers.get("X-Control-Request-Id"))
            if not valid_draft_revision(body["revision"]) or body["request_id"] is None:
                raise ValueError("invalid_photo")
        else:
            body=await request.json()
        cid,key=body["id"],body["question_key"]
        slot=body.get("gallery_slot",0)
        request_id=body.get("request_id")
        if request_id is not None and (not isinstance(request_id,str) or len(request_id)!=32 or any(ch not in "0123456789abcdef" for ch in request_id)):
            raise ValueError("invalid_request_id")
        if not valid_photo_slot(slot):
            raise ValueError("invalid_photo_slot")
        if not valid_control_id(cid) or not isinstance(key,str) or len(key)>32:
            raise ValueError("invalid_photo")
        if binary:
            if request.content_length is not None and not 0<request.content_length<=5*1024*1024:
                return receipt_upload_error("invalid_photo",413)
            data=await request.read()
        else:
            encoded=body["photo"]
            if not isinstance(encoded,str) or len(encoded)>6990510:
                raise ValueError("invalid_photo")
            data=base64.b64decode(encoded,validate=True)
        data,mime=await asyncio.to_thread(sanitize_photo,data)
    except ConnectionError:
        return receipt_upload_error("upload_interrupted",408)
    except (ValueError,TypeError,KeyError):
        return web.json_response({"error":"invalid_photo"},status=400,headers=NO_STORE)
    if binary:
        # The session may have been revoked while the device uploaded the body.
        refreshed=await control_user(request)
        if not refreshed or refreshed["user_id"]!=user["user_id"]:
            return receipt_upload_error("forbidden",403)
        user=refreshed
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            if portal_audit_only(user):
                user = await refresh_portal_auditor(conn, user, cid)
                if user is None:
                    return report_error("not_found",404)
                scope = await restaurant_scope(user)
            guard, args = portal_audit_guard(user, 5)
            row=await conn.fetchrow("""SELECT c.completed_at,c.draft_revision,v.definition FROM control_checks c
                JOIN control_template_versions v ON v.id=c.version_id WHERE c.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND (c.self_started_by IS NULL OR c.self_started_by=$4) AND (c.report_state='active' OR (c.report_state='rework' AND c.rework_by=$4))
                AND (CASE WHEN $3::bigint IS NOT NULL THEN c.guest_id=$3 AND v.definition->>'category'='mystery_guest' ELSE c.guest_id IS NULL AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) END)""" + guard + " FOR UPDATE OF c",cid,scope,user['user_id'] if is_mystery_guest(user) else None,user["user_id"],*args)
            if not row:
                return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
            if row["completed_at"]:
                return web.json_response({"error":"already_completed"},status=409,headers=NO_STORE)
            definition=json.loads(row["definition"]) if isinstance(row["definition"],str) else row["definition"]
            if mobile_session(user) or row.get("draft_revision", 0):
                if not valid_draft_revision(body.get("revision")):
                    return web.json_response({"error":"draft_conflict"},status=409,headers=NO_STORE)
                if body["revision"] != row.get("draft_revision", 0):
                    if request_id and body["revision"]+1 == row["draft_revision"]:
                        saved=await conn.fetchval("""SELECT id FROM control_check_photos WHERE check_id=$1 AND question_key=$2 AND gallery_slot=$3 AND uploaded_by=$4 AND upload_request_id=$5 AND content=$6 AND content_type=$7""",cid,key,slot,user["user_id"],request_id,data,mime)
                        if saved is not None:
                            return web.json_response({"id":saved,"revision":row["draft_revision"]},headers=NO_STORE)
                    return web.json_response({"error":"draft_conflict"},status=409,headers=NO_STORE)
            keys={f"{i}:{j}" for i,sec in enumerate(definition["sections"]) for j,q in enumerate(sec["questions"])}
            if key not in keys:
                return web.json_response({"error":"unknown_question"},status=400,headers=NO_STORE)
            pid=await conn.fetchval("""INSERT INTO control_check_photos(check_id,question_key,uploaded_by,content_type,content,gallery_slot,upload_request_id)
                VALUES($1,$2,$3,$4,$5,$6,$7) ON CONFLICT(check_id,question_key,gallery_slot) DO UPDATE SET
                uploaded_by=EXCLUDED.uploaded_by,content_type=EXCLUDED.content_type,content=EXCLUDED.content,upload_request_id=EXCLUDED.upload_request_id,created_at=NOW()
                RETURNING id""",cid,key,user["user_id"],mime,data,slot,request_id)
            if mobile_session(user) or row.get("draft_revision", 0):
                revision=await conn.fetchval("UPDATE control_checks SET draft_revision=draft_revision+1 WHERE id=$1 RETURNING draft_revision",cid)
                return web.json_response({"id":pid,"revision":revision},headers=NO_STORE)
    return web.json_response({"id":pid},headers=NO_STORE)

@routes.post("/api/control/checks/photos")
async def list_check_photos(request):
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        cid=body["id"]
        if not valid_control_id(cid):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return web.json_response({"error":"invalid_id"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        rows=await conn.fetch("""SELECT p.id,p.question_key,CASE WHEN $3::boolean OR (c.guest_id IS NULL AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history u WHERE u.user_id=p.uploaded_by)) THEN p.uploaded_by ELSE NULL END AS uploaded_by,p.created_at FROM control_check_photos p
            JOIN control_checks c ON c.id=p.check_id WHERE c.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND (c.self_started_by IS NULL OR c.completed_at IS NOT NULL) AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) AND ($3::boolean OR control_guest_evidence_public(c))""",cid,scope,_is_hr_or_super(user))
    return web.json_response({"photos":[journal_json(r) for r in rows]},headers=NO_STORE)

@routes.get("/api/control/photos/{id:\\d+}")
async def get_check_photo(request):
    user=await control_user(request)
    if not user:
        return web.Response(status=403,headers=NO_STORE)
    raw_id=request.match_info["id"]
    if not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id)>19 or not 0<int(raw_id)<2**63:
        return web.Response(status=404,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        row=await conn.fetchrow("""SELECT p.content,p.content_type FROM control_check_photos p
            JOIN control_checks c ON c.id=p.check_id WHERE p.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND (c.self_started_by IS NULL OR c.completed_at IS NOT NULL) AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) AND ($3::boolean OR control_guest_evidence_public(c))""",int(raw_id),scope,_is_hr_or_super(user))
    if not row:
        return web.Response(status=404,headers=NO_STORE)
    return await safe_photo_response(row["content"])

@routes.post("/api/control/tasks/photos")
async def task_photos(request):
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        tid=body["id"]
        if not valid_control_id(tid):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return web.json_response({"error":"invalid_id"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        task=await conn.fetchrow("""SELECT t.check_id,t.question_key FROM control_tasks t JOIN control_checks c ON c.id=t.check_id
            WHERE t.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND t.report_active AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2)) AND ($3::boolean OR t.assignee_id=$4)""",tid,scope,task_manager(user),user["user_id"])
        if not task:
            return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
        before = await conn.fetch("SELECT p.id,CASE WHEN $3::boolean OR (c.guest_id IS NULL AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history u WHERE u.user_id=p.uploaded_by)) THEN p.uploaded_by ELSE NULL END AS uploaded_by,p.created_at FROM control_check_photos p JOIN control_checks c ON c.id=p.check_id WHERE p.check_id=$1 AND p.question_key=$2 AND ($3::boolean OR control_guest_evidence_public(c)) ORDER BY p.gallery_slot,p.id",task["check_id"],task["question_key"],_is_hr_or_super(user))
        after=await conn.fetch("SELECT p.id,CASE WHEN $2::boolean OR NOT EXISTS (SELECT 1 FROM control_guest_identity_history u WHERE u.user_id=p.uploaded_by) THEN p.uploaded_by ELSE NULL END AS uploaded_by,p.created_at FROM control_task_photos p JOIN control_tasks t ON t.id=p.task_id JOIN control_checks c ON c.id=t.check_id WHERE p.task_id=$1 AND ($2::boolean OR control_guest_evidence_public(c)) ORDER BY p.id DESC LIMIT 100",tid,_is_hr_or_super(user))
    return web.json_response({"before":journal_json(before[0]) if before else None,"before_photos":[journal_json(p) for p in before],"after":[journal_json(p) for p in after]},headers=NO_STORE)

@routes.get("/api/control/task-photos/{id:\\d+}")
async def get_task_photo(request):
    user=await control_user(request)
    if not user:
        return web.Response(status=403,headers=NO_STORE)
    raw_id=request.match_info["id"]
    if not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id)>19 or not 0<int(raw_id)<2**63:
        return web.Response(status=404,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        row=await conn.fetchrow("""SELECT p.content,p.content_type FROM control_task_photos p JOIN control_tasks t ON t.id=p.task_id
            JOIN control_checks c ON c.id=t.check_id WHERE p.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND t.report_active AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2))
            AND ($3::boolean OR t.assignee_id=$4) AND ($5::boolean OR control_guest_evidence_public(c))""",int(raw_id),scope,task_manager(user),user["user_id"],_is_hr_or_super(user))
    if not row:
        return web.Response(status=404,headers=NO_STORE)
    return await safe_photo_response(row["content"])

def analytics_period(body):
    from datetime import date,timedelta
    if not isinstance(body,dict):
        raise ValueError("invalid_period")
    start=date.fromisoformat(body["start"])
    end=date.fromisoformat(body["end"])
    if end<start or (end-start).days>365:
        raise ValueError("invalid_period")
    return start,end+timedelta(days=1)

@routes.post("/api/control/analytics")
async def control_analytics(request):
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        start,end=analytics_period(body)
        key=body.get("restaurant_key")
        if key is not None and not isinstance(key,str):
            raise ValueError()
    except (ValueError,TypeError,KeyError,OverflowError):
        return web.json_response({"error":"Укажите период до 366 дней"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    if key is not None:
        if scope is not None and key not in scope:
            return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
        scope=[key]
    async with db.get_pool(request.app).acquire() as conn:
        rows=await conn.fetch("""WITH bounds AS (
            SELECT ($1::date::timestamp AT TIME ZONE 'Europe/Moscow') AS lo,
                   ($2::date::timestamp AT TIME ZONE 'Europe/Moscow') AS hi
        ), checks AS (
            SELECT c.restaurant_key,COUNT(*) AS completed,COUNT(c.score) AS scored,
                   SUM(c.score) AS score_sum
            FROM control_checks c CROSS JOIN bounds b
            WHERE c.report_state='active' AND c.completed_at>=b.lo AND c.completed_at<b.hi
              AND ($3::text[] IS NULL OR c.restaurant_key=ANY($3))
            GROUP BY c.restaurant_key
        ), tasks AS (
            SELECT c.restaurant_key,COUNT(*) AS tasks_created,
                   COUNT(*) FILTER(WHERE t.critical) AS critical_tasks
            FROM control_tasks t JOIN control_checks c ON c.id=t.check_id CROSS JOIN bounds b
            WHERE c.report_state='active' AND t.report_active AND t.created_at>=b.lo AND t.created_at<b.hi
              AND ($3::text[] IS NULL OR c.restaurant_key=ANY($3))
            GROUP BY c.restaurant_key
        ), overdue AS (
            SELECT c.restaurant_key,COUNT(*) AS overdue_now
            FROM control_tasks t JOIN control_checks c ON c.id=t.check_id
            WHERE c.report_state='active' AND t.report_active AND t.due_at<NOW() AND t.status!='closed'
              AND ($3::text[] IS NULL OR c.restaurant_key=ANY($3))
            GROUP BY c.restaurant_key
        )
        SELECT r.key AS restaurant_key,r.name,CASE WHEN (lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' OR EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=r.territory_manager_id)) THEN NULL ELSE r.territory_manager_id END AS territory_manager_id,CASE WHEN (lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' OR EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=r.territory_manager_id)) THEN NULL ELSE u.full_name END AS territory_manager,COALESCE(c.completed,0) AS completed,
            COALESCE(c.scored,0) AS scored,c.score_sum,
            COALESCE(t.tasks_created,0) AS tasks_created,COALESCE(t.critical_tasks,0) AS critical_tasks,
            COALESCE(o.overdue_now,0) AS overdue_now
        FROM restaurants r LEFT JOIN users u ON u.user_id=r.territory_manager_id LEFT JOIN checks c ON c.restaurant_key=r.key
        LEFT JOIN tasks t ON t.restaurant_key=r.key LEFT JOIN overdue o ON o.restaurant_key=r.key
        WHERE COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис' AND ($3::text[] IS NULL OR r.key=ANY($3)) ORDER BY r.name""",start,end,scope)
    items=[]
    for row in rows:
        item=dict(row)
        total=item.pop("score_sum")
        item["average_score"]=round(float(total)/item["scored"],2) if item["scored"] else None
        items.append(item)
    scored=sum(r["scored"] for r in rows)
    total=sum(float(r["score_sum"] or 0) for r in rows)
    summary={k:sum(i[k] for i in items) for k in ("completed","scored","tasks_created","critical_tasks","overdue_now")}
    summary["average_score"]=round(total/scored,2) if scored else None
    items.sort(key=lambda i:(i["average_score"] is None,-(i["average_score"] or 0),i["name"]))
    territories={}
    for row in rows:
        tid=row["territory_manager_id"]
        group=territories.setdefault(tid,{"manager_id":tid,"name":row["territory_manager"] or "Без закреплённого ТУ","restaurants":0,"completed":0,"scored":0,"tasks_created":0,"critical_tasks":0,"overdue_now":0,"score_sum":0.0})
        group["restaurants"]+=1
        for field in ("completed","scored","tasks_created","critical_tasks","overdue_now"):
            group[field]+=row[field]
        group["score_sum"]+=float(row["score_sum"] or 0)
    for group in territories.values():
        total=group.pop("score_sum")
        group["average_score"]=round(total/group["scored"],2) if group["scored"] else None
    return web.json_response({"summary":summary,"restaurants":items,"territories":list(territories.values())},headers=NO_STORE)

@routes.post("/api/control/analytics/trends")
async def analytics_trends(request):
    from datetime import timedelta
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        start,end=analytics_period(body)
        previous=start-(end-start)
        key=body.get("restaurant_key")
        if key is not None and not isinstance(key,str):
            raise ValueError()
    except (ValueError,TypeError,KeyError,OverflowError):
        return web.json_response({"error":"invalid_period"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    if key is not None:
        if scope is not None and key not in scope:
            return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
        scope=[key]
    async with db.get_pool(request.app).acquire() as conn:
        checks=await conn.fetch("""SELECT (completed_at AT TIME ZONE 'Europe/Moscow')::date AS day,
            COUNT(*) AS completed,COUNT(score) AS scored,SUM(score) AS score_sum
            FROM control_checks WHERE restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND report_state='active' AND completed_at>=($1::date::timestamp AT TIME ZONE 'Europe/Moscow')
            AND completed_at<($2::date::timestamp AT TIME ZONE 'Europe/Moscow')
            AND ($3::text[] IS NULL OR restaurant_key=ANY($3)) GROUP BY 1 ORDER BY 1""",previous,end,scope)
        readings=await conn.fetch("""SELECT (r.recorded_at AT TIME ZONE 'Europe/Moscow')::date AS day,
            COUNT(*) AS readings,COUNT(*) FILTER(WHERE r.deviation) AS deviations
            FROM control_readings r JOIN control_equipment e ON e.id=r.equipment_id
            WHERE e.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND r.recorded_at>=($1::date::timestamp AT TIME ZONE 'Europe/Moscow')
            AND r.recorded_at<($2::date::timestamp AT TIME ZONE 'Europe/Moscow')
            AND ($3::text[] IS NULL OR e.restaurant_key=ANY($3)) GROUP BY 1 ORDER BY 1""",previous,end,scope)
    def summarize(lo,hi):
        cs=[r for r in checks if lo<=r["day"]<hi]
        rs=[r for r in readings if lo<=r["day"]<hi]
        n=sum(r["scored"] for r in cs)
        return {"completed":sum(r["completed"] for r in cs),
                "average_score":round(sum(float(r["score_sum"] or 0) for r in cs)/n,2) if n else None,
                "readings":sum(r["readings"] for r in rs),"deviations":sum(r["deviations"] for r in rs)}
    current=summarize(start,end)
    prior=summarize(previous,start)
    daily=[]
    for offset in range((end-start).days):
        day=start+timedelta(days=offset)
        daily.append({"date":day.isoformat(),**summarize(day,day+timedelta(days=1))})
    return web.json_response({"current":current,"previous":prior,"previous_start":previous.isoformat(),
        "previous_end":(start-timedelta(days=1)).isoformat(),"daily":daily},headers=NO_STORE)

def correction_metrics(row):
    counts = {key: int(row[key]) for key in ("created", "closed", "review", "open", "overdue",
                                               "critical", "due_matured", "on_time", "timed_closed")}
    counts["closure_rate"] = round(100 * counts["closed"] / counts["created"], 2) if counts["created"] else None
    counts["on_time_rate"] = round(100 * counts["on_time"] / counts["due_matured"], 2) if counts["due_matured"] else None
    counts["average_hours"] = round(float(row["average_hours"]), 2) if row["average_hours"] is not None else None
    return counts


@routes.post("/api/control/analytics/corrections")
async def correction_analytics(request):
    from datetime import timedelta
    user = await control_user(request)
    if not user or mobile_session(user) or is_mystery_guest(user):
        return web.json_response({"error": "Доступ запрещён"}, status=403, headers=NO_STORE)
    try:
        body = await request.json()
        start, end = analytics_period(body)
        previous = start - (end - start)
        key = body.get("restaurant_key")
        if key is not None and (not isinstance(key, str) or not key or len(key) > 200):
            raise ValueError()
    except (ValueError, TypeError, KeyError, OverflowError):
        return web.json_response({"error": "Укажите корректный период до 366 дней"}, status=400, headers=NO_STORE)
    scope = await restaurant_scope(user)
    if key is not None:
        if scope is not None and key not in scope:
            return web.json_response({"error": "not_found"}, status=404, headers=NO_STORE)
        scope = [key]
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            rows = await conn.fetch("""WITH bounds AS (
                SELECT ($1::date::timestamp AT TIME ZONE 'Europe/Moscow') AS prior,
                       ($2::date::timestamp AT TIME ZONE 'Europe/Moscow') AS lo,
                       ($3::date::timestamp AT TIME ZONE 'Europe/Moscow') AS hi
            ), cohort AS (
                SELECT t.*, CASE WHEN t.created_at>=b.lo THEN 'current' ELSE 'previous' END AS period,
                       a.approved_at
                FROM control_tasks t JOIN control_checks c ON c.id=t.check_id CROSS JOIN bounds b
                LEFT JOIN LATERAL (
                    SELECT MAX(h.created_at) AS approved_at FROM control_task_history h
                    WHERE h.task_id=t.id AND h.action='approve'
                ) a ON TRUE
                WHERE c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND c.report_state='active' AND t.report_active AND t.created_at>=b.prior AND t.created_at<b.hi
                  AND ($4::text[] IS NULL OR c.restaurant_key=ANY($4))
            )
            SELECT period,COUNT(*) AS created,
                COUNT(*) FILTER(WHERE status='closed') AS closed,
                COUNT(*) FILTER(WHERE status='review') AS review,
                COUNT(*) FILTER(WHERE status IN ('new','in_progress')) AS open,
                COUNT(*) FILTER(WHERE status<>'closed' AND due_at<NOW()) AS overdue,
                COUNT(*) FILTER(WHERE critical) AS critical,
                COUNT(*) FILTER(WHERE due_at<=NOW()) AS due_matured,
                COUNT(*) FILTER(WHERE due_at<=NOW() AND status='closed' AND approved_at<=due_at) AS on_time,
                COUNT(*) FILTER(WHERE status='closed' AND approved_at>=created_at) AS timed_closed,
                AVG(EXTRACT(EPOCH FROM (approved_at-created_at))/3600)
                    FILTER(WHERE status='closed' AND approved_at>=created_at) AS average_hours
            FROM cohort GROUP BY period""", previous, start, end, scope)
            repeated = await conn.fetch("""WITH bounds AS (
                SELECT ($1::date::timestamp AT TIME ZONE 'Europe/Moscow') AS lo,
                       ($2::date::timestamp AT TIME ZONE 'Europe/Moscow') AS hi
            )
            SELECT r.key AS restaurant_key,r.name,
                MIN(t.description) AS description,COUNT(DISTINCT t.check_id) AS checks,
                COUNT(*) FILTER(WHERE t.critical) AS critical,
                COUNT(*) FILTER(WHERE t.status<>'closed') AS unclosed
            FROM control_tasks t JOIN control_checks c ON c.id=t.check_id
            JOIN restaurants r ON r.key=c.restaurant_key AND COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис' CROSS JOIN bounds b
            WHERE c.report_state='active' AND t.report_active AND t.created_at>=b.lo AND t.created_at<b.hi
              AND ($3::text[] IS NULL OR c.restaurant_key=ANY($3))
            GROUP BY r.key,r.name,lower(btrim(t.description))
            HAVING COUNT(DISTINCT t.check_id)>1
            ORDER BY checks DESC,r.name,description,r.key LIMIT 100""", start, end, scope)
    empty = dict.fromkeys(("created", "closed", "review", "open", "overdue", "critical",
                          "due_matured", "on_time", "timed_closed"), 0)
    empty["average_hours"] = None
    periods = {r["period"]: correction_metrics(r) for r in rows}
    return web.json_response({"current": periods.get("current", correction_metrics(empty)),
        "previous": periods.get("previous", correction_metrics(empty)),
        "previous_start": previous.isoformat(), "previous_end": (start-timedelta(days=1)).isoformat(),
        "repeated": [dict(r) for r in repeated], "repeat_limit": 100,
        "basis": "task_created_period_current_status"}, headers=NO_STORE)


RATING_WEIGHTS={"audits":35,"checklists":20,"haccp":20,"tasks":15,"learning":5,"mystery_guest":5}

def calculate_control_rating(values):
    available={k:v for k,v in values.items() if k in RATING_WEIGHTS and v is not None}
    coverage=sum(RATING_WEIGHTS[k] for k in available)
    points=sum(RATING_WEIGHTS[k]*float(v)/100 for k,v in available.items())
    return {"rating":round(points,2) if coverage==100 else None,
            "provisional":round(points*100/coverage,2) if coverage else None,
            "coverage":coverage,"components":{k:values.get(k) for k in RATING_WEIGHTS}}

@routes.post("/api/control/analytics/rating")
async def analytics_rating(request):
    user=await control_user(request)
    if not user:
        return web.json_response({"error":"forbidden"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        start,end=analytics_period(body)
        key=body.get("restaurant_key")
        if key is not None and not isinstance(key,str):
            raise ValueError()
    except (ValueError,TypeError,KeyError,OverflowError):
        return web.json_response({"error":"invalid_period"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    if key is not None:
        if scope is not None and key not in scope:
            return web.json_response({"error":"not_found"},status=404,headers=NO_STORE)
        scope=[key]
    async with db.get_pool(request.app).acquire() as conn:
        rows=await conn.fetch("""WITH bounds AS (
            SELECT ($1::date::timestamp AT TIME ZONE 'Europe/Moscow') lo,
                   ($2::date::timestamp AT TIME ZONE 'Europe/Moscow') hi
        ), checks AS (
            SELECT c.restaurant_key,
                AVG(c.score) FILTER(WHERE COALESCE(v.definition->>'category','checklist')='checklist') AS checklist_score,
                AVG(c.score) FILTER(WHERE v.definition->>'category'='audit') AS audit_score,
                AVG(c.score) FILTER(WHERE v.definition->>'category'='mystery_guest') AS mystery_score
            FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id CROSS JOIN bounds
            WHERE c.report_state='active' AND c.completed_at>=lo AND c.completed_at<hi GROUP BY c.restaurant_key
        ), haccp AS (
            SELECT e.restaurant_key,100.0*COUNT(*) FILTER(WHERE NOT r.deviation)/COUNT(*) score
            FROM control_readings r JOIN control_equipment e ON e.id=r.equipment_id CROSS JOIN bounds
            WHERE r.recorded_at>=lo AND r.recorded_at<hi GROUP BY e.restaurant_key
        ), tasks AS (
            SELECT c.restaurant_key,100.0*COUNT(*) FILTER(WHERE EXISTS(
                SELECT 1 FROM control_task_history h WHERE h.task_id=t.id AND h.action='approve' AND h.created_at<=t.due_at
            ))/COUNT(*) score
            FROM control_tasks t JOIN control_checks c ON c.id=t.check_id CROSS JOIN bounds
            WHERE c.report_state='active' AND t.report_active AND t.due_at>=lo AND t.due_at<hi AND t.due_at<=NOW() GROUP BY c.restaurant_key
        )
        SELECT r.key,r.name,c.checklist_score AS checklists,c.audit_score AS audits,c.mystery_score AS mystery_guest,h.score AS haccp,t.score AS tasks,
            NULL::numeric AS learning
        FROM restaurants r LEFT JOIN checks c ON c.restaurant_key=r.key
        LEFT JOIN haccp h ON h.restaurant_key=r.key LEFT JOIN tasks t ON t.restaurant_key=r.key
        WHERE COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис' AND ($3::text[] IS NULL OR r.key=ANY($3)) ORDER BY r.name""",start,end,scope)
    items=[]
    for r in rows:
        values={k:round(float(r[k]),2) if r[k] is not None else None for k in ("checklists","audits","mystery_guest","haccp","tasks")}
        items.append({"restaurant_key":r["key"],"name":r["name"],**calculate_control_rating(values)})
    return web.json_response({"weights":RATING_WEIGHTS,"restaurants":items,"learning_basis":"in_development"},headers=NO_STORE)


async def refresh_control_notifications(conn, user):
    """Materialize current attention events only for the authenticated recipient."""
    if not control_allowed(user) or is_mystery_guest(user):
        return
    scope = await restaurant_scope(user)
    await conn.execute("""INSERT INTO control_notifications(recipient_id,restaurant_key,event_kind,source_id)
        SELECT $1,c.restaurant_key,e.kind,c.id FROM control_checks c
        CROSS JOIN LATERAL (VALUES ('check_overdue',c.due_at<NOW()),('check_assigned',c.guest_id IS NULL)) e(kind,active)
        WHERE (c.report_state='active' OR (c.report_state='rework' AND c.rework_by=$1)) AND c.completed_at IS NULL AND (c.self_started_by IS NULL OR c.self_started_by=$1) AND e.active
          AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2))
        UNION ALL
        SELECT $1,c.restaurant_key,e.kind,t.id FROM control_tasks t
        JOIN control_checks c ON c.id=t.check_id
        CROSS JOIN LATERAL (VALUES ('task_overdue',t.due_at<NOW()),('task_critical',t.critical),('task_assigned',t.assignee_id=$1)) e(kind,active)
        WHERE c.report_state='active' AND t.report_active AND t.status!='closed' AND e.active AND ($3::boolean OR t.assignee_id=$1)
          AND ($2::text[] IS NULL OR c.restaurant_key=ANY($2))
        UNION ALL
        SELECT $1,e.restaurant_key,'haccp_deviation',r.id FROM control_readings r
        JOIN control_equipment e ON e.id=r.equipment_id
        WHERE r.deviation AND r.recorded_at >= NOW() - INTERVAL '30 days'
          AND ($2::text[] IS NULL OR e.restaurant_key=ANY($2))
        ON CONFLICT (recipient_id,event_kind,source_id) DO NOTHING""",user["user_id"],scope,task_manager(user))

@routes.post("/api/control/notifications")
async def notifications(request):
    user=await control_user(request)
    if not user or is_mystery_guest(user):
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        await refresh_control_notifications(conn,user)
        rows=await conn.fetch("""SELECT n.id,n.restaurant_key,n.event_kind,n.source_id,n.created_at,n.read_at,r.name AS restaurant_name, e.id::text AS equipment_id
            FROM control_notifications n JOIN restaurants r ON r.key=n.restaurant_key AND COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
            LEFT JOIN control_readings cr ON n.event_kind='haccp_deviation' AND cr.id=n.source_id
            LEFT JOIN control_equipment e ON e.id=cr.equipment_id AND e.restaurant_key=n.restaurant_key WHERE n.recipient_id=$1
            AND ($2::text[] IS NULL OR n.restaurant_key=ANY($2))
            AND (n.event_kind NOT LIKE 'check_%' OR EXISTS (SELECT 1 FROM control_checks ck WHERE ck.id=n.source_id AND ck.restaurant_key=n.restaurant_key AND (ck.report_state='active' OR (ck.report_state='rework' AND ck.rework_by=$1)) AND (ck.completed_at IS NOT NULL OR ck.self_started_by IS NULL OR ck.self_started_by=$1)))
            AND (n.event_kind NOT LIKE 'task_%' OR EXISTS (SELECT 1 FROM control_tasks nt JOIN control_checks nc ON nc.id=nt.check_id WHERE nt.id=n.source_id AND nc.report_state='active' AND nt.report_active AND nc.restaurant_key=n.restaurant_key AND ($3::boolean OR nt.assignee_id=$1)))
            ORDER BY n.created_at DESC,n.id DESC LIMIT 100""",user["user_id"],scope,task_manager(user))
        unread=await conn.fetchval("""SELECT count(*) FROM control_notifications WHERE recipient_id=$1
            AND read_at IS NULL AND restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND ($2::text[] IS NULL OR restaurant_key=ANY($2)) AND (control_notifications.event_kind NOT LIKE 'check_%' OR EXISTS (SELECT 1 FROM control_checks ck WHERE ck.id=control_notifications.source_id AND ck.restaurant_key=control_notifications.restaurant_key AND (ck.report_state='active' OR (ck.report_state='rework' AND ck.rework_by=$1)) AND (ck.completed_at IS NOT NULL OR ck.self_started_by IS NULL OR ck.self_started_by=$1))) AND (control_notifications.event_kind NOT LIKE 'task_%' OR EXISTS (SELECT 1 FROM control_tasks nt JOIN control_checks nc ON nc.id=nt.check_id WHERE nt.id=control_notifications.source_id AND nc.report_state='active' AND nt.report_active AND nc.restaurant_key=control_notifications.restaurant_key AND ($3::boolean OR nt.assignee_id=$1)))""",user["user_id"],scope,task_manager(user))
    items=[dict(row,id=str(row["id"]),source_id=str(row["source_id"]),created_at=row["created_at"].isoformat(),read_at=row["read_at"].isoformat() if row["read_at"] else None) for row in rows]
    return web.json_response({"notifications":items,"unread":unread},headers=NO_STORE)


@routes.post("/api/control/notifications/read")
async def read_notifications(request):
    user=await control_user(request)
    if not user or is_mystery_guest(user):
        return web.json_response({"error":"Доступ запрещён"},status=403,headers=NO_STORE)
    try:
        body=await request.json()
        if not isinstance(body,dict):
            raise ValueError()
        all_items=body.get("all") is True
        raw=body.get("id")
        if all_items:
            if set(body)!={"all"}:
                raise ValueError()
            nid=None
        else:
            if set(body)!={"id"} or not isinstance(raw,str) or not raw.isascii() or not raw.isdecimal() or len(raw)>19:
                raise ValueError()
            nid=int(raw)
            if not 0<nid<2**63:
                raise ValueError()
    except (ValueError,TypeError):
        return web.json_response({"error":"invalid_notification"},status=400,headers=NO_STORE)
    scope=await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        changed=await conn.fetchval("""WITH updated AS (UPDATE control_notifications SET read_at=NOW()
            WHERE recipient_id=$1 AND read_at IS NULL
            AND restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND ($2::text[] IS NULL OR restaurant_key=ANY($2))
            AND (control_notifications.event_kind NOT LIKE 'check_%' OR EXISTS (SELECT 1 FROM control_checks ck WHERE ck.id=control_notifications.source_id AND ck.restaurant_key=control_notifications.restaurant_key AND (ck.report_state='active' OR (ck.report_state='rework' AND ck.rework_by=$1)) AND (ck.completed_at IS NOT NULL OR ck.self_started_by IS NULL OR ck.self_started_by=$1)))
            AND (control_notifications.event_kind NOT LIKE 'task_%' OR EXISTS (SELECT 1 FROM control_tasks nt JOIN control_checks nc ON nc.id=nt.check_id WHERE nt.id=control_notifications.source_id AND nc.report_state='active' AND nt.report_active AND nc.restaurant_key=control_notifications.restaurant_key AND ($4::boolean OR nt.assignee_id=$1)))
            AND ($3::bigint IS NULL OR id=$3) RETURNING id)
            SELECT count(*) FROM updated""",user["user_id"],scope,nid,task_manager(user))
        unread=await conn.fetchval("""SELECT count(*) FROM control_notifications WHERE recipient_id=$1
            AND read_at IS NULL AND restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND ($2::text[] IS NULL OR restaurant_key=ANY($2)) AND (control_notifications.event_kind NOT LIKE 'check_%' OR EXISTS (SELECT 1 FROM control_checks ck WHERE ck.id=control_notifications.source_id AND ck.restaurant_key=control_notifications.restaurant_key AND (ck.report_state='active' OR (ck.report_state='rework' AND ck.rework_by=$1)) AND (ck.completed_at IS NOT NULL OR ck.self_started_by IS NULL OR ck.self_started_by=$1))) AND (control_notifications.event_kind NOT LIKE 'task_%' OR EXISTS (SELECT 1 FROM control_tasks nt JOIN control_checks nc ON nc.id=nt.check_id WHERE nt.id=control_notifications.source_id AND nc.report_state='active' AND nt.report_active AND nc.restaurant_key=control_notifications.restaurant_key AND ($3::boolean OR nt.assignee_id=$1)))""",user["user_id"],scope,task_manager(user))
    return web.json_response({"updated":changed,"unread":unread},headers=NO_STORE)


# CONTROL 5.2 — all management actions are desktop-only and independently authorized.
def report_manager(user):
    return bool(control_allowed(user) and _is_hr_or_super(user)
                and not is_mystery_guest(user) and desktop_session(user))


def report_error(error, status=400):
    return web.json_response({"error": error}, status=status, headers=NO_STORE)


def report_json(value):
    return json.loads(value) if isinstance(value, str) else value


async def sync_report_tasks(conn, cid, violations):
    desired = {key: q for key, q in violations if q.get("create_task") or q.get("critical")}
    # Retain task history and evidence. A newly recurring violation gets a new task,
    # never a previously closed task with an obsolete approval.
    await conn.execute("""UPDATE control_tasks SET report_active=FALSE
        WHERE check_id=$1 AND report_active AND NOT(question_key=ANY($2::text[]))""",
        cid, list(desired))
    if desired:
        await conn.execute("""INSERT INTO control_tasks(check_id,question_key,description,critical)
            SELECT $1,t.question_key,t.description,t.critical
            FROM unnest($2::text[],$3::text[],$4::boolean[]) AS t(question_key,description,critical)
            ON CONFLICT(check_id,question_key) WHERE report_active DO NOTHING""",
            cid, list(desired), [q["text"] for q in desired.values()],
            [bool(q.get("critical")) for q in desired.values()])


async def snapshot_report(conn, row, actor, action, reason, state, answers, score):
    revision = row["report_revision"] + 1
    vid = await conn.fetchval("""INSERT INTO control_report_versions
        (check_id,revision,actor_id,action,reason,before_state,after_state,before_answers,
         after_answers,before_score,after_score,before_completed_at)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9::jsonb,$10,$11,$12) RETURNING id""",
        row["id"], revision, actor, action, reason, row["report_state"], state,
        json.dumps(report_json(row["answers"]) or {},ensure_ascii=False),
        json.dumps(answers or {},ensure_ascii=False), row["score"], score, row["completed_at"])
    # Preserve actual bytes, not just locators that can later be replaced.
    await conn.execute("""INSERT INTO control_report_version_photos
        (version_id,photo_id,question_key,gallery_slot,uploaded_by,content_type,content,created_at)
        SELECT $1,id,question_key,gallery_slot,uploaded_by,content_type,content,created_at
        FROM control_check_photos WHERE check_id=$2""", vid, row["id"])
    return revision


@routes.post("/api/control/reports/manage/list")
async def manage_report_list(request):
    user = await control_user(request)
    if not report_manager(user):
        return report_error("forbidden",403)
    try:
        body = await request.json()
        state = body.get("state","active")
        offset = body.get("offset",0)
        if state not in ("active","void","trash","rework") or type(offset) is not int or not 0 <= offset <= 100000:
            raise ValueError()
    except (ValueError,TypeError,AttributeError):
        return report_error("invalid_request")
    async with db.get_pool(request.app).acquire() as conn:
        rows = await conn.fetch("""SELECT c.id,c.report_revision,c.report_state,c.score,
            COALESCE(c.completed_at,c.original_completed_at) AS completed_at,
            r.name AS restaurant_name,v.definition->>'title' AS title
            FROM control_checks c JOIN restaurants r ON r.key=c.restaurant_key AND COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
            JOIN control_template_versions v ON v.id=c.version_id
            WHERE c.report_state=$1 AND (c.completed_at IS NOT NULL OR c.report_state='rework')
            ORDER BY COALESCE(c.completed_at,c.original_completed_at) DESC,c.id DESC
            LIMIT 101 OFFSET $2""",state,offset)
    return web.json_response({"reports":[{"id":r["id"],"revision":r["report_revision"],
        "state":r["report_state"],"score":float(r["score"]) if r["score"] is not None else None,
        "completed_at":r["completed_at"].isoformat() if r["completed_at"] else None,
        "restaurant_name":r["restaurant_name"],"title":r["title"]} for r in rows[:100]],
        "more":len(rows)>100},headers=NO_STORE)


@routes.post("/api/control/reports/manage/get")
async def manage_report_get(request):
    user = await control_user(request)
    if not report_manager(user):
        return report_error("forbidden",403)
    try:
        body=await request.json()
        cid=body["id"]
        if not valid_control_id(cid):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return report_error("invalid_id")
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction(isolation="repeatable_read",readonly=True):
            row=await conn.fetchrow("""SELECT c.id,c.report_revision,c.report_state,c.answers,c.score,
                COALESCE(c.completed_at,c.original_completed_at) AS completed_at,v.definition,r.name AS restaurant_name
                FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id
                JOIN restaurants r ON r.key=c.restaurant_key AND COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис' WHERE c.id=$1
                AND (c.completed_at IS NOT NULL OR c.report_state='rework')""",cid)
            if not row:
                return report_error("not_found",404)
            photos=await conn.fetch("""SELECT id::text AS id,question_key,gallery_slot FROM control_check_photos
                WHERE check_id=$1 ORDER BY question_key,gallery_slot""",cid)
            history=await conn.fetch("""SELECT h.id::text AS id,h.revision,h.action,h.reason,h.before_state,h.after_state,
                h.before_score,h.after_score,h.created_at,u.full_name AS actor
                FROM control_report_versions h JOIN users u ON u.user_id=h.actor_id
                WHERE h.check_id=$1 ORDER BY h.revision DESC LIMIT 100""",cid)
    return web.json_response({"id":row["id"],"revision":row["report_revision"],"state":row["report_state"],
        "restaurant_name":row["restaurant_name"],"definition":report_json(row["definition"]),
        "answers":report_json(row["answers"]) or {},"score":float(row["score"]) if row["score"] is not None else None,
        "photos":[dict(p) for p in photos],"history":[dict(h,
            before_score=float(h["before_score"]) if h["before_score"] is not None else None,
            after_score=float(h["after_score"]) if h["after_score"] is not None else None,
            created_at=h["created_at"].isoformat()) for h in history]},headers=NO_STORE)


@routes.post("/api/control/reports/manage/version")
async def manage_report_version(request):
    user = await control_user(request)
    if not report_manager(user):
        return report_error("forbidden",403)
    try:
        body=await request.json()
        cid=body["id"]
        revision=body["revision"]
        if not valid_control_id(cid) or not valid_draft_revision(revision) or revision==0:
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return report_error("invalid_request")
    async with db.get_pool(request.app).acquire() as conn:
        h=await conn.fetchrow("""SELECT id,before_answers,after_answers,before_score,after_score,reason,action
            FROM control_report_versions WHERE check_id=$1 AND revision=$2""",cid,revision)
        if not h:
            return report_error("not_found",404)
        photos=await conn.fetch("""SELECT photo_id::text AS id,question_key,gallery_slot FROM control_report_version_photos
            WHERE version_id=$1 ORDER BY question_key,gallery_slot""",h["id"])
    return web.json_response({"before_answers":report_json(h["before_answers"]),
        "after_answers":report_json(h["after_answers"]),"before_score":float(h["before_score"]) if h["before_score"] is not None else None,
        "after_score":float(h["after_score"]) if h["after_score"] is not None else None,
        "reason":h["reason"],"action":h["action"],"photos":[dict(p) for p in photos]},headers=NO_STORE)


@routes.post("/api/control/reports/manage/photo")
async def manage_report_photo(request):
    user=await control_user(request)
    if not report_manager(user):
        return web.Response(status=403,headers=NO_STORE)
    try:
        body=await request.json()
        cid,raw=body["id"],body["photo_id"]
        revision=body.get("revision")
        if not valid_control_id(cid) or not isinstance(raw,str) or not raw.isascii() or not raw.isdecimal() or len(raw)>19 or not valid_control_id(int(raw)):
            raise ValueError()
        if revision is not None and (not valid_draft_revision(revision) or revision==0):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return web.Response(status=400,headers=NO_STORE)
    async with db.get_pool(request.app).acquire() as conn:
        if revision is None:
            row=await conn.fetchrow("""SELECT p.content FROM control_check_photos p JOIN control_checks c ON c.id=p.check_id
                WHERE c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') AND p.check_id=$1 AND p.id=$2 AND (c.completed_at IS NOT NULL OR c.report_state='rework')""",cid,int(raw))
        else:
            row=await conn.fetchrow("""SELECT p.content FROM control_report_version_photos p
                JOIN control_report_versions h ON h.id=p.version_id
                WHERE h.check_id=$1 AND h.revision=$2 AND p.photo_id=$3 AND EXISTS (SELECT 1 FROM control_checks c WHERE c.id=h.check_id AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'))""",cid,revision,int(raw))
    return await safe_photo_response(row["content"]) if row else web.Response(status=404,headers=NO_STORE)


@routes.post("/api/control/reports/manage/change")
async def manage_report_change(request):
    # Allow explicit return to the original auditor; direct edits and void remain disabled.
    return await _apply_report_change(request, allow_legacy=False)


async def _apply_report_change(request, *, allow_legacy=False):
    """Public lifecycle supports trash, restore and auditor rework only.
    Direct editing and void remain internal regression fixtures.
    """
    import base64
    user=await control_user(request)
    if not report_manager(user):
        return report_error("forbidden",403)
    try:
        body=await request.json()
        cid,expected,action,reason=body["id"],body["revision"],body["action"],body["reason"]
        if not valid_control_id(cid) or not valid_draft_revision(expected) or action not in ("edit","void","trash","restore","rework") or not isinstance(reason,str) or not 1<=len(reason.strip())<=4000:
            raise ValueError()
        if not allow_legacy and action not in ("trash", "restore", "rework"):
            return report_error("report_action_disabled", 403)
        if not allow_legacy and ("answers" in body or "photo_change" in body):
            return report_error("invalid_request")
        reason=reason.strip()
        photo=body.get("photo_change")
        clean=mime=None
        if photo is not None:
            if action!="edit" or not isinstance(photo,dict) or photo.get("action") not in ("add","replace","remove") or not isinstance(photo.get("question_key"),str) or not valid_photo_slot(photo.get("gallery_slot")):
                raise ValueError()
            if photo["action"]!="remove":
                encoded=photo["photo"]
                if not isinstance(encoded,str) or len(encoded)>6990510:
                    raise ValueError()
                clean,mime=await asyncio.to_thread(sanitize_photo,base64.b64decode(encoded,validate=True))
    except (ValueError,TypeError,KeyError):
        return report_error("invalid_request")
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            if action=="restore":
                owner=await conn.fetchval("SELECT self_started_by FROM control_checks WHERE id=$1",cid)
                if owner is not None:
                    await conn.fetchval("SELECT user_id FROM users WHERE user_id=$1 FOR UPDATE",owner)
            row=await conn.fetchrow("""SELECT c.*,v.definition FROM control_checks c
                JOIN control_template_versions v ON v.id=c.version_id WHERE c.id=$1 AND c.restaurant_key IN (SELECT key FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис') FOR UPDATE OF c""",cid)
            if not row:
                return report_error("not_found",404)
            if not row["completed_at"] and action not in ("trash","restore"):
                return report_error("invalid_transition",409)
            if expected!=row["report_revision"]:
                return report_error("report_conflict",409)
            state=row["report_state"]
            allowed={"edit":{"active"},"void":{"active"},"trash":{"active","void","rework"},
                     "restore":{"void","trash"},"rework":{"active"}}
            if state not in allowed[action]:
                return report_error("invalid_transition",409)
            answers=report_json(row["answers"]) or {}
            definition=report_json(row["definition"])
            score=row["score"]
            violations=None
            new_state={"edit":"active","void":"void","trash":"trash","restore":"active","rework":"rework"}[action]
            if action=="restore" and not row["completed_at"]:
                if row["rework_by"] is not None:
                    new_state="rework"
                elif row["self_started_by"] is not None and await conn.fetchval("""SELECT EXISTS(SELECT 1 FROM control_checks c
                    JOIN control_template_versions v ON v.id=c.version_id
                    WHERE c.id<>$1 AND c.self_started_by=$2 AND c.restaurant_key=$3
                    AND v.template_id=(SELECT template_id FROM control_template_versions WHERE id=$4)
                    AND c.completed_at IS NULL AND c.report_state IN ('active','rework'))""",cid,row["self_started_by"],row["restaurant_key"],row["version_id"]):
                    return report_error("active_check_exists",409)
            if action=="edit":
                if "answers" in body:
                    answers=body["answers"]
                photos=await conn.fetch("SELECT question_key,gallery_slot FROM control_check_photos WHERE check_id=$1",cid)
                slots={(p["question_key"],p["gallery_slot"]) for p in photos}
                if photo is not None:
                    key,slot=photo["question_key"],photo["gallery_slot"]
                    keys={f"{i}:{j}" for i,sec in enumerate(definition["sections"]) for j,q in enumerate(sec["questions"])}
                    if key not in keys:
                        return report_error("unknown_question")
                    if photo["action"]=="add":
                        if (key,slot) in slots:
                            return report_error("photo_slot_occupied",409)
                        slots.add((key,slot))
                    elif (key,slot) not in slots:
                        return report_error("not_found",404)
                    elif photo["action"]=="remove":
                        slots.remove((key,slot))
                try:
                    score,violations=score_check(definition,answers,{k for k,s in slots})
                except ValueError as exc:
                    return report_error(str(exc))
            draft=None
            if action=="rework":
                auditor=await conn.fetchrow("SELECT * FROM users WHERE user_id=$1",row["completed_by"])
                if not auditor or not control_allowed(dict(auditor)):
                    return report_error("auditor_unavailable",409)
                if row["guest_id"] is not None:
                    if not is_mystery_guest(dict(auditor)) or row["guest_id"]!=row["completed_by"]:
                        return report_error("auditor_unavailable",409)
                else:
                    scope=await restaurant_scope(dict(auditor))
                    if is_mystery_guest(dict(auditor)) or (scope is not None and row["restaurant_key"] not in scope):
                        return report_error("auditor_unavailable",409)
                normalized={k:{"value":str(v.get("value")) if isinstance(v,dict) else str(v),
                    "comment":v.get("comment","") if isinstance(v,dict) else ""} for k,v in answers.items()}
                draft={"answers":normalized,"comments":{k:v["comment"] for k,v in normalized.items()},"index":0}
                try:
                    validate_check_draft(definition,draft)
                except ValueError as exc:
                    return report_error(str(exc),409)
            revision=await snapshot_report(conn,row,user["user_id"],action,reason,new_state,
                {} if action=="rework" else answers,None if action=="rework" else score)
            if action=="edit":
                if photo is not None:
                    key,slot=photo["question_key"],photo["gallery_slot"]
                    if photo["action"]=="remove":
                        await conn.execute("DELETE FROM control_check_photos WHERE check_id=$1 AND question_key=$2 AND gallery_slot=$3",cid,key,slot)
                    else:
                        await conn.execute("""INSERT INTO control_check_photos(check_id,question_key,gallery_slot,uploaded_by,content_type,content)
                            VALUES($1,$2,$3,$4,$5,$6) ON CONFLICT(check_id,question_key,gallery_slot) DO UPDATE SET
                            uploaded_by=EXCLUDED.uploaded_by,content_type=EXCLUDED.content_type,content=EXCLUDED.content,
                            upload_request_id=NULL,created_at=NOW()""",cid,key,slot,user["user_id"],mime,clean)
                await sync_report_tasks(conn,cid,violations)
                await conn.execute("""UPDATE control_checks SET answers=$2::jsonb,score=$3,report_revision=$4
                    WHERE id=$1""",cid,json.dumps(answers,ensure_ascii=False),score,revision)
            elif action=="rework":
                next_draft=row["draft_revision"]+1
                await conn.execute("""UPDATE control_checks SET report_state='rework',report_revision=$2,
                    original_completed_at=completed_at,completed_at=NULL,answers=NULL,score=NULL,
                    rework_by=completed_by,draft_revision=$3,draft_payload=NULL WHERE id=$1""",cid,revision,next_draft)
                await conn.execute("DELETE FROM control_check_drafts WHERE check_id=$1",cid)
                await conn.execute("""INSERT INTO control_check_drafts(check_id,user_id,answers,revision,draft_payload)
                    VALUES($1,$2,'{}'::jsonb,$3,$4::jsonb)""",cid,row["completed_by"],next_draft,json.dumps(draft,ensure_ascii=False))
            else:
                await conn.execute("""UPDATE control_checks SET report_state=$2,report_revision=$3,
                    draft_revision=draft_revision+CASE WHEN completed_at IS NULL THEN 1 ELSE 0 END WHERE id=$1""",cid,new_state,revision)
    return web.json_response({"id":cid,"revision":revision,"state":new_state,
        "score":float(score) if score is not None and action!="rework" else None},headers=NO_STORE)


# CONTROL 5.3 — self-start uses existing published, executable templates only.
def can_self_start(user):
    # Self-start is a mobile executor action, not permission to assign to others.
    return bool(control_allowed(user) and mobile_session(user))


async def self_start_scope(user):
    if portal_audit_only(user):
        return await restaurant_scope(user)
    if is_mystery_guest(user):
        # Network-wide restaurant selection is limited to guest self-start.
        # All other guest routes retain their existing ownership checks.
        return None
    # Standards specialists may conduct network audits when separately granted
    # network view, without gaining the right to assign work to others.
    position = " ".join((user.get("position") or "").casefold().split())
    if (is_auditor(user) or position == "специалист по стандартам"
            or task_manager(user) or _is_hr_or_super(user)):
        return await restaurant_scope(user)
    # A new executor can start in their own restaurant only, even when they
    # already have broader *read* access to CONTROL.
    return [user["restaurant_key"]] if user.get("restaurant_key") else []


def self_template_allowed(user, definition):
    if portal_audit_only(user) and definition.get("category") not in ("audit", "checklist"):
        return False
    guest_template = definition.get("category") == "mystery_guest"
    return guest_template == is_mystery_guest(user) and executable_template(definition)


@routes.post("/api/control/checks/self-catalog")
async def self_start_catalog(request):
    user = await control_user(request)
    if not can_self_start(user):
        return report_error("forbidden",403)
    async with db.get_pool(request.app).acquire() as conn:
        scope=await self_start_scope(user)
        from utils.sales_restaurant_status import active_sql
        active = active_sql() if portal_audit_only(user) else "COALESCE(force_status, 'open') <> 'closed'"
        restaurants=await conn.fetch(f"""SELECT key,name FROM restaurants
            WHERE {active} AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис' AND ($1::text[] IS NULL OR key=ANY($1)) ORDER BY name,key""",scope)
        rows=await conn.fetch("""SELECT t.id,t.title,v.version,v.definition
            FROM control_templates t JOIN LATERAL
            (SELECT version,definition FROM control_template_versions
             WHERE template_id=t.id ORDER BY version DESC LIMIT 1) v ON TRUE
            WHERE t.archived_at IS NULL
            ORDER BY t.title,t.id""")
    templates=[]
    for row in rows:
        definition=report_json(row["definition"])
        if self_template_allowed(user,definition):
            templates.append({"id":row["id"],"title":row["title"],"version":row["version"],
                "category":definition.get("category","checklist"),
                "question_count":sum(len(section["questions"]) for section in definition["sections"])})
    return web.json_response({"restaurants":[dict(r) for r in restaurants],"templates":templates},headers=NO_STORE)


@routes.post("/api/control/checks/self-start")
async def self_start_check(request):
    user=await control_user(request)
    if not can_self_start(user):
        return report_error("forbidden",403)
    try:
        body=await request.json()
        key,tid,version=body["restaurant_key"],body["template_id"],body["version"]
        if not isinstance(body,dict) or set(body)!={"restaurant_key","template_id","version"} or not isinstance(key,str) or not 1<=len(key)<=256 or not valid_control_id(tid) or not valid_control_id(version):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return report_error("invalid_request")
    async with db.get_pool(request.app).acquire() as conn:
        async with conn.transaction():
            # Serialize repeated/concurrent starts by this auditor and re-read their
            # current authorization before inserting any check.
            actor=await conn.fetchrow("SELECT * FROM users WHERE user_id=$1 FOR UPDATE",user["user_id"])
            if not actor:
                return report_error("forbidden",403)
            if portal_audit_only(user):
                from routes.portal_control_mobile import execution_account
                updated = await execution_account(conn, dict(actor), lock_scope=True)
                if (not portal_audit_only(updated) or updated["control_portal_execution_kind"] != user["control_portal_execution_kind"]):
                    return report_error("forbidden",403)
                user = updated
            else:
                if user.get("control_portal_bound") and actor["is_super_admin"] is not True:
                    return report_error("forbidden",403)
                user=dict(actor,control_client_kind=user["control_client_kind"])
            if not can_self_start(user):
                return report_error("forbidden",403)
            scope=await self_start_scope(user)
            if scope is not None and key not in scope:
                return report_error("not_found",404)
            from utils.sales_restaurant_status import active_sql
            active = active_sql() if portal_audit_only(user) else "COALESCE(force_status, 'open') <> 'closed'"
            restaurant=await conn.fetchrow(f"SELECT key,name FROM restaurants WHERE key=$1 AND {active} AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'" + (" FOR SHARE" if portal_audit_only(user) else ""),key)
            if not restaurant:
                return report_error("not_found",404)
            if not await conn.fetchval("SELECT id FROM control_templates WHERE id=$1 AND archived_at IS NULL FOR SHARE", tid):
                return report_error("not_found",404)
            row=await conn.fetchrow("""SELECT id,version,definition FROM control_template_versions
                WHERE template_id=$1 ORDER BY version DESC LIMIT 1""",tid)
            if not row:
                return report_error("not_found",404)
            definition=report_json(row["definition"])
            if not self_template_allowed(user,definition):
                return report_error("not_found",404)
            guest=user["user_id"] if is_mystery_guest(user) else None
            # Existing assigned guest visit / own unfinished audit takes precedence
            # over a new visit, even after a new template version is published.
            pending=await conn.fetchrow("""SELECT c.id,c.due_at,v.definition,c.report_state,
                CASE WHEN c.report_state='rework' THEN (SELECT h.reason FROM control_report_versions h
                  WHERE h.check_id=c.id AND h.action='rework' ORDER BY h.revision DESC LIMIT 1) END AS rework_reason
                FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id
                WHERE c.restaurant_key=$1 AND v.template_id=$2 AND c.completed_at IS NULL
                AND (c.report_state='active' OR (c.report_state='rework' AND c.rework_by=$3))
                AND (c.self_started_by=$3 OR c.rework_by=$3 OR ($4::bigint IS NOT NULL AND c.guest_id=$4))
                """ + (" AND c.guest_id IS NULL AND v.definition->>'category' IN ('audit','checklist')" if portal_audit_only(user) else "") + """
                ORDER BY (c.report_state='rework') DESC,c.due_at,c.id LIMIT 1 FOR UPDATE OF c""",
                key,tid,user["user_id"],guest)
            if pending:
                definition=report_json(pending["definition"])
                if not self_template_allowed(user,definition):
                    return report_error("not_found",404)
                return web.json_response({"check":{"id":pending["id"],"definition":definition,"restaurant_key":key,
                    "restaurant_name":restaurant["name"],"due_at":pending["due_at"].isoformat(),"completed_at":None,
                    "score":None,"can_complete":True,"report_state":pending["report_state"],
                    "rework_reason":pending["rework_reason"]},"resumed":True},headers=NO_STORE)
            if version!=row["version"]:
                return report_error("template_changed",409)
            created=await conn.fetchrow("""INSERT INTO control_checks
                (restaurant_key,version_id,assigned_by,due_at,guest_id,self_started_by)
                VALUES($1,$2,$3,clock_timestamp()+INTERVAL '24 hours',$4,$3)
                RETURNING id,due_at""",key,row["id"],user["user_id"],guest)
    return web.json_response({"check":{"id":created["id"],"definition":definition,"restaurant_key":key,
        "restaurant_name":restaurant["name"],"due_at":created["due_at"].isoformat(),"completed_at":None,
        "score":None,"can_complete":True,"report_state":"active"},"resumed":False},status=201,headers=NO_STORE)


# CONTROL 5.4: a single desktop registry, including all unfinished checks for HR/superadmin.
@routes.post("/api/control/checks/registry")
async def check_registry(request):
    user=await control_user(request)
    if not user or not desktop_session(user) or is_mystery_guest(user):
        return report_error("forbidden",403)
    manager=report_manager(user)
    try:
        body=await request.json()
        mode=body.get("mode","all")
        offset=body.get("offset",0)
        search=body.get("search","")
        if mode not in ("all","completed","pending","trash","void") or type(offset) is not int or not 0<=offset<=100000 or not isinstance(search,str) or len(search)>200:
            raise ValueError()
        if mode in ("trash","void") and not manager:
            return report_error("forbidden",403)
    except (ValueError,TypeError,AttributeError):
        return report_error("invalid_request")
    scope=None if manager else await restaurant_scope(user)
    async with db.get_pool(request.app).acquire() as conn:
        rows=await conn.fetch("""SELECT c.id,c.report_revision AS revision,c.report_state AS state,c.score,
            c.completed_at,c.due_at,r.name AS restaurant_name,v.definition->>'title' AS title,
            v.definition->>'category' AS category
            FROM control_checks c JOIN restaurants r ON r.key=c.restaurant_key AND COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
            JOIN control_template_versions v ON v.id=c.version_id
            WHERE ($1::text[] IS NULL OR c.restaurant_key=ANY($1))
            AND ($2::boolean OR c.completed_at IS NOT NULL OR
                (c.report_state='active' AND c.guest_id IS NULL AND c.self_started_by IS NULL))
            AND (CASE $3::text WHEN 'all' THEN c.report_state IN ('active','rework')
                 WHEN 'completed' THEN c.report_state='active' AND c.completed_at IS NOT NULL
                 WHEN 'pending' THEN c.report_state IN ('active','rework') AND c.completed_at IS NULL
                 ELSE c.report_state=$3 END)
            AND ($4::text='' OR strpos(lower(r.name),lower($4))>0 OR
                 strpos(lower(v.definition->>'title'),lower($4))>0 OR c.id::text=$4)
            ORDER BY (c.completed_at IS NULL) ASC,COALESCE(c.completed_at,c.due_at) DESC,c.id DESC
            LIMIT 101 OFFSET $5""",scope,manager,mode,search.strip(),offset)
    return web.json_response({"checks":[{"id":r["id"],"revision":r["revision"],"state":r["state"],
        "score":float(r["score"]) if r["score"] is not None else None,
        "completed_at":r["completed_at"].isoformat() if r["completed_at"] else None,
        "due_at":r["due_at"].isoformat(),"restaurant_name":r["restaurant_name"],"title":r["title"],
        "category":r["category"]} for r in rows[:100]],"more":len(rows)>100},headers=NO_STORE)
