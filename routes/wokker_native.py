"""Initial, disabled-by-default native Android Wokker contract.

A native access token is bound to this API and never promoted to an existing
browser, module, desktop-admin or standalone Sales session.
"""
import asyncio
from functools import partial
import json
import os
import re
import time

from aiohttp import web
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor

from db import _run, get_conn
from middleware.rate_limit import get_client_ip
from routes import mobile_week, schedule_roster
from routes.mobile_medbooks import capability as medbooks_capability, serve as serve_medbooks
from routes.auth import _sync_get_user_by_login
from routes.portal_access import role_for
from routes.portal_sales import _mobile_report, _mobile_restaurants, sales_allowed
from routes.portal_session import _staff_account, is_portal_host
from routes.wokker_native_control import control_access, serve_control
from routes.wokker_native_home import home_access, read_directory, read_news
from routes.wokker_native_team import team_allowed, read_team
from routes import wokker_native_push as release_push
from routes import wokker_native_manual_news_pilot as manual_news_pilot
from routes import wokker_work_notifications as work_push
from routes.wokker_native_update import UPDATE_SLOTS, serve_update
from routes.wokker_native_orders import manager_position, queue_reader, serve_order
from utils.auth_helpers import _sync_delete_session, _sync_get_session_user, _sync_get_user
from utils import employee_first_login as first
from utils import employee_auth_pool
from utils.security import _check_rate_limit, _reset_rate_limit, validate_login_data, verify_password
from utils import login_shared_limit as shared_limit
from utils.wokker_native_token import TTL_SECONDS, from_authorization, issue, session_key

PREFIX = "/api/wokker/native/v1"
_SECRET = re.compile(r"[0-9a-fA-F]{64}")
_CORPORATE_LOGIN = re.compile(r"[a-z]{3}[0-9]{2}")
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def _pilots(name="WOKKER_NATIVE_ANDROID_PILOT_LOGINS"):
    raw = os.getenv(name, "")
    logins = tuple(login.strip() for login in raw.split(","))
    if len(logins) > 25 or not all(_CORPORATE_LOGIN.fullmatch(login) for login in logins):
        return frozenset()
    return frozenset(logins)


def _all_staff_enabled():
    return os.getenv("WOKKER_NATIVE_ANDROID_ALL_STAFF") == "1"


def _pilot_login_allowed(login):
    return bool(isinstance(login, str) and _CORPORATE_LOGIN.fullmatch(login)
                and (_all_staff_enabled() or login in _pilots()))


def _secret(request):
    if not is_portal_host(request) or os.getenv("WOKKER_NATIVE_ANDROID_ENABLED") != "1":
        return None
    if not (_all_staff_enabled() or _pilots()):
        return None
    configured = os.getenv("WOKKER_NATIVE_ANDROID_SESSION_SECRET", "")
    return bytes.fromhex(configured) if _SECRET.fullmatch(configured) else None


def _json(payload, status=200):
    return web.json_response(payload, status=status, headers=_HEADERS)


def _sync_issue_native(user_id, expected_login, expected_hash, secret, previous_key):
    now = int(time.time())
    token = issue(now)
    key = session_key(token, secret, now)
    with employee_auth_pool.sync_connection(get_conn) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Populating the same revocable store keeps password-reset and HR
            # deactivation behavior the same without sharing credential syntax.
            cur.execute("SELECT login, password_hash, is_fired, position FROM users WHERE user_id = %s FOR UPDATE",
                        (user_id,))
            account = cur.fetchone()
            if (not _staff_account(account) or account["password_hash"] != expected_hash
                    or account["login"] != expected_login or not _pilot_login_allowed(expected_login)
                    or first.campaign_pending_locked(cur, user_id)):
                return None
            cur.execute("INSERT INTO web_sessions (token, user_id, last_used_at) VALUES (%s, %s, NOW())",
                        (key, user_id))
            if previous_key is not None:
                cur.execute("DELETE FROM web_sessions WHERE token = %s AND user_id = %s",
                            (previous_key, user_id))
    return token


def _request_key(request, secret):
    return from_authorization(request.headers.getall("Authorization", []), secret, int(time.time()))


async def _native_user(request, secret):
    key = _request_key(request, secret)
    if not key:
        return None
    uid = await _run(_sync_get_session_user, key)
    if uid is None:
        return None
    account = await _run(_sync_get_user, uid)
    return account if _staff_account(account) and _pilot_login_allowed(account.get("login")) else None


async def login(request):
    secret = _secret(request)
    if secret is None:
        return _json({"error": "native_unavailable"}, 404)
    if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 4096:
        return _json({"error": "invalid_json"}, 400)
    try:
        body = await request.json()
    except (ValueError, UnicodeError, RecursionError):
        return _json({"error": "invalid_json"}, 400)
    if not isinstance(body, dict):
        return _json({"error": "invalid_json"}, 400)
    validated, error = validate_login_data(body)
    if error:
        return _json({"error": error}, 400)
    ip = get_client_ip(request)
    allowed, reservation, unavailable = await shared_limit.admit(ip, _check_rate_limit)
    if unavailable:
        return _json({"error": "login_temporarily_unavailable"}, 503)
    if not allowed:
        return _json({"error": "too_many_attempts"}, 429)
    account = await _run(_sync_get_user_by_login, validated["login"])
    stored_hash = (account or {}).get("password_hash") or ""
    if (first.enabled() and stored_hash == first.PENDING_PASSWORD
            and _staff_account(account) and _pilot_login_allowed(validated["login"])):
        if await _run(first.matches, account, validated["password"]):
            return _json({"error": "first_login_required"}, 409)
    if (not account or not await _run(verify_password, validated["password"], stored_hash)
            or not _pilot_login_allowed(validated["login"])):
        return _json({"error": "invalid_credentials"}, 401)
    if not _staff_account(account):
        return _json({"error": "forbidden"}, 403)
    if first.campaign_enabled() and await _run(first.campaign_required, account):
        return _json({"error": "first_login_required"}, 409)
    token = await _run(_sync_issue_native, account["user_id"], validated["login"],
                       stored_hash, secret, _request_key(request, secret))
    if token is None:
        return _json({"error": "invalid_credentials"}, 401)
    if reservation is None:
        _reset_rate_limit(ip)
    await shared_limit.succeeded(reservation)
    return _json({"access_token": token, "token_type": "Bearer", "expires_in": TTL_SECONDS})


async def logout(request):
    secret = _secret(request)
    if secret is None:
        return _json({"error": "native_unavailable"}, 404)
    key = _request_key(request, secret)
    if key:
        await _run(_sync_delete_session, key)
    return _json({"ok": True})


async def workspace(request):
    secret = _secret(request)
    if secret is None:
        return _json({"error": "native_unavailable"}, 404)
    account = await _native_user(request, secret)
    if not account:
        return _json({"error": "unauthorized"}, 401)
    # List only modules with a working native adapter; not direct browser URLs.
    modules = ["sales"] if sales_allowed(account) else []
    home = home_access(account)
    if control_access(request, account):
        modules.append("control")
        # Android needs both the module and its tile. A mobile TU has the
        # redacted report route even without the separate desktop grant.
        if home.get("directory") and "control" not in home["tiles"]:
            home["tiles"].append("control")
    if _can_read_queue(account, home):
        modules.append("orders_owner_read")
    elif _can_order(account, home):
        modules.append("orders")
    session_key = _request_key(request, secret)
    if await mobile_week.advertised(account, session_key, legacy_possible=bool(home.get("directory"))):
        modules.append("personal_week")
        if "schedule" not in home["tiles"]:
            home["tiles"].append("schedule")
        home["preview_tiles"] = [t for t in home.get("preview_tiles", []) if t != "schedule"]
    if team_allowed(account, home):
        modules.append("team")
    from routes import schedule_roster_v7 as v7
    v7_allowed = False
    v7_facts = False
    if v7.candidate(account, native=True) and session_key:
        try:
            actor = await _run(schedule_roster.native_session_account, session_key)
            v7_allowed = (v7.candidate(actor, native=True) and actor['user_id']==account['user_id']
                          and actor['login']==account.get('login') and _pilot_login_allowed(actor['login']))
            v7_facts = bool(v7_allowed and v7.facts_enabled(actor,True,schedule_roster._today(),schedule_roster._today(),False))
        except DatabaseError:
            pass
    if v7_allowed or await _team_schedule_advertised(account, session_key):
        modules.append("team_schedule")
        home["tiles"].append("team_schedule")
    if medbooks_capability(account):
        modules.append("medbooks")
    return _json({"name": account.get("full_name") or "Сотрудник",
                  "role": role_for(account.get("position"), account.get("is_super_admin") is True).value,
                  "modules": modules, "home": home, **({"team_schedule_v7": True, **({"team_schedule_v7_single_restaurant": True} if v7.is_manager(account) else {}), **({"team_schedule_v7_facts": True} if v7_facts else {})} if v7_allowed else {})})


def _can_order(account, home):
    return account.get("is_super_admin") is not True and manager_position(account.get("position")) and "orders" in home["tiles"]


def _can_read_queue(account, home):
    return queue_reader(account) is not None and "orders" in home["tiles"]


async def orders(request):
    secret = _secret(request)
    if secret is None:
        return _json({"error": "native_unavailable"}, 404)
    account = await _native_user(request, secret)
    if not account:
        return _json({"error": "unauthorized"}, 401)
    home = home_access(account)
    allowed = (_can_read_queue(account, home) if request.match_info.get("action") == "owner_queue"
               else _can_order(account, home))
    if not allowed:
        return _json({"error": "forbidden"}, 403)
    return await serve_order(request, account)


async def control(request):
    secret = _secret(request)
    if secret is None:
        return _json({"error": "native_unavailable"}, 404)
    account = await _native_user(request, secret)
    if not account:
        return _json({"error": "unauthorized"}, 401)
    if not control_access(request, account):
        return _json({"error": "forbidden"}, 403)
    return await serve_control(request, account)


async def medbooks(request):
    secret = _secret(request)
    if secret is None:
        return _json({"error": "native_unavailable"}, 404)
    account = await _native_user(request, secret)
    if not account:
        return _json({"error": "unauthorized"}, 401)
    return await serve_medbooks(request, account)


def _home_read(capability, reader):
    async def endpoint(request):
        secret = _secret(request)
        if secret is None:
            return _json({"error": "native_unavailable"}, 404)
        account = await _native_user(request, secret)
        if not account:
            return _json({"error": "unauthorized"}, 401)
        if not home_access(account).get(capability):
            return _json({"error": "forbidden"}, 403)
        return _json(await _run(reader, account))
    return endpoint


def _sales(reader):
    async def endpoint(request):
        secret = _secret(request)
        if secret is None:
            return _json({"error": "native_unavailable"}, 404)
        account = await _native_user(request, secret)
        if not account:
            return _json({"error": "unauthorized"}, 401)
        if not sales_allowed(account):
            return _json({"error": "forbidden"}, 403)
        response = await reader(request, account)
        response.headers.update(_HEADERS)
        return response
    return endpoint


async def personal_week(request):
    secret = _secret(request)
    if secret is None:
        return _json({"error": "native_unavailable"}, 404)
    account = await _native_user(request, secret)
    if (account and not mobile_week.expanded_candidate(account)
            and not home_access(account).get("directory")):
        return _json({"error": "forbidden"}, 403)
    return await mobile_week.serve(request, account, _request_key(request, secret))


async def _team_schedule_advertised(account, key):
    if not key or not schedule_roster.candidate(account, native=True):
        return False
    # The roster excludes identities with guest history even after a role change.
    try:
        actor = await _run(schedule_roster.native_session_account, key)
    except DatabaseError:
        return False
    return (schedule_roster.candidate(actor, native=True)
            and actor["user_id"] == account["user_id"]
            and actor["login"] == account.get("login") and _pilot_login_allowed(actor["login"]))


def _unique_roster_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


async def _roster_body(request):
    if (request.content_type != "application/json"
            or request.headers.getall("Content-Encoding", []) not in ([], ["identity"])
            or not 0 < (request.content_length or 0) <= 1024):
        return None
    try:
        body = json.loads((await request.read()).decode("utf-8"), object_pairs_hook=_unique_roster_object)
    except (ValueError,RecursionError):
        return None
    return body if type(body) is dict else None


async def native_attendance_day(request):
    from routes.native_roster_day_adapter import enabled, read_native_selected_day
    if not enabled(request):
        return _json({"error": "native_unavailable"}, 404)
    body = await _roster_body(request)
    if body is None:
        return _json({"error": "invalid_request"}, 400)
    status, data = await read_native_selected_day(request, body)
    if status == 200:
        return _json(data)
    errors = {400: "invalid_request", 401: "unauthorized", 403: "forbidden", 404: "native_unavailable"}
    return _json({"error": errors.get(status, "attendance_unavailable")}, status)


async def team_schedule(request):
    secret = _secret(request)
    if secret is None or not schedule_roster.native_enabled():
        return _json({"error": "native_unavailable"}, 404)
    key = _request_key(request, secret)
    if not key:
        return _json({"error": "unauthorized"}, 401)
    try:
        # Do not refresh the general session heartbeat on this read-only route.
        account = await _run(schedule_roster.native_session_account, key)
    except DatabaseError:
        return _json({"error": "team_schedule_unavailable"}, 503)
    if not _staff_account(account) or not _pilot_login_allowed(account.get("login")):
        return _json({"error": "unauthorized"}, 401)
    if not schedule_roster.candidate(account, native=True):
        return _json({"error": "forbidden"}, 403)
    body = await _roster_body(request)
    if body is None:
        return _json({"error": "invalid_request"}, 400)
    try:
        if not body:
            rows = await _run(partial(schedule_roster.restaurants, native=True), account, key)
            if rows is None:
                return _json({"error": "forbidden"}, 403)
            from routes.native_roster_day_adapter import advertised
            result = {"restaurants": rows}
            if await advertised(request, account, key):
                result["explicit_iiko_day"] = True
            return _json(result)
        if (set(body) != {"restaurant", "week"} or type(body["restaurant"]) is not str
                or not 1 <= len(body["restaurant"]) <= 200
                or any(ord(char) < 32 or ord(char) == 127 or 0xd800 <= ord(char) <= 0xdfff
                       for char in body["restaurant"])
                or body["week"] not in ("current", "next")):
            return _json({"error": "invalid_request"}, 400)
        week = await _run(partial(schedule_roster.week, native=True), account, key, body["restaurant"], body["week"])
    except DatabaseError:
        return _json({"error": "team_schedule_unavailable"}, 503)
    return _json(week) if week is not None else _json({"error": "forbidden"}, 403)


async def team_schedule_v7(request):
    from routes import schedule_roster_v7 as v7
    secret = _secret(request)
    if secret is None or not v7.enabled(native=True):
        return _json({"error":"native_unavailable"},404)
    key = _request_key(request,secret)
    if not key:
        return _json({"error":"unauthorized"},401)
    body = await _roster_body(request)
    if body is None:
        return _json({"error":"invalid_request"},400)
    try:
        v7.parse_body(body,schedule_roster._today())
    except (ValueError,TypeError):
        return _json({"error":"invalid_request"},400)
    try:
        actor = await _run(schedule_roster.native_session_account,key)
        if not _staff_account(actor) or not _pilot_login_allowed(actor.get("login")):
            return _json({"error":"unauthorized"},401)
        code,data = await _run(partial(v7.read,native=True),actor,key,body)
    except (DatabaseError,ValueError):
        return _json({"error":"temporarily_unavailable"},503)
    return _json(data if code==200 else {"error":"forbidden" if code==403 else "temporarily_unavailable"},code)


async def team(request):
    secret = _secret(request)
    if secret is None:
        return _json({"error": "native_unavailable"}, 404)
    account = await _native_user(request, secret)
    if not account:
        return _json({"error": "unauthorized"}, 401)
    if not team_allowed(account, home_access(account)):
        return _json({"error": "forbidden"}, 403)
    return _json(await _run(read_team, account))


async def _update(request):
    secret = _secret(request)
    allowed = _pilots("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS")
    all_staff = os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF") == "1"
    if secret is None or os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_ENABLED") != "1" or not (allowed or all_staff):
        return _json({"error": "update_unavailable"}, 404)
    account = await _native_user(request, secret)
    if not account:
        return _json({"error": "unauthorized"}, 401)
    # This only widens the update audience; _native_user still enforces the
    # current native-login policy and employee/session state on both routes.
    if not all_staff and account.get("login") not in allowed:
        return _json({"error": "forbidden"}, 403)
    return await serve_update(request, _HEADERS)


async def _update_push(request):
    if not is_portal_host(request):
        return _json({"error": "update_unavailable"}, 404)
    secret = _secret(request)
    if secret is None:
        return _json({"error": "update_unavailable"}, 404)
    key = _request_key(request, secret)
    # This gate permits registration only. It never enables a sender or source.
    enroll_staff = os.getenv("WOKKER_ANDROID_PUSH_ENROLL_ALL") == "1"
    pilots = _pilots("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_LOGINS")
    pilot_enabled = os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED") == "1" and bool(pilots)
    if request.method == "DELETE":
        if key is None:
            return _json({"error": "unauthorized"}, 401)
        if not (enroll_staff or pilot_enabled):
            # When the feature is parked, do not require a migrated database.
            return _json({"error": "update_unavailable"}, 404)
        if await _native_user(request, secret) is None:
            return _json({"error": "unauthorized"}, 401)
        try:
            await _run(release_push.revoke, key)
        except DatabaseError:
            return _json({"error": "push_unavailable"}, 503)
        return _json({"ok": True})

    allowed = _pilots("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS")
    all_staff = os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF") == "1"
    if (not (enroll_staff or pilot_enabled)
            or os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_ENABLED") != "1"
            or not (allowed or all_staff)):
        return _json({"error": "update_unavailable"}, 404)
    account = await _native_user(request, secret)
    if key is None or account is None:
        return _json({"error": "unauthorized"}, 401)
    login_name = account.get("login")
    legacy_pilot = pilot_enabled and login_name in pilots
    if not (enroll_staff or legacy_pilot) or (not all_staff and login_name not in allowed):
        return _json({"error": "forbidden"}, 403)
    if request.method == "GET":
        try:
            active = await _run(release_push.active_registration, key, account["user_id"])
        except DatabaseError:
            return _json({"error": "push_unavailable"}, 503)
        return _json({"ok": True}) if active else _json({"error": "push_not_registered"}, 403)
    if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 4608:
        return _json({"error": "invalid_json"}, 400)
    try:
        body = await request.json()
    except (ValueError, UnicodeError, RecursionError):
        return _json({"error": "invalid_json"}, 400)
    payload = release_push.registration(body)
    if payload is None or (not legacy_pilot and (len(payload) not in (3,4) or payload[2] is not True)):
        return _json({"error": "invalid_registration"}, 400)
    # _request_key above authenticates and validates the exact bearer structure.
    issued = int(request.headers["Authorization"].split(".")[1])
    try:
        saved = await _run(release_push.register, key, account["user_id"], issued + TTL_SECONDS, *payload)
    except DatabaseError:
        # Fail closed (e.g. intentionally unapplied optional schema); don't echo tokens.
        return _json({"error": "push_unavailable"}, 503)
    return _json({"ok": True}) if saved else _json({"error": "registration_conflict"}, 409)


async def _work_push_status(request):
    secret = _secret(request)
    manual_scope = manual_news_pilot.scope_from_env()
    staff_delivery = work_push.staff_delivery_enabled()
    if secret is None or (not staff_delivery and not work_push.enabled() and manual_scope is None):
        return _json({"error": "work_push_unavailable"}, 404)
    key = _request_key(request, secret)
    account = await _native_user(request, secret)
    if key is None or account is None:
        return _json({"error": "unauthorized"}, 401)
    if staff_delivery:
        allowed = work_push.staff_delivery_access(account)
        manual_access = False
    else:
        manual_access = manual_news_pilot.can_open(manual_scope, account)
        allowed = manual_access or (work_push.enabled() and work_push.can_subscribe(account))
    if not allowed:
        return _json({"error": "forbidden"}, 403)
    notice_id = None
    capability = None
    if request.method == "POST":
        if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 100:
            return _json({"error": "invalid_notice"}, 400)
        try:
            body = await request.json()
            raw = body.get("notice") if isinstance(body, dict) and set(body) in ({"notice"},{"notice","capability"}) else None
            capability = body.get("capability") if isinstance(body,dict) else None
            if capability is not None and capability != "personal_schedule_point_v7":
                return _json({"error":"invalid_notice"},400)
            if not isinstance(raw,str) or not re.fullmatch(r"[1-9][0-9]{0,18}",raw) or int(raw) > 9223372036854775807:
                return _json({"error": "invalid_notice"}, 400)
            notice_id = int(raw)
        except (ValueError, UnicodeError, RecursionError):
            return _json({"error": "invalid_notice"}, 400)
    try:
        if staff_delivery:
            notice = await _run(work_push.read_staff_delivery, key, account["user_id"], notice_id,
                                *((capability,) if capability else ()))
        elif manual_access:
            notice = await _run(manual_news_pilot.read_notice, manual_scope, key, account["user_id"], notice_id)
        else:
            notice = await _run(work_push.read_current, key, account["user_id"], notice_id)
    except DatabaseError:
        return _json({"error": "work_push_unavailable"}, 503)
    return _json({"notice": notice})


def register_wokker_native(app):
    app[UPDATE_SLOTS] = asyncio.Semaphore(2)
    app.router.add_get(PREFIX+"/updates/push", _update_push, allow_head=False)
    app.router.add_get(PREFIX+"/updates/push/work", _work_push_status, allow_head=False)
    app.router.add_post(PREFIX+"/updates/push/work/open", _work_push_status)
    app.router.add_post(PREFIX+"/updates/push", _update_push)
    app.router.add_delete(PREFIX+"/updates/push", _update_push)
    app.router.add_get(PREFIX+"/updates/latest", _update, allow_head=False)
    app.router.add_get(PREFIX+r"/updates/apk/{version:[1-9][0-9]{0,9}}", _update, allow_head=False)
    app.router.add_post(PREFIX+"/login", login)
    app.router.add_post(PREFIX+"/logout", logout)
    app.router.add_get(PREFIX+"/workspace", workspace, allow_head=False)
    app.router.add_get(PREFIX+"/team", team, allow_head=False)
    app.router.add_post(PREFIX+"/team-schedule", team_schedule)
    app.router.add_post(PREFIX+"/team-schedule-v7", team_schedule_v7)
    app.router.add_post(PREFIX+"/team-attendance-day", native_attendance_day)
    app.router.add_get(PREFIX+"/personal-week/{week:current|next}", personal_week, allow_head=False)
    app.router.add_get(PREFIX+"/home/restaurants", _home_read("directory", read_directory), allow_head=False)
    app.router.add_get(PREFIX+"/home/news", _home_read("news", read_news), allow_head=False)
    app.router.add_get(PREFIX+"/sales/restaurants", _sales(_mobile_restaurants), allow_head=False)
    app.router.add_post(PREFIX+"/sales/{operation:overview|plans|rating}", _sales(_mobile_report))
    app.router.add_post(PREFIX+"/control/{operation:registry|report}", control)
    app.router.add_post(PREFIX+"/medbooks/{operation:list|get|date}", medbooks)
    app.router.add_post(PREFIX+"/orders/{action:setup|history|supplier_choices|form|submit|owner_queue}", orders)
