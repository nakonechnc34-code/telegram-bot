"""Mobile session API and its isolated account-block control."""
from aiohttp import web

import config
import db
from middleware.auth import require_admin, require_super_admin
from middleware.rate_limit import get_client_ip
from routes.auth import _sync_get_user_by_login
from utils.mobile_access import capabilities, restaurant_rows, role_for, workspace_sections
from utils.mobile_sessions import eligible, issue_session, resolve_mobile_user, rotate_or_revoke
from utils.security import _check_rate_limit, _reset_rate_limit, validate_login_data, verify_password

routes = web.RouteTableDef()
PREFIX = "/api/mobile/v1"
NO_STORE = {"Cache-Control": "no-store"}
# Fixed dummy verifier gives unknown usernames the same PBKDF2 work.
DUMMY_PASSWORD_HASH = "pbkdf2_sha256$" + "0" * 32 + "$" + "0" * 64


def reply(data, status=200):
    return web.json_response(data, status=status, headers=NO_STORE)


async def json_object(request):
    try:
        if request.content_type != "application/json" or request.content_length is None or request.content_length > 4096:
            return {}
        value = await request.json()
        return value if isinstance(value, dict) else {}
    except (ValueError, UnicodeError):
        return {}


@routes.post(PREFIX + "/session/login")
async def login(request):
    if not config.ENABLE_MOBILE_SESSIONS:
        return reply({"error": "mobile_unavailable"}, 503)
    data, error = validate_login_data(await json_object(request))
    if error or len(data["password"]) > 256:
        return reply({"error": "invalid_credentials"}, 400)
    ip = get_client_ip(request)
    if not _check_rate_limit(ip):
        return reply({"error": "too_many_attempts"}, 429)
    user = await db._run(_sync_get_user_by_login, data["login"])
    valid = await db._run(verify_password, data["password"],
                          (user and user.get("password_hash")) or DUMMY_PASSWORD_HASH)
    if not valid or not eligible(user) or not any(capabilities(user).values()):
        return reply({"error": "invalid_credentials"}, 401)
    credentials = await issue_session(request, user)
    if credentials is None:
        return reply({"error": "invalid_credentials"}, 401)
    _reset_rate_limit(ip)
    return reply(credentials)


@routes.post(PREFIX + "/session/refresh")
async def refresh(request):
    if not config.ENABLE_MOBILE_SESSIONS:
        return reply({"error": "mobile_unavailable"}, 503)
    result = await rotate_or_revoke(request, (await json_object(request)).get("refresh_token"))
    return reply(result) if result else reply({"error": "invalid_session"}, 401)


@routes.post(PREFIX + "/session/logout")
async def logout(request):
    if not config.ENABLE_MOBILE_SESSIONS:
        return reply({"error": "mobile_unavailable"}, 503)
    await rotate_or_revoke(request, (await json_object(request)).get("refresh_token"), logout=True)
    return reply({"ok": True})


@routes.get(PREFIX + "/me")
async def me(request):
    user = await resolve_mobile_user(request)
    if user is None:
        return reply({"error": "invalid_session"}, 401)
    role = role_for(user)
    modules = capabilities(user)
    from routes.control import can_self_start
    restaurants = {key: [] for key in ("control", "sales", "timesheet")}
    if role != "guest" and any(modules[key] for key in restaurants):
        async with db.get_pool(request.app).acquire() as conn:
            rows = await conn.fetch("""
                SELECT key,name,territory_manager_id FROM restaurants
                WHERE COALESCE(force_status,'open') <> 'closed' ORDER BY name,key
            """)
        for module in restaurants:
            if modules[module]:
                restaurants[module] = [
                    {"key": row["key"], "name": row["name"]}
                    for row in restaurant_rows(rows, user, include_office=module == "timesheet")
                ]
    return reply({
        "role": role,
        "profile": {"display_name": "Тайный гость" if role == "guest" else user["full_name"]},
        "modules": modules,
        "control_self_start": modules["control"] and can_self_start(dict(user, control_client_kind="mobile")),
        "sections": workspace_sections(user, modules),
        "restaurants": restaurants,
    })


@routes.post("/api/admin/mobile-access")
@require_admin
@require_super_admin
async def set_block(request):
    if not config.ENABLE_MOBILE_SESSIONS:
        return reply({"error": "mobile_unavailable"}, 503)
    body = await json_object(request)
    user_id, blocked = body.get("user_id"), body.get("blocked")
    if type(user_id) is not int or not 0 < user_id < 2**63 or type(blocked) is not bool:
        return reply({"error": "invalid_input"}, 400)
    async with db.get_pool(request.app).acquire() as conn, conn.transaction():
        if not await conn.fetchval("UPDATE users SET mobile_access_blocked=$2 WHERE user_id=$1 RETURNING user_id",
                                   user_id, blocked):
            return reply({"error": "not_found"}, 404)
        await conn.execute("""
            INSERT INTO admin_audit(admin_id,action,target_type,target_id,details)
            VALUES($1,'mobile_access','user',$2,$3)
        """, request["user"]["user_id"], str(user_id), "blocked" if blocked else "unblocked")
    return reply({"ok": True})
