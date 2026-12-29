import secrets
import json
import logging
from aiohttp import web
from psycopg2.extras import RealDictCursor
from db import get_conn, _run
from config import SESSION_TTL_DAYS
from utils import employee_first_login as first
from utils import employee_auth_pool

logger = logging.getLogger(__name__)

def _sync_get_user(user_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE user_id = %s", (user_id,))
            return cur.fetchone()


def _sync_get_session_user(token):
    with get_conn() as conn:
        with conn.cursor() as cur:
            # Проверка срока и продление выполняются одной операцией в БД.
            cur.execute(
                "UPDATE web_sessions SET last_used_at = NOW() "
                "WHERE token = %s AND last_used_at > NOW() - %s * INTERVAL '1 day' "
                "RETURNING user_id",
                (token, SESSION_TTL_DAYS),
            )
            row = cur.fetchone()
            return row[0] if row else None


def _sync_create_session(user_id, expected_password_hash):
    token = secrets.token_urlsafe(32)
    with employee_auth_pool.sync_connection(get_conn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM users WHERE user_id=%s AND password_hash=%s AND NOT is_fired FOR UPDATE",
                        (user_id, expected_password_hash))
            if cur.fetchone() is None or first.campaign_pending_locked(cur, user_id):
                return None
            cur.execute("INSERT INTO web_sessions (token, user_id, last_used_at) VALUES (%s,%s,NOW())", (token, user_id))
    return token


def _sync_delete_session(token):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM web_sessions WHERE token = %s", (token,))
            return cur.rowcount > 0


# Ordinary administrator platform grants remain independent.
PLATFORM_GRANTS = frozenset({"admin_access", "academy_access", "academy_edit", "timesheet_access"})


# Closed list: a job title by itself never grants administrative access.
_HR_POSITIONS = frozenset({"hr", "hr-специалист", "hr специалист"})
_PROJECT_POSITIONS = frozenset({"руководитель проекта"})
_OPERATIONS_PERMISSIONS = PLATFORM_GRANTS | frozenset({
    "users_create", "users_edit", "users_fire", "medbook_edit", "standards_edit",
    "checklist_create", "checklist_edit", "news_write", "news_edit", "news_suggest",
    "faq_edit", "questions_reply", "certification_edit",
    "sales_access", "control_access", "control_view_all", "control_manage", "control_receipts_view",
})


def _position_name(position):
    if not isinstance(position, str):
        return ""
    return " ".join(position.casefold().split()).replace("‑", "-").replace("–", "-")


def is_operations_position(position):
    return _position_name(position) in _HR_POSITIONS | _PROJECT_POSITIONS


def operations_delegate(user):
    return bool(user and user.get("is_admin") is True and not user.get("is_fired")
                and user.get("is_super_admin") is not True
                and is_operations_position(user.get("position")))


def operations_admin(user):
    return bool(user and not user.get("is_fired")
                and (user.get("position") or "").strip().casefold() != "тайный гость"
                and (user.get("is_super_admin") is True or operations_delegate(user)))


def can_enter_sales_turnover(user):
    return operations_admin(user)


def _explicit_permission(user, perm):
    perms = user.get("permissions")
    if isinstance(perms, str):
        try:
            perms = json.loads(perms)
        except (ValueError, TypeError):
            return False
    if not isinstance(perms, dict):
        return False
    value = perms.get(perm)
    if perm in {"timesheet_access", "academy_edit"} or perm not in PLATFORM_GRANTS:
        return value is True or value == 1 or value == "1" or (
            isinstance(value, str) and value.lower() == "true"
        )
    return value is True


def _sync_user_has_perm(user, perm):
    if not user or user.get("is_fired"):
        return False
    if user.get("is_super_admin"):
        return True
    if operations_delegate(user):
        return perm in _OPERATIONS_PERMISSIONS
    return _explicit_permission(user, perm)


def _admin_role_allowed(user):
    return bool(user and not user.get("is_fired")
                and (user.get("position") or "").strip().casefold() != "тайный гость"
                and (user.get("is_admin") or user.get("is_super_admin")))


def admin_panel_allowed(user):
    return bool(_admin_role_allowed(user) and _sync_user_has_perm(user, "admin_access"))


def academy_allowed(user):
    if not user or user.get("is_fired") or (user.get("position") or "").strip().casefold() == "тайный гость":
        return False
    # Personal learning stays available to employees. An administrator's platform access is explicit.
    return not _admin_role_allowed(user) or _sync_user_has_perm(user, "academy_access")


def academy_manage_allowed(user):
    return bool(_admin_role_allowed(user) and academy_allowed(user)
                and _sync_user_has_perm(user, "academy_edit"))


def _is_hr_position(position):
    return _position_name(position) in _HR_POSITIONS


def _is_hr_or_super(user):
    return bool(user and (
        user.get("is_super_admin") or (user.get("is_admin") and _is_hr_position(user.get("position")))
    ))


def _is_tu(user):
    if not user:
        return False
    if _is_hr_or_super(user):
        return False
    return "территориальный" in (user.get("position") or "").lower()


def _sync_get_tu_rests(user_id):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT key FROM restaurants WHERE territory_manager_id = %s", (user_id,))
            return [r[0] for r in cur.fetchall()]


# ===================== EXTRACT TOKEN =====================
async def _extract_token(request, *, allow_query=True):
    """
    Единый способ извлечь токен из запроса.
    Приоритет:
      1) Authorization: Bearer <token>   — современный
      2) X-Token                         — для multipart/form-data
      3) query (?token= / ?webToken=)    — для скачивания файлов
      4) body JSON {webToken|token}      — LEGACY, для index.html/timesheet.html
    """
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return token

    x_token = request.headers.get("X-Token", "").strip()
    if x_token:
        return x_token

    if allow_query:
        token = request.query.get("token") or request.query.get("webToken")
        if token:
            return token

    if request.method == "POST":
        ctype = request.headers.get("Content-Type", "")
        if "application/json" in ctype:
            try:
                body_bytes = await request.read()
                if body_bytes:
                    body = json.loads(body_bytes)
                    if isinstance(body, dict):
                        token = body.get("webToken") or body.get("token")
                        if isinstance(token, str) and token:
                            logger.warning(
                                "[AUTH] Token via body (legacy). path=%s user_agent=%s",
                                request.path, request.headers.get("User-Agent", "-")
                            )
                            return token
            except Exception:
                pass

    return None


# ===================== GET AUTH USER =====================
async def get_auth_user(request):
    token = await _extract_token(request)
    if not token:
        return None, 401

    user_id = await _run(_sync_get_session_user, token)
    if not user_id:
        return None, 401

    user = await _run(_sync_get_user, user_id)
    if not user:
        return None, 401
    if user.get("is_fired") or (user.get("position") or "").strip().casefold()=="тайный гость":
        return None, "fired"
    return user, None


def denied(status):
    if status == "fired":
        return web.json_response({"error": "fired"}, status=403)
    if status == 403:
        return web.json_response({"error": "forbidden"}, status=403)
    return web.json_response({"error": "unauthorized"}, status=401)


def require_perm(user, perm):
    if not _sync_user_has_perm(user, perm):
        return web.json_response({"error": "forbidden"}, status=403)
    return None


def portal_admin_allowed(user):
    """Only roles with audited network access can use the original admin in the portal."""
    if not admin_panel_allowed(user):
        return False
    # The original admin contains several network-wide views. A territory
    # grant must never turn into network access on those views.
    from routes.portal_access import role_for
    from utils.portal_policy import Role, Scope, action_scope
    role = role_for(user.get("position"), user.get("is_super_admin") is True)
    return role in {Role.OWNER, Role.HR} and action_scope(role, "admin.open") == Scope.NETWORK


def territory_admin_allowed(user):
    """The territorial shell only honors a direct platform grant."""
    if not (_is_tu(user) and admin_panel_allowed(user)):
        return False
    from routes.portal_access import role_for
    from utils.portal_policy import Role, Scope, action_scope
    role = role_for(user.get("position"), False)
    return role == Role.TERRITORY and action_scope(role, "admin.open") == Scope.TERRITORY


# Keep network-only routes closed even if a legacy bearer is supplied.
# Only these endpoints have the territorial contract; writes require their
# separate existing permission and a transaction-time scope check.
TERRITORY_ADMIN_ENDPOINTS = frozenset({
    "/api/admin/me", "/api/admin/users", "/api/admin/user/get",
    "/api/admin/restaurants", "/api/admin/positions", "/api/admin/citizenships",
    "/api/admin/user/create", "/api/admin/user/first-login-mode",
    "/api/admin/user/update",
})


def portal_admin_request(request):
    return request.headers.getall("X-Wokker-Portal", []) == ["admin"]


async def get_admin_user(request):
    if request.path.startswith("/api/admin/") and request.headers.getall("X-Wokker-Portal", []):
        from routes.portal_pilot import primary_enabled
        from routes.portal_session import get_portal_session_user, is_portal_same_origin
        if not (portal_admin_request(request) and primary_enabled(request) and is_portal_same_origin(request)):
            return None, 403
        user = await get_portal_session_user(request)
        if user is None:
            return None, 401
        if portal_admin_allowed(user):
            return user, None
        if territory_admin_allowed(user) and request.path in TERRITORY_ADMIN_ENDPOINTS:
            return user, None
        return None, 403
    user, err = await get_auth_user(request)
    if err:
        return None, err
    if not admin_panel_allowed(user):
        return None, 403
    if _is_tu(user) and request.path.startswith("/api/admin/"):
        if not territory_admin_allowed(user) or request.path not in TERRITORY_ADMIN_ENDPOINTS:
            return None, 403
    return user, None
