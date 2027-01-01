from aiohttp import web
from psycopg2.extras import RealDictCursor
from psycopg2.errors import CheckViolation
from db import get_conn, _run
from utils.auth_helpers import get_auth_user, denied, _is_hr_or_super, _is_hr_position, _is_tu, _sync_user_has_perm, _sync_get_tu_rests, operations_admin, operations_delegate
from utils.attendance_rounding import allocate_daily_minutes, round_daily_minutes
import calendar
from datetime import datetime, date, time
import io
import json
import math
import re
import traceback
import logging
from openpyxl import Workbook
from utils.tabular_excel import load_tabular_workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from utils.common import safe_int, safe_float

import secrets
import hashlib
from middleware.rate_limit import get_client_ip
from utils import employee_first_login as first
from utils import employee_auth_pool
from utils.security import validate_login_data, verify_password, _check_rate_limit, _reset_rate_limit
from utils import login_shared_limit as shared_limit
from routes.auth import _sync_get_user_by_login
from routes.portal_access import role_for
from utils.portal_policy import Scope, action_scope
from utils.auth_helpers import _extract_token

routes = web.RouteTableDef()

def _private_guest(user):
    return (user.get("position") or "").strip().casefold() == "тайный гость"

def _session_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

def _sync_timesheet_session(token):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT u.* FROM timesheet_sessions s JOIN users u ON u.user_id=s.user_id WHERE s.token_hash=%s AND s.expires_at>NOW()", (_session_hash(token),))
            return cur.fetchone()

def _timesheet_role_allowed(user):
    return not user.get('is_fired') and not _private_guest(user) and (user.get("is_admin") or _is_hr_or_super(user) or _is_tu(user))


def timesheet_allowed(user):
    return bool(user and _timesheet_role_allowed(user) and _sync_user_has_perm(user, "timesheet_access"))


def portal_timesheet_allowed(user):
    if not timesheet_allowed(user):
        return False
    role = role_for(user.get("position"), user.get("is_super_admin") is True)
    return action_scope(role, "time.open") != Scope.NONE and (
        operations_admin(user) or _is_tu(user)
    )


def _portal_restaurant(cur, actor, key):
    # Caller holds an actor lock. Keep the chosen restaurant in scope through the operation.
    cur.execute("""SELECT territory_manager_id FROM restaurants WHERE key=%s
        AND COALESCE(force_status, 'open') <> 'closed'
        AND lower(btrim(key)) NOT IN ('office','офис') AND lower(btrim(name)) <> 'офис'
        AND (%s OR territory_manager_id=%s) FOR SHARE""",
        (key, operations_admin(actor), actor["user_id"]))
    return cur.fetchone()


def _portal_timesheet_action(actor, action):
    role = role_for(actor.get("position"), actor.get("is_super_admin") is True)
    return portal_timesheet_allowed(actor) and action_scope(role, "time." + action) != Scope.NONE


# Delegating platform entry to an ordinary admin must not delegate payroll,
# staff editing or approval. These entry points already apply scoped reads.
_BASIC_ADMIN_ATTENDANCE_READS = frozenset({
    ("GET", "/api/timesheet/workspace"),
    ("POST", "/api/timesheet/restaurants"),
    ("POST", "/api/timesheet/matrix"),
})


def _uses_original_portal(request):
    return request.headers.get("X-Wokker-Portal") == "timesheet"


async def _timesheet_user(request):
    if _uses_original_portal(request):
        # Keep the original module's handlers and object-level permissions.
        # This marker selects an authenticator; it is not itself a credential.
        from routes.portal_pilot import primary_enabled
        from routes.portal_session import get_portal_session_user

        if not primary_enabled(request):
            return None, 401
        user = await get_portal_session_user(request)
        if not user:
            return None, 401
        if not portal_timesheet_allowed(user):
            return None, 403
        return user, None

    token = await _extract_token(request, allow_query=False)
    user = await _run(_sync_timesheet_session, token) if token else None
    if not user:
        return None, 401
    if not timesheet_allowed(user):
        return None, 403
    if not (operations_admin(user) or _is_tu(user)) and (
        (request.method, request.path) not in _BASIC_ADMIN_ATTENDANCE_READS
    ):
        return None, 403
    return user, None

def _sync_timesheet_create(user_id, token, expected_password_hash):
    with employee_auth_pool.sync_connection(get_conn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM users WHERE user_id=%s AND password_hash=%s AND NOT is_fired FOR UPDATE",
                        (user_id, expected_password_hash))
            if cur.fetchone() is None or first.campaign_pending_locked(cur, user_id):
                return False
            cur.execute("INSERT INTO timesheet_sessions(token_hash,user_id) VALUES(%s,%s)", (_session_hash(token),user_id))
            return True

def _sync_timesheet_delete(token):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM timesheet_sessions WHERE token_hash=%s", (_session_hash(token),))

@routes.post('/api/timesheet/login')
async def timesheet_login(request):
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"error":"Некорректный запрос"}, status=400)
    data, err = validate_login_data(body)
    if err:
        return web.json_response({"error":"Некорректный логин или пароль"}, status=400)
    ip = get_client_ip(request)
    allowed, reservation, unavailable = await shared_limit.admit(ip, _check_rate_limit)
    if unavailable:
        return web.json_response({"error": "login_temporarily_unavailable"}, status=503, headers={"Cache-Control":"no-store"})
    if not allowed:
        return web.json_response({"error":"Слишком много попыток"}, status=429)
    user = await _run(_sync_get_user_by_login, data["login"])
    if (first.enabled() and user and user.get("password_hash") == first.PENDING_PASSWORD
            and await _run(first.matches, user, data["password"])):
        return web.json_response({"error":"first_login_required"},status=409,headers={"Cache-Control":"no-store"})
    if not user or not verify_password(data["password"], user.get("password_hash") or ""):
        return web.json_response({"error":"Неверный логин или пароль"}, status=401)
    if not timesheet_allowed(user):
        return web.json_response({"error":"Нет доступа к Табелю"}, status=403)
    if first.campaign_enabled() and await _run(first.campaign_required, user):
        return web.json_response({"error":"first_login_required"},status=409,headers={"Cache-Control":"no-store"})
    if reservation is None:
        _reset_rate_limit(ip)
    token = secrets.token_urlsafe(48)
    if not await _run(_sync_timesheet_create,user["user_id"],token,user["password_hash"]):
        return web.json_response({"error":"Неверный логин или пароль"}, status=401)
    await shared_limit.succeeded(reservation)
    return web.json_response({"token":token},headers={"Cache-Control":"no-store"})

@routes.post('/api/timesheet/logout')
async def timesheet_logout(request):
    token = await _extract_token(request, allow_query=False)
    if token:
        await _run(_sync_timesheet_delete,token)
    return web.json_response({"ok":True},headers={"Cache-Control":"no-store"})



def _require_timesheet_access(user):
    if not _sync_user_has_perm(user, "timesheet_access"):
        raise web.HTTPForbidden(text='{"error": "forbidden"}', content_type='application/json')


def _positive_id(value):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return 0
    value = safe_int(value)
    return value if 0 < value <= 2**63 - 1 else 0


def _date_range(body):
    date_from, date_to = body.get("date_from"), body.get("date_to")
    if date_from is None and date_to is None:
        today = date.today()
        month = _positive_id(body.get("month", today.month))
        year = _positive_id(body.get("year", today.year))
        date_from = date(year, month, 1).isoformat()
        date_to = date(year, month, calendar.monthrange(year, month)[1]).isoformat()
    start, end = date.fromisoformat(date_from), date.fromisoformat(date_to)
    if start > end:
        raise ValueError("invalid date range")
    return start.isoformat(), end.isoformat()


def _finite_number(value):
    if isinstance(value, bool):
        raise ValueError("invalid number")
    number = safe_float(value, default=float("nan"))
    if not math.isfinite(number):
        raise ValueError("invalid number")
    return number


def _shift_time(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?", value):
        raise ValueError("invalid time")
    return time(*map(int, value.split(":")))


def _restaurant_in_scope(user, key, territory_keys):
    if operations_admin(user):
        return True
    if _is_tu(user):
        return key in territory_keys
    return bool(key) and key == user.get("restaurant_key")


def _check_can_edit_user(editor_user, target_uid):
    if _private_guest(editor_user):
        return False
    if _is_hr_or_super(editor_user):
        return True
    if operations_admin(editor_user):
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("""SELECT 1 FROM users u WHERE u.user_id=%s AND NOT COALESCE(u.is_fired,FALSE)
                AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'
                AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)""", (target_uid,))
            return bool(cur.fetchone())
    if editor_user["user_id"] == target_uid:
        return True
    pos_lower = (editor_user.get("position") or "").lower()
    is_tu = "территориальный" in pos_lower
    is_us = "управляющий сменой" in pos_lower
    if not (is_tu or is_us):
        return False
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""SELECT restaurant_key, position FROM users u WHERE user_id = %s
                AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)""", (target_uid,))
            target = cur.fetchone()
            if not target or _private_guest(target):
                return False
            if is_us:
                return _restaurant_in_scope(editor_user, target["restaurant_key"], ())
            elif is_tu:
                cur.execute(
                    "SELECT key FROM restaurants WHERE territory_manager_id = %s AND key = %s",
                    (editor_user["user_id"], target["restaurant_key"])
                )
                return cur.fetchone() is not None
    return False


def _sync_rounding_settings(user, change=None):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if change is not None:
                cur.execute("SELECT pg_advisory_xact_lock(814726, 2)")
            cur.execute("SELECT step_minutes, revision FROM timesheet_rounding_settings WHERE singleton = TRUE" + (" FOR UPDATE" if change is not None else ""))
            current = dict(cur.fetchone())
            if change is not None:
                if current["revision"] != change["revision"]:
                    return None
                if current["step_minutes"] != change["step_minutes"]:
                    revision = current["revision"] + 1
                    cur.execute("UPDATE timesheet_rounding_settings SET step_minutes=%s, revision=%s WHERE singleton=TRUE", (change["step_minutes"], revision))
                    cur.execute("INSERT INTO timesheet_rounding_history(revision, previous_step, new_step, actor_id) VALUES (%s,%s,%s,%s)", (revision, current["step_minutes"], change["step_minutes"], user["user_id"]))
                    current = {"step_minutes": change["step_minutes"], "revision": revision}
            cur.execute("SELECT revision, previous_step, new_step, actor_id, created_at::text AS created_at FROM timesheet_rounding_history ORDER BY revision DESC LIMIT 100")
            current["history"] = [dict(row) for row in cur.fetchall()]
            return current


@routes.get('/api/timesheet/rounding')
@routes.post('/api/timesheet/rounding')
async def handle_timesheet_rounding(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    if not operations_admin(user):
        return denied(403)
    change = None
    if request.method == "POST":
        if user.get("is_super_admin") is not True:
            return denied(403)
        try:
            change = await request.json()
        except (ValueError, TypeError):
            return web.json_response({"error": "Некорректный запрос"}, status=400)
        if (not isinstance(change, dict)
                or type(change.get("step_minutes")) is not int
                or change["step_minutes"] not in (1, 5, 10, 15, 30, 60)
                or type(change.get("revision")) is not int
                or not 0 <= change["revision"] < 2147483647):
            return web.json_response({"error": "Некорректные настройки"}, status=400)
    result = await _run(_sync_rounding_settings, user, change)
    if result is None:
        return web.json_response({"error": "Настройки уже изменены"}, status=409)
    return web.json_response({**result, "can_manage": user.get("is_super_admin") is True}, headers={"Cache-Control": "no-store"})


def _sync_workspace_settings(user, change=None):
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        if change is not None:
            cur.execute("SELECT pg_advisory_xact_lock(814726,2)")
        cur.execute("SELECT name,default_month::text,suggestions,revision FROM timesheet_workspace_settings WHERE singleton=TRUE"
                    + (" FOR UPDATE" if change is not None else ""))
        current=dict(cur.fetchone())
        if change is not None:
            if current["revision"]!=change["revision"]:
                return None
            if any(current[key]!=change[key] for key in ("name","default_month","suggestions")):
                cur.execute("""UPDATE timesheet_workspace_settings SET name=%s,default_month=%s,suggestions=%s,
                    revision=revision+1 WHERE singleton=TRUE RETURNING name,default_month::text,suggestions,revision""",
                    (change["name"],change["default_month"],change["suggestions"]))
                updated=dict(cur.fetchone())
                cur.execute("""INSERT INTO timesheet_workspace_history(revision,actor_id,before_data,after_data)
                    VALUES(%s,%s,%s::jsonb,%s::jsonb)""",(updated["revision"],user["user_id"],json.dumps(current),json.dumps(updated)))
                current=updated
        return {**current,"can_manage":user.get("is_super_admin") is True}


@routes.get('/api/timesheet/workspace')
@routes.post('/api/timesheet/workspace')
async def handle_workspace_settings(request):
    user,err=await _timesheet_user(request)
    if err:
        return denied(err)
    change=None
    if request.method=="POST":
        if user.get("is_super_admin") is not True:
            return denied(403)
        try:
            change=await request.json()
            if not isinstance(change,dict) or not isinstance(change.get("name"),str):
                raise ValueError
            change["name"]=change["name"].strip()
            if not 1<=len(change["name"])<=65 or type(change.get("suggestions")) is not bool or type(change.get("revision")) is not int or not 0<=change["revision"]<2147483647:
                raise ValueError
            month=change.get("default_month")
            change["default_month"]=month
            if month is not None and (not isinstance(month,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-01",month) or date.fromisoformat(month).day!=1):
                raise ValueError
        except (ValueError,TypeError):
            return web.json_response({"error":"Некорректные настройки рабочего пространства"},status=400)
    from utils.closed_read_gateway_off import dispatch_if_bound
    proxied = await dispatch_if_bound(request, user)
    if proxied is not None:
        return proxied
    result=await _run(_sync_workspace_settings,user,change)
    if result is None:
        return web.json_response({"error":"Настройки уже изменены. Обновите страницу."},status=409)
    return web.json_response(result,headers={"Cache-Control":"no-store"})


def _sync_workspace_audit():
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT created_at::text,actor_id,category,action,detail FROM (
                SELECT created_at,actor_id,'settings' AS category,'Рабочее пространство' AS action,
                    concat(before_data->>'name',' → ',after_data->>'name',
                           ' · Период: ',COALESCE(after_data->>'default_month','текущий'),
                           ' · Подсказки: ',after_data->>'suggestions') AS detail
                FROM timesheet_workspace_history
                UNION ALL SELECT created_at,actor_id,'settings','Округление времени',
                    concat(previous_step,' → ',new_step,' мин.') FROM timesheet_rounding_history
                UNION ALL SELECT created_at,actor_id,'matching','Сопоставление',
                    concat(kind,' · ',source,' · ',previous_target,' → ',new_target) FROM attendance_matching_history
                UNION ALL SELECT created_at,uploaded_by,'import','Загрузка табеля',
                    concat('№',id,' · ',date_from,' — ',date_to) FROM attendance_imports
                UNION ALL SELECT created_at,uploaded_by,'import','Архив частичного импорта',
                    concat('№',id) FROM attendance_partial_reports
                UNION ALL SELECT created_at,actor_id,'approval','Согласование',
                    concat(restaurant_key,' · ',month_start,' · ',previous_status,' → ',new_status) FROM timesheet_approval_history
                UNION ALL SELECT created_at,actor_id,'rates','Изменение ставки',
                    concat('ID ',user_id,' · ',previous_rate,' → ',new_rate) FROM timesheet_rate_history
                UNION ALL SELECT created_at,actor_id,'cells','Правка табеля',
                    concat('ID ',user_id,' · ',work_date,' · ',old_restaurant,' → ',new_restaurant) FROM timesheet_cell_edits
                UNION ALL SELECT occurred_at,actor_id,'payments','Реестр выплат',
                    concat('№',register_id,' · ',action) FROM timesheet_payment_events
                UNION ALL SELECT created_at,actor_id,'payments','Дополнительная выплата',
                    concat('№',supplement_id,' · ',action) FROM timesheet_supplement_events
                UNION ALL SELECT created_at,actor_id,'settings','Финансовый справочник',
                    concat(kind,' · ',target_id,' · ',action) FROM timesheet_directory_events
            ) events ORDER BY created_at DESC,category,detail LIMIT 500
        """)
        return [dict(row) for row in cur.fetchall()]


@routes.get('/api/timesheet/workspace/audit')
async def handle_workspace_audit(request):
    user,err=await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    rows=await _run(_sync_workspace_audit)
    return web.json_response({"events":rows},headers={"Cache-Control":"no-store"})


def _sync_timesheet_restaurants(user):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if _is_hr_or_super(user) or operations_delegate(user):
                cur.execute("SELECT key, name, territory_manager_id FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) NOT IN ('office','офис') AND lower(btrim(name)) <> 'офис' ORDER BY name")
            elif _is_tu(user):
                cur.execute("SELECT key, name, territory_manager_id FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) NOT IN ('office','офис') AND lower(btrim(name)) <> 'офис' AND territory_manager_id = %s ORDER BY name", (user["user_id"],))
            else:
                cur.execute("SELECT key, name FROM restaurants WHERE COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) NOT IN ('office','офис') AND lower(btrim(name)) <> 'офис' AND key = %s", (user.get("restaurant_key"),))
            return [
                {"key": row["key"], "name": row["name"],
                 **({"territory_key": str(row["territory_manager_id"]) if row["territory_manager_id"] is not None else "unassigned"}
                    if "territory_manager_id" in row else {})}
                for row in cur.fetchall()
            ]


@routes.post('/api/timesheet/restaurants')
async def handle_timesheet_restaurants(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)
    rests = await _run(_sync_timesheet_restaurants, user)
    return web.json_response({"restaurants": rests}, headers={"Cache-Control": "no-store"})


def _sync_timesheet_matrix(user_id, date_from, date_to, include_imports=False, include_edits=False, *, portal_restaurant=None):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if portal_restaurant is None:
                cur.execute("SELECT * FROM users WHERE user_id = %s", (user_id,))
            else:
                cur.execute("SELECT * FROM users WHERE user_id = %s FOR SHARE", (user_id,))
            u = cur.fetchone()
            if portal_restaurant is not None:
                if not portal_timesheet_allowed(u):
                    raise PermissionError()
                if not _portal_restaurant(cur, u, portal_restaurant):
                    raise PermissionError()
            if not u:
                return []

            network_access = _is_hr_or_super(u) or operations_delegate(u)
            is_tu = _is_tu(u)
            is_us = "управляющий сменой" in (u.get("position") or "").lower()

            payroll_columns = "" if portal_restaurant is not None else """,
                       COALESCE(ir.hourly_rate, 0) AS rate, u.payment_type"""
            rates_join = "" if portal_restaurant is not None else (
                "LEFT JOIN timesheet_individual_rates ir ON ir.user_id=u.user_id"
            )
            query = f"""SELECT u.user_id, u.full_name, u.position, u.restaurant_key AS main_restaurant_key,
                       r.name AS restaurant_name {payroll_columns}
                FROM users u LEFT JOIN restaurants r ON u.restaurant_key = r.key
                {rates_join}
                WHERE COALESCE(u.is_fired, FALSE) = FALSE
                  AND COALESCE(u.is_admin, FALSE) = FALSE
                  AND (r.key IS NULL OR (COALESCE(r.force_status, 'open') <> 'closed'
                      AND lower(btrim(r.key)) NOT IN ('office','офис') AND lower(btrim(r.name)) <> 'офис'))
                  AND u.login IS NOT NULL
                  """
            params = []
            if portal_restaurant is not None or not _is_hr_or_super(u):
                query += " AND lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость'"
                query += " AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)"
            if is_us:
                query += " AND u.restaurant_key = %s"
                params.append(u.get("restaurant_key"))
            elif is_tu:
                query += " AND u.restaurant_key IN (SELECT key FROM restaurants WHERE territory_manager_id = %s)"
                params.append(user_id)
            elif not network_access:
                query += " AND u.user_id = %s"
                params.append(user_id)
            if portal_restaurant is not None:
                # Read only assigned staff or staff with a recorded shift in the chosen restaurant.
                query += """ AND (u.restaurant_key = %s OR EXISTS (
                        SELECT 1 FROM timesheet_records t WHERE t.user_id=u.user_id AND t.restaurant_key=%s
                        AND t.work_date BETWEEN %s::date AND %s::date
                    ) OR EXISTS (
                        SELECT 1 FROM attendance_import_days d WHERE d.user_id=u.user_id AND d.restaurant_key=%s
                        AND d.work_date BETWEEN %s::date AND %s::date
                    ))"""
                params.extend((portal_restaurant, portal_restaurant, date_from, date_to,
                               portal_restaurant, date_from, date_to))
            query += " ORDER BY r.name, u.full_name"

            cur.execute(query, params)
            employees = [dict(r) for r in cur.fetchall()]
            if not employees:
                return []

            emp_ids = [e["user_id"] for e in employees]
            revision_column = ", updated_at::text AS portal_revision" if portal_restaurant is not None else ""
            cur.execute(
                f"""SELECT user_id, work_date, hours, status, restaurant_key,
                          to_char(start_time, 'HH24:MI') as st, to_char(end_time, 'HH24:MI') as et
                          {revision_column}
                   FROM timesheet_records
                   WHERE user_id = ANY(%s) AND work_date >= %s::date AND work_date <= %s::date
                     AND (%s OR (%s AND COALESCE(restaurant_key, (SELECT u.restaurant_key FROM users u WHERE u.user_id = timesheet_records.user_id))
                         IN (SELECT key FROM restaurants WHERE territory_manager_id = %s))
                         OR (%s AND COALESCE(restaurant_key, (SELECT u.restaurant_key FROM users u WHERE u.user_id = timesheet_records.user_id)) = %s)
                         OR (%s AND user_id = %s))""",
                (emp_ids, date_from, date_to, network_access, is_tu, user_id,
                 is_us, u.get("restaurant_key"), not (network_access or is_tu or is_us), user_id)
            )
            records = cur.fetchall()

            data_map = {eid: {} for eid in emp_ids}
            full_date_map = {eid: {} for eid in emp_ids}
            for r in records:
                cell = {
                    "h": float(r["hours"] or 0),
                    "s": r["status"] or "work",
                    "rk": r["restaurant_key"],
                    "st": r["st"] or "",
                    "et": r["et"] or ""
                }
                if portal_restaurant is not None:
                    cell["portal_revision"] = r["portal_revision"]
                data_map[r["user_id"]][str(r["work_date"].day)] = cell
                full_date_map[r["user_id"]][r["work_date"].isoformat()] = cell
            imported = {eid: {} for eid in emp_ids}
            if include_imports:
                cur.execute("""SELECT d.user_id, d.work_date, d.restaurant_key, d.status,
                    d.worked_minutes FROM attendance_import_days d
                    JOIN restaurants r ON r.key = d.restaurant_key
                    WHERE d.user_id = ANY(%s) AND d.work_date BETWEEN %s::date AND %s::date
                    AND (%s OR (%s AND r.territory_manager_id = %s)
                         OR (%s AND r.key = %s) OR (%s AND d.user_id = %s))
                    ORDER BY d.work_date, d.restaurant_key""",
                    (emp_ids, date_from, date_to, network_access, is_tu, user_id,
                     is_us, u.get("restaurant_key"), not (network_access or is_tu or is_us), user_id))
                for r in cur.fetchall():
                    day = r["work_date"].isoformat()
                    imported[r["user_id"]].setdefault(day, {})[r["restaurant_key"]] = {
                        "h": r["worked_minutes"] / 60, "minutes": r["worked_minutes"],
                        "s": r["status"], "rk": r["restaurant_key"], "imported": True}
            if include_imports:
                cur.execute("SELECT step_minutes FROM timesheet_rounding_settings WHERE singleton = TRUE")
                step_minutes = cur.fetchone()["step_minutes"]
                cur.execute("""SELECT user_id, work_date, restaurant_key, worked_minutes
                    FROM attendance_import_days
                    WHERE user_id = ANY(%s) AND work_date BETWEEN %s::date AND %s::date
                    ORDER BY work_date, restaurant_key""", (emp_ids, date_from, date_to))
                all_daily = {}
                for row in cur.fetchall():
                    key = (row["user_id"], row["work_date"].isoformat())
                    all_daily.setdefault(key, {})[row["restaurant_key"]] = row["worked_minutes"]
                for eid in emp_ids:
                    for day, cells in imported[eid].items():
                        raw = {key: cell["minutes"] for key, cell in cells.items()}
                        rounded = allocate_daily_minutes(all_daily[(eid, day)], step_minutes)
                        for key, cell in cells.items():
                            cell["raw_minutes"] = raw[key]
                            cell["minutes"] = rounded[key]
                            cell["h"] = rounded[key] / 60
                    for day, cell in full_date_map[eid].items():
                        if (eid, day) not in all_daily:
                            raw = int(round(cell["h"] * 60))
                            if 0 <= raw <= 1440:
                                cell["raw_minutes"] = raw
                                cell["minutes"] = round_daily_minutes(raw, step_minutes)
                                cell["h"] = cell["minutes"] / 60
            if include_edits:
                cur.execute("""
                    SELECT DISTINCT ON (h.user_id,h.work_date)
                           h.user_id,h.work_date,h.actor_name,h.created_at::text,h.reason,h.before_cell,h.after_cell,
                           COALESCE(h.new_restaurant,h.old_restaurant) AS restaurant
                    FROM timesheet_cell_edits h
                    WHERE h.user_id=ANY(%s) AND h.work_date BETWEEN %s::date AND %s::date
                      AND (%s OR (
                        (h.old_restaurant IS NULL OR h.old_restaurant IN (SELECT key FROM restaurants WHERE territory_manager_id=%s))
                        AND (h.new_restaurant IS NULL OR h.new_restaurant IN (SELECT key FROM restaurants WHERE territory_manager_id=%s))
                        AND COALESCE(h.new_restaurant,h.old_restaurant) IS NOT NULL))
                    ORDER BY h.user_id,h.work_date,h.id DESC
                """, (emp_ids,date_from,date_to,network_access,user_id,user_id))
                for item in cur.fetchall():
                    row = dict(item)
                    day = row.pop("work_date").isoformat()
                    employee = row.pop("user_id")
                    full_date_map[employee].setdefault(day, {})["edit"] = row
            for e in employees:
                e["imported_by_date"] = imported[e["user_id"]]
                e["data"] = data_map[e["user_id"]]
                e["data_by_date"] = full_date_map[e["user_id"]]
            return employees


@routes.post('/api/timesheet/matrix')
async def handle_timesheet_matrix(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_json"}, status=400)

    try:
        date_from, date_to = _date_range(body)
    except (ValueError, TypeError, OverflowError):
        return web.json_response({"error": "invalid_dates"}, status=400)

    employees = await _run(_sync_timesheet_matrix, user["user_id"], date_from, date_to,
                           body.get("period") in ("week", "month"), body.get("include_edits") is True)
    return web.json_response({"employees": employees})


def _sync_save_cell(user_id, target_uid, work_date, hours, status, restaurant_key=None, start_time=None, end_time=None, reason="", *, portal=False, expected_cell=None):
    hours = round(hours, 2)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(814726, 2)")
            cur.execute("SELECT * FROM users WHERE user_id = %s FOR UPDATE", (user_id,))
            actor_row = cur.fetchone()
            if not actor_row:
                return "forbidden"
            actor = dict(zip([d[0] for d in cur.description], actor_row))
            if not timesheet_allowed(actor):
                return "forbidden"
            if portal:
                if not _portal_timesheet_action(actor, "write") or not _portal_restaurant(cur, actor, restaurant_key):
                    return "forbidden"
                cur.execute("""SELECT u.restaurant_key FROM users u WHERE u.user_id=%s
                    AND NOT COALESCE(u.is_fired,FALSE) AND NOT COALESCE(u.is_admin,FALSE)
                    AND u.login IS NOT NULL AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                    FOR UPDATE OF u""", (target_uid,))
                target = cur.fetchone()
                if not target:
                    return "forbidden"
                home = target[0]
                cur.execute("""SELECT restaurant_key,updated_at::text FROM timesheet_records
                    WHERE user_id=%s AND work_date=%s FOR UPDATE""", (target_uid,work_date))
                current = cur.fetchone()
                if ((current[0] or home) if current else home) != restaurant_key:
                    return "forbidden"
                if (current[1] if current else None) != expected_cell:
                    return "cell_conflict"
            if not _is_hr_or_super(actor):
                cur.execute("""SELECT u.restaurant_key FROM users u WHERE u.user_id = %s
                    AND NOT COALESCE(u.is_fired,FALSE)
                    AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                    FOR UPDATE OF u""", (target_uid,))
                target = cur.fetchone()
                if not target:
                    return "forbidden"
                home = target[0]
                territory = ()
                if _is_tu(actor):
                    cur.execute("SELECT key FROM restaurants WHERE territory_manager_id = %s", (user_id,))
                    territory = tuple(row[0] for row in cur.fetchall())
                cur.execute("SELECT restaurant_key FROM timesheet_records WHERE user_id = %s AND work_date = %s FOR UPDATE", (target_uid, work_date))
                existing = cur.fetchone()
                if not _restaurant_in_scope(actor, home, territory) or not _restaurant_in_scope(actor, restaurant_key or home, territory):
                    return "forbidden"
                if existing and not _restaurant_in_scope(actor, existing[0] or home, territory):
                    return "forbidden"
            cur.execute("SELECT 1 FROM attendance_import_days WHERE user_id = %s AND work_date = %s LIMIT 1",
                        (target_uid, work_date))
            if cur.fetchone():
                return False
            cur.execute("SELECT set_config('wokker.timesheet_edit_actor', %s, true), "
                        "set_config('wokker.timesheet_edit_reason', %s, true)", (str(user_id), reason))
            if hours <= 0 and status == 'work':
                cur.execute("DELETE FROM timesheet_records WHERE user_id = %s AND work_date = %s", (target_uid, work_date))
            else:
                cur.execute(
                    """INSERT INTO timesheet_records (user_id, work_date, hours, status, restaurant_key, start_time, end_time, updated_at)
                       VALUES (%s, %s, %s, %s, %s, %s::time, %s::time, NOW())
                       ON CONFLICT (user_id, work_date) DO UPDATE SET
                           hours = EXCLUDED.hours, status = EXCLUDED.status,
                           restaurant_key = EXCLUDED.restaurant_key,
                           start_time = EXCLUDED.start_time, end_time = EXCLUDED.end_time, updated_at = NOW()""",
                    (target_uid, work_date, hours, status, restaurant_key, start_time or None, end_time or None)
                )
    return True


def _sync_cell_edit_history(user, employee, day, before):
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT h.id,h.actor_name,h.created_at::text,h.reason,h.before_cell,h.after_cell
            FROM timesheet_cell_edits h
            WHERE h.user_id=%s AND h.work_date=%s AND h.id<%s
              AND (%s OR (
                EXISTS (SELECT 1 FROM users target JOIN restaurants r ON r.key=target.restaurant_key
                    WHERE target.user_id=h.user_id AND r.territory_manager_id=%s
                    AND lower(btrim(COALESCE(target.position,''))) <> 'тайный гость')
                AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=h.user_id)
                AND (h.old_restaurant IS NULL OR h.old_restaurant IN (SELECT key FROM restaurants WHERE territory_manager_id=%s))
                AND (h.new_restaurant IS NULL OR h.new_restaurant IN (SELECT key FROM restaurants WHERE territory_manager_id=%s))
                AND COALESCE(h.new_restaurant,h.old_restaurant) IS NOT NULL))
            ORDER BY h.id DESC LIMIT 51
        """, (employee,day,before,_is_hr_or_super(user),user["user_id"],user["user_id"],user["user_id"]))
        rows = cur.fetchall()
        return {"entries": rows[:50], "next_before": rows[49]["id"] if len(rows)>50 else None}


@routes.get('/api/timesheet/cell-edits')
async def handle_timesheet_cell_edits(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    try:
        employee = _positive_id(request.query.get("user_id"))
        day = date.fromisoformat(request.query.get("date", ""))
        before = int(request.query.get("before", 2**63-1))
        if not employee or not 1 <= before < 2**63:
            raise ValueError
    except (ValueError, TypeError):
        return web.json_response({"error":"Некорректная ячейка табеля"}, status=400)
    if not await _run(_check_can_edit_user,user,employee):
        return denied(403)
    result = await _run(_sync_cell_edit_history,user,employee,day,before)
    return web.json_response(result,headers={"Cache-Control":"no-store"})


@routes.post('/api/timesheet/save_cell')
async def handle_timesheet_save_cell(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_json"}, status=400)

    target_uid = _positive_id(body.get("user_id"))
    status = body.get("status", "work")
    restaurant_key = body.get("restaurant_key")
    try:
        work_date = date.fromisoformat(body.get("work_date")).isoformat()
        hours = _finite_number(body.get("hours", 0))
        start_time = _shift_time(body.get("start_time"))
        end_time = _shift_time(body.get("end_time"))
    except (ValueError, TypeError):
        return web.json_response({"error": "invalid_data"}, status=400)
    if (not target_uid or not 0 <= hours <= 24
            or status not in ("work", "vacation", "sick", "absent")
            or (restaurant_key is not None and not isinstance(restaurant_key, str))):
        return web.json_response({"error": "invalid_data"}, status=400)
    reason = body.get("reason", "")
    if not isinstance(reason, str) or len(reason) > 1000 or ("reason" in body and not reason.strip()):
        return web.json_response({"error": "Укажите причину изменения"}, status=400)
    restaurant_key = restaurant_key or None
    allowed = await _run(_check_can_edit_user, user, target_uid)
    if not allowed:
        return web.json_response({"error": "forbidden_edit_other"}, status=403)

    if restaurant_key:
        territory_keys = await _run(_sync_get_tu_rests, user["user_id"]) if _is_tu(user) else ()
        if not _restaurant_in_scope(user, restaurant_key, territory_keys):
            return web.json_response({"error": "forbidden_restaurant"}, status=403)

    try:
        saved = await _run(_sync_save_cell, user["user_id"], target_uid, work_date, hours, status, restaurant_key, start_time, end_time, reason.strip())
    except CheckViolation as exc:
        if exc.diag.message_primary != "Timesheet is locked for approval":
            raise
        return web.json_response({"error": "Табель закрыт на согласование или утверждён"}, status=409)
    if saved == "forbidden":
        return web.json_response({"error": "forbidden_restaurant"}, status=403)
    if saved is False:
        return web.json_response({"error": "День закрыт импортированным отчётом"}, status=409)
    return web.json_response({"ok": True})


def _parse_date(val):
    if isinstance(val, (datetime, date)):
        return val.strftime("%Y-%m-%d")
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except Exception:
            pass
    return None


def _sync_import_attendance(user, rows, default_rest_key=None):
    success = 0
    errors = []

    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT user_id, login, personnel_number, restaurant_key
                FROM users
                WHERE personnel_number IS NOT NULL AND personnel_number != '' AND COALESCE(is_fired, FALSE) = FALSE
                  AND (%s OR lower(btrim(COALESCE(position, ''))) <> 'тайный гость')
            """, (_is_hr_or_super(user),))
            users_map = {str(u["personnel_number"]).strip(): u for u in cur.fetchall()}

            cur.execute("SELECT key, name, territory_manager_id FROM restaurants")
            restaurants = cur.fetchall()
            rest_map = {r["name"].strip().lower(): r["key"] for r in restaurants}
            known_keys = set(rest_map.values())
            territory_keys = {r["key"] for r in restaurants if r["territory_manager_id"] == user["user_id"]}
            is_shift_manager = "управляющий сменой" in (user.get("position") or "").lower()

            for row in rows:
                try:
                    date_str = row[0]
                    personnel_number = row[1]
                    raw_val = row[2]
                    rest_name = row[3] if len(row) > 3 else None

                    if not date_str or not personnel_number:
                        continue

                    target_user = users_map.get(personnel_number)
                    if not target_user:
                        errors.append(f"Сотрудник с таб. номером '{personnel_number}' не найден")
                        continue

                    if (target_user["user_id"] != user["user_id"] and not _is_hr_or_super(user)
                            and not ((_is_tu(user) or is_shift_manager)
                                     and _restaurant_in_scope(user, target_user["restaurant_key"], territory_keys))):
                        errors.append("Нет доступа к сотруднику в строке табеля")
                        continue

                    date_str = date.fromisoformat(date_str).isoformat()
                    status = "work"
                    start_time = end_time = None
                    if raw_val in ("В", "Б", "Н"):
                        status = {"В": "vacation", "Б": "sick", "Н": "absent"}[raw_val]
                        hours = 0 if status == "absent" else 8
                    elif "-" in raw_val:
                        start, end = raw_val.split("-")
                        start_time = _shift_time(start.strip())
                        end_time = _shift_time(end.strip())
                        start_seconds = start_time.hour * 3600 + start_time.minute * 60 + start_time.second
                        end_seconds = end_time.hour * 3600 + end_time.minute * 60 + end_time.second
                        hours = (end_seconds - start_seconds) % 86400 / 3600
                    elif ":" in raw_val:
                        if raw_val in ("24:00", "24:00:00"):
                            hours = 24
                        else:
                            parsed = _shift_time(raw_val)
                            hours = parsed.hour + parsed.minute / 60 + parsed.second / 3600
                    else:
                        hours = _finite_number(raw_val)
                    if not 0 <= hours <= 24:
                        raise ValueError("invalid hours")
                    hours = round(hours, 2)

                    r_key = None
                    if rest_name:
                        clean_rest_name = rest_name.strip().lower()
                        r_key = rest_map.get(clean_rest_name)
                        if not r_key:
                            for db_name, db_key in rest_map.items():
                                if clean_rest_name in db_name or db_name in clean_rest_name:
                                    r_key = db_key
                                    break
                    if not r_key:
                        r_key = default_rest_key or target_user["restaurant_key"]

                    if r_key and (r_key not in known_keys or not _restaurant_in_scope(user, r_key, territory_keys)):
                        errors.append("Недопустимый ресторан в строке табеля")
                        continue

                    if hours <= 0 and status == 'work':
                        cur.execute("DELETE FROM timesheet_records WHERE user_id = %s AND work_date = %s",
                                    (target_user["user_id"], date_str))
                    else:
                        cur.execute(
                            """INSERT INTO timesheet_records (user_id, work_date, hours, status, restaurant_key, start_time, end_time, updated_at)
                               VALUES (%s, %s, %s, %s, %s, %s::time, %s::time, NOW())
                               ON CONFLICT (user_id, work_date) DO UPDATE SET
                                   hours = EXCLUDED.hours, status = EXCLUDED.status,
                                   restaurant_key = EXCLUDED.restaurant_key,
                                   start_time = EXCLUDED.start_time, end_time = EXCLUDED.end_time, updated_at = NOW()""",
                            (target_user["user_id"], date_str, hours, status, r_key, start_time, end_time)
                        )
                    success += 1
                except (ValueError, TypeError, AttributeError):
                    errors.append("Недопустимые дата, часы или время в строке табеля")

    return success, errors[:10]


def _parse_excel_rows(file_data):
    wb = load_tabular_workbook(io.BytesIO(file_data), read_only=False)
    ws = wb.active
    rows = [list(row) for row in ws.iter_rows(values_only=True)]
    for merged in ws.merged_cells.ranges:
        if merged.min_col == merged.max_col and merged.min_row < merged.max_row:
            value = rows[merged.min_row - 1][merged.min_col - 1]
            for row_index in range(merged.min_row, merged.max_row):
                rows[row_index][merged.min_col - 1] = value

    header_idx = -1
    for i, row in enumerate(rows):
        if any(cell and "табельный номер" in str(cell).lower() for cell in row):
            header_idx = i
            break

    if header_idx == -1:
        raise Exception("Не найдена строка с заголовками (Табельный номер)")

    headers = rows[header_idx]
    pers_num_col = -1
    rest_col = -1
    date_cols = {}

    for col_idx, cell_val in enumerate(headers):
        if not cell_val:
            continue
        val_str = str(cell_val).strip().lower()

        if "табельный номер" in val_str:
            pers_num_col = col_idx
        elif "подразделение" in val_str or "ресторан" in val_str:
            rest_col = col_idx
        else:
            date_str = _parse_date(cell_val)
            if date_str:
                date_cols[col_idx] = date_str

    if pers_num_col == -1:
        raise Exception("Колонка 'Табельный номер' не найдена")

    parsed_data = []
    current_pers_num = None

    for row in rows[header_idx + 1:]:
        if not row:
            continue

        if len(row) > pers_num_col and row[pers_num_col]:
            current_pers_num = str(row[pers_num_col]).strip()

        if not current_pers_num:
            continue

        rest_name = ""
        if rest_col != -1 and rest_col < len(row) and row[rest_col]:
            rest_name = str(row[rest_col]).strip()

        has_data = False
        for col_idx in date_cols.keys():
            if col_idx < len(row) and row[col_idx] is not None:
                has_data = True
                break
        if not has_data:
            continue

        for col_idx, date_str in date_cols.items():
            if col_idx < len(row) and row[col_idx] is not None:
                cell_val = row[col_idx]

                if isinstance(cell_val, time):
                    raw_val = f"{cell_val.hour}:{cell_val.minute:02d}"
                elif isinstance(cell_val, (float, int)):
                    raw_val = str(cell_val)
                else:
                    raw_val = str(cell_val).strip()

                if not raw_val or raw_val.upper() == 'NONE':
                    continue
                parsed_data.append((date_str, current_pers_num, raw_val.upper(), rest_name))

    return parsed_data



def _normalize_attendance_number(value):
    number = str(value).strip()
    if number.isascii() and number.isdecimal():
        return number.lstrip("0") or "0"
    return number


def _attendance_restaurant_name(value):
    return " ".join(str(value).casefold().replace("ё", "е").split())


def _sync_matching_registry(user, change=None):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if change is not None:
                kind, source, target = change
                cur.execute("SELECT pg_advisory_xact_lock(814726, 3)")
                if target is not None:
                    if kind == "employees":
                        cur.execute("SELECT user_id FROM users WHERE user_id::text=%s AND COALESCE(is_fired,FALSE)=FALSE", (target,))
                        matches = cur.fetchall()
                    else:
                        cur.execute("SELECT key FROM restaurants WHERE key=%s", (target,))
                        matches = cur.fetchall()
                    if len(matches) != 1:
                        raise ValueError("Unknown or ambiguous target")
                cur.execute("SELECT target FROM attendance_matching WHERE kind=%s AND source=%s FOR UPDATE", (kind, source))
                row = cur.fetchone()
                previous = row["target"] if row else None
                if previous != target:
                    if target is None:
                        cur.execute("DELETE FROM attendance_matching WHERE kind=%s AND source=%s", (kind, source))
                    else:
                        cur.execute("INSERT INTO attendance_matching(kind,source,target,actor_id) VALUES (%s,%s,%s,%s) ON CONFLICT(kind,source) DO UPDATE SET target=EXCLUDED.target,actor_id=EXCLUDED.actor_id,updated_at=now()", (kind,source,target,user["user_id"]))
                    cur.execute("INSERT INTO attendance_matching_history(kind,source,previous_target,new_target,actor_id) VALUES (%s,%s,%s,%s,%s)", (kind,source,previous,target,user["user_id"]))
            cur.execute("SELECT kind,source,target,actor_id,updated_at::text FROM attendance_matching ORDER BY kind,source")
            entries = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT id,kind,source,previous_target,new_target,actor_id,created_at::text FROM attendance_matching_history ORDER BY id DESC LIMIT 100")
            history = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT user_id::text AS id, full_name, personnel_number FROM users WHERE COALESCE(is_fired,FALSE)=FALSE ORDER BY full_name,user_id")
            employees = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT key AS id,name,force_status FROM restaurants ORDER BY name,key")
            all_restaurants = [dict(r) for r in cur.fetchall()]
            restaurants = [{"id":r["id"],"name":r["name"]} for r in all_restaurants if r["force_status"] != "closed"]
            targets = {"employees": {r["id"]: r for r in employees},
                       "restaurants": {r["id"]: r for r in all_restaurants}}
            for entry in entries:
                entry["stale"] = entry["target"] not in targets[entry["kind"]]
            return {"entries": entries, "history": history, "employees": employees, "restaurants": restaurants}


@routes.get('/api/timesheet/matching')
@routes.post('/api/timesheet/matching')
@routes.delete('/api/timesheet/matching')
async def handle_attendance_matching(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    if not _is_hr_or_super(user):
        return denied(403)
    change = None
    if request.method != "GET":
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError()
            kind, source = data.get("kind"), data.get("source")
            target = data.get("target") if request.method == "POST" else None
            if kind not in ("employees", "restaurants") or not isinstance(source,str) or not 1 <= len(source.strip()) <= 200:
                raise ValueError()
            if request.method == "POST" and (not isinstance(target,str) or not 1 <= len(target.strip()) <= 200):
                raise ValueError()
            change = (kind,source.strip(),target.strip() if target is not None else None)
        except (ValueError, TypeError):
            return web.json_response({"error":"Некорректное соответствие"},status=400)
    try:
        result = await _run(_sync_matching_registry,user,change)
    except ValueError:
        return web.json_response({"error":"Выбранная запись недоступна. Обновите справочник и выберите действующего сотрудника или ресторан."},status=400)
    return web.json_response(result,headers={"Cache-Control":"no-store"})


def _merge_saved_attendance_mapping(rows, saved, manual):
    merged = {"employees": {}, "restaurants": {}}
    restaurant_variants = {}
    for entry in saved:
        merged[entry["kind"]][entry["source"]] = entry["target"]
        if entry["kind"] == "restaurants" and isinstance(entry["target"], tuple):
            normalized = _attendance_restaurant_name(entry["source"])
            target = entry["target"]
            restaurant_variants.setdefault(normalized, {})[target[1]] = target
    for kind, target_type in (("employees", "personnel_number"), ("restaurants", "restaurant_name")):
        for source, target in (manual or {}).get(kind, {}).items():
            merged[kind][source] = (target_type, target, source)

    def source(value):
        return value[2] if isinstance(value, tuple) else value

    def resolve(kind, value):
        key = source(value)
        target = merged[kind].get(str(key) if kind == "employees" else key)
        if target is None and kind == "restaurants":
            candidates = restaurant_variants.get(_attendance_restaurant_name(key), {})
            if len(candidates) == 1:
                selected = next(iter(candidates.values()))
                target = (selected[0], selected[1], key)
        if isinstance(value, tuple) and value[0].startswith("confirmed_"):
            return (*value, target)
        return target if target is not None else value

    return [(day, resolve("employees", number), raw, resolve("restaurants", name))
            for day, number, raw, name in rows]


def _load_saved_attendance_mapping():
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT kind,source,target FROM attendance_matching")
            return [dict(entry, target=("employee_id", entry["target"], entry["source"]) if entry["kind"] == "employees"
                         else ("restaurant_key", entry["target"], entry["source"])) for entry in cur.fetchall()]


def _apply_attendance_mapping(user, rows, mapping):
    if mapping is None:
        return rows
    if not _is_hr_or_super(user):
        raise PermissionError("Manual matching requires HR or super administrator")
    if not isinstance(mapping, dict) or set(mapping) - {"employees", "restaurants"}:
        raise ValueError("Invalid mapping")
    employees = mapping.get("employees", {})
    restaurants = mapping.get("restaurants", {})
    for entries in (employees, restaurants):
        if not isinstance(entries, dict) or len(entries) > 500 or any(
            not isinstance(k, str) or not isinstance(v, str) or not k.strip() or not v.strip()
            or len(k) > 200 or len(v) > 200 for k, v in entries.items()
        ):
            raise ValueError("Invalid mapping entries")
    source_numbers = {str(number) for _, number, _, _ in rows}
    source_names = {name for _, _, _, name in rows}
    if set(employees) - source_numbers or set(restaurants) - source_names:
        raise ValueError("Mapping source not present in report")
    return [(day, employees.get(str(number), number), raw, restaurants.get(name, name))
            for day, number, raw, name in rows]


def _sync_preview_attendance(user, rows, default_rest_key=None, pending=None):
    """Validate scope and calculate minutes without changing payroll records."""
    from utils.attendance_minutes import shift_interval, worked_minutes
    groups = {}
    statuses = {}
    errors = []
    matching_errors = set()
    cell_errors = []
    unresolved_employees = set()
    unresolved_restaurants = set()
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT user_id, personnel_number, restaurant_key FROM users WHERE COALESCE(is_fired, FALSE) = FALSE")
            users = {}
            users_by_id = {}
            for employee in cur.fetchall():
                users_by_id[str(employee["user_id"])] = employee
                if employee["personnel_number"] is not None:
                    users.setdefault(_normalize_attendance_number(employee["personnel_number"]), []).append(employee)
            cur.execute("SELECT key, name, territory_manager_id FROM restaurants")
            restaurants = cur.fetchall()
    territory = {r["key"] for r in restaurants if r["territory_manager_id"] == user["user_id"]}
    known = {r["key"] for r in restaurants}
    for day, number, raw, name in rows:
        original_row = (day, number, raw, name)
        original_number = number[2] if isinstance(number, tuple) else number
        original_name = name[2] if isinstance(name, tuple) else name
        if isinstance(number, tuple) and number[0] != "personnel_number":
            selected = users_by_id.get(number[1])
            if selected is None and len(number) == 4 and number[3]:
                selected = users_by_id.get(number[3][1])
            candidates = [selected] if selected else []
        else:
            target_number = number[1] if isinstance(number, tuple) else number
            candidates = users.get(_normalize_attendance_number(target_number), [])
        employee = candidates[0] if len(candidates) == 1 else None
        if isinstance(name, tuple) and name[0] != "restaurant_name":
            target_key = name[1]
            if target_key not in known and len(name) == 4 and name[3]:
                target_key = name[3][1]
            matches = [target_key]
        elif name:
            target_name = name[1] if isinstance(name, tuple) else name
            matches = [r["key"] for r in restaurants if _attendance_restaurant_name(r["name"]) == _attendance_restaurant_name(target_name)]
        else:
            matches = []
        key = matches[0] if len(matches) == 1 else (default_rest_key or (employee or {}).get("restaurant_key")) if not name else None
        restaurant_unresolved = bool(name or employee) and (key not in known or not _restaurant_in_scope(user, key, territory))
        if not employee:
            unresolved_employees.add(str(original_number))
            reason = "не найден" if not candidates else "неоднозначен"
            matching_errors.add(f"Табельный номер {original_number}: {reason} ({original_name or '-'})")
        if restaurant_unresolved:
            if original_name:
                unresolved_restaurants.add(original_name)
            matching_errors.add(f"Неизвестный или недоступный ресторан: {original_name or '-'}")
        if not employee or restaurant_unresolved:
            if pending is not None:
                if employee and isinstance(number, tuple):
                    number = ("confirmed_employee", str(employee["user_id"]), original_number)
                elif isinstance(number, tuple) and number[0] == "confirmed_employee":
                    number = original_number
                if name and not restaurant_unresolved and isinstance(name, tuple):
                    name = ("confirmed_restaurant", key, original_name)
                elif isinstance(name, tuple) and name[0] == "confirmed_restaurant":
                    name = original_name
                pending.append((day, number, raw, name))
            continue
        number = employee["user_id"]
        if not _is_hr_or_super(user) and employee["user_id"] != user["user_id"]:
            if not (_is_tu(user) or "управляющий сменой" in (user.get("position") or "").lower()) or not _restaurant_in_scope(user, employee["restaurant_key"], territory):
                errors.append("Нет доступа к сотруднику")
                continue
        if raw in ("В", "Б", "Н"):
            statuses.setdefault((number, day, key), set()).add(raw)
            continue
        try:
            shift_interval(raw)
        except ValueError:
            cell_errors.append(f"{day}, табельный номер {original_number}: некорректный интервал смены")
            if pending is not None:
                pending.append(tuple(value[:3] if isinstance(value, tuple) else value for value in original_row))
            continue
        groups.setdefault((number, day, key), []).append(raw)
    records = [{"user_id": number, "personnel_number": _normalize_attendance_number(users_by_id[str(number)]["personnel_number"] or ""), "date": day, "restaurant_key": key,
                "minutes": worked_minutes(values), "shifts": values}
               for (number, day, key), values in sorted(groups.items())]
    work_days = {(number, day) for number, day, key in groups}
    status_days = {}
    for (number, day, key), values in statuses.items():
        status_days.setdefault((number, day), []).append((key, values))
        if len(values) != 1 or (number, day) in work_days:
            errors.append("Конфликт статуса отсутствия и смены")
        else:
            status = {"В": "vacation", "Б": "sick", "Н": "absent"}[next(iter(values))]
            records.append({"user_id": number, "personnel_number": _normalize_attendance_number(users_by_id[str(number)]["personnel_number"] or ""), "date": day, "restaurant_key": key,
                            "minutes": 0, "shifts": [], "status": status})
    for entries in status_days.values():
        if len(entries) > 1:
            errors.append("Статус отсутствия указан в нескольких ресторанах")
    by_employee = {}
    for (number, day, key), values in groups.items():
        offset = date.fromisoformat(day).toordinal() * 1440
        for value in values:
            start, end = shift_interval(value)
            by_employee.setdefault(number, []).append((offset + start, offset + end, day, key))
    for intervals in by_employee.values():
        intervals.sort()
        for i, (start, end, day, key) in enumerate(intervals):
            for left, right, other_day, other_key in intervals[i+1:]:
                if left >= end:
                    break
                if start < right and (other_key != key or other_day != day):
                    errors.append("Пересечение смен в разных ресторанах или рабочих датах")
                    break
    blocking_errors = len(errors)
    errors.extend(cell_errors)
    errors.extend(sorted(matching_errors))
    is_privileged = _is_hr_or_super(user)
    matching = {"employees": sorted(unresolved_employees), "restaurants": sorted(unresolved_restaurants)} if is_privileged else None
    partial_allowed = is_privileged and not blocking_errors and bool(matching_errors or cell_errors)
    return {"matching": matching, "ok": not errors, "partial_allowed": partial_allowed, "preview": True, "records": records,
            "total_minutes": sum(r["minutes"] for r in records) if not errors or partial_allowed else None,
            "error_count": len(errors), "errors": errors[:50]}


def _sync_attendance_history(user):
    """Return only restaurant-level summaries within the current user's scope."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT key, territory_manager_id FROM restaurants")
            restaurants = cur.fetchall()
            territory = {r["key"] for r in restaurants if r["territory_manager_id"] == user["user_id"]}
            allowed = [r["key"] for r in restaurants if _restaurant_in_scope(user, r["key"], territory)]
            cur.execute("""SELECT i.id, i.created_at::text AS created_at,
                d.restaurant_key, MIN(d.work_date)::text AS date_from,
                MAX(d.work_date)::text AS date_to, COUNT(*) AS record_count,
                SUM(d.worked_minutes) AS total_minutes
                FROM attendance_imports i JOIN attendance_import_days d ON d.import_id = i.id
                WHERE d.restaurant_key = ANY(%s)
                GROUP BY i.id, i.created_at, d.restaurant_key
                ORDER BY i.id DESC, d.restaurant_key LIMIT 200""", (allowed,))
            return [dict(row) for row in cur.fetchall()]


@routes.get('/api/timesheet/import_attendance/history')
async def handle_attendance_history(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)
    if not (_is_hr_or_super(user) or operations_delegate(user) or _is_tu(user)):
        return web.json_response({"error": "Нет права на просмотр истории"}, status=403)
    records = await _run(_sync_attendance_history, user)
    return web.json_response({"records": records}, headers={"Cache-Control": "no-store"})


def _sync_delete_attendance(user, import_id, restaurant_key):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(814726, 2)")
            cur.execute("SELECT key, territory_manager_id FROM restaurants WHERE key = %s FOR SHARE", (restaurant_key,))
            restaurant = cur.fetchone()
            territory = {restaurant_key} if restaurant and restaurant["territory_manager_id"] == user["user_id"] else set()
            if not restaurant or not _restaurant_in_scope(user, restaurant_key, territory):
                return None
            cur.execute("DELETE FROM attendance_import_days WHERE import_id = %s AND restaurant_key = %s", (import_id, restaurant_key))
            deleted = cur.rowcount
            cur.execute("DELETE FROM attendance_imports i WHERE id = %s AND NOT EXISTS (SELECT 1 FROM attendance_import_days d WHERE d.import_id = i.id)", (import_id,))
            return deleted


@routes.post('/api/timesheet/import_attendance/delete')
async def handle_delete_attendance(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)
    if not (_is_hr_or_super(user) or operations_delegate(user) or _is_tu(user)):
        return web.json_response({"error": "Нет права на удаление"}, status=403)
    try:
        body = await request.json()
        import_id = body["import_id"]
        restaurant_key = body["restaurant_key"]
        if type(import_id) is not int or not 0 < import_id < 2**63 or not isinstance(restaurant_key, str) or not restaurant_key or len(restaurant_key) > 256:
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return web.json_response({"error": "Некорректные параметры отчёта"}, status=400)
    try:
        deleted = await _run(_sync_delete_attendance, user, import_id, restaurant_key)
    except CheckViolation as exc:
        if exc.diag.message_primary != "Timesheet is locked for approval":
            raise
        return web.json_response({"error": "Табель закрыт на согласование или утверждён"}, status=409)
    if deleted is None:
        return web.json_response({"error": "Нет доступа к ресторану"}, status=403)
    if not deleted:
        return web.json_response({"error": "Отчёт не найден"}, status=404)
    logging.getLogger(__name__).info("attendance_import_deleted actor=%s import_id=%s restaurant=%r deleted_count=%s",
                                    user["user_id"], import_id, restaurant_key, deleted)
    return web.json_response({"ok": True, "deleted_count": deleted}, headers={"Cache-Control": "no-store"})


def _attendance_saved_conflict(cur, records, employee_ids, partial=False):
    """Check surviving staged records before replacing restaurant/date pairs."""
    from utils.attendance_minutes import shift_interval
    replacements = {(r["restaurant_key"], r["date"]) for r in records} if not partial else set()
    for record in records:
        day = date.fromisoformat(record["date"])
        cur.execute("""SELECT d.restaurant_key, d.work_date::text AS work_date,
            d.status, i.start_minute, i.end_minute
            FROM attendance_import_days d
            LEFT JOIN attendance_import_intervals i ON i.day_id = d.id
            WHERE d.user_id = %s AND d.work_date BETWEEN %s::date - 1 AND %s::date + 1""",
                    (record["user_id"], day, day))
        offset = day.toordinal() * 1440
        incoming = [(offset + a, offset + b) for a, b in
                    (shift_interval(v) for v in record["shifts"])]
        for saved in cur.fetchall():
            if (saved["restaurant_key"], saved["work_date"]) in replacements:
                continue
            if saved["work_date"] == record["date"] and (
                saved["status"] != "work" or record.get("status", "work") != "work"
            ):
                return True
            if saved["start_minute"] is None:
                continue
            base = date.fromisoformat(saved["work_date"]).toordinal() * 1440
            left, right = base + saved["start_minute"], base + saved["end_minute"]
            if any(start < right and left < end for start, end in incoming):
                return True
    return False


def _attendance_manual_conflict(cursor, records):
    """Imports must not hide an explicitly edited employee-day."""
    if not records:
        return None
    cursor.execute("SELECT to_regclass('timesheet_cell_edits') AS edit_log")
    if not cursor.fetchone()["edit_log"]:
        return None
    cursor.execute("""
        SELECT h.user_id,h.work_date::text,u.full_name,incoming.restaurant_key,r.name AS restaurant_name
        FROM jsonb_to_recordset(%s::jsonb) AS incoming(user_id BIGINT,date DATE,restaurant_key TEXT)
        JOIN timesheet_cell_edits h ON h.user_id=incoming.user_id AND h.work_date=incoming.date
        LEFT JOIN users u ON u.user_id=h.user_id
        LEFT JOIN restaurants r ON r.key=incoming.restaurant_key
        ORDER BY h.work_date,h.id LIMIT 1
    """, (json.dumps(records),))
    return cursor.fetchone()


def _sync_stage_attendance(user, rows, default_rest_key=None, partial=False, source_file=None, retry_id=None, expected_pending=None):
    """Store a validated batch for review, without affecting legacy payroll."""
    from utils.attendance_minutes import shift_interval
    pending = []
    result = _sync_preview_attendance(user, rows, default_rest_key, pending) if partial else _sync_preview_attendance(user, rows, default_rest_key)
    allow_pending = partial and result["partial_allowed"]
    if not result["ok"] and not allow_pending:
        return {"ok": False, "errors": result["errors"]}
    records = result["records"]
    if not records and (not allow_pending or retry_id is not None):
        return {"ok": False, "errors": result["errors"] or ["Нет записей для загрузки"]}
    if partial and (not _is_hr_or_super(user) or (retry_id is None and not source_file)):
        raise ValueError("Partial import requires authorized source file")
    report_id = retry_id
    diagnostics = {key: result[key] for key in ("errors", "matching", "error_count")} if partial else None
    if partial:
        diagnostics["pending_rows"] = pending
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(814726, 2)")
            if retry_id is not None:
                cur.execute("""SELECT diagnostics->'pending_rows' AS pending_rows
                    FROM attendance_partial_reports WHERE id=%s AND resolved_at IS NULL FOR UPDATE""", (retry_id,))
                archive = cur.fetchone()
                if not archive or (expected_pending is not None and archive["pending_rows"] != expected_pending):
                    return {"ok": False, "errors": ["Отчёт изменён или уже обработан. Повторите проверку."]}
            elif source_file:
                cur.execute("""SELECT id FROM attendance_partial_reports
                    WHERE sha256(source_file)=sha256(%s::bytea)
                    AND COALESCE(default_restaurant_key, '')=COALESCE(%s, '')
                    ORDER BY id LIMIT 1""", (bytes(source_file), default_rest_key))
                existing_report = cur.fetchone()
                if existing_report:
                    message = "Файл уже сохранён. Проверьте архив отчётов." if _is_hr_or_super(user) else "Файл уже сохранён"
                    return {"ok": False, "errors": [message]}
            employee_ids = {}
            cur.execute("SELECT key, territory_manager_id FROM restaurants FOR SHARE")
            restaurants = cur.fetchall()
            territory = {r["key"] for r in restaurants if r["territory_manager_id"] == user["user_id"]}
            known = {r["key"] for r in restaurants}
            for uid in sorted({r["user_id"] for r in records}):
                cur.execute("SELECT user_id,restaurant_key FROM users WHERE user_id=%s AND COALESCE(is_fired,FALSE)=FALSE FOR SHARE", (uid,))
                employee = cur.fetchone()
                if not employee or (not _is_hr_or_super(user) and not _restaurant_in_scope(user, employee["restaurant_key"], territory)):
                    raise ValueError("Employee changed during import")
            if any(r["restaurant_key"] not in known or not _restaurant_in_scope(user,r["restaurant_key"],territory) for r in records):
                raise ValueError("Restaurant changed during import")
            edited = _attendance_manual_conflict(cur, records)
            if edited:
                return {"ok":False,"errors":[
                    f"Сохранение остановлено: {edited['work_date']}, "
                    f"сотрудник {edited['full_name'] or '№'+str(edited['user_id'])}, "
                    f"ресторан {edited['restaurant_name'] or edited['restaurant_key']} — "
                    "день исправлен вручную. Исключите этот день из загрузки или передайте его на сверку HR."
                ]}
            if partial:
                new_records = []
                for record in records:
                    cur.execute("""SELECT d.status, d.worked_minutes, i.start_minute, i.end_minute
                        FROM attendance_import_days d LEFT JOIN attendance_import_intervals i ON i.day_id=d.id
                        WHERE d.user_id=%s AND d.restaurant_key=%s AND d.work_date=%s""",
                        (record["user_id"], record["restaurant_key"], record["date"]))
                    existing = cur.fetchall()
                    if not existing:
                        new_records.append(record)
                        continue
                    expected = {shift_interval(value) for value in record["shifts"]}
                    actual = {(row["start_minute"], row["end_minute"]) for row in existing if row["start_minute"] is not None}
                    if expected != actual or any(row["status"] != record.get("status", "work") or row["worked_minutes"] != record["minutes"] for row in existing):
                        return {"ok": False, "errors": ["Исправленный отчёт отличается от сохранённого рабочего дня. Требуется ручная сверка; отчёт не закрыт."]}
                records = new_records
            if _attendance_saved_conflict(cur, records, employee_ids, partial):
                return {"ok": False, "errors": ["Конфликт с ранее загруженным отчётом: пересечение смен или статусов отсутствия. Проверьте данные."]}
            if not partial:
                for key, day in sorted({(r["restaurant_key"], r["date"]) for r in records}):
                    cur.execute("DELETE FROM attendance_import_days WHERE restaurant_key = %s AND work_date = %s", (key, day))
            import_id = None
            if records:
                cur.execute("DELETE FROM attendance_imports i WHERE NOT EXISTS (SELECT 1 FROM attendance_import_days d WHERE d.import_id = i.id)")
                cur.execute("INSERT INTO attendance_imports (uploaded_by, date_from, date_to) VALUES (%s, %s, %s) RETURNING id",
                            (user["user_id"], min(r["date"] for r in records), max(r["date"] for r in records)))
                import_id = cur.fetchone()["id"]
                for record in records:
                    cur.execute("""INSERT INTO attendance_import_days
                        (import_id, user_id, work_date, restaurant_key, status, worked_minutes)
                        VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
                        (import_id, record["user_id"], record["date"], record["restaurant_key"],
                         record.get("status", "work"), record["minutes"]))
                    day_id = cur.fetchone()["id"]
                    for start, end in sorted({shift_interval(v) for v in record["shifts"]}):
                        cur.execute("INSERT INTO attendance_import_intervals (day_id, start_minute, end_minute) VALUES (%s, %s, %s)",
                                    (day_id, start, end))
            if retry_id is not None:
                cur.execute("""UPDATE attendance_partial_reports SET diagnostics=%s::jsonb,
                    resolved_at=CASE WHEN %s THEN NULL ELSE now() END WHERE id=%s""",
                    (json.dumps(diagnostics), bool(pending), retry_id))
            elif allow_pending:
                cur.execute("""INSERT INTO attendance_partial_reports
                    (uploaded_by, source_file, diagnostics, default_restaurant_key)
                    VALUES (%s,%s,%s::jsonb,%s) RETURNING id""",
                    (user["user_id"], bytes(source_file), json.dumps(diagnostics), default_rest_key))
                report_id = cur.fetchone()["id"]
    return {"ok": True, "report_id": report_id, "import_id": import_id, "success_count": len(records), "staged": True,
            "partial": bool(partial and not result["ok"]), "errors": result["errors"], "error_count": result["error_count"]}


def _sync_partial_report_list():
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""SELECT id, uploaded_by, created_at::text AS created_at,
                diagnostics - 'pending_rows' AS diagnostics, resolved_at::text AS resolved_at
                FROM attendance_partial_reports ORDER BY id DESC LIMIT 200""")
            return [dict(row) for row in cur.fetchall()]


def _sync_partial_report_pending(report_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT diagnostics, default_restaurant_key FROM attendance_partial_reports WHERE id=%s AND resolved_at IS NULL", (report_id,))
            row = cur.fetchone()
    if not row or not row["diagnostics"].get("pending_rows"):
        raise ValueError("No recoverable pending rows")
    pending = []
    for day, number, raw, name in row["diagnostics"]["pending_rows"]:
        pending.append((day, tuple(number) if isinstance(number, list) else number,
                        raw, tuple(name) if isinstance(name, list) else name))
    return pending, row["default_restaurant_key"]


def _sync_partial_report_file(report_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT source_file FROM attendance_partial_reports WHERE id=%s", (report_id,))
            row = cur.fetchone()
            return bytes(row["source_file"]) if row else None


@routes.get('/api/timesheet/import_attendance/partial_reports')
async def handle_partial_reports(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)
    if not _is_hr_or_super(user):
        return denied(403)
    return web.json_response({"records": await _run(_sync_partial_report_list)}, headers={"Cache-Control": "no-store"})


@routes.post('/api/timesheet/import_attendance/partial_reports/{report_id}/preview')
async def handle_partial_report_preview(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)
    if not _is_hr_or_super(user):
        return denied(403)
    try:
        report_id = int(request.match_info["report_id"])
        if not 0 < report_id < 2**63:
            raise ValueError()
    except ValueError:
        return web.json_response({"error": "Некорректный номер отчёта"}, status=400)
    try:
        rows, default_rest = await _run(_sync_partial_report_pending, report_id)
        saved = await _run(_load_saved_attendance_mapping)
        rows = _merge_saved_attendance_mapping(rows, saved, None)
        result = await _run(_sync_preview_attendance, user, rows, default_rest)
    except ValueError:
        return web.json_response({"error": "Не удалось проверить отчёт"}, status=400)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


@routes.post('/api/timesheet/import_attendance/partial_reports/{report_id}/stage')
async def handle_partial_report_stage(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)
    if not _is_hr_or_super(user):
        return denied(403)
    try:
        report_id = int(request.match_info["report_id"])
        if not 0 < report_id < 2**63:
            raise ValueError()
    except ValueError:
        return web.json_response({"error": "Некорректный номер отчёта"}, status=400)
    try:
        rows, default_rest = await _run(_sync_partial_report_pending, report_id)
        expected_pending = json.loads(json.dumps(rows))
        saved = await _run(_load_saved_attendance_mapping)
        rows = _merge_saved_attendance_mapping(rows, saved, None)
        result = await _run(_sync_stage_attendance, user, rows, default_rest, True,
                            None, report_id, expected_pending)
    except CheckViolation as exc:
        if exc.diag.message_primary != "Timesheet is locked for approval":
            raise
        return web.json_response({"error": "Табель закрыт на согласование или утверждён"}, status=409)
    except ValueError:
        return web.json_response({"error": "Не удалось обработать отчёт"}, status=400)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


@routes.get('/api/timesheet/import_attendance/partial_reports/{report_id}/file')
async def handle_partial_report_file(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)
    if not _is_hr_or_super(user):
        return denied(403)
    try:
        report_id = int(request.match_info["report_id"])
        if not 0 < report_id < 2**63:
            raise ValueError()
    except ValueError:
        return web.json_response({"error": "Некорректный номер отчёта"}, status=400)
    source = await _run(_sync_partial_report_file, report_id)
    if source is None:
        return web.json_response({"error": "Отчёт не найден"}, status=404)
    return web.Response(body=source, content_type="application/octet-stream",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "Content-Disposition": f'attachment; filename="attendance-{report_id}.xlsx"'})


@routes.post('/api/timesheet/import_attendance/stage')
@routes.post('/api/timesheet/import_attendance/preview')
@routes.post('/api/timesheet/import_attendance')
async def handle_import_attendance(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)

    if not (_is_hr_or_super(user) or _is_tu(user)):
        return web.json_response({"error": "Нет права на загрузку"}, status=403)
    if request.path == "/api/timesheet/import_attendance":
        return web.json_response({"error": "Используйте предварительную проверку и сохранение отчёта"}, status=410)

    if request.content_type != "multipart/form-data":
        return web.json_response({"error": "Загрузите Excel через форму выбора файла"}, status=400)

    try:
        reader = await request.multipart()
        file_data = None
        default_rest = request.query.get("restaurant_key")
        mapping = None
        mapping_seen = False

        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == 'file':
                if file_data is not None:
                    return web.json_response({"error": "Допускается один файл"}, status=400)
                file_data = bytearray()
                while chunk := await part.read_chunk():
                    file_data.extend(chunk)
                    if request.client_max_size and len(file_data) > request.client_max_size:
                        return web.json_response({"error": "Файл слишком большой"}, status=413)
            elif part.name == "mapping":
                if not _is_hr_or_super(user):
                    return denied(403)
                if mapping_seen:
                    return web.json_response({"error": "Допускается один набор соответствий"}, status=400)
                mapping_seen = True
                try:
                    raw_mapping = bytearray()
                    while chunk := await part.read_chunk():
                        raw_mapping.extend(chunk)
                        if len(raw_mapping) > 100000:
                            break
                    if len(raw_mapping) > 100000:
                        return web.json_response({"error": "Слишком много соответствий"}, status=400)
                    mapping = json.loads(raw_mapping)
                    if not isinstance(mapping, dict):
                        raise ValueError("Invalid mapping")
                except (ValueError, UnicodeError):
                    return web.json_response({"error": "Некорректные соответствия"}, status=400)
    except (ValueError, AssertionError):
        return web.json_response({"error": "Не удалось прочитать форму загрузки Excel"}, status=400)

    if not file_data:
        return web.json_response({"error": "Файл не загружен"}, status=400)

    try:
        rows = await _run(_parse_excel_rows, file_data)
    except Exception:
        return web.json_response({"error": "Не удалось прочитать Excel"}, status=400)

    try:
        _apply_attendance_mapping(user, rows, mapping)
        saved = await _run(_load_saved_attendance_mapping)
        rows = _merge_saved_attendance_mapping(rows, saved, mapping)
    except PermissionError:
        return denied(403)
    except ValueError:
        return web.json_response({"error": "Некорректные соответствия"}, status=400)

    if request.path.endswith("/preview"):
        result = await _run(_sync_preview_attendance, user, rows, default_rest)
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    if request.path.endswith("/stage"):
        if not (_is_hr_or_super(user) or _is_tu(user)):
            return web.json_response({"error": "Нет права на загрузку"}, status=403)
        try:
            if request.query.get("partial") == "1":
                if not _is_hr_or_super(user):
                    return denied(403)
                result = await _run(_sync_stage_attendance, user, rows, default_rest, True, file_data)
            else:
                result = await _run(_sync_stage_attendance, user, rows, default_rest, False, file_data)
        except CheckViolation as exc:
            if exc.diag.message_primary != "Timesheet is locked for approval":
                raise
            return web.json_response({"error": "Табель закрыт на согласование или утверждён"}, status=409)
        except ValueError:
            return web.json_response({"error": "Данные сотрудников изменились. Повторите проверку."}, status=409)
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    success, errors = await _run(_sync_import_attendance, user, rows, default_rest)
    return web.json_response({"ok": True, "success_count": success, "errors": errors})


# ИСПРАВЛЕНО: добавлен флаг only_me и LEFT JOIN для корректной работы сотрудников без часов
# Imported employee-days supersede legacy records, including absence days.
_EFFECTIVE_ATTENDANCE_SQL = """
    WITH rounding AS (
        SELECT step_minutes AS step FROM timesheet_rounding_settings WHERE singleton = TRUE
    ), daily AS (
        SELECT d.user_id, d.work_date, d.restaurant_key,
               CASE WHEN d.status = 'work' THEN d.worked_minutes ELSE 0 END AS minutes
        FROM attendance_import_days d
    ), totals AS (
        SELECT *, SUM(minutes) OVER (PARTITION BY user_id, work_date) AS total
        FROM daily
    ), allocation AS (
        SELECT *, COALESCE(FLOOR(minutes::numeric * (ROUND(total::numeric / (SELECT step FROM rounding)) * (SELECT step FROM rounding)) / NULLIF(total, 0)), 0) AS base,
               COALESCE(MOD(minutes::numeric * (ROUND(total::numeric / (SELECT step FROM rounding)) * (SELECT step FROM rounding)), NULLIF(total, 0)), 0) AS remainder
        FROM totals
    ), ranked AS (
        SELECT *, ROW_NUMBER() OVER (PARTITION BY user_id, work_date ORDER BY remainder DESC, restaurant_key COLLATE "C") AS rank,
               SUM(base) OVER (PARTITION BY user_id, work_date) AS allocated
        FROM allocation
    )
    SELECT t.user_id, t.work_date, t.restaurant_key,
           ROUND(ROUND(t.hours::numeric * 60) / (SELECT step FROM rounding)) * (SELECT step FROM rounding) / 60 AS hours
    FROM timesheet_records t
    WHERE NOT EXISTS (
        SELECT 1 FROM attendance_import_days d
        WHERE d.user_id = t.user_id AND d.work_date = t.work_date
    )
    UNION ALL
    SELECT user_id, work_date, restaurant_key,
           (base + CASE WHEN rank <= ROUND(total::numeric / (SELECT step FROM rounding)) * (SELECT step FROM rounding) - allocated THEN 1 ELSE 0 END) / 60 AS hours
    FROM ranked
"""


def _sync_approved_reports(user_id, date_from, date_to, only_me=False, identity=False):
    """Return approved monthly totals or immutable daily detail, never draft calculations."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE user_id=%s", (user_id,))
            user = cur.fetchone()
            if not user or user.get("is_fired"):
                return []
            sql = """SELECT s.full_name,s.position,s.restaurant_name,
                       SUM(CASE WHEN period.full_month THEN s.worked_minutes ELSE detail.minutes END)::numeric/60 AS total_hours,
                       s.rate,s.payment_type,SUM(CASE WHEN period.full_month THEN s.total_salary ELSE detail.salary END) AS total_salary
                FROM timesheet_accrual_snapshots s
                JOIN timesheet_approvals a ON a.restaurant_key=s.restaurant_key
                    AND a.month_start=s.month_start AND a.revision=s.revision
                CROSS JOIN (SELECT %s::date AS start_date,%s::date AS end_date) bounds
                CROSS JOIN LATERAL (SELECT s.month_start>=bounds.start_date
                    AND s.month_start+INTERVAL '1 month'-INTERVAL '1 day'<=bounds.end_date AS full_month) period
                LEFT JOIN LATERAL (
                    SELECT SUM(d.worked_minutes) AS minutes,SUM(d.total_salary) AS salary
                    FROM timesheet_accrual_snapshot_days d
                    WHERE d.restaurant_key=s.restaurant_key AND d.month_start=s.month_start
                        AND d.revision=s.revision AND d.user_id=s.user_id
                        AND d.work_date BETWEEN bounds.start_date AND bounds.end_date
                ) detail ON NOT period.full_month
                WHERE a.status='approved' AND s.month_start<=bounds.end_date
                    AND s.month_start+INTERVAL '1 month'>bounds.start_date
                    AND (period.full_month OR detail.minutes IS NOT NULL)"""
            params = [date_from,date_to]
            if only_me:
                sql += " AND s.user_id=%s"
                params.append(user_id)
            elif _is_tu(user):
                sql += " AND s.restaurant_key IN (SELECT key FROM restaurants WHERE territory_manager_id=%s)"
                params.append(user_id)
                sql += """ AND NOT EXISTS (SELECT 1 FROM users target WHERE target.user_id=s.user_id
                    AND lower(btrim(COALESCE(target.position,'')))='тайный гость')
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=s.user_id)"""
            elif not _is_hr_or_super(user):
                return []
            if identity:
                sql=sql.replace("SELECT s.full_name,s.position,s.restaurant_name,", "SELECT s.user_id,s.restaurant_key,s.full_name,s.position,s.restaurant_name,",1)
            sql += """ GROUP BY s.user_id,s.restaurant_key,s.full_name,s.position,s.restaurant_name,s.rate,s.payment_type
                       ORDER BY s.restaurant_name,s.full_name"""
            cur.execute(sql,params)
            return [dict(row) for row in cur.fetchall()]


def _report_hours_rows(employees, allowed, matches):
    from decimal import Decimal
    rows=[]
    for employee in employees:
        if not matches(employee):
            continue
        totals={}
        home=employee.get("main_restaurant_key")
        imported=employee.get("imported_by_date",{})
        manual=employee.get("data_by_date",{})
        for day in set(imported)|set(manual):
            cells=imported.get(day) or {}
            if not cells and day in manual:
                cell=manual[day]
                cells={cell.get("rk") or home:cell}
            for location,cell in cells.items():
                if location in allowed and cell.get("s")=="work":
                    totals[location]=totals.get(location,0)+cell.get("minutes",round(cell.get("h",0)*60))
        for location,minutes in sorted(totals.items()):
            rows.append([employee["full_name"],allowed[location],Decimal(minutes)/60])
    return rows


def _sync_report_center(user,kind,start,end,restaurant,territory,search,company):
    from decimal import Decimal
    visible=_sync_timesheet_restaurants(user)
    allowed={r["key"]:r["name"] for r in visible
             if (not restaurant or r["key"]==restaurant) and (not territory or r.get("territory_key")==territory)}
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT u.user_id,u.personnel_number,
            (lower(btrim(COALESCE(u.position,'')))='тайный гость' OR
             EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)) AS private
            FROM users u""")
        directory={row["user_id"]:row for row in cur.fetchall()}
    def matches(row):
        uid=row["user_id"]
        employee=directory.get(uid,{})
        if not _is_hr_or_super(user) and (not employee or employee.get("private")):
            return False
        return not search or search.casefold() in " ".join(
            str(value or "") for value in (row.get("full_name"),employee.get("personnel_number"),uid)).casefold()
    notice=""
    if kind=="hours":
        employees=_sync_timesheet_matrix(user["user_id"],start,end,True)
        rows=_report_hours_rows(employees,allowed,matches)
        headers=["Сотрудник","Ресторан","Часы"]
        numeric=[2]
        title="Отработанное время"
    elif kind=="accruals":
        entries=_sync_approved_reports(user["user_id"],start,end,False,True)
        rows=[[r["full_name"],r["restaurant_name"],r["total_hours"],r["rate"],r["total_salary"]]
              for r in entries if r["restaurant_key"] in allowed and matches(r)]
        headers=["Сотрудник","Ресторан","Часы HR","Ставка","Начислено"]
        numeric=[2,3,4]
        title="Утверждённые начисления"
        missing=_sync_legacy_partial_months(user["user_id"],start,end)
        if missing:
            notice="В доступном контуре отсутствует часть исторической детализации: "+", ".join(missing)
    else:
        from utils import payment_registers
        entries=payment_registers.recent_accounts(date.fromisoformat(start),company)
        rows=[[r["full_name"],r["restaurant_name"],r["total_salary"]+r["extra"],r["paid"],r["reserved"],r["debt"],r["available"],
               "Требуется сверка" if r["needs_reconciliation"] else "—"]
              for r in entries if r["restaurant_key"] in allowed and matches(r)]
        headers=["Сотрудник","Ресторан","Начислено","Выплачено","Резерв","Долг","Доступно","Сверка"]
        numeric=[2,3,4,5,6]
        title="Остатки и выплаты"
        if company:
            notice="Отобраны счета, связанные с выбранной компанией через реестры. Суммы показывают полный месячный счёт, а не долю компании."
    rows.sort(key=lambda row:(row[0].casefold(),row[1]))
    report={"title":title,"period":start+" — "+end,"headers":headers,"rows":rows,"numeric":numeric,"notice":notice}
    report["fingerprint"]=hashlib.sha256(json.dumps(report,default=str,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    return report


def _report_center_excel(report):
    workbook=Workbook()
    sheet=workbook.active
    sheet.title="Отчёт"
    sheet.append([report["title"],report["period"]])
    sheet.append(report["headers"])
    for values in report["rows"]:
        sheet.append(values)
        for i,cell in enumerate(sheet[sheet.max_row]):
            if i not in report["numeric"]:
                cell.data_type="s"
            else:
                cell.number_format="0.00"
    sheet.freeze_panes="C3"
    sheet.auto_filter.ref=f"A2:{sheet.cell(2,len(report['headers'])).column_letter}{sheet.max_row}"
    for cell in sheet[2]:
        sheet.column_dimensions[cell.column_letter].width=30 if cell.column<=2 else 18
        cell.font=Font(bold=True)
    if report["notice"]:
        workbook.create_sheet("Примечание").append([report["notice"]])
    output=io.BytesIO()
    workbook.save(output)
    return output.getvalue()


@routes.get('/api/timesheet/report-center')
async def handle_report_center(request):
    user,err=await _timesheet_user(request)
    if err:
        return denied(err)
    kind=request.query.get("kind","hours")
    if kind=="balances" and not _is_hr_or_super(user):
        return denied(403)
    try:
        start,end=_date_range({"date_from":request.query["date_from"],"date_to":request.query["date_to"]})
        first,last=date.fromisoformat(start),date.fromisoformat(end)
        restaurant=request.query.get("restaurant","")
        territory=request.query.get("territory","")
        search=request.query.get("search","").strip()
        raw_company=request.query.get("company","")
        company=_positive_id(raw_company) if raw_company else None
        if raw_company and not company:
            raise ValueError
        if kind not in ("hours","accruals","balances") or (last-first).days>366 or len(restaurant)>255 or len(search)>200 or (territory and not re.fullmatch(r"[0-9]{1,19}|unassigned",territory)):
            raise ValueError
        if company and kind!="balances":
            raise ValueError
        if kind=="balances" and (first.day!=1 or first.year!=last.year or first.month!=last.month or last.day!=calendar.monthrange(first.year,first.month)[1]):
            raise ValueError
    except (KeyError,ValueError,TypeError,OverflowError):
        return web.json_response({"error":"Проверьте период и фильтры. Остатки формируются за полный месяц."},status=400)
    report=await _run(_sync_report_center,user,kind,start,end,restaurant,territory,search,company)
    if request.query.get("format")=="xlsx":
        if request.query.get("fingerprint")!=report["fingerprint"]:
            return web.json_response({"error":"Данные изменились. Сформируйте отчёт повторно."},status=409)
        return web.Response(body=await _run(_report_center_excel,report),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            headers={"Cache-Control":"no-store","Content-Disposition":'attachment; filename="attendance-report.xlsx"'})
    return web.json_response(report,dumps=lambda data:json.dumps(data,default=str),headers={"Cache-Control":"no-store"})


def _sync_legacy_partial_months(user_id, date_from, date_to, only_me=False):
    """Identify visible approved months whose historical daily detail is unavailable."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE user_id=%s", (user_id,))
            user = cur.fetchone()
            if not user or user.get("is_fired"):
                return []
            sql = """SELECT DISTINCT s.month_start::text AS month_start
                FROM timesheet_accrual_snapshots s
                JOIN timesheet_approvals a ON a.restaurant_key=s.restaurant_key
                    AND a.month_start=s.month_start AND a.revision=s.revision
                CROSS JOIN (SELECT %s::date AS start_date,%s::date AS end_date) b
                WHERE a.status='approved' AND s.month_start<=b.end_date
                    AND s.month_start+INTERVAL '1 month'>b.start_date
                    AND NOT (s.month_start>=b.start_date AND
                        s.month_start+INTERVAL '1 month'-INTERVAL '1 day'<=b.end_date)
                    AND (s.worked_minutes>0 OR s.total_salary>0)
                    AND NOT EXISTS (SELECT 1 FROM timesheet_accrual_snapshot_days d
                        WHERE d.restaurant_key=s.restaurant_key AND d.month_start=s.month_start
                        AND d.revision=s.revision AND d.user_id=s.user_id)"""
            params = [date_from,date_to]
            if only_me:
                sql += " AND s.user_id=%s"
                params.append(user_id)
            elif _is_tu(user):
                sql += " AND s.restaurant_key IN (SELECT key FROM restaurants WHERE territory_manager_id=%s)"
                params.append(user_id)
            elif not _is_hr_or_super(user):
                return []
            cur.execute(sql+" ORDER BY month_start",params)
            return [row["month_start"] for row in cur.fetchall()]


def _sync_reports(user_id, date_from, date_to, only_me=False):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE user_id = %s", (user_id,))
            u = cur.fetchone()
            network_access = _is_hr_or_super(u) or operations_delegate(u)
            is_tu = _is_tu(u)
            is_us = "управляющий сменой" in (u.get("position") or "").lower()

            base = "WITH effective_attendance AS (" + _EFFECTIVE_ATTENDANCE_SQL + """),
                period_attendance AS (
                    SELECT * FROM effective_attendance WHERE work_date BETWEEN %s::date AND %s::date
                )
                SELECT u.full_name, u.position,
                       COALESCE(tr.name, r.name) AS restaurant_name,
                       COALESCE(SUM(t.hours), 0) as total_hours,
                       COALESCE(ir.hourly_rate, 0) AS rate, u.payment_type,
                       ROUND(ROUND(COALESCE(SUM(t.hours), 0)*60)::numeric * COALESCE(ir.hourly_rate, 0)/60,2) as total_salary
                FROM users u 
                LEFT JOIN period_attendance t ON u.user_id = t.user_id
                LEFT JOIN restaurants r ON u.restaurant_key = r.key
                LEFT JOIN restaurants tr ON t.restaurant_key = tr.key
                LEFT JOIN timesheet_individual_rates ir ON ir.user_id=u.user_id
                WHERE COALESCE(u.is_fired, FALSE) = FALSE AND u.login IS NOT NULL"""
            
            params = [date_from, date_to]
            if not _is_hr_or_super(u):
                base += " AND lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость'"
            
            if only_me:
                base += " AND u.user_id = %s"
                params.append(user_id)
            elif is_us:
                base += " AND COALESCE(t.restaurant_key, u.restaurant_key) = %s"
                params.append(u.get("restaurant_key"))
            elif is_tu:
                base += " AND COALESCE(t.restaurant_key, u.restaurant_key) IN (SELECT key FROM restaurants WHERE territory_manager_id = %s)"
                params.append(user_id)
            elif not network_access:
                base += " AND u.user_id = %s"
                params.append(user_id)
                
            base += " GROUP BY u.user_id, u.full_name, u.position, COALESCE(tr.name, r.name), COALESCE(t.restaurant_key, u.restaurant_key), u.restaurant_key, ir.hourly_rate, u.payment_type ORDER BY COALESCE(tr.name, r.name), u.full_name"

            cur.execute(base, params)
            return [dict(r) for r in cur.fetchall()]


@routes.post('/api/timesheet/reports')
async def handle_timesheet_reports(request):
    user, err = await get_auth_user(request)
    if err:
        return denied(err)
    # ИСПРАВЛЕНО: убрали _require_timesheet_access(user), чтобы сотрудники могли видеть свои выплаты

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_json"}, status=400)

    try:
        date_from, date_to = _date_range(body)
    except (ValueError, TypeError, OverflowError):
        return web.json_response({"error": "invalid_dates"}, status=400)

    # ИСПРАВЛЕНО: Передаем True в only_me, чтобы каждый видел только свою зарплату в личном кабинете
    report = await _run(_sync_approved_reports, user["user_id"], date_from, date_to, True)
    legacy = await _run(_sync_legacy_partial_months, user["user_id"], date_from, date_to, True)
    return web.json_response({"report": [{**row, "total_hours": float(row["total_hours"]),
        "rate": float(row["rate"]), "total_salary": float(row["total_salary"])} for row in report],
        "legacy_partial_months": legacy}, headers={"Cache-Control":"no-store"})


@routes.post('/api/timesheet/accruals')
async def handle_timesheet_accruals(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("invalid body")
        date_from, date_to = _date_range(body)
    except (ValueError, TypeError, OverflowError):
        return web.json_response({"error": "invalid_dates"}, status=400)
    report = await _run(_sync_approved_reports, user["user_id"], date_from, date_to, False)
    legacy = await _run(_sync_legacy_partial_months, user["user_id"], date_from, date_to, False)
    return web.json_response({"legacy_partial_months": legacy, "report": [
        {**row, "total_hours": float(row["total_hours"]),
         "rate": float(row["rate"]), "total_salary": float(row["total_salary"])}
        for row in report
    ]}, headers={"Cache-Control": "no-store"})


def _timesheet_matrix_workbook(employees, start, end, restaurant="", search="", allowed_restaurants=None):
    from datetime import timedelta
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    days = [(first + timedelta(days=offset)).isoformat() for offset in range((last-first).days+1)]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Табель"
    sheet.append(["Сотрудник", "Должность", "Ресторан", *days, "Всего часов"])
    for employee in employees:
        name, position = employee["full_name"], employee.get("position") or ""
        identifier = search.casefold().removeprefix("id:")
        if search.casefold().startswith("id:") and identifier.isascii() and identifier.isdecimal():
            if str(employee.get("user_id")) != identifier:
                continue
        elif search and search.casefold() not in (name + " " + position).casefold():
            continue
        home = employee.get("main_restaurant_key") or ""
        locations = {}
        for day in days:
            imported = employee["imported_by_date"].get(day, {})
            cells = imported
            if not imported:
                manual = employee["data_by_date"].get(day)
                cells = {(manual.get("rk") or home): manual} if manual else {}
            for location, cell in cells.items():
                if location and (not restaurant or location == restaurant) and (allowed_restaurants is None or location in allowed_restaurants):
                    locations.setdefault(location,{})[day] = cell
        for location, cells in sorted(locations.items()):
            minutes = sum(c.get("minutes",round(c.get("h",0)*60)) for c in cells.values() if c.get("s") == "work")
            values = []
            for day in days:
                cell = cells.get(day)
                if not cell:
                    values.append(None)
                elif cell.get("s") == "work":
                    values.append(cell.get("minutes",round(cell.get("h",0)*60))/60)
                else:
                    values.append({"vacation":"В","sick":"Б","absent":"Н"}.get(cell.get("s")))
            sheet.append([name,position,location,*values,minutes/60])
            for index in (1,2,3):
                sheet.cell(sheet.max_row,index).data_type = "s"
            for cell in sheet[sheet.max_row][3:]:
                if cell.data_type == "n":
                    cell.number_format = "0.00"
    sheet.freeze_panes = "D2"
    sheet.auto_filter.ref = sheet.dimensions
    for cell in sheet[1]:
        cell.font = Font(bold=True,color="FFFFFF")
        cell.fill = PatternFill("solid",fgColor="1E3A31")
        sheet.column_dimensions[cell.column_letter].width = 27 if cell.column <= 3 else 13
    contents = io.BytesIO()
    workbook.save(contents)
    return contents.getvalue()


@routes.get('/api/timesheet/export_excel')
async def handle_timesheet_export_excel(request):
    user, err = await _timesheet_user(request)
    if err and request.query.get("only_me") == "true" and not _uses_original_portal(request):
        user, err = await get_auth_user(request)
    if err:
        return denied(err)
    if request.query.get("only_me") != "true":
        _require_timesheet_access(user)

    date_from = request.query.get("date_from")
    date_to = request.query.get("date_to")
    try:
        if not date_from or not date_to:
            raise ValueError("missing date")
        date_from, date_to = _date_range({"date_from": date_from, "date_to": date_to})
    except (ValueError, TypeError):
        return web.Response(text="Укажите корректные даты", status=400)

    if request.query.get("format") == "matrix":
        if request.query.get("only_me") == "true":
            return denied(403)
        restaurant = request.query.get("restaurant","")
        search = request.query.get("search","").strip()
        territory = request.query.get("territory", "")
        if len(restaurant)>255 or len(search)>200 or (territory and not re.fullmatch(r"(?:[0-9]{1,19}|unassigned)", territory)):
            return web.json_response({"error":"Некорректный фильтр табеля"},status=400)
        visible = await _run(_sync_timesheet_restaurants, user)
        allowed = {r["key"] for r in visible if not territory or r.get("territory_key") == territory}
        employees = await _run(_sync_timesheet_matrix,user["user_id"],date_from,date_to,True)
        contents = await _run(_timesheet_matrix_workbook,employees,date_from,date_to,restaurant,search,allowed)
        return web.Response(body=contents,headers={
            "Content-Type":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "Content-Disposition":"attachment; filename=timesheet.xlsx","Cache-Control":"no-store"
        })

    # Если сотрудник качает из профиля, он передает only_me=true. Иначе (из табеля админа) качаем всех доступных.
    only_me = request.query.get("only_me") == "true"
    report = await _run(_sync_approved_reports, user["user_id"], date_from, date_to, only_me)

    legacy = await _run(_sync_legacy_partial_months, user["user_id"], date_from, date_to, only_me)
    wb = Workbook()
    ws = wb.active
    ws.title = "Табель"
    if legacy:
        notice = wb.create_sheet("Предупреждение")
        notice.append(["Отчёт неполный: отсутствует ежедневная детализация исторических табелей."])
        notice.append(["Выберите полный календарный месяц для просмотра исторических начислений."])
        for month in legacy:
            notice.append([month])
        notice.column_dimensions["A"].width = 100

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1C1C1E", end_color="1C1C1E", fill_type="solid")
    border = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))
    center_align = Alignment(horizontal="center", vertical="center")

    headers = ["Сотрудник", "Должность", "Ресторан", "Часов", "Ставка (₽/ч)", "К оплате (₽)", "Пометка"]
    ws.append(headers)

    for col_num, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_num)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center_align
        cell.border = border

    for r in report:
        row_data = [
            r.get("full_name", ""),
            r.get("position", ""),
            r.get("restaurant_name", ""),
            float(r.get("total_hours", 0)),
            float(r.get("rate", 0)),
            float(r.get("total_salary", 0)),
            "Оклад" if r.get("payment_type") == "fixed" else "",
        ]
        ws.append(row_data)
        current_row = ws.max_row
        for col_num in range(1, 8):
            cell = ws.cell(row=current_row, column=col_num)
            cell.border = border
            if col_num <= 3 or col_num == 7:
                cell.data_type = "s"
            if 4 <= col_num <= 6:
                cell.alignment = Alignment(horizontal="right", vertical="center")

    for col in ws.columns:
        max_length = 0
        column = col[0].column_letter
        for cell in col:
            try:
                if len(str(cell.value)) > max_length:
                    max_length = len(str(cell.value))
            except Exception:
                pass
        ws.column_dimensions[column].width = max_length + 2

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"Табель_{date_from}_{date_to}.xlsx"
    return web.Response(
        body=output.read(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


def _sync_settings_get(user_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE user_id = %s", (user_id,))
            u = cur.fetchone()
            if not u or not _is_hr_or_super(u):
                return []
            cur.execute("""SELECT p.name AS position_name, COALESCE(pr.rate, 0) AS rate
                FROM positions p LEFT JOIN position_rates pr ON p.name = pr.position_name
                WHERE p.is_archived = FALSE ORDER BY p.sort, p.name""")
            return [dict(r) for r in cur.fetchall()]


@routes.post('/api/timesheet/settings')
async def handle_timesheet_settings_get(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    settings = await _run(_sync_settings_get, user["user_id"])
    return web.json_response({"settings": settings})


@routes.post('/api/timesheet/settings/save')
async def handle_timesheet_settings_save(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    if not _is_hr_or_super(user):
        return web.json_response({"error": "forbidden"}, status=403)
    return web.json_response({"error": "position_rates_retired"}, status=410)


# ===================== ВЫПЛАТЫ =====================
@routes.post('/api/payments/add')
async def handle_payment_add(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_json"}, status=400)

    target_uid = _positive_id(body.get("user_id"))
    comment = body.get("comment")
    payment_date = body.get("payment_date")
    try:
        amount = _finite_number(body.get("amount", 0))
        payment_date = date.fromisoformat(payment_date).isoformat() if payment_date else None
    except (ValueError, TypeError):
        return web.json_response({"error": "invalid_data"}, status=400)

    if target_uid <= 0:
        return web.json_response({"error": "Выберите сотрудника"}, status=400)
    if amount <= 0:
        return web.json_response({"error": "Сумма должна быть больше нуля"}, status=400)
    if not isinstance(comment, str) or not comment.strip():
        return web.json_response({"error": "Комментарий обязателен"}, status=400)
    comment = comment.strip()
    if not await _run(_check_can_edit_user, user, target_uid):
        return web.json_response({"error": "forbidden_edit_other"}, status=403)

    def _sync():
        from utils.payment_registers import active_policy

        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(814726, 2)")
                if active_policy():
                    return False
                cur.execute("SELECT to_regclass('timesheet_payment_register_lines')")
                if cur.fetchone()[0]:
                    cur.execute("""
                        SELECT 1 FROM timesheet_payment_register_lines l
                        JOIN timesheet_payment_registers r ON r.id=l.register_id
                        WHERE l.user_id=%s AND r.state IN ('reserved','approved','confirmed') LIMIT 1
                    """, (target_uid,))
                    if cur.fetchone():
                        return False
                cur.execute("""
                    INSERT INTO payments (user_id, amount, comment, created_by, record_type, status, payment_date)
                    VALUES (%s, %s, %s, %s, 'payout', 'approved', COALESCE(%s::date, CURRENT_DATE))
                """, (target_uid, amount, comment, user["user_id"], payment_date))

        return True

    if not await _run(_sync):
        return web.json_response({"error": "Используйте серверный реестр выплат"}, status=409)
    return web.json_response({"ok": True})


# ===================== НАЧИСЛЕНИЯ =====================
@routes.post('/api/accruals/add')
async def handle_accrual_add(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    _require_timesheet_access(user)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_json"}, status=400)

    target_uid = _positive_id(body.get("user_id"))
    comment = body.get("comment")
    payment_date = body.get("payment_date")
    try:
        amount = _finite_number(body.get("amount", 0))
        payment_date = date.fromisoformat(payment_date).isoformat() if payment_date else None
    except (ValueError, TypeError):
        return web.json_response({"error": "invalid_data"}, status=400)

    if target_uid <= 0:
        return web.json_response({"error": "Выберите сотрудника"}, status=400)
    if amount <= 0:
        return web.json_response({"error": "Сумма должна быть больше нуля"}, status=400)
    if not isinstance(comment, str) or not comment.strip():
        return web.json_response({"error": "Комментарий обязателен"}, status=400)
    comment = comment.strip()
    if not await _run(_check_can_edit_user, user, target_uid):
        return web.json_response({"error": "forbidden_edit_other"}, status=403)

    is_hr_or_super = _is_hr_or_super(user)
    status = 'approved' if is_hr_or_super else 'pending'
    proposed_by_name = None if is_hr_or_super else user.get("full_name")

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO payments (user_id, amount, comment, created_by, record_type, status, proposed_by_name, payment_date)
                    VALUES (%s, %s, %s, %s, 'accrual', %s, %s, COALESCE(%s::date, CURRENT_DATE))
                """, (target_uid, amount, comment, user["user_id"], status, proposed_by_name, payment_date))

    await _run(_sync)
    return web.json_response({"ok": True})


@routes.post('/api/accruals/approve')
async def handle_accrual_approve(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    if not _is_hr_or_super(user):
        return web.json_response({"error": "forbidden"}, status=403)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_json"}, status=400)

    pid = _positive_id(body.get("id"))
    if pid <= 0:
        return web.json_response({"error": "invalid_id"}, status=400)

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE payments SET status='approved', approved_by_name=%s WHERE id=%s",
                    (user.get("full_name"), pid)
                )

    await _run(_sync)
    return web.json_response({"ok": True})


@routes.post('/api/accruals/reject')
async def handle_accrual_reject(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    if not _is_hr_or_super(user):
        return web.json_response({"error": "forbidden"}, status=403)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_json"}, status=400)

    pid = _positive_id(body.get("id"))
    if pid <= 0:
        return web.json_response({"error": "invalid_id"}, status=400)

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM payments WHERE id=%s AND status='pending'", (pid,))

    await _run(_sync)
    return web.json_response({"ok": True})


def _sync_employee_payment_summary(user_id, date_from, date_to):
    """Read-only summary scoped to the authenticated employee."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT
                    COALESCE(t.total_hours, 0) AS total_hours,
                    COALESCE(t.timesheet_accrued, 0) AS timesheet_accrued,
                    COALESCE(p.extra_accrued, 0) AS extra_accrued,
                    COALESCE(p.paid, 0) AS paid
                FROM users u
                LEFT JOIN LATERAL (
                    SELECT SUM(s.worked_minutes)::numeric/60 AS total_hours,
                           SUM(s.total_salary) AS timesheet_accrued
                    FROM timesheet_accrual_snapshots s
                    JOIN timesheet_approvals a ON a.restaurant_key=s.restaurant_key
                        AND a.month_start=s.month_start AND a.revision=s.revision
                    WHERE s.user_id=u.user_id AND a.status='approved'
                      AND s.month_start >= %s::date
                      AND s.month_start + INTERVAL '1 month' - INTERVAL '1 day' <= %s::date
                ) t ON TRUE
                LEFT JOIN LATERAL (
                    SELECT
                        SUM(amount) FILTER (
                            WHERE record_type = 'accrual' AND status = 'approved'
                        ) AS extra_accrued,
                        SUM(amount) FILTER (
                            WHERE record_type = 'payout' AND status = 'approved'
                        ) AS paid
                    FROM payments
                    WHERE user_id = u.user_id
                      AND payment_date BETWEEN %s::date AND %s::date
                ) p ON TRUE
                WHERE u.user_id = %s
            """, (date_from, date_to, date_from, date_to, user_id))
            row = cur.fetchone()
            if row is None:
                return None
            hours = float(row["total_hours"] or 0)
            accrued = float(row["timesheet_accrued"] or 0)
            extra = float(row["extra_accrued"] or 0)
            paid = float(row["paid"] or 0)
            return {
                "total_hours": hours,
                "timesheet_accrued": accrued,
                "extra_accrued": extra,
                "paid": paid,
                "remaining": accrued + extra - paid,
            }


@routes.post('/api/payments/employee')
async def handle_employee_payment_summary(request, *, portal_user=None):
    user, err = (portal_user, None) if portal_user is not None else await get_auth_user(request)
    if err:
        return denied(err)
    if _private_guest(user):
        return web.json_response({"error": "forbidden"}, status=403)
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_json"}, status=400)
    try:
        date_from, date_to = _date_range(body)
    except (ValueError, TypeError, OverflowError):
        return web.json_response({"error": "invalid_dates"}, status=400)

    # Never trust a client-supplied user_id: employees may only read their own pay.
    summary = await _run(
        _sync_employee_payment_summary, user["user_id"], date_from, date_to
    )
    if summary is None:
        return web.json_response({"error": "user_not_found"}, status=404)
    return web.json_response(summary)


def _snapshot_approved_accruals(cur, key, month, revision):
    """Capture the monthly payroll using the approval transaction's cursor."""
    cur.execute("WITH effective AS (" + _EFFECTIVE_ATTENDANCE_SQL + """),
        monthly AS (
            SELECT e.user_id, COALESCE(e.restaurant_key,u.restaurant_key) AS restaurant_key,
                   ROUND(SUM(e.hours)*60)::integer AS minutes
            FROM effective e JOIN users u ON u.user_id=e.user_id
            WHERE e.work_date >= %s::date AND e.work_date < %s::date + INTERVAL '1 month'
            GROUP BY e.user_id, COALESCE(e.restaurant_key,u.restaurant_key)
        ), candidates AS (
            SELECT u.user_id,u.full_name,u.position,u.payment_type,
                   COALESCE(ir.hourly_rate, 0) AS rate,
                   COALESCE(m.restaurant_key,u.restaurant_key) AS restaurant_key,
                   COALESCE(m.minutes,0) AS minutes
            FROM users u LEFT JOIN monthly m ON m.user_id=u.user_id
                LEFT JOIN timesheet_individual_rates ir ON ir.user_id=u.user_id
            WHERE u.login IS NOT NULL AND COALESCE(u.is_fired,FALSE)=FALSE
        )
        , captured AS (
        INSERT INTO timesheet_accrual_snapshots
            (restaurant_key,month_start,revision,user_id,full_name,position,restaurant_name,payment_type,rate,worked_minutes,total_salary)
        SELECT c.restaurant_key,%s,%s,c.user_id,c.full_name,c.position,r.name,c.payment_type,c.rate,c.minutes,
               ROUND(c.minutes::numeric*c.rate/60,2)
        FROM candidates c JOIN restaurants r ON r.key=c.restaurant_key
        WHERE c.restaurant_key=%s
        RETURNING restaurant_key,month_start,revision,user_id,rate
        ),
        daily AS (
            SELECT s.restaurant_key,s.month_start,s.revision,s.user_id,e.work_date,
                   ROUND(SUM(e.hours)*60)::integer AS minutes,s.rate
            FROM captured s
            JOIN users u ON u.user_id=s.user_id
            JOIN effective e ON e.user_id=s.user_id
                AND COALESCE(e.restaurant_key,u.restaurant_key)=s.restaurant_key
            WHERE e.work_date>=s.month_start AND e.work_date<s.month_start+INTERVAL '1 month'
            GROUP BY s.restaurant_key,s.month_start,s.revision,s.user_id,e.work_date,s.rate
        ), cumulative AS (
            SELECT *, SUM(minutes) OVER (PARTITION BY restaurant_key,month_start,revision,user_id
                ORDER BY work_date ROWS UNBOUNDED PRECEDING) AS running_minutes
            FROM daily
        )
        INSERT INTO timesheet_accrual_snapshot_days
            (restaurant_key,month_start,revision,user_id,work_date,worked_minutes,total_salary)
        SELECT restaurant_key,month_start,revision,user_id,work_date,minutes,
               ROUND(running_minutes*rate/60,2)-ROUND((running_minutes-minutes)*rate/60,2)
        FROM cumulative""", (month,month,month,revision,key))



def _can_approve_timesheet(user):
    return _is_hr_or_super(user) and _is_hr_position(user.get("position"))


def _approval_exceeds_corrected_obligations(cur, key, month, revision):
    cur.execute("""
        WITH payments_for_period AS (
            SELECT l.user_id, l.amount
            FROM timesheet_payment_register_lines l
            JOIN timesheet_payment_registers r ON r.id=l.register_id
            WHERE l.restaurant_key=%s AND l.month_start=%s AND r.state='confirmed'
            UNION ALL
            SELECT user_id,amount FROM timesheet_legacy_payout_periods
            WHERE restaurant_key=%s AND month_start=%s
        ), paid AS (
            SELECT user_id,SUM(amount) AS amount FROM payments_for_period GROUP BY user_id
        )
        SELECT EXISTS (
            SELECT 1 FROM paid p
            LEFT JOIN timesheet_accrual_snapshots s
              ON s.restaurant_key=%s AND s.month_start=%s AND s.revision=%s AND s.user_id=p.user_id
            WHERE p.amount > COALESCE(s.total_salary,0) + COALESCE((
                SELECT SUM(x.amount) FROM timesheet_payment_supplements x
                WHERE x.restaurant_key=%s AND x.month_start=%s AND x.user_id=p.user_id AND x.state='approved'
            ),0)
        ) AS conflict
    """, (key, month, key, month, key, month, revision, key, month))
    return cur.fetchone()["conflict"]


def _sync_approval_transition(user, key, month, action, comment, revision, *, portal=False):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(814726, 2)")
            if portal:
                cur.execute("SELECT * FROM users WHERE user_id=%s FOR SHARE", (user["user_id"],))
                user = cur.fetchone()
                capability = "write" if action in ("tu_confirm", "submit") else "approve"
                if not user or not _portal_timesheet_action(user, capability):
                    return 403, {"error":"forbidden"}
                restaurant = _portal_restaurant(cur, user, key)
            else:
                cur.execute("SELECT territory_manager_id FROM restaurants WHERE key=%s", (key,))
                restaurant = cur.fetchone()
            if not restaurant or not _timesheet_role_allowed(user):
                return 403, {"error": "forbidden"}
            privileged = _is_hr_or_super(user)
            if action == "approve" and not _can_approve_timesheet(user):
                return 403, {"error": "forbidden"}
            assigned_tu = _is_tu(user) and restaurant["territory_manager_id"] == user["user_id"]
            if action in ("tu_confirm", "submit"):
                if not assigned_tu:
                    return 403, {"error": "forbidden"}
            elif not privileged:
                return 403, {"error": "forbidden"}
            if not portal:
                cur.execute("INSERT INTO timesheet_approvals(restaurant_key,month_start) VALUES (%s,%s) ON CONFLICT DO NOTHING", (key,month))
            cur.execute("SELECT status,revision FROM timesheet_approvals WHERE restaurant_key=%s AND month_start=%s FOR UPDATE", (key,month))
            stored = cur.fetchone()
            row = stored or {"status":"draft","revision":0}
            transitions = {("draft","tu_confirm"):"tu_approved", ("returned","tu_confirm"):"tu_approved",
                           ("tu_approved","submit"):"pending",
                           ("pending","approve"):"approved", ("pending","return"):"returned",
                           ("approved","reopen"):"returned"}
            target = transitions.get((row["status"],action))
            if not target or revision != row["revision"]:
                return 409, {"error":"approval_conflict"}
            if portal and stored is None:
                cur.execute("INSERT INTO timesheet_approvals(restaurant_key,month_start) VALUES (%s,%s)", (key,month))
            has_registers = False
            if action in ("reopen", "approve"):
                cur.execute("SELECT to_regclass('timesheet_payment_register_lines') AS register_table")
                has_registers = bool(cur.fetchone()["register_table"])
            if action == "reopen" and has_registers:
                cur.execute("""
                    SELECT 1 FROM timesheet_payment_register_lines l
                    JOIN timesheet_payment_registers r ON r.id=l.register_id
                    WHERE l.restaurant_key=%s AND l.month_start=%s
                      AND r.state IN ('reserved','approved') LIMIT 1
                """, (key, month))
                if cur.fetchone():
                    return 409, {"error": "Перед открытием периода отмените или проведите активные реестры."}
                cur.execute("""
                    SELECT 1 FROM timesheet_accrual_snapshots s
                    JOIN payments p ON p.user_id=s.user_id
                    WHERE s.restaurant_key=%s AND s.month_start=%s AND s.revision=%s
                      AND p.status='approved' AND p.record_type='payout'
                      AND (p.payment_date IS NULL OR p.payment_date>=s.month_start)
                      AND NOT EXISTS (SELECT 1 FROM timesheet_legacy_payout_periods h WHERE h.payment_id=p.id)
                    LIMIT 1
                """, (key, month, revision))
                if cur.fetchone():
                    return 409, {"error": "Перед открытием периода требуется сверка исторических выплат."}
            if target == "approved":
                cur.execute("WITH effective AS (" + _EFFECTIVE_ATTENDANCE_SQL + """)
                    SELECT DISTINCT u.user_id,u.full_name
                    FROM effective e JOIN users u ON u.user_id=e.user_id
                    LEFT JOIN timesheet_individual_rates ir ON ir.user_id=u.user_id
                    WHERE COALESCE(e.restaurant_key,u.restaurant_key)=%s
                      AND e.work_date >= %s::date
                      AND e.work_date < %s::date + INTERVAL '1 month'
                      AND e.hours > 0 AND ir.user_id IS NULL
                    ORDER BY u.full_name,u.user_id""", (key,month,month))
                missing = [dict(item) for item in cur.fetchall()]
                if missing:
                    return 409, {"error":"missing_hourly_rates","employees":missing}
            next_revision = revision + 1
            if target == "approved" and has_registers:
                cur.execute("SAVEPOINT approval_financial_check")
            cur.execute("UPDATE timesheet_approvals SET status=%s,revision=%s,updated_by=%s,updated_at=NOW() WHERE restaurant_key=%s AND month_start=%s",
                        (target,next_revision,user["user_id"],key,month))
            cur.execute("INSERT INTO timesheet_approval_history(restaurant_key,month_start,revision,previous_status,new_status,actor_id,comment) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        (key,month,next_revision,row["status"],target,user["user_id"],comment))
            if target == "approved":
                _snapshot_approved_accruals(cur,key,month,next_revision)
                if has_registers and _approval_exceeds_corrected_obligations(cur, key, month, next_revision):
                    cur.execute("ROLLBACK TO SAVEPOINT approval_financial_check")
                    return 409, {"error": "Проведённые выплаты превышают обязательства после корректировки. Требуется финансовая сверка."}
            return 200, {"status":target,"revision":next_revision}


@routes.post('/api/timesheet/approval/transition')
async def handle_approval_transition(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    try:
        body = await request.json()
        key, action = body["restaurant_key"], body["action"]
        month = date.fromisoformat(body["month_start"])
        revision = body["revision"]
        comment = body.get("comment", "")
        if not isinstance(key,str) or not key or len(key)>255 or month.day != 1:
            raise ValueError()
        if action not in ("tu_confirm","submit","approve","return","reopen") or type(revision) is not int or not 0 <= revision < 2147483647:
            raise ValueError()
        if not isinstance(comment,str) or len(comment)>2000 or (action in ("return","reopen") and not comment.strip()):
            raise ValueError()
    except (ValueError, TypeError, KeyError, OverflowError):
        return web.json_response({"error":"invalid_approval"},status=400)
    status, result = await _run(_sync_approval_transition,user,key,month,action,comment.strip(),revision)
    return web.json_response(result,status=status,headers={"Cache-Control":"no-store"})



def _sync_approval_status(user, key, month, *, portal=False):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if portal:
                cur.execute("SELECT * FROM users WHERE user_id=%s FOR SHARE", (user["user_id"],))
                user = cur.fetchone()
                if not portal_timesheet_allowed(user):
                    return None
                restaurant = _portal_restaurant(cur, user, key)
            else:
                cur.execute("SELECT territory_manager_id FROM restaurants WHERE key=%s", (key,))
                restaurant = cur.fetchone()
            if not restaurant or not _timesheet_role_allowed(user):
                return None
            privileged = operations_admin(user)
            if not privileged and restaurant["territory_manager_id"] != user["user_id"]:
                return None
            cur.execute("SELECT status,revision FROM timesheet_approvals WHERE restaurant_key=%s AND month_start=%s", (key,month))
            row = cur.fetchone() or {"status":"draft","revision":0}
            assigned_tu = bool(_is_tu(user) and restaurant["territory_manager_id"] == user["user_id"])
            if portal:
                allowed = []
                if assigned_tu and _portal_timesheet_action(user, "write"):
                    if row["status"] in ("draft","returned"):
                        allowed.append("tu_confirm")
                    elif row["status"] == "tu_approved":
                        allowed.append("submit")
                if _is_hr_or_super(user) and _portal_timesheet_action(user, "approve"):
                    if row["status"] == "pending":
                        allowed.append("return")
                        if _can_approve_timesheet(user):
                            allowed.append("approve")
                    elif row["status"] == "approved":
                        allowed.append("reopen")
                return {**row, "actions":allowed, "can_edit":_portal_timesheet_action(user,"write")
                        and row["status"] in ("draft","returned")}
            cur.execute("""SELECT h.revision,h.previous_status,h.new_status,h.comment,
                           h.created_at::text AS created_at,u.full_name AS actor_name
                           FROM timesheet_approval_history h LEFT JOIN users u ON u.user_id=h.actor_id
                           WHERE h.restaurant_key=%s AND h.month_start=%s AND h.revision<=%s
                           ORDER BY h.revision DESC""", (key,month,row["revision"]))
            assigned_tu = bool(_is_tu(user) and restaurant["territory_manager_id"] == user["user_id"])
            return {**row,"can_review":privileged,"can_approve":_can_approve_timesheet(user),
                    "can_confirm_tu":assigned_tu and row["status"] in ("draft","returned"),
                    "can_submit":assigned_tu and row["status"] == "tu_approved",
                    "history":[dict(h) for h in cur.fetchall()]}


def _sync_approval_overview(user, month):
    if not _timesheet_role_allowed(user):
        return []
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("WITH effective AS (" + _EFFECTIVE_ATTENDANCE_SQL + """
            ), scoped AS (
                SELECT r.key,r.name,r.territory_manager_id,COALESCE(a.status,'draft') AS status,a.revision
                FROM restaurants r LEFT JOIN timesheet_approvals a
                    ON a.restaurant_key=r.key AND a.month_start=%s
                WHERE (%s OR r.territory_manager_id=%s)
                    AND COALESCE(r.force_status, 'open') <> 'closed'
            ), live AS (
                SELECT r.key,ROUND(SUM(e.hours)*60)::bigint AS minutes
                FROM effective e JOIN users u ON u.user_id=e.user_id
                JOIN scoped r ON r.key=COALESCE(e.restaurant_key,u.restaurant_key)
                WHERE e.work_date >= %s::date AND e.work_date < %s::date + INTERVAL '1 month'
                    AND u.login IS NOT NULL AND NOT COALESCE(u.is_fired,FALSE)
                    AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                GROUP BY r.key
            ), frozen AS (
                SELECT r.key,SUM(s.worked_minutes)::bigint AS minutes
                FROM scoped r JOIN timesheet_accrual_snapshots s
                    ON s.restaurant_key=r.key AND s.revision=r.revision AND s.month_start=%s
                WHERE lower(btrim(COALESCE(s.position,''))) <> 'тайный гость'
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=s.user_id)
                    AND NOT EXISTS (SELECT 1 FROM users u WHERE u.user_id=s.user_id
                        AND lower(btrim(COALESCE(u.position,'')))='тайный гость')
                GROUP BY r.key
            )
            SELECT r.key,r.name,r.status,r.territory_manager_id,
                COALESCE(CASE WHEN r.status='approved' THEN frozen.minutes ELSE live.minutes END,0) AS worked_minutes
            FROM scoped r LEFT JOIN live ON live.key=r.key LEFT JOIN frozen ON frozen.key=r.key
            ORDER BY r.name,r.key
        """, (month,operations_admin(user),user["user_id"],month,month,month))
        result = []
        for record in cur.fetchall():
            row = dict(record)
            assigned_tu = bool(_is_tu(user) and row["territory_manager_id"] == user["user_id"])
            row.pop("territory_manager_id")
            row.update(can_review=_is_hr_or_super(user),
                       can_approve=_can_approve_timesheet(user),
                       can_confirm_tu=assigned_tu and row["status"] in ("draft","returned"),
                       can_submit=assigned_tu and row["status"] == "tu_approved")
            result.append(row)
        return result


@routes.get('/api/timesheet/approval/overview')
async def handle_approval_overview(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    try:
        month = date.fromisoformat(request.query.get("month",""))
        if month.day != 1:
            raise ValueError()
    except ValueError:
        return web.json_response({"error":"Укажите месяц согласования"},status=400)
    restaurants = await _run(_sync_approval_overview,user,month)
    return web.json_response({"restaurants":restaurants},headers={"Cache-Control":"no-store"})


@routes.post('/api/timesheet/approval/status')
async def handle_approval_status(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    try:
        body = await request.json()
        key = body["restaurant_key"]
        month = date.fromisoformat(body["month_start"])
        if not isinstance(key,str) or not key or len(key)>255 or month.day != 1:
            raise ValueError()
    except (ValueError,TypeError,KeyError,OverflowError):
        return web.json_response({"error":"invalid_approval"},status=400)
    result = await _run(_sync_approval_status,user,key,month)
    if result is None:
        return denied(403)
    return web.json_response(result,headers={"Cache-Control":"no-store"})


# Individual hourly rates: HR and super administrators may write.
def _can_set_individual_rate(user):
    return bool(user and not user.get("is_fired") and not _private_guest(user) and _is_hr_or_super(user))


def _sync_set_individual_rate(actor, target, rate):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(814726, 2)")
            cur.execute("SELECT * FROM users WHERE user_id=%s FOR UPDATE", (actor,))
            if not _can_set_individual_rate(cur.fetchone()):
                return 403
            cur.execute("SELECT user_id FROM users WHERE user_id=%s AND NOT COALESCE(is_fired,FALSE) FOR UPDATE", (target,))
            if not cur.fetchone():
                return 404
            cur.execute("SELECT hourly_rate FROM timesheet_individual_rates WHERE user_id=%s FOR UPDATE", (target,))
            old = cur.fetchone()
            previous = old["hourly_rate"] if old else None
            if previous == rate:
                return 200
            cur.execute("""INSERT INTO timesheet_individual_rates(user_id,hourly_rate,updated_by)
                VALUES (%s,%s,%s) ON CONFLICT(user_id) DO UPDATE SET
                hourly_rate=EXCLUDED.hourly_rate, updated_by=EXCLUDED.updated_by,
                revision=timesheet_individual_rates.revision+1, updated_at=NOW()""", (target,rate,actor))
            cur.execute("""INSERT INTO timesheet_rate_history(user_id,previous_rate,new_rate,actor_id)
                VALUES (%s,%s,%s,%s)""", (target,previous,rate,actor))
            cur.execute("""UPDATE timesheet_rate_requests SET status='rejected',
                decided_by=%s,decided_at=NOW(),
                decision_comment='Ставка изменена напрямую. Создайте новый запрос.'
                WHERE user_id=%s AND status='pending'""",(actor,target))
            return 200


@routes.post('/api/timesheet/individual-rate')
async def handle_individual_rate(request):
    from decimal import Decimal, InvalidOperation
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    if not _can_set_individual_rate(user):
        return denied(403)
    try:
        data = await request.json()
        target = data["user_id"]
        raw = data["hourly_rate"]
        if type(target) is not int or not 0 < target < 2**63 or type(raw) not in (str,int,float):
            raise ValueError()
        rate = Decimal(str(raw))
        if not rate.is_finite() or not 0 <= rate <= Decimal("9999999999.99") or rate != rate.quantize(Decimal("0.01")):
            raise ValueError()
    except (ValueError, TypeError, KeyError, InvalidOperation):
        return web.json_response({"error":"Некорректная ставка"}, status=400)
    status = await _run(_sync_set_individual_rate, user["user_id"], target, rate)
    return web.json_response({"ok":status == 200}, status=status, headers={"Cache-Control":"no-store"})


def _sync_create_rate_request(actor, target, rate, reason):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(814726, 2)")
            cur.execute("SELECT * FROM users WHERE user_id=%s FOR UPDATE", (actor,))
            user = cur.fetchone()
            if not user or user.get("is_fired") or _private_guest(user) or not (_is_tu(user) or user.get("is_super_admin")):
                return 403
            cur.execute("""SELECT u.user_id,u.position,r.territory_manager_id FROM users u
                LEFT JOIN restaurants r ON r.key=u.restaurant_key
                WHERE u.user_id=%s AND NOT COALESCE(u.is_fired,FALSE) FOR UPDATE OF u""", (target,))
            employee = cur.fetchone()
            if not employee or (not user.get("is_super_admin") and (_private_guest(employee) or employee["territory_manager_id"] != actor)):
                return 404
            if not user.get("is_super_admin"):
                cur.execute("SELECT 1 FROM control_guest_identity_history WHERE user_id=%s LIMIT 1",(target,))
                if cur.fetchone():
                    return 404
            cur.execute("""INSERT INTO timesheet_rate_requests(user_id,requested_by,proposed_rate,reason)
                VALUES (%s,%s,%s,%s) ON CONFLICT (user_id) WHERE status='pending'
                DO NOTHING RETURNING id""", (target,actor,rate,reason))
            return 201 if cur.fetchone() else 409


@routes.post('/api/timesheet/rate-requests')
async def handle_create_rate_request(request):
    from decimal import Decimal, InvalidOperation
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    if not (_is_tu(user) or user.get("is_super_admin")):
        return denied(403)
    try:
        data = await request.json()
        target, raw, reason = data["user_id"], data["proposed_rate"], data["reason"]
        if type(target) is not int or not 0 < target < 2**63 or type(raw) not in (str,int,float):
            raise ValueError()
        if not isinstance(reason,str) or not 1 <= len(reason.strip()) <= 2000:
            raise ValueError()
        rate = Decimal(str(raw))
        if not rate.is_finite() or not 0 <= rate <= Decimal("9999999999.99") or rate != rate.quantize(Decimal("0.01")):
            raise ValueError()
    except (ValueError, TypeError, KeyError, InvalidOperation):
        return web.json_response({"error":"Некорректный запрос"}, status=400)
    status = await _run(_sync_create_rate_request,user["user_id"],target,rate,reason.strip())
    return web.json_response({"ok":status == 201},status=status,headers={"Cache-Control":"no-store"})


def _sync_decide_rate_request(actor, request_id, decision, comment):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(814726, 2)")
            cur.execute("SELECT * FROM users WHERE user_id=%s FOR UPDATE", (actor,))
            if not _can_set_individual_rate(cur.fetchone()):
                return 403
            cur.execute("SELECT user_id FROM timesheet_rate_requests WHERE id=%s", (request_id,))
            target = cur.fetchone()
            if not target:
                return 404
            cur.execute("SELECT user_id,is_fired FROM users WHERE user_id=%s FOR UPDATE", (target["user_id"],))
            employee = cur.fetchone()
            cur.execute("SELECT * FROM timesheet_rate_requests WHERE id=%s FOR UPDATE", (request_id,))
            pending = cur.fetchone()
            if not pending:
                return 404
            if pending["status"] != "pending":
                return 409
            if decision == "approved":
                if not employee or employee["is_fired"]:
                    return 409
                cur.execute("SELECT hourly_rate FROM timesheet_individual_rates WHERE user_id=%s FOR UPDATE", (pending["user_id"],))
                old = cur.fetchone()
                previous = old["hourly_rate"] if old else None
                rate = pending["proposed_rate"]
                if previous != rate:
                    cur.execute("""INSERT INTO timesheet_individual_rates(user_id,hourly_rate,updated_by)
                        VALUES (%s,%s,%s) ON CONFLICT(user_id) DO UPDATE SET
                        hourly_rate=EXCLUDED.hourly_rate,updated_by=EXCLUDED.updated_by,
                        revision=timesheet_individual_rates.revision+1,updated_at=NOW()""",
                        (pending["user_id"],rate,actor))
                    cur.execute("""INSERT INTO timesheet_rate_history(user_id,previous_rate,new_rate,actor_id,request_id)
                        VALUES (%s,%s,%s,%s,%s)""",(pending["user_id"],previous,rate,actor,request_id))
            cur.execute("""UPDATE timesheet_rate_requests SET status=%s,decided_by=%s,
                decided_at=NOW(),decision_comment=%s WHERE id=%s""",(decision,actor,comment,request_id))
            return 200


@routes.post('/api/timesheet/rate-requests/{request_id}/decision')
async def handle_decide_rate_request(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    if not _can_set_individual_rate(user):
        return denied(403)
    try:
        request_id = int(request.match_info["request_id"])
        data = await request.json()
        decision = data["decision"]
        comment = data.get("comment","")
        if not 0 < request_id < 2**63 or decision not in ("approved","rejected"):
            raise ValueError()
        if not isinstance(comment,str) or len(comment.strip()) > 2000:
            raise ValueError()
        if decision == "rejected" and not comment.strip():
            raise ValueError()
    except (ValueError,TypeError,KeyError,AttributeError):
        return web.json_response({"error":"Некорректное решение"},status=400)
    status = await _run(_sync_decide_rate_request,user["user_id"],request_id,decision,comment.strip())
    return web.json_response({"ok":status == 200},status=status,headers={"Cache-Control":"no-store"})


def _sync_rate_records(actor, kind):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE user_id=%s", (actor,))
            user = cur.fetchone()
            if not user or user.get("is_fired") or _private_guest(user) or not (_can_set_individual_rate(user) or _is_tu(user)):
                return None
            if kind == "requests":
                sql = """SELECT q.id,q.user_id,u.full_name,u.restaurant_key,
                    q.proposed_rate::text AS proposed_rate,q.reason,q.status,
                    q.requested_by,q.created_at::text AS created_at,q.decided_by,
                    q.decided_at::text AS decided_at,q.decision_comment,
                    ir.hourly_rate::text AS current_rate
                    FROM timesheet_rate_requests q JOIN users u ON u.user_id=q.user_id
                    LEFT JOIN timesheet_individual_rates ir ON ir.user_id=u.user_id
                    LEFT JOIN restaurants r ON r.key=u.restaurant_key"""
                order = " ORDER BY (q.status='pending') DESC,q.id DESC"
            else:
                sql = """SELECT h.id,h.user_id,u.full_name,u.restaurant_key,
                    h.previous_rate::text AS previous_rate,h.new_rate::text AS new_rate,
                    h.actor_id,h.request_id,h.created_at::text AS created_at
                    FROM timesheet_rate_history h JOIN users u ON u.user_id=h.user_id
                    LEFT JOIN restaurants r ON r.key=u.restaurant_key"""
                order = " ORDER BY h.id DESC"
            params = []
            if not _can_set_individual_rate(user):
                sql += """ WHERE r.territory_manager_id=%s
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id = """ + (
                        "q.requested_by OR g.user_id=q.decided_by)" if kind == "requests" else "h.actor_id)"
                    )
                params.append(actor)
            cur.execute(sql + order + " LIMIT 500", params)
            return [dict(row) for row in cur.fetchall()]


@routes.get('/api/timesheet/rate-requests')
@routes.get('/api/timesheet/rate-history')
async def handle_rate_records(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    kind = "requests" if request.path.endswith("/rate-requests") else "history"
    rows = await _run(_sync_rate_records,user["user_id"],kind)
    if rows is None:
        return denied(403)
    return web.json_response({kind:rows},headers={"Cache-Control":"no-store"})


def _sync_rate_employees(actor):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE user_id=%s", (actor,))
            user = cur.fetchone()
            manage = _can_set_individual_rate(user)
            if not user or user.get("is_fired") or _private_guest(user) or not (manage or _is_tu(user)):
                return None
            sql = """SELECT u.user_id,u.full_name,u.position,u.restaurant_key,u.personnel_number,
                r.name AS restaurant_name,u.payment_type,
                ir.hourly_rate::text AS individual_rate,
                COALESCE(ir.hourly_rate, 0)::text AS rate
                FROM users u LEFT JOIN restaurants r ON r.key=u.restaurant_key
                LEFT JOIN timesheet_individual_rates ir ON ir.user_id=u.user_id
                WHERE NOT COALESCE(u.is_fired,FALSE) AND u.login IS NOT NULL"""
            params = []
            if not manage:
                sql += """ AND r.territory_manager_id=%s AND lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость'
                    AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)"""
                params.append(actor)
            cur.execute(sql+" ORDER BY r.name,u.full_name,u.user_id",params)
            return {"employees":[dict(row) for row in cur.fetchall()],
                    "can_manage":manage,"can_request":bool(_is_tu(user) or user.get("is_super_admin"))}


@routes.get('/api/timesheet/rate-employees')
async def handle_rate_employees(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    result = await _run(_sync_rate_employees,user["user_id"])
    if result is None:
        return denied(403)
    return web.json_response(result,headers={"Cache-Control":"no-store"})


def _kol_scope(cursor, restaurant):
    cursor.execute("SELECT key FROM restaurants WHERE %s IS NULL OR key = %s ORDER BY key",
                   (restaurant, restaurant))
    return [row["key"] for row in cursor.fetchall()]


def _sync_kol_report(periods, restaurant):
    from utils.attendance_kol import load_period

    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        keys = _kol_scope(cur, restaurant)
        if restaurant and not keys:
            return None
        return [load_period(cur, start, end, keys, all_restaurants=restaurant is None)
                for start, end in periods]


def _kol_date_range(data):
    if not isinstance(data, dict):
        raise ValueError
    start, end = (date.fromisoformat(data[key]) for key in ("date_from", "date_to"))
    if not 0 <= (end - start).days <= 366:
        raise ValueError
    return start, end


def _kol_excel(periods):
    workbook = Workbook()
    for index, period in enumerate(periods):
        sheet = workbook.active if index == 0 else workbook.create_sheet()
        sheet.title = "КОЛ" if index == 0 else "Сравнение"
        sheet.append(["Период", period["start"], period["end"]])
        sheet.append(["Выплаты без ресторана", period["unattributed"]["count"], period["unattributed"]["amount"]])
        sheet.append(["Объект", "Товарооборот", "Выплаты", "КОЛ, %", "План, %", "Отклонение, п. п.", "Отклонение, ₽"])
        fields = ["turnover", "paid", "percentage", "planned_percentage", "difference_pp", "difference_rubles"]
        for item in period["restaurants"]:
            sheet.append([item["name"], *(item[key] for key in fields)])
            sheet.cell(sheet.max_row, 1).data_type = "s"
        for item in period["territories"]:
            sheet.append([f"Территория ТУ №{item['territory_manager_id']}" if item["territory_manager_id"] else "Без территории",
                          *(item[key] for key in fields)])
        sheet.append(["Итого", *(period["total"][key] for key in fields)])
        for cell in sheet[3]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="12664E")
        for row in sheet.iter_rows(min_row=4, min_col=2):
            for cell in row:
                cell.number_format = "#,##0.00"
        for column in "ABCDEFG":
            sheet.column_dimensions[column].width = 26
        sheet.freeze_panes = "B4"
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


@routes.post("/api/timesheet/kol")
@routes.post("/api/timesheet/kol/excel")
async def handle_timesheet_kol(request):
    from decimal import Decimal

    user, err = await _timesheet_user(request)
    if err or not operations_admin(user):
        return denied(err or 403)
    try:
        body = await request.json()
        periods = [_kol_date_range(body)]
        comparison = body.get("comparison")
        if comparison is not None:
            periods.append(_kol_date_range(comparison))
        restaurant = body.get("restaurant_key") or None
        if restaurant is not None and (not isinstance(restaurant, str) or len(restaurant) > 255):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        return web.json_response({"error": "Укажите корректный период до 367 дней и ресторан"}, status=400)
    result = await _run(_sync_kol_report, periods, restaurant)
    if result is None:
        return web.json_response({"error": "Ресторан не найден"}, status=404)
    if request.path.endswith("/excel"):
        return web.Response(body=_kol_excel(result), headers={
            "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "Content-Disposition": 'attachment; filename="WOKKER_KOL.xlsx"',
            "Cache-Control": "no-store",
        })
    return web.json_response({"periods": result}, dumps=lambda value: json.dumps(
        value, default=lambda item: str(item) if isinstance(item, Decimal) else item.isoformat()),
        headers={"Cache-Control": "no-store"})


def _sync_add_kol_plan(actor, restaurant, effective, percentage):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO timesheet_kol_plans(restaurant_key,effective_from,percentage,created_by)
            SELECT key,%s,%s,%s FROM restaurants WHERE key=%s
            ON CONFLICT (restaurant_key,effective_from) DO NOTHING
        """, (effective, percentage, actor, restaurant))
        return cur.rowcount == 1


@routes.post("/api/timesheet/kol/plans")
async def handle_timesheet_kol_plan(request):
    from decimal import Decimal, InvalidOperation

    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    try:
        body = await request.json()
        restaurant = body["restaurant_key"]
        effective = date.fromisoformat(body["effective_from"])
        raw = body["percentage"]
        if not isinstance(raw, str) or not re.fullmatch(r"\d{1,3}(?:\.\d{1,4})?", raw):
            raise ValueError
        percentage = Decimal(raw)
        if not 0 <= percentage <= 100 or not isinstance(restaurant, str) or not 1 <= len(restaurant) <= 255:
            raise ValueError
    except (ValueError, TypeError, KeyError, InvalidOperation):
        return web.json_response({"error": "Укажите ресторан, дату и план от 0 до 100%"}, status=400)
    if not await _run(_sync_add_kol_plan, user["user_id"], restaurant, effective, percentage):
        return web.json_response({"error": "Ресторан отсутствует или план на эту дату уже записан"}, status=409)
    return web.json_response({"ok": True}, status=201)


def _sync_unattributed_kol_payouts(before):
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT p.id, p.user_id, u.full_name, p.payment_date, p.amount
            FROM payments p
            LEFT JOIN users u ON u.user_id=p.user_id
            LEFT JOIN timesheet_kol_payment_locations l ON l.payment_id=p.id
            WHERE p.status='approved' AND p.record_type='payout'
              AND p.payment_date IS NOT NULL AND l.payment_id IS NULL AND p.id < %s
            ORDER BY p.id DESC LIMIT 51
        """, (before,))
        rows = cur.fetchall()
        return {"payments": rows[:50], "next_before": rows[49]["id"] if len(rows) > 50 else None}


@routes.get("/api/timesheet/kol/attribution")
async def handle_timesheet_kol_unattributed(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    try:
        before = int(request.query.get("before", 2**31))
        if not 1 <= before <= 2**31:
            raise ValueError
    except ValueError:
        return web.json_response({"error": "Некорректный номер выплаты"}, status=400)
    from decimal import Decimal
    result = await _run(_sync_unattributed_kol_payouts, before)
    return web.json_response(result, dumps=lambda value: json.dumps(
        value, default=lambda item: str(item) if isinstance(item, Decimal) else item.isoformat()),
        headers={"Cache-Control": "no-store"})


def _sync_kol_attribute(actor, restaurant, payment_id, reason):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO timesheet_kol_payment_locations(payment_id, restaurant_key, created_by, reason)
            SELECT p.id, r.key, %s, %s FROM payments p CROSS JOIN restaurants r
            WHERE p.id=%s AND p.status='approved' AND p.record_type='payout'
              AND p.payment_date IS NOT NULL AND r.key=%s
            ON CONFLICT (payment_id) DO NOTHING
        """, (actor, reason, payment_id, restaurant))
        return cur.rowcount == 1


@routes.post("/api/timesheet/kol/attribution")
async def handle_timesheet_kol_attribution(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    try:
        body = await request.json()
        payment_id = body["payment_id"]
        restaurant = body["restaurant_key"]
        reason = body["reason"].strip() if isinstance(body["reason"], str) else ""
        if type(payment_id) is not int or not 0 < payment_id < 2**31 or not reason or len(reason) > 1000:
            raise ValueError
        if not isinstance(restaurant, str) or not 1 <= len(restaurant) <= 255:
            raise ValueError
    except (TypeError, KeyError, ValueError):
        return web.json_response({"error": "Укажите выплату, ресторан и основание"}, status=400)
    if not await _run(_sync_kol_attribute, user["user_id"], restaurant, payment_id, reason):
        return web.json_response({"error": "Выплата не найдена, не проведена или уже сопоставлена"}, status=409)
    return web.json_response({"ok": True}, status=201)


@routes.get("/api/timesheet/kol/plans")
async def handle_timesheet_kol_plan_history(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    restaurant = request.query.get("restaurant_key", "")
    if not 1 <= len(restaurant) <= 255:
        return web.json_response({"error": "Выберите ресторан"}, status=400)

    def load():
        with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT effective_from::text, percentage::text, created_by, created_at::text
                FROM timesheet_kol_plans WHERE restaurant_key=%s
                ORDER BY effective_from DESC
            """, (restaurant,))
            return cur.fetchall()

    return web.json_response({"plans": await _run(load)}, headers={"Cache-Control": "no-store"})
