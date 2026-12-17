from aiohttp import web
from psycopg2.extras import RealDictCursor, Json
from psycopg2 import sql, errors
from db import get_conn, _run
from utils.auth_helpers import get_admin_user, denied, require_perm, _is_tu, _sync_user_has_perm, _is_hr_or_super
import datetime
import calendar
import json
import hashlib
import hmac
import os
import re
from utils.common import safe_int
from utils.wokker_notification_contract import Kind, event_enabled, observe_medbook_expiry

routes = web.RouteTableDef()

_REF_CONFIG = {
    "doctor": ("medbook_doctors", "medbook_doctors_manage"),
    "test": ("medbook_tests", "medbook_tests_manage"),
    "vaccine": ("medbook_vaccines", "medbook_vaccines_manage"),
}


def _can_read_medbooks(admin):
    return _is_tu(admin) or _sync_user_has_perm(admin, "medbook_edit")


def _require_ref_manage_perm(admin, rtype):
    cfg = _REF_CONFIG.get(rtype) if isinstance(rtype, str) else None
    if not cfg:
        return web.json_response({"error": "invalid_type"}, status=400)
    _, specific_perm = cfg
    if _sync_user_has_perm(admin, specific_perm) or _sync_user_has_perm(admin, "medbook_edit"):
        return None
    return web.json_response({"error": "forbidden"}, status=403)


def parse_date_ddmmYYYY(s):
    if not s:
        return None
    import re
    m = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$", str(s).strip())
    if not m:
        return None
    try:
        d = datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if d.day != int(m.group(1)) or d.month != int(m.group(2)):
            return None
        return d
    except ValueError:
        return None


def add_months(dt, months):
    y = dt.year + (dt.month - 1 + months) // 12
    m = (dt.month - 1 + months) % 12 + 1
    day = min(dt.day, calendar.monthrange(y, m)[1])
    return dt.replace(year=y, month=m, day=day)


def entry_status(date_str, validity_months, *, as_of=None):
    if not date_str:
        return "missing"
    d = parse_date_ddmmYYYY(date_str)
    if not d:
        return "invalid_date"
    if validity_months is None:
        return "ok"
    try:
        exp = add_months(d, validity_months)
    except (ValueError, OverflowError):
        return "invalid_date"
    today = as_of if as_of is not None else datetime.datetime.now(datetime.timezone.utc).date()
    if exp < today:
        return "expired"
    if (exp - today).days <= 30:
        return "expiring"
    return "ok"


def _test_required(ref, citizenship_id):
    scope = ref.get("requirement_scope", "legacy")
    if scope == "selected":
        return citizenship_id is not None and citizenship_id in ref.get("citizenship_ids", ())
    return scope != "optional"


def _medbook_dict(medbook):
    if isinstance(medbook, str):
        try:
            medbook = json.loads(medbook)
        except (ValueError, TypeError):
            return {}
    return medbook if isinstance(medbook, dict) else {}


def _entry_date(medbook, section, entry_id):
    entries = medbook.get(section)
    return entries.get(str(entry_id), "") if isinstance(entries, dict) else ""


def _mb_items(medbook, doctors, tests, vaccines, citizenship_id=None):
    mb = _medbook_dict(medbook)
    items = []
    for section, refs in (("doctors", doctors), ("tests", tests), ("vaccines", vaccines)):
        for ref in refs:
            if section == "tests" and not _test_required(ref, citizenship_id):
                continue
            items.append((_entry_date(mb, section, ref["id"]), ref["validity_months"]))
    return items


def medbook_issue_reasons(medbook, doctors, tests, vaccines, citizenship_id=None, *, as_of=None):
    """Independent reason flags; a record can have several problems."""
    found = {entry_status(date_str, validity, as_of=as_of) for date_str, validity in _mb_items(medbook, doctors, tests, vaccines, citizenship_id)}
    return [reason for reason in ("missing", "expired", "invalid_date") if reason in found]


def compute_medbook_status(medbook, doctors, tests, vaccines, citizenship_id=None):
    has_expiring = False
    for date_str, validity in _mb_items(medbook, doctors, tests, vaccines, citizenship_id):
        s = entry_status(date_str, validity)
        if s in ("missing", "invalid_date", "expired"):
            return "invalid"
        if s == "expiring":
            has_expiring = True
    return "expiring" if has_expiring else "ok"


def _read_medbook_refs(cur):
    cur.execute("SELECT * FROM medbook_doctors ORDER BY sort, id")
    doctors = [dict(r) for r in cur.fetchall()]
    cur.execute("""
        SELECT t.*, ARRAY(SELECT c.citizenship_id FROM medbook_test_citizenships c
                          WHERE c.test_id = t.id ORDER BY c.citizenship_id) AS citizenship_ids
        FROM medbook_tests t ORDER BY t.sort, t.id
    """)
    tests = [dict(r) for r in cur.fetchall()]
    for test in tests:
        if test.pop("no_expiry", False):
            test["validity_months"] = None
    cur.execute("SELECT * FROM medbook_vaccines ORDER BY sort, id")
    vaccines = [dict(r) for r in cur.fetchall()]
    return doctors, tests, vaccines


def stage_medbook_expiry_batch(after_user_id=0, limit=100):
    """Offline worker entry point only; not called by web views or a scheduler."""
    if not event_enabled(Kind.MEDBOOK_EXPIRED):
        return {"processed": 0, "last_user_id": after_user_id, "staged": 0}
    if type(after_user_id) is not int or after_user_id < 0 or type(limit) is not int or not 1 <= limit <= 250:
        raise ValueError("Invalid bounded scan")
    secret = os.getenv("WOKKER_NOTIFICATION_MEDBOOK_EPISODE_SECRET", "")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", secret):
        raise RuntimeError("Medbook notification episode key is not configured")
    from routes.portal_access import role_for
    from utils.portal_policy import Role
    staged = 0
    as_of = datetime.datetime.now(datetime.timezone.utc).date()
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        doctors, tests, vaccines = _read_medbook_refs(cur)
        cur.execute(
            """SELECT user_id, position, medbook, citizenship_id
               FROM users WHERE user_id > %s AND login IS NOT NULL
               AND COALESCE(is_fired,FALSE)=FALSE
               AND COALESCE(is_admin,FALSE)=FALSE AND COALESCE(is_super_admin,FALSE)=FALSE
               ORDER BY user_id LIMIT %s""", (after_user_id, limit))
        rows = cur.fetchall()
        for row in rows:
            if role_for(row["position"]) == Role.GUEST:
                continue
            expired = "expired" in medbook_issue_reasons(
                row["medbook"] or {}, doctors, tests, vaccines, row["citizenship_id"], as_of=as_of)
            ref = hmac.new(bytes.fromhex(secret), f"medbook:{row['user_id']}".encode(),
                           hashlib.sha256).hexdigest()
            staged += observe_medbook_expiry(cur, ref, expired, row['user_id']) is not None
    return {"processed": len(rows), "last_user_id": rows[-1]["user_id"] if rows else after_user_id,
            "staged": staged}


def _sync_get_medbook_refs():
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            return _read_medbook_refs(cur)


def _sync_medbooks_full(user_id, is_tu_flag, include_guests=False):
    doctors, tests, vaccines = _sync_get_medbook_refs()
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if is_tu_flag:
                cur.execute(
                    "SELECT u.user_id, u.full_name, u.position, u.medbook, u.citizenship_id, r.name AS restaurant_name "
                    "FROM users u LEFT JOIN restaurants r ON u.restaurant_key = r.key "
                    "WHERE COALESCE(u.is_admin, FALSE) = FALSE AND COALESCE(u.is_super_admin, FALSE) = FALSE "
                    "AND COALESCE(u.is_fired, FALSE) = FALSE "
                    "AND u.login IS NOT NULL AND r.territory_manager_id = %s "
                    "AND (%s OR lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость') ORDER BY u.full_name",
                    (user_id, include_guests)
                )
            else:
                cur.execute(
                    "SELECT u.user_id, u.full_name, u.position, u.medbook, u.citizenship_id, r.name AS restaurant_name "
                    "FROM users u LEFT JOIN restaurants r ON u.restaurant_key = r.key "
                    "WHERE COALESCE(u.is_admin, FALSE) = FALSE AND COALESCE(u.is_super_admin, FALSE) = FALSE "
                    "AND COALESCE(u.is_fired, FALSE) = FALSE "
                    "AND u.login IS NOT NULL AND (%s OR lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость') ORDER BY u.full_name",
                    (include_guests,)
                )
            users = [dict(r) for r in cur.fetchall()]
    for u in users:
        mb = u.get("medbook") or {}
        citizenship_id = u.pop("citizenship_id", None)
        u["medbook_status"] = compute_medbook_status(mb, doctors, tests, vaccines, citizenship_id)
        u["medbook_issue_reasons"] = medbook_issue_reasons(mb, doctors, tests, vaccines, citizenship_id)
    return doctors, tests, vaccines, users


@routes.post('/api/admin/medbooks')
async def handle_admin_medbooks(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if not _can_read_medbooks(admin):
        return denied(403)
    doctors, tests, vaccines, users = await _run(_sync_medbooks_full, admin["user_id"], _is_tu(admin), _is_hr_or_super(admin))
    return web.json_response({"doctors": doctors, "tests": tests, "vaccines": vaccines, "users": users})


def _medbook_revision(raw):
    serialized = json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@routes.post('/api/admin/medbook/get')
async def handle_admin_medbook_get(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if not _can_read_medbooks(admin):
        return denied(403)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    uid = safe_int(body.get("user_id")) if isinstance(body, dict) else 0
    if uid <= 0:
        return web.json_response({"error": "invalid_id"}, status=400)

    def _sync():
        scope = " AND r.territory_manager_id = %s" if _is_tu(admin) else ""
        params = (uid, admin["user_id"]) if scope else (uid,)
        scope += " AND (%s OR lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость')"
        params += (_is_hr_or_super(admin),)
        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT u.user_id, u.full_name, u.position, u.medbook, u.citizenship_id, r.name AS restaurant_name "
                    "FROM users u LEFT JOIN restaurants r ON u.restaurant_key = r.key WHERE u.user_id = %s "
                    "AND COALESCE(u.is_admin, FALSE) = FALSE AND COALESCE(u.is_super_admin, FALSE) = FALSE "
                    "AND COALESCE(u.is_fired, FALSE) = FALSE AND u.login IS NOT NULL" + scope,
                    params
                )
                return cur.fetchone()

    user = await _run(_sync)
    if not user:
        return web.json_response({"error": "not_found"}, status=404)

    doctors, tests, vaccines = await _run(_sync_get_medbook_refs)
    medbook = _medbook_dict(user.get("medbook"))
    employee_tests = [{
        "id": test["id"],
        "name": test["name"],
        "required": _test_required(test, user.get("citizenship_id")),
        "validity_months": test["validity_months"],
        "status": entry_status(_entry_date(medbook, "tests", test["id"]), test["validity_months"]),
    } for test in tests]
    return web.json_response({
        "user": {
            "user_id": user["user_id"],
            "full_name": user.get("full_name"),
            "position": user.get("position"),
            "restaurant_name": user.get("restaurant_name") or "",
        },
        "medbook": medbook,
        "revision": _medbook_revision(user.get("medbook")),
        "doctors": doctors,
        "tests": employee_tests,
        "vaccines": vaccines,
    })


@routes.post('/api/admin/medbook/save')
async def handle_admin_medbook_save(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "medbook_edit")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    uid = safe_int(body.get("user_id")) if isinstance(body, dict) else 0
    if uid <= 0:
        return web.json_response({"error": "invalid_id"}, status=400)

    mb = body.get("medbook")
    if mb is None:
        mb = {"doctors": {}, "tests": {}, "vaccines": {}}
    if not isinstance(mb, dict) or any(
        not isinstance(mb.get(section, {}), dict) for section in ("doctors", "tests", "vaccines")
    ):
        return web.json_response({"error": "invalid_medbook"}, status=400)

    expected = body.get("revision")
    # Keep old clients supported while the mobile editor is off. When it is
    # enabled, an old page must reopen rather than overwrite newer mobile data.
    guard = expected is not None or os.getenv("WOKKER_MOBILE_MEDBOOKS_ENABLED") == "1"
    if guard and (not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected)):
        return web.json_response({"error": "medbook_reload_required"}, status=409)

    def _sync():
        where = (" WHERE user_id = %s "
                 "AND COALESCE(is_admin, FALSE) = FALSE AND COALESCE(is_super_admin, FALSE) = FALSE "
                 "AND COALESCE(is_fired, FALSE) = FALSE AND login IS NOT NULL")
        args = (uid,)
        where += " AND (%s OR lower(btrim(COALESCE(position, ''))) <> 'тайный гость')"
        args += (_is_hr_or_super(admin),)
        if _is_tu(admin):
            where += (" AND restaurant_key IN "
                      "(SELECT key FROM restaurants WHERE territory_manager_id = %s)")
            args += (admin["user_id"],)
        with get_conn() as conn:
            with conn.cursor() as cur:
                if guard:
                    cur.execute("SELECT medbook FROM users" + where + " FOR UPDATE", args)
                    row = cur.fetchone()
                    if row is None:
                        return 404
                    if _medbook_revision(row[0]) != expected:
                        return 409
                cur.execute("UPDATE users SET medbook = %s" + where, (Json(mb),) + args)
                return 200 if cur.rowcount > 0 else 404

    status = await _run(_sync)
    if status != 200:
        return web.json_response({"error": "medbook_reload_required" if status == 409 else "not_found"}, status=status)
    return web.json_response({"ok": True})


def _reference_changes(body, rtype, creating=False):
    """Validate writes; absent fields in a PATCH keep the existing rule."""
    changes = {}
    if creating or "name" in body:
        name = body.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            raise ValueError("invalid_name")
        changes["name"] = name.strip()
    if creating or "validity_months" in body:
        months = body.get("validity_months", 12)
        if rtype == "test":
            changes["no_expiry"] = months is None
        if rtype != "test" or months is not None:
            if type(months) is not int or not 1 <= months <= 120:
                raise ValueError("invalid_validity")
            changes["validity_months"] = months
    if "required" in body:
        if not isinstance(body["required"], bool):
            raise ValueError("invalid_required")
        changes["required"] = body["required"]

    ids = None
    if "requirement_scope" in body or "citizenship_ids" in body:
        scope = body.get("requirement_scope")
        if rtype != "test" or scope not in ("all", "selected", "optional"):
            raise ValueError("invalid_requirement")
        ids = body.get("citizenship_ids", [])
        if (not isinstance(ids, list) or len(ids) > 250
                or any(type(cid) is not int or not 0 < cid <= 2147483647 for cid in ids)
                or (scope == "selected") != bool(ids)):
            raise ValueError("invalid_citizenships")
        changes["requirement_scope"] = scope
        changes["required"] = scope == "all"
        ids = sorted(set(ids))
    elif creating and rtype == "test":
        changes["requirement_scope"] = "all" if changes.get("required", True) else "optional"
        changes["required"] = changes["requirement_scope"] == "all"
    return changes, ids


def _sync_save_reference(rtype, rid, changes, citizenship_ids):
    table = sql.Identifier(_REF_CONFIG[rtype][0])
    with get_conn() as conn:
        with conn.cursor() as cur:
            values = dict(changes)
            if rid is None:
                cur.execute(sql.SQL("SELECT COALESCE(MAX(sort), 0) + 1 FROM {}").format(table))
                values["sort"] = cur.fetchone()[0]
                cur.execute(
                    sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING id").format(
                        table, sql.SQL(", ").join(map(sql.Identifier, values)),
                        sql.SQL(", ").join(sql.Placeholder() for _ in values)),
                    tuple(values.values())
                )
                rid = cur.fetchone()[0]
            elif values:
                assignments = sql.SQL(", ").join(
                    sql.SQL("{} = %s").format(sql.Identifier(key)) for key in values
                )
                cur.execute(sql.SQL("UPDATE {} SET {} WHERE id = %s").format(table, assignments),
                            (*values.values(), rid))
                if not cur.rowcount:
                    return False

            if citizenship_ids is not None:
                cur.execute("DELETE FROM medbook_test_citizenships WHERE test_id = %s", (rid,))
                if citizenship_ids:
                    cur.execute(
                        "INSERT INTO medbook_test_citizenships (test_id, citizenship_id) "
                        "SELECT %s, cid FROM unnest(%s::integer[]) AS ids(cid)",
                        (rid, citizenship_ids)
                    )
    return True


async def _save_reference(request, creating=False):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_json"}, status=400)
    rtype = body.get("type")
    perm_err = _require_ref_manage_perm(admin, rtype)
    if perm_err:
        return perm_err
    rid = None if creating else safe_int(body.get("id"))
    if not creating and not 0 < rid <= 2147483647:
        return web.json_response({"error": "invalid_id"}, status=400)
    try:
        changes, citizenship_ids = _reference_changes(body, rtype, creating)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    if not changes:
        return web.json_response({"error": "invalid"}, status=400)
    try:
        if not await _run(_sync_save_reference, rtype, rid, changes, citizenship_ids):
            return web.json_response({"error": "not_found"}, status=404)
    except errors.ForeignKeyViolation:
        return web.json_response({"error": "invalid_citizenships"}, status=400)
    return web.json_response({"ok": True})


@routes.post('/api/admin/medbook/reference/add')
async def handle_admin_medbook_ref_add(request):
    return await _save_reference(request, creating=True)


@routes.post('/api/admin/medbook/reference/update')
async def handle_admin_medbook_ref_update(request):
    return await _save_reference(request)


@routes.post('/api/admin/medbook/reference/delete')
async def handle_admin_medbook_ref_delete(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    rtype = body.get("type")
    rid = safe_int(body.get("id"))
    perm_err = _require_ref_manage_perm(admin, rtype)
    if perm_err:
        return perm_err
    if not rid:
        return web.json_response({"error": "invalid"}, status=400)
    table = _REF_CONFIG[rtype][0]

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("DELETE FROM {} WHERE id = %s").format(sql.Identifier(table)), (rid,))

    await _run(_sync)
    return web.json_response({"ok": True})
