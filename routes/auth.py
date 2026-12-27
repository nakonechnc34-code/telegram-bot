from aiohttp import web
from middleware.rate_limit import get_client_ip
from psycopg2.extras import RealDictCursor
from db import get_conn, _run
from utils import employee_first_login as first
from utils.security import validate_login_data, verify_password, _check_rate_limit, _reset_rate_limit
from utils import login_shared_limit as shared_limit
from utils.auth_helpers import (
    _extract_token, _sync_create_session, _sync_delete_session, admin_panel_allowed, _is_hr_position, operations_delegate, territory_admin_allowed
)
from middleware.auth import require_admin
from utils.workspace_permissions import workspace_permission_summary

routes = web.RouteTableDef()


def _sync_get_user_by_login(login):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE LOWER(login) = LOWER(%s)", (login,))
            return cur.fetchone()

# ============= СТАФФ (СОТРУДНИК) =============
@routes.post('/api/auth/login')
async def handle_auth_login_staff(request):
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    data, err = validate_login_data(body)
    if err:
        return web.json_response({"error": err}, status=400)

    login, password = data["login"], data["password"]
    ip = get_client_ip(request)

    allowed, reservation, unavailable = await shared_limit.admit(ip, _check_rate_limit)
    if unavailable:
        return web.json_response({"error": "login_temporarily_unavailable"}, status=503, headers={"Cache-Control": "no-store"})
    if not allowed:
        return web.json_response({"error": "too_many_attempts"}, status=429)

    user = await _run(_sync_get_user_by_login, login)
    if (first.enabled() and user and user.get("password_hash") == first.PENDING_PASSWORD
            and await _run(first.matches, user, password)):
        return web.json_response({"error":"first_login_required"},status=409,headers={"Cache-Control":"no-store"})
    if not user or not verify_password(password, user.get("password_hash") or ""):
        return web.json_response({"error": "invalid_credentials"}, status=401)

    if reservation is None:
        _reset_rate_limit(ip)

    if user.get("is_fired") or (user.get("position") or "").strip().casefold()=="тайный гость":
        return web.json_response({"error": "fired"}, status=403)

    if first.campaign_enabled() and await _run(first.campaign_required, user):
        return web.json_response({"error": "first_login_required"}, status=409, headers={"Cache-Control": "no-store"})
    token = await _run(_sync_create_session, user["user_id"], user["password_hash"])
    if token is None:
        return web.json_response({"error": "invalid_credentials"}, status=401)
    await shared_limit.succeeded(reservation)
    return web.json_response({
        "ok": True,
        "token": token,
        "is_admin": admin_panel_allowed(user)
    }, headers={"Cache-Control": "no-store"})

@routes.post('/api/auth/logout')
async def handle_auth_logout(request):
    token = await _extract_token(request, allow_query=False)
    if token:
        await _run(_sync_delete_session, token)

    return web.json_response({"ok": True})

# ============= АДМИН =============
@routes.post('/api/admin/login')
async def handle_auth_login_admin(request):
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    data, err = validate_login_data(body)
    if err:
        return web.json_response({"error": err}, status=400)

    login, password = data["login"], data["password"]
    ip = get_client_ip(request)

    allowed, reservation, unavailable = await shared_limit.admit(ip, _check_rate_limit)
    if unavailable:
        return web.json_response({"error": "login_temporarily_unavailable"}, status=503, headers={"Cache-Control": "no-store"})
    if not allowed:
        return web.json_response({"error": "too_many_attempts"}, status=429)

    user = await _run(_sync_get_user_by_login, login)
    if (first.enabled() and user and user.get("password_hash") == first.PENDING_PASSWORD
            and await _run(first.matches, user, password)):
        return web.json_response({"error":"first_login_required"},status=409,headers={"Cache-Control":"no-store"})
    if not user or not verify_password(password, user.get("password_hash") or ""):
        return web.json_response({"error": "invalid_credentials"}, status=401)

    if reservation is None:
        _reset_rate_limit(ip)

    if user.get("is_fired") or (user.get("position") or "").strip().casefold()=="тайный гость":
        return web.json_response({"error": "fired"}, status=403)

    if not admin_panel_allowed(user):
        return web.json_response({"error": "not_admin"}, status=403)

    if first.campaign_enabled() and await _run(first.campaign_required, user):
        return web.json_response({"error": "first_login_required"}, status=409, headers={"Cache-Control": "no-store"})
    token = await _run(_sync_create_session, user["user_id"], user["password_hash"])
    if token is None:
        return web.json_response({"error": "invalid_credentials"}, status=401)
    await shared_limit.succeeded(reservation)
    return web.json_response({
        "ok": True,
        "token": token,
        "is_admin": True
    }, headers={"Cache-Control": "no-store"})

@routes.post('/api/admin/me')
@require_admin
async def handle_admin_me(request):
    user = request['user']
    return web.json_response({
        "is_admin": True,
        "profile": {
            "user_id": user["user_id"],
            "login": user.get("login") or "",
            "full_name": user.get("full_name") or "",
            "position": user.get("position") or "",
            "is_super_admin": bool(user.get("is_super_admin")),
            "is_hr": _is_hr_position(user.get("position")),
            "operations_delegate": operations_delegate(user),
            "territory_admin_limited": territory_admin_allowed(user),
            "permissions": user.get("permissions") or {},
            "workspace_permissions": workspace_permission_summary(user),
        }
    })
