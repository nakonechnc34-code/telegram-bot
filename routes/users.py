from aiohttp import web
from psycopg2.extras import RealDictCursor, Json
from psycopg2 import Error as DatabaseError, sql
from config import LOGIN_RE, SESSION_TTL_DAYS
from db import get_conn, _run
from utils.auth_helpers import get_admin_user, denied, require_perm, _is_tu, _sync_get_tu_rests, _is_hr_or_super, is_operations_position, operations_admin
from utils.security import hash_password
from utils import employee_first_login as first
from routes.medbooks import _can_read_medbooks, compute_medbook_status, _sync_get_medbook_refs
from utils.common import safe_int, generate_login_for

routes = web.RouteTableDef()


def _additional_restaurants(value):
    if (not isinstance(value,list) or len(value)>30 or any(
            not isinstance(key,str) or not key or len(key)>100
            or key!=key.strip() or not key.isprintable() for key in value)
            or len(set(value))!=len(value)):
        raise ValueError("invalid_mobile_restaurants")
    return value


def _mobile_assignment_error(cur, primary, keys, office, position, actor=None):
    if not keys:
        return None
    if office or not primary or primary in keys or _private_guest_position(position):
        return "invalid_mobile_restaurants"
    requested = [primary,*keys]
    cur.execute("""SELECT key,territory_manager_id FROM restaurants
        WHERE key=ANY(%s) AND COALESCE(force_status,'open') NOT IN ('closed','temporarily_closed','temporary_closed')
        AND lower(btrim(key))<>'office' AND lower(btrim(name))<>'офис' ORDER BY key FOR SHARE""",(requested,))
    locations = {row[0]:row[1] for row in cur.fetchall()}
    if len(locations)!=len(requested) or not locations.get(primary) or len(set(locations.values()))!=1:
        return "mobile_restaurants_require_same_territory"
    if actor is not None and _is_tu(actor) and locations[primary]!=actor["user_id"]:
        return "forbidden"
    return None


def validate_user_create_data(body):
    if not isinstance(body, dict):
        return None, "invalid_json"
    full_name = (body.get("full_name") or "").strip()
    password = body.get("password") or ""
    if not full_name or len(full_name) > 100:
        return None, "invalid_full_name"
    initial = body.get("first_login", False)
    if type(initial) is not bool:
        return None, "invalid_data"
    if initial:
        if password:
            return None, "invalid_first_login"
    elif not isinstance(password, str) or len(password) < 6:
        return None, "invalid_password"
    office_employee = body.get("office_employee", False)
    if type(office_employee) is not bool:
        return None, "invalid_office_employee"
    restaurant_key = (body.get("restaurant_key") or body.get("restaurant") or "")[:100]
    if office_employee and restaurant_key:
        return None, "office_employee_requires_no_restaurant"
    try:
        extra = _additional_restaurants(body.get("additional_restaurant_keys",[]))
    except ValueError as exc:
        return None,str(exc)
    if extra and (office_employee or not restaurant_key or restaurant_key in extra or _private_guest_position(body.get("position"))):
        return None,"invalid_mobile_restaurants"
    payment_type = body.get("payment_type") or "hourly"
    if payment_type not in ('hourly', 'fixed'):
        return None, "invalid_payment_type"
    citizenship_id = body.get("citizenship_id")
    if citizenship_id == "":
        citizenship_id = None
    elif citizenship_id is not None:
        try:
            citizenship_id = int(citizenship_id)
        except (ValueError, TypeError):
            return None, "invalid_citizenship_id"
    return {
        "full_name": full_name,
        "password": password,
        "first_login": initial,
        "personnel_number": (body.get("personnel_number") or "").strip()[:50],
        "phone": (body.get("phone") or "")[:50],
        "birth_date": (body.get("birth_date") or "")[:20],
        "position": (body.get("position") or "")[:100],
        "restaurant_key": restaurant_key,
        "office_employee": office_employee,
        "additional_restaurant_keys": extra,
        "is_certified": bool(body.get("is_certified")),
        "hire_date": (body.get("hire_date") or "")[:20],
        "citizenship_id": citizenship_id,
        "payment_type": payment_type,
    }, None


def _private_guest_position(position):
    return (position or "").strip().casefold() == "тайный гость"


# Current ownership is enforced in the same statement as the employee read;
# reject malformed or cross-territory mobile assignments instead of leaking keys.
_TU_USER_SCOPE = """r.territory_manager_id = %s
    AND NOT COALESCE(u.office_employee,FALSE)
    AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
    AND NOT EXISTS (
        SELECT 1 FROM unnest(COALESCE(u.additional_restaurant_keys, ARRAY[]::text[])) k(key)
        LEFT JOIN restaurants x ON x.key=k.key
        WHERE x.territory_manager_id IS DISTINCT FROM r.territory_manager_id
           OR lower(btrim(x.key))='office' OR lower(btrim(x.name))='офис')"""


def _sync_list_users(search="", fired=False, tu_rests=None, include_guests=False, tu_id=None):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            base = """SELECT u.user_id, u.login, u.full_name, u.personnel_number, u.phone, u.birth_date, u.position, u.restaurant_key, r.name AS restaurant_name,
                       u.additional_restaurant_keys,
                       ARRAY(SELECT other.name FROM restaurants other
                             WHERE other.key=ANY(u.additional_restaurant_keys)
                               AND other.territory_manager_id=r.territory_manager_id
                               AND COALESCE(r.force_status,'open') NOT IN ('closed','temporarily_closed','temporary_closed')
                               AND COALESCE(other.force_status,'open') NOT IN ('closed','temporarily_closed','temporary_closed')
                               AND lower(btrim(other.key))<>'office' AND lower(btrim(other.name))<>'офис'
                             ORDER BY other.name,other.key) AS additional_restaurant_names,
                       (u.office_employee OR COALESCE(lower(btrim(r.key)) = 'office' OR lower(btrim(r.name)) = 'офис', FALSE)) AS office_employee,
                       COALESCE(u.is_admin, FALSE) AS is_admin, COALESCE(u.is_super_admin, FALSE) AS is_super_admin,
                       COALESCE(u.is_fired, FALSE) AS is_fired, COALESCE(u.is_certified, FALSE) AS is_certified,
                       u.medbook, u.created_at, u.last_seen_at, u.fired_at, u.fired_by,
                       u.hire_date, u.citizenship_id, c.name AS citizenship_name, u.payment_type
                FROM users u LEFT JOIN restaurants r ON u.restaurant_key = r.key
                LEFT JOIN citizenships c ON u.citizenship_id = c.id
                WHERE COALESCE(u.is_fired, FALSE) = %s AND u.login IS NOT NULL"""
            params = [bool(fired)]
            if not include_guests:
                base += " AND lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость'"
            if tu_id is not None:
                base += " AND " + _TU_USER_SCOPE
                params.append(tu_id)
            elif tu_rests is not None:
                if not tu_rests:
                    return []
                base += " AND u.restaurant_key = ANY(%s)"
                params.append(tu_rests)
            if search:
                base += " AND (LOWER(COALESCE(u.full_name,'')) LIKE %s OR LOWER(COALESCE(u.login,'')) LIKE %s OR COALESCE(u.phone,'') LIKE %s OR CAST(u.user_id AS TEXT) LIKE %s OR LOWER(COALESCE(u.personnel_number,'')) LIKE %s)"
                s = f"%{search.lower()}%"
                params.extend([s, s, f"%{search}%", f"%{search}%", s])
            base += " ORDER BY u.user_id DESC"
            cur.execute(base, params)
            return [dict(r) for r in cur.fetchall()]


def _sync_get_user_by_id(user_id, tu_id=None):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """SELECT u.user_id, u.login, u.full_name, u.personnel_number, u.phone, u.birth_date, u.position, u.restaurant_key, r.name AS restaurant_name,
                       u.additional_restaurant_keys,
                       ARRAY(SELECT other.name FROM restaurants other
                             WHERE other.key=ANY(u.additional_restaurant_keys)
                               AND other.territory_manager_id=r.territory_manager_id
                               AND COALESCE(r.force_status,'open') NOT IN ('closed','temporarily_closed','temporary_closed')
                               AND COALESCE(other.force_status,'open') NOT IN ('closed','temporarily_closed','temporary_closed')
                               AND lower(btrim(other.key))<>'office' AND lower(btrim(other.name))<>'офис'
                             ORDER BY other.name,other.key) AS additional_restaurant_names,
                       (u.office_employee OR COALESCE(lower(btrim(r.key)) = 'office' OR lower(btrim(r.name)) = 'офис', FALSE)) AS office_employee,
                       COALESCE(u.is_admin, FALSE) AS is_admin, COALESCE(u.is_super_admin, FALSE) AS is_super_admin,
                       COALESCE(u.is_fired, FALSE) AS is_fired, COALESCE(u.is_certified, FALSE) AS is_certified,
                       u.created_at, u.last_seen_at, u.fired_at, u.fired_by, u.permissions,
                       u.hire_date, u.citizenship_id, c.name AS citizenship_name, u.payment_type
                FROM users u LEFT JOIN restaurants r ON u.restaurant_key = r.key
                LEFT JOIN citizenships c ON u.citizenship_id = c.id WHERE u.user_id = %s"""
                + (" AND " + _TU_USER_SCOPE + " AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'"
                   if tu_id is not None else ""),
                (user_id, tu_id) if tu_id is not None else (user_id,)
            )
            row = cur.fetchone()
            return dict(row) if row else None


async def _check_admin_can_manage_user(admin, target_uid):
    target = await _run(_sync_get_user_by_id, target_uid)
    if not target:
        return False
    if _private_guest_position(target.get("position")) and not _is_hr_or_super(admin):
        return False
    if operations_admin(admin):
        return True
    if _is_tu(admin):
        allowed_rests = await _run(_sync_get_tu_rests, admin["user_id"])
        return bool(allowed_rests) and target.get("restaurant_key") in allowed_rests
    return False


@routes.post('/api/admin/users')
async def handle_admin_users(request):
    user, err = await get_admin_user(request)
    if err:
        return denied(err)
    try:
        body = await request.json()
    except Exception:
        body = {}
    search = (body.get("search") or "").strip()
    fired = bool(body.get("fired"))
    territorial = _is_tu(user)
    if territorial:
        users = await _run(_sync_list_users, search, fired, None, False, user["user_id"])
        for item in users:
            item.pop("fired_by", None)
    else:
        users = await _run(_sync_list_users, search, fired, None, _is_hr_or_super(user))

    can_read_medbooks = not territorial and _can_read_medbooks(user)
    if can_read_medbooks:
        doctors, tests, vaccines = await _run(_sync_get_medbook_refs)
    for u in users:
        mb = u.pop("medbook", None) or {}
        if not can_read_medbooks or u.get("is_admin"):
            u["medbook_status"] = "—"
        else:
            u["medbook_status"] = compute_medbook_status(mb, doctors, tests, vaccines, u.get("citizenship_id"))

    return web.json_response({"users": users})


def _lock_tu_actor(cur, actor, perm):
    """Revalidate the direct grant inside the write transaction."""
    from utils.auth_helpers import territory_admin_allowed, _sync_user_has_perm
    cur.execute("""SELECT user_id,position,is_admin,is_super_admin,is_fired,permissions
        FROM users WHERE user_id=%s FOR SHARE""", (actor["user_id"],))
    row = cur.fetchone()
    if not row:
        return False
    current = dict(zip(("user_id","position","is_admin","is_super_admin","is_fired","permissions"), row))
    return territory_admin_allowed(current) and _sync_user_has_perm(current, perm)


def _lock_tu_restaurants(cur, actor, primary, extra, require_open=False):
    if not primary or not isinstance(extra, list) or any(not isinstance(k, str) for k in extra):
        return False
    requested = sorted(set([primary, *extra]))
    cur.execute("""SELECT key FROM restaurants WHERE key=ANY(%s) AND territory_manager_id=%s
        AND lower(btrim(key))<>'office' AND lower(btrim(name))<>'офис'
        AND (NOT %s OR COALESCE(force_status,'open') NOT IN ('closed','temporarily_closed','temporary_closed'))
        ORDER BY key FOR SHARE""", (requested, actor["user_id"], require_open))
    return {row[0] for row in cur.fetchall()} == set(requested)


def _sync_create_user(data, existing_logins, admin_id=None, actor=None, temporary=None):
    full_name = data["full_name"]
    login = generate_login_for(full_name, existing_logins)
    restaurant_key = data.get("restaurant_key") or ""
    if restaurant_key:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT key FROM restaurants WHERE key = %s AND COALESCE(force_status, 'open') <> 'closed' AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'", (restaurant_key,))
                if not cur.fetchone():
                    return None, "invalid_restaurant"
    pw_hash = first.PENDING_PASSWORD if temporary else hash_password(data["password"])
    with get_conn() as conn:
        extra = data.get("additional_restaurant_keys",[])
        # The shared workplace validator reads tuple rows. Keep its locks in the
        # same transaction as the INSERT, whose result needs a named cursor.
        with conn.cursor() as validation_cursor:
            if _is_tu(actor) and (not _lock_tu_actor(validation_cursor, actor, "users_create")
                                  or not _lock_tu_restaurants(validation_cursor, actor, restaurant_key, extra, require_open=True)):
                return None, "forbidden"
            error = _mobile_assignment_error(validation_cursor,restaurant_key,extra,data.get("office_employee"),data.get("position"),actor)
            if error:
                return None,error
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            try:
                cur.execute(
                    """INSERT INTO users (login, password_hash, full_name, personnel_number, phone, birth_date, position, restaurant_key, is_certified, hire_date, citizenship_id, payment_type, office_employee, additional_restaurant_keys, permissions)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                    (
                        login, pw_hash, full_name, data.get("personnel_number", ""),
                        data.get("phone", ""), data.get("birth_date", ""), data.get("position", ""),
                        restaurant_key, data.get("is_certified", False), data.get("hire_date", ""),
                        data.get("citizenship_id"), data.get("payment_type", "hourly"), data.get("office_employee", False),
                        extra, Json({"control_access": True} if _private_guest_position(data.get("position")) else {})
                    )
                )
            except Exception as e:
                conn.rollback()
                return None, f"insert_failed:{str(e)[:100]}"
            new_user = dict(cur.fetchone())
            if temporary:
                first.install(cur, new_user["user_id"], login, temporary)
            cur.execute(
                "INSERT INTO admin_audit (admin_id, action, target_type, target_id, details) VALUES (%s,%s,%s,%s,%s)",
                (admin_id, "user_create", "user", str(new_user["user_id"]), f"login={login}")
            )
    return new_user, None


def _sync_get_all_logins():
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT LOWER(login) FROM users WHERE login IS NOT NULL")
            return set(r[0] for r in cur.fetchall())


@routes.post('/api/admin/user/first-login-mode')
async def handle_first_login_mode(request):
    from routes.portal_session import is_portal_same_origin

    actor, error = await get_admin_user(request)
    if error:
        return denied(error)
    permission_error = require_perm(actor, "users_create")
    if permission_error:
        return permission_error
    from utils.auth_helpers import portal_admin_request

    return web.json_response({"enabled": first.enabled() and portal_admin_request(request)
                                           and is_portal_same_origin(request)},
                             headers={"Cache-Control": "no-store"})


@routes.post('/api/admin/user/create')
async def handle_admin_user_create(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "users_create")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    data, err = validate_user_create_data(body)
    if err:
        return web.json_response({"error": err}, status=400)
    if _private_guest_position(data.get("position")) and not _is_hr_or_super(admin):
        return denied(403)
    if is_operations_position(data.get("position")) and not admin.get("is_super_admin"):
        return denied(403)
    if data["office_employee"] and _is_tu(admin):
        return denied(403)
    if _is_tu(admin):
        allowed_rests = await _run(_sync_get_tu_rests, admin["user_id"])
        rest_key = data.get("restaurant_key") or ""
        if not rest_key or not allowed_rests or rest_key not in allowed_rests:
            return web.json_response({"error": "forbidden_restaurant"}, status=403)
    temporary = None
    from routes.portal_session import is_portal_same_origin
    from utils.auth_helpers import portal_admin_request

    enabled_here = first.enabled() and portal_admin_request(request) and is_portal_same_origin(request)
    if enabled_here and not data.get("first_login"):
        return web.json_response({"error": "temporary_password_required"}, status=400)
    if data.get("first_login"):
        if not enabled_here:
            return web.json_response({"error": "first_login_unavailable"}, status=403)
        temporary = first.issue()
    existing_logins = await _run(_sync_get_all_logins)
    if temporary:
        new_user, err_code = await _run(_sync_create_user, data, existing_logins,
                                       admin["user_id"], admin, temporary)
    else:
        new_user, err_code = await _run(_sync_create_user, data, existing_logins, admin["user_id"], admin)
    if err_code == "forbidden":
        return denied(403)
    if err_code:
        return web.json_response({"error": err_code}, status=400)
    new_user.pop("password_hash", None)
    answer = {"ok": True, "user": new_user}
    if temporary:
        answer["first_login"] = {"temporary_password": temporary, "hours": 72}
    return web.json_response(answer, headers={"Cache-Control": "no-store"})


@routes.post('/api/admin/user/get')
async def handle_admin_user_get(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    uid = safe_int(body.get("user_id"))
    if uid <= 0:
        return web.json_response({"error": "invalid_id"}, status=400)

    territorial = _is_tu(admin)
    if territorial:
        user = await _run(_sync_get_user_by_id, uid, admin["user_id"])
        if not user:
            return denied(403)
        user.pop("permissions", None)
        user.pop("fired_by", None)
    else:
        if not await _check_admin_can_manage_user(admin, uid):
            return denied(403)
        user = await _run(_sync_get_user_by_id, uid)
        if not user:
            return web.json_response({"error": "not_found"}, status=404)
    from routes.portal_session import is_portal_same_origin
    from utils.auth_helpers import portal_admin_request

    reset_enabled = (not territorial and first.enabled() and portal_admin_request(request) and is_portal_same_origin(request)
                     and require_perm(admin, "users_edit") is None
                     and _can_reset_employee(admin, user))
    return web.json_response({"user": user, "password_reset_enabled": reset_enabled,
                              "legacy_password_edit_allowed": not territorial and _legacy_password_edit_allowed(admin, user)},
                             headers={"Cache-Control": "no-store"})


def _legacy_password_edit_allowed(actor, target):
    """Describe the existing password-update guard; never authorize a mutation."""
    if not actor or not target or require_perm(actor, "users_edit") is not None:
        return False
    if first.enabled() and not target.get("is_super_admin"):
        return False
    if actor.get("is_super_admin"):
        return True
    return not (target.get("is_super_admin") or target.get("is_admin")
                or is_operations_position(target.get("position")))


def _can_reset_employee(actor, target):
    if (not actor or not target or target.get("is_fired") or target.get("is_super_admin")
            or actor["user_id"] == target["user_id"]
            or not LOGIN_RE.fullmatch(target.get("login") or "")):
        return False
    if not actor.get("is_super_admin") and not first.delegated_resets_enabled():
        return False
    if (target.get("is_admin") or is_operations_position(target.get("position"))) and not actor.get("is_super_admin"):
        return False
    if _private_guest_position(target.get("position")) and not _is_hr_or_super(actor):
        return False
    return True


def _sync_reset_employee_password(actor_id, target_id, session_key, temporary):
    from utils.auth_helpers import portal_admin_allowed, _sync_user_has_perm

    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        # Keep a consistent order when two authorized administrators reset accounts concurrently.
        cur.execute("""SELECT user_id,login,restaurant_key,position,is_admin,is_super_admin,is_fired,permissions
                      FROM users WHERE user_id=ANY(%s) ORDER BY user_id FOR UPDATE""", ([actor_id,target_id],))
        rows = {r["user_id"]: r for r in cur.fetchall()}
        actor, target = rows.get(actor_id), rows.get(target_id)
        if not (portal_admin_allowed(actor) and _sync_user_has_perm(actor, "users_edit")
                and _can_reset_employee(actor, target)):
            return None
        if _is_tu(actor):
            cur.execute("SELECT key FROM restaurants WHERE key=%s AND territory_manager_id=%s FOR SHARE",
                        (target["restaurant_key"], actor_id))
            if cur.fetchone() is None:
                return None
        elif not operations_admin(actor):
            return None
        cur.execute("""SELECT user_id FROM web_sessions WHERE token=%s AND user_id=%s
                        AND last_used_at>clock_timestamp()-%s::integer*interval '1 day' FOR SHARE""",
                    (session_key, actor_id, SESSION_TTL_DAYS))
        if cur.fetchone() is None:
            return None
        cur.execute("UPDATE users SET password_hash=%s WHERE user_id=%s", (first.PENDING_PASSWORD, target_id))
        cur.execute("DELETE FROM wokker_employee_first_login WHERE user_id=%s", (target_id,))
        first.install(cur, target_id, target["login"], temporary)
        first.revoke_password_sessions(cur, target_id)
        cur.execute("""INSERT INTO admin_audit(admin_id,action,target_type,target_id,details)
                       VALUES (%s,'employee_password_reset','user',%s,'')""", (actor_id, str(target_id)))
        return target["login"]


@routes.post('/api/admin/user/password-reset')
async def handle_admin_reset_employee_password(request):
    from routes.portal_session import _request_db_key, is_portal_same_origin
    from utils.auth_helpers import portal_admin_request

    headers = {"Cache-Control": "no-store"}
    if not first.enabled():
        return web.json_response({"error":"first_login_unavailable"}, status=404,headers=headers)
    if not portal_admin_request(request) or not is_portal_same_origin(request):
        return denied(403)
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "users_edit")
    if perm_err:
        return perm_err
    session_key = _request_db_key(request)
    if not session_key:
        return denied(401)
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return web.json_response({"error":"invalid_json"}, status=400,headers=headers)
    uid = body.get("user_id") if isinstance(body,dict) and set(body)=={"user_id"} else None
    if type(uid) is not int or not 1<=uid<2**63:
        return web.json_response({"error":"invalid_id"}, status=400,headers=headers)
    temporary = first.issue()
    try:
        login = await _run(_sync_reset_employee_password, admin["user_id"], uid, session_key, temporary)
    except DatabaseError:
        return web.json_response({"error":"password_reset_unavailable"}, status=503,headers=headers)
    if login is None:
        return denied(403)
    return web.json_response({"ok":True,"login":login,
                              "first_login":{"temporary_password":temporary,"hours":72}},headers=headers)


def _sync_update_user(uid, updates, actor=None):
    allowed_simple = {
        "full_name", "phone", "birth_date", "position",
        "is_certified", "hire_date", "citizenship_id", "payment_type", "personnel_number"
    }
    if "payment_type" in updates and updates["payment_type"] not in ('hourly', 'fixed'):
        return "invalid_payment_type"
    with get_conn() as conn:
        with conn.cursor() as cur:
            if _is_tu(actor):
                # Passwords, rights, privileged identities and office changes
                # have global effects and are not part of this territorial surface.
                if (uid == actor["user_id"] or set(updates) & {"password", "is_admin", "guest_control_access", "office_employee"}
                        or not _lock_tu_actor(cur, actor, "users_edit")):
                    return "forbidden"
                cur.execute("""SELECT restaurant_key,additional_restaurant_keys,
                    COALESCE(is_admin,FALSE),COALESCE(is_super_admin,FALSE),position,COALESCE(office_employee,FALSE)
                    FROM users WHERE user_id=%s FOR UPDATE""", (uid,))
                scoped = cur.fetchone()
                if (not scoped or scoped[2] or scoped[3] or scoped[5]
                        or is_operations_position(scoped[4]) or _private_guest_position(scoped[4])
                        or not _lock_tu_restaurants(cur,actor,scoped[0],scoped[1])):
                    return "forbidden"
                try:
                    next_extra = _additional_restaurants(updates.get("additional_restaurant_keys",scoped[1]))
                except ValueError as exc:
                    return str(exc)
                if not _lock_tu_restaurants(cur,actor,updates.get("restaurant_key",scoped[0]),next_extra):
                    return "forbidden"
            if actor is not None:
                cur.execute("""SELECT position, COALESCE(is_admin,FALSE), COALESCE(is_super_admin,FALSE)
                    FROM users WHERE user_id = %s FOR UPDATE""", (uid,))
                locked = cur.fetchone()
                if not locked:
                    return "not_found"
                if not actor.get("is_super_admin") and (
                    locked[2] or "is_admin" in updates
                    or is_operations_position(updates.get("position"))
                    or (is_operations_position(locked[0]) and "position" in updates)
                    or (locked[1] and "password" in updates)
                    or (_private_guest_position(locked[0]) and not _is_hr_or_super(actor))
                ):
                    return "forbidden"
            # Keep primary assignment and mobile locations in one transaction.
            assignment_changed = any(key in updates for key in ("office_employee","restaurant_key","additional_restaurant_keys"))
            if assignment_changed:
                if "office_employee" in updates and type(updates["office_employee"]) is not bool:
                    return "invalid_office_employee"
                cur.execute("SELECT restaurant_key, office_employee, additional_restaurant_keys, position FROM users WHERE user_id = %s FOR UPDATE", (uid,))
                assignment = cur.fetchone()
                if not assignment:
                    return "not_found"
                previous_restaurant, previous_office, previous_extra, previous_position = assignment
                restaurant_key = updates.get("restaurant_key", previous_restaurant) or ""
                office_employee = updates.get("office_employee", previous_office)
                if office_employee and restaurant_key:
                    if "restaurant_key" in updates:
                        return "office_employee_requires_no_restaurant"
                    restaurant_key = ""
                # Historic assignments may be preserved but not newly assigned as real restaurants.
                if restaurant_key and restaurant_key != previous_restaurant:
                    cur.execute("""SELECT 1 FROM restaurants WHERE key = %s
                        AND COALESCE(force_status, 'open') <> 'closed'
                        AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'""",
                        (restaurant_key,))
                    if not cur.fetchone():
                        return "invalid_restaurant"
                try:
                    extra = _additional_restaurants(updates.get("additional_restaurant_keys",previous_extra))
                except ValueError as exc:
                    return str(exc)
                if (office_employee or not restaurant_key) and "additional_restaurant_keys" not in updates:
                    extra = []
                if ("additional_restaurant_keys" in updates or extra!=previous_extra
                        or restaurant_key!=previous_restaurant or office_employee!=previous_office):
                    error = _mobile_assignment_error(cur,restaurant_key,extra,office_employee,
                                                     updates.get("position",previous_position),actor)
                    if error:
                        return error
            # Serialize role and permission changes for the same employee.
            if "position" in updates or "guest_control_access" in updates:
                cur.execute("SELECT position, COALESCE(is_fired,FALSE), COALESCE(is_super_admin,FALSE) FROM users WHERE user_id = %s FOR UPDATE", (uid,))
                current = cur.fetchone()
                if not current:
                    return "not_found"
                previous_guest = _private_guest_position(current[0])
                effective_guest = _private_guest_position(updates.get("position", current[0]))
                if "guest_control_access" in updates and (type(updates["guest_control_access"]) is not bool or not effective_guest or current[1] or current[2]):
                    return "invalid_guest_control_access"
                if previous_guest and not effective_guest:
                    cur.execute("UPDATE users SET permissions = COALESCE(permissions,'{}'::jsonb) - 'control_access' WHERE user_id = %s", (uid,))
            if assignment_changed:
                cur.execute("UPDATE users SET restaurant_key=%s, office_employee=%s, additional_restaurant_keys=%s WHERE user_id=%s",
                            (restaurant_key,office_employee,extra,uid))
                if actor is not None and extra!=previous_extra:
                    cur.execute("""INSERT INTO admin_audit(admin_id,action,target_type,target_id,details)
                        VALUES (%s,'user_mobile_restaurants','user',%s,%s)""",
                        (actor["user_id"],str(uid),",".join(extra)))
            if _private_guest_position(updates.get("position")):
                cur.execute("UPDATE users SET additional_restaurant_keys='{}' WHERE user_id=%s AND cardinality(additional_restaurant_keys)>0",(uid,))
            for k, v in updates.items():
                if k in allowed_simple:
                    if k == "citizenship_id" and v == "":
                        v = None
                    elif k == "citizenship_id" and v is not None:
                        v = int(v)
                    query = sql.SQL("UPDATE users SET {} = %s WHERE user_id = %s").format(sql.Identifier(k))
                    cur.execute(query, (v, uid))
            if "password" in updates and updates["password"]:
                cur.execute("UPDATE users SET password_hash = %s WHERE user_id = %s", (hash_password(updates["password"]), uid))
                # Password/account lifecycle changes invalidate every independent session store.
                first.revoke_password_sessions(cur, uid)
            if "is_admin" in updates:
                cur.execute("UPDATE users SET is_admin = %s WHERE user_id = %s", (bool(updates["is_admin"]), uid))
                if not updates["is_admin"]:
                    cur.execute("""UPDATE users SET permissions = CASE
                        WHEN lower(btrim(COALESCE(position,''))) = 'тайный гость'
                             AND permissions->'control_access' = 'true'::jsonb
                        THEN '{"control_access":true}'::jsonb ELSE '{}'::jsonb END,
                        is_super_admin = FALSE WHERE user_id = %s""", (uid,))
            if "guest_control_access" in updates:
                if updates["guest_control_access"]:
                    cur.execute("""UPDATE users SET permissions = jsonb_set(COALESCE(permissions,'{}'::jsonb),
                        '{control_access}', 'true'::jsonb, true) WHERE user_id = %s""", (uid,))
                else:
                    cur.execute("UPDATE users SET permissions = COALESCE(permissions,'{}'::jsonb) - 'control_access' WHERE user_id = %s", (uid,))
    return None


@routes.post('/api/admin/user/update')
async def handle_admin_user_update(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "users_edit")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    uid = safe_int(body.get("user_id"))
    if uid <= 0:
        return web.json_response({"error": "invalid_id"}, status=400)

    if not await _check_admin_can_manage_user(admin, uid):
        return web.json_response({"error": "forbidden"}, status=403)

    updates = body.get("updates") or {}
    if not isinstance(updates, dict):
        return web.json_response({"error": "invalid_updates"}, status=400)
    if "control_receipts_view" in updates:
        return web.json_response({"error": "assign_receipts_in_admin_permissions"}, status=400)
    if "guest_control_access" in updates and not _is_hr_or_super(admin):
        return denied(403)
    if "guest_control_access" in updates and type(updates["guest_control_access"]) is not bool:
        return web.json_response({"error": "invalid_guest_control_access"}, status=400)
    if _private_guest_position(updates.get("position")) and not _is_hr_or_super(admin):
        return denied(403)
    target = await _run(_sync_get_user_by_id, uid)
    if not target:
        return web.json_response({"error": "not_found"}, status=404)
    if "guest_control_access" in updates and (not _private_guest_position(updates.get("position", target.get("position"))) or target.get("is_fired") or target.get("is_super_admin")):
        return web.json_response({"error": "invalid_guest_control_access"}, status=400)
    if "is_admin" in updates and type(updates["is_admin"]) is not bool:
        return web.json_response({"error": "invalid_is_admin"}, status=400)
    if "is_admin" in updates and not admin["is_super_admin"]:
        return web.json_response({"error": "forbidden_is_admin"}, status=403)
    if first.enabled() and "password" in updates and not target.get("is_super_admin"):
        return web.json_response({"error":"use_employee_password_reset"}, status=400)
    if target.get("is_super_admin") and not admin["is_super_admin"]:
        return web.json_response({"error": "cannot_edit_super"}, status=403)
    if not admin.get("is_super_admin") and (
        is_operations_position(updates.get("position"))
        or (is_operations_position(target.get("position")) and ("position" in updates or "password" in updates))
        or (target.get("is_admin") and "password" in updates)
    ):
        return denied(403)
    if "restaurant" in updates:
        updates["restaurant_key"] = updates.pop("restaurant")
    if "office_employee" in updates:
        if type(updates["office_employee"]) is not bool:
            return web.json_response({"error": "invalid_office_employee"}, status=400)
        if _is_tu(admin):
            return denied(403)


    if _is_tu(admin) and "restaurant_key" in updates:
        allowed_rests = await _run(_sync_get_tu_rests, admin["user_id"])
        rest_key = updates["restaurant_key"] or ""
        if not rest_key or not allowed_rests or rest_key not in allowed_rests:
            return web.json_response({"error": "forbidden_restaurant"}, status=403)

    err_code = await _run(_sync_update_user, uid, updates, admin)
    if err_code == "forbidden":
        return denied(403)
    if err_code:
        return web.json_response({"error": err_code}, status=400)
    updated = (await _run(_sync_get_user_by_id, uid, admin["user_id"]) if _is_tu(admin)
               else await _run(_sync_get_user_by_id, uid))
    if _is_tu(admin):
        if not updated:
            return denied(403)
        updated.pop("permissions", None)
        updated.pop("fired_by", None)
    return web.json_response({"ok": True, "user": updated})


@routes.post('/api/admin/user/fire')
async def handle_admin_user_fire(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "users_fire")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    uid = safe_int(body.get("user_id"))
    if uid <= 0:
        return web.json_response({"error": "invalid_id"}, status=400)

    if not await _check_admin_can_manage_user(admin, uid):
        return web.json_response({"error": "forbidden"}, status=403)

    target = await _run(_sync_get_user_by_id, uid)
    if not target:
        return web.json_response({"error": "not_found"}, status=404)
    if target.get("is_super_admin"):
        return web.json_response({"error": "cannot_fire_super"}, status=403)
    if target.get("is_admin") and not admin["is_super_admin"]:
        return web.json_response({"error": "cannot_fire_admin"}, status=403)
    if uid == admin["user_id"]:
        return web.json_response({"error": "cannot_fire_self"}, status=403)

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """UPDATE users SET is_fired = TRUE, fired_at = NOW(), fired_by = %s, is_admin = FALSE, is_super_admin = FALSE, permissions = '{}'::jsonb
                    WHERE user_id = %s AND NOT COALESCE(is_super_admin,FALSE)
                      AND (%s OR NOT COALESCE(is_admin,FALSE))
                      AND (%s OR lower(btrim(COALESCE(position,''))) <> 'тайный гость')""",
                    (admin["login"], uid, bool(admin.get("is_super_admin")), _is_hr_or_super(admin))
                )
                if cur.rowcount != 1:
                    return False
                cur.execute(
                    "INSERT INTO admin_audit (admin_id, action, target_type, target_id, details) VALUES (%s,%s,%s,%s,%s)",
                    (admin["user_id"], "user_fire", "user", str(uid), f"by={admin['login']}")
                )
                # Password/account lifecycle changes invalidate every independent session store.
                first.revoke_password_sessions(cur, uid)
                return True

    if not await _run(_sync):
        return denied(403)
    return web.json_response({"ok": True})


@routes.post('/api/admin/user/restore')
async def handle_admin_user_restore(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "users_fire")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    uid = safe_int(body.get("user_id"))
    if uid <= 0:
        return web.json_response({"error": "invalid_id"}, status=400)

    if not await _check_admin_can_manage_user(admin, uid):
        return web.json_response({"error": "forbidden"}, status=403)

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                # A pre-existing fired account may still have old bearer rows.
                # Serialize restoration with issuance and revoke only on a real
                # transition; an idempotent restore of an active account must
                # not invalidate its current legitimate sessions.
                cur.execute("SELECT is_fired FROM users WHERE user_id = %s FOR UPDATE", (uid,))
                previous = cur.fetchone()
                cur.execute("UPDATE users SET is_fired = FALSE, fired_at = NULL, fired_by = NULL WHERE user_id = %s", (uid,))
                if previous is not None and previous[0] is True:
                    first.revoke_password_sessions(cur, uid)
                cur.execute(
                    "INSERT INTO admin_audit (admin_id, action, target_type, target_id, details) VALUES (%s,%s,%s,%s,%s)",
                    (admin["user_id"], "user_restore", "user", str(uid), f"by={admin['login']}")
                )

    await _run(_sync)
    return web.json_response({"ok": True})


def _sync_dashboard_stats(admin):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM users WHERE COALESCE(is_admin, FALSE) = FALSE AND COALESCE(is_fired, FALSE) = FALSE AND login IS NOT NULL")
            active = cur.fetchone()[0] or 0
            cur.execute("SELECT COUNT(*) FROM users WHERE login IS NOT NULL")
            total = cur.fetchone()[0] or 0
            cur.execute("SELECT COUNT(*) FROM users WHERE COALESCE(is_fired, FALSE) = TRUE")
            fired = cur.fetchone()[0] or 0
            cur.execute("SELECT COUNT(*) FROM users WHERE created_at >= NOW() - INTERVAL '7 days' AND COALESCE(is_admin, FALSE) = FALSE AND COALESCE(is_fired, FALSE) = FALSE AND login IS NOT NULL")
            new7 = cur.fetchone()[0] or 0
            cur.execute("SELECT COUNT(*) FROM questions WHERE replied = FALSE")
            questions_open = cur.fetchone()[0] or 0
            cur.execute("SELECT COUNT(*) FROM news WHERE status = 'pending'")
            news_pending = cur.fetchone()[0] or 0
            cur.execute("SELECT COUNT(*) FROM standards WHERE status = 'pending'")
            standards_pending = cur.fetchone()[0] or 0

            mb_alerts = 0
            if _can_read_medbooks(admin):
                doctors, tests, vaccines = _sync_get_medbook_refs()
                query = ("SELECT medbook, citizenship_id FROM users WHERE login IS NOT NULL "
                         "AND COALESCE(is_fired, FALSE) = FALSE AND COALESCE(is_admin, FALSE) = FALSE "
                         "AND COALESCE(is_super_admin, FALSE) = FALSE")
                if not _is_hr_or_super(admin):
                    query += " AND lower(btrim(COALESCE(position, ''))) <> 'тайный гость'"
                params = ()
                if _is_tu(admin):
                    query += (" AND restaurant_key IN "
                              "(SELECT key FROM restaurants WHERE territory_manager_id = %s)")
                    params = (admin["user_id"],)
                cur.execute(query, params)
                for row in cur.fetchall():
                    status = compute_medbook_status(row[0] or {}, doctors, tests, vaccines, row[1])
                    if status in ("invalid", "expiring"):
                        mb_alerts += 1
    return {
        "total": total,
        "active": active,
        "fired": fired,
        "new7": new7,
        "questions_open": questions_open,
        "news_pending": news_pending,
        "standards_pending": standards_pending,
        "medbooks_alert": mb_alerts,
    }


@routes.post('/api/admin/dashboard')
async def handle_admin_dashboard(request):
    user, err = await get_admin_user(request)
    if err:
        return denied(err)
    stats = await _run(_sync_dashboard_stats, user)
    return web.json_response({"stats": stats})


@routes.post('/api/admin/reports')
async def handle_admin_reports(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    stats = await _run(_sync_dashboard_stats, admin)
    return web.json_response({"report": stats})


# ================== БЫСТРЫЙ ДАШБОРД ==================
@routes.post('/api/admin/dashboard/summary')
async def handle_admin_dashboard_summary(request):
    user, err = await get_admin_user(request)
    if err:
        return denied(err)

    def _sync():
        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("""
                    SELECT
                        COUNT(*) FILTER (WHERE COALESCE(is_admin, FALSE) = FALSE AND COALESCE(is_fired, FALSE) = FALSE AND login IS NOT NULL) as active,
                        COUNT(*) FILTER (WHERE login IS NOT NULL) as total,
                        COUNT(*) FILTER (WHERE COALESCE(is_fired, FALSE) = TRUE) as fired,
                        COUNT(*) FILTER (WHERE created_at >= NOW() - INTERVAL '7 days' AND COALESCE(is_admin, FALSE) = FALSE AND COALESCE(is_fired, FALSE) = FALSE AND login IS NOT NULL) as new7
                    FROM users
                """)
                stats = dict(cur.fetchone())

                cur.execute("SELECT COUNT(*) as cnt FROM questions WHERE replied = FALSE")
                stats["questions_open"] = cur.fetchone()["cnt"] or 0
                cur.execute("SELECT q.id, q.text, u.full_name FROM questions q LEFT JOIN users u ON q.user_id = u.user_id WHERE q.replied = FALSE AND (%s OR lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость') ORDER BY q.created_at DESC LIMIT 4", (_is_hr_or_super(user),))
                open_qs = [dict(r) for r in cur.fetchall()]

                cur.execute("SELECT COUNT(*) as cnt FROM news WHERE status = 'pending'")
                stats["news_pending"] = cur.fetchone()["cnt"] or 0
                cur.execute("SELECT id, title FROM news WHERE status = 'pending' ORDER BY created_at DESC LIMIT 2")
                pending_news = [dict(r) for r in cur.fetchall()]

                cur.execute("SELECT COUNT(*) as cnt FROM standards WHERE status = 'pending'")
                stats["standards_pending"] = cur.fetchone()["cnt"] or 0

                guest_filter = "" if _is_hr_or_super(user) else " AND lower(btrim(COALESCE(position, ''))) <> 'тайный гость'"
                new_users_query = ("SELECT user_id, full_name, position, created_at FROM users WHERE login IS NOT NULL "
                                   "AND COALESCE(is_fired, FALSE) = FALSE AND COALESCE(is_admin, FALSE) = FALSE "
                                   "AND COALESCE(is_super_admin, FALSE) = FALSE" + guest_filter)
                new_users_params = ()
                if _is_tu(user):
                    new_users_query += " AND restaurant_key IN (SELECT key FROM restaurants WHERE territory_manager_id = %s)"
                    new_users_params = (user["user_id"],)
                cur.execute(new_users_query + " ORDER BY created_at DESC LIMIT 4", new_users_params)
                new_users = [dict(r) for r in cur.fetchall()]

                total_mb_alerts = 0
                mb_alerts = []
                mb_breakdown = None
                if _can_read_medbooks(user):
                    doctors, tests, vaccines = _sync_get_medbook_refs()
                    mb_breakdown = {"ok": 0, "expiring": 0, "invalid": 0}
                    query = ("SELECT user_id, full_name, medbook, citizenship_id FROM users WHERE login IS NOT NULL "
                             "AND COALESCE(is_fired, FALSE) = FALSE AND COALESCE(is_admin, FALSE) = FALSE "
                             "AND COALESCE(is_super_admin, FALSE) = FALSE")
                    query += guest_filter
                    params = ()
                    if _is_tu(user):
                        query += (" AND restaurant_key IN "
                                  "(SELECT key FROM restaurants WHERE territory_manager_id = %s)")
                        params = (user["user_id"],)
                    cur.execute(query + " ORDER BY user_id", params)
                    prioritized = {"invalid": [], "expiring": []}
                    for employee in cur.fetchall():
                        status = compute_medbook_status(employee["medbook"] or {}, doctors, tests, vaccines, employee.get("citizenship_id"))
                        mb_breakdown[status] += 1
                        if status in prioritized:
                            total_mb_alerts += 1
                            if len(prioritized[status]) < 5:
                                prioritized[status].append({"user_id": employee["user_id"], "full_name": employee["full_name"], "status": status})
                    mb_alerts = (prioritized["invalid"] + prioritized["expiring"])[:5]

                stats["medbooks_alert"] = total_mb_alerts

        return {
            "stats": stats,
            "questions": open_qs,
            "news": pending_news,
            "users": new_users,
            "medbook_alerts": mb_alerts,
            "medbook_breakdown": mb_breakdown,
        }

    data = await _run(_sync)
    return web.json_response(data)


# ================== ДОЛЖНОСТИ ==================
@routes.post('/api/admin/positions')
async def handle_admin_positions(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)

    def _sync():
        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT id, name, is_archived, sort FROM positions ORDER BY sort, name")
                return [dict(r) for r in cur.fetchall()]

    items = await _run(_sync)
    return web.json_response({"positions": items})


@routes.post('/api/admin/position/add')
async def handle_admin_position_add(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "positions_edit")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    name = (body.get("name") or "").strip()
    if not name or len(name) > 100:
        return web.json_response({"error": "invalid_name"}, status=400)

    def _sync():
        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT id FROM positions WHERE LOWER(name) = LOWER(%s)", (name,))
                if cur.fetchone():
                    return "duplicate"
                cur.execute("SELECT COALESCE(MAX(sort), 0) + 1 AS next_sort FROM positions")
                sort_val = cur.fetchone()["next_sort"]
                cur.execute(
                    "INSERT INTO positions (name, sort, is_archived) VALUES (%s, %s, FALSE) RETURNING *",
                    (name, sort_val)
                )
                item = dict(cur.fetchone())
                cur.execute(
                    "INSERT INTO admin_audit (admin_id, action, target_type, target_id, details) VALUES (%s,%s,%s,%s,%s)",
                    (admin["user_id"], "position_add", "position", str(item["id"]), f"name={name}")
                )
                return item

    res = await _run(_sync)
    if res == "duplicate":
        return web.json_response({"error": "duplicate"}, status=409)
    return web.json_response({"ok": True, "item": res})


@routes.post('/api/admin/position/archive')
async def handle_admin_position_archive(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "positions_edit")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    pid = safe_int(body.get("id"))
    if pid <= 0:
        return web.json_response({"error": "invalid_id"}, status=400)

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE positions SET is_archived = TRUE WHERE id = %s", (pid,))
                cur.execute(
                    "INSERT INTO admin_audit (admin_id, action, target_type, target_id, details) VALUES (%s,%s,%s,%s,%s)",
                    (admin["user_id"], "position_archive", "position", str(pid), "")
                )

    await _run(_sync)
    return web.json_response({"ok": True})


# ================== ВОПРОСЫ ==================
@routes.post('/api/admin/questions')
async def handle_admin_questions(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)

    def _sync():
        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("""
                    SELECT q.id, q.text, q.created_at, q.replied, q.replied_at,
                           u.full_name
                    FROM questions q
                    LEFT JOIN users u ON q.user_id = u.user_id
                    WHERE (%s OR lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость')
                    ORDER BY q.replied ASC, q.created_at DESC
                    LIMIT 200
                """, (_is_hr_or_super(admin),))
                return [dict(r) for r in cur.fetchall()]

    items = await _run(_sync)
    return web.json_response({"questions": items})
