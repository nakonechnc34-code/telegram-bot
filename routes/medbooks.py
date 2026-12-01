from aiohttp import web
from psycopg2.extras import RealDictCursor, Json
from psycopg2 import sql
from db import get_conn, _run
from utils.auth_helpers import get_admin_user, denied, require_perm, _is_tu, _sync_user_has_perm, _is_hr_or_super
import datetime
import calendar
import json
from utils.common import safe_int

routes = web.RouteTableDef()

_REF_CONFIG = {
    "doctor": ("medbook_doctors", "medbook_doctors_manage"),
    "test": ("medbook_tests", "medbook_tests_manage"),
    "vaccine": ("medbook_vaccines", "medbook_vaccines_manage"),
}


def _can_read_medbooks(admin):
    return bool(_is_hr_or_super(admin) or _is_tu(admin) or (
        admin.get("restaurant_key") and _sync_user_has_perm(admin, "medbook_edit")
    ))


def _require_ref_manage_perm(admin, rtype):
    cfg = _REF_CONFIG.get(rtype)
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


def entry_status(date_str, validity_months):
    if not date_str:
        return "missing"
    d = parse_date_ddmmYYYY(date_str)
    if not d:
        return "invalid_date"
    try:
        exp = add_months(d, validity_months)
    except (ValueError, OverflowError):
        return "invalid_date"
    today = datetime.datetime.utcnow().date()
    if exp < today:
        return "expired"
    if (exp - today).days <= 30:
        return "expiring"
    return "ok"


def _mb_items(medbook, doctors, tests, vaccines):
    mb = medbook or {}
    if isinstance(mb, str):
        try:
            mb = json.loads(mb)
        except Exception:
            mb = {}
    if not isinstance(mb, dict):
        mb = {}
    items = []
    for section, refs in (("doctors", doctors), ("tests", tests), ("vaccines", vaccines)):
        entries = mb.get(section)
        if not isinstance(entries, dict):
            entries = {}
        for ref in refs:
            items.append((entries.get(str(ref["id"])), ref["validity_months"]))
    return items


def medbook_issue_reasons(medbook, doctors, tests, vaccines):
    """Independent reason flags; a record can have several problems."""
    found = {entry_status(date_str, validity) for date_str, validity in _mb_items(medbook, doctors, tests, vaccines)}
    return [reason for reason in ("missing", "expired", "invalid_date") if reason in found]


def compute_medbook_status(medbook, doctors, tests, vaccines):
    has_expiring = False
    for date_str, validity in _mb_items(medbook, doctors, tests, vaccines):
        s = entry_status(date_str, validity)
        if s in ("missing", "invalid_date", "expired"):
            return "invalid"
        if s == "expiring":
            has_expiring = True
    return "expiring" if has_expiring else "ok"


def _sync_get_medbook_refs():
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM medbook_doctors ORDER BY sort, id")
            doctors = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT * FROM medbook_tests ORDER BY sort, id")
            tests = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT * FROM medbook_vaccines ORDER BY sort, id")
            vaccines = [dict(r) for r in cur.fetchall()]
    return doctors, tests, vaccines


def _sync_medbooks_full(user_id, is_tu_flag, include_guests=False, restaurant_key=None):
    doctors, tests, vaccines = _sync_get_medbook_refs()
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if is_tu_flag:
                cur.execute(
                    "SELECT u.user_id, u.full_name, u.position, u.medbook, r.name AS restaurant_name "
                    "FROM users u LEFT JOIN restaurants r ON u.restaurant_key = r.key "
                    "WHERE COALESCE(u.is_admin, FALSE) = FALSE AND COALESCE(u.is_super_admin, FALSE) = FALSE "
                    "AND COALESCE(u.is_fired, FALSE) = FALSE "
                    "AND u.login IS NOT NULL AND r.territory_manager_id = %s "
                    "AND (%s OR lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость') ORDER BY u.full_name",
                    (user_id, include_guests)
                )
            else:
                cur.execute(
                    "SELECT u.user_id, u.full_name, u.position, u.medbook, r.name AS restaurant_name "
                    "FROM users u LEFT JOIN restaurants r ON u.restaurant_key = r.key "
                    "WHERE COALESCE(u.is_admin, FALSE) = FALSE AND COALESCE(u.is_super_admin, FALSE) = FALSE "
                    "AND COALESCE(u.is_fired, FALSE) = FALSE "
                    "AND u.login IS NOT NULL AND (%s OR lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость') "
                    "AND (%s OR u.restaurant_key = %s) ORDER BY u.full_name",
                    (include_guests, include_guests, restaurant_key)
                )
            users = [dict(r) for r in cur.fetchall()]
    for u in users:
        mb = u.get("medbook") or {}
        u["medbook_status"] = compute_medbook_status(mb, doctors, tests, vaccines)
        u["medbook_issue_reasons"] = medbook_issue_reasons(mb, doctors, tests, vaccines)
    return doctors, tests, vaccines, users


@routes.post('/api/admin/medbooks')
async def handle_admin_medbooks(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if not _can_read_medbooks(admin):
        return denied(403)
    doctors, tests, vaccines, users = await _run(_sync_medbooks_full, admin["user_id"], _is_tu(admin), _is_hr_or_super(admin), admin.get("restaurant_key"))
    return web.json_response({"doctors": doctors, "tests": tests, "vaccines": vaccines, "users": users})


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
        if not _is_hr_or_super(admin) and not _is_tu(admin):
            scope += " AND u.restaurant_key = %s"
            params += (admin.get("restaurant_key"),)
        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT u.user_id, u.full_name, u.position, u.medbook, r.name AS restaurant_name "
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
    return web.json_response({
        "user": {
            "user_id": user["user_id"],
            "full_name": user.get("full_name"),
            "position": user.get("position"),
            "restaurant_name": user.get("restaurant_name") or "",
        },
        "medbook": user.get("medbook") or {},
        "doctors": doctors,
        "tests": tests,
        "vaccines": vaccines,
    })


@routes.post('/api/admin/medbook/save')
async def handle_admin_medbook_save(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if not _can_read_medbooks(admin):
        return denied(403)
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

    def _sync():
        query = ("UPDATE users SET medbook = %s WHERE user_id = %s "
                 "AND COALESCE(is_admin, FALSE) = FALSE AND COALESCE(is_super_admin, FALSE) = FALSE "
                 "AND COALESCE(is_fired, FALSE) = FALSE AND login IS NOT NULL")
        params = (Json(mb), uid)
        query += " AND (%s OR lower(btrim(COALESCE(position, ''))) <> 'тайный гость')"
        params += (_is_hr_or_super(admin),)
        if _is_tu(admin):
            query += (" AND restaurant_key IN "
                      "(SELECT key FROM restaurants WHERE territory_manager_id = %s)")
            params += (admin["user_id"],)
        elif not _is_hr_or_super(admin):
            query += " AND restaurant_key = %s"
            params += (admin.get("restaurant_key"),)
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, params)
                return cur.rowcount > 0

    if not await _run(_sync):
        return web.json_response({"error": "not_found"}, status=404)
    return web.json_response({"ok": True})


@routes.post('/api/admin/medbook/reference/add')
async def handle_admin_medbook_ref_add(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    rtype = body.get("type")
    perm_err = _require_ref_manage_perm(admin, rtype)
    if perm_err:
        return perm_err
    name = (body.get("name") or "").strip()
    if not name or len(name) > 100:
        return web.json_response({"error": "invalid"}, status=400)
    months = max(1, min(120, safe_int(body.get("validity_months", 12))))
    required = bool(body.get("required"))
    table = _REF_CONFIG[rtype][0]

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("SELECT COALESCE(MAX(sort), 0) FROM {}").format(sql.Identifier(table)))
                sort = (cur.fetchone()[0] or 0) + 1
                cur.execute(
                    sql.SQL("INSERT INTO {} (name, required, validity_months, sort) VALUES (%s,%s,%s,%s)").format(sql.Identifier(table)),
                    (name, required, months, sort)
                )

    await _run(_sync)
    return web.json_response({"ok": True})


@routes.post('/api/admin/medbook/reference/update')
async def handle_admin_medbook_ref_update(request):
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
                if "name" in body:
                    cur.execute(sql.SQL("UPDATE {} SET name = %s WHERE id = %s").format(sql.Identifier(table)), (body["name"], rid))
                if "validity_months" in body:
                    cur.execute(
                        sql.SQL("UPDATE {} SET validity_months = %s WHERE id = %s").format(sql.Identifier(table)),
                        (max(1, min(120, safe_int(body["validity_months"]))), rid)
                    )
                if "required" in body:
                    cur.execute(sql.SQL("UPDATE {} SET required = %s WHERE id = %s").format(sql.Identifier(table)), (bool(body["required"]), rid))

    await _run(_sync)
    return web.json_response({"ok": True})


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


# Medical scans deliberately bypass the shared upload/download directories.
from utils import medical_documents as medical_files
from utils.medical_encryption import MedicalEncryptionError
from uuid import UUID


def _medical_employee_id(request):
    uid = safe_int(request.match_info.get("employee_id"))
    return uid if 0 < uid < 2**63 else None


def _medical_response(data, status=200):
    return web.json_response(data, status=status, headers={"Cache-Control": "private, no-store"})


@routes.get('/api/admin/medbook/documents/{employee_id}')
async def handle_medical_documents_list(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if not _can_read_medbooks(admin):
        return denied(403)
    uid = _medical_employee_id(request)
    if uid is None:
        return _medical_response({"error": "invalid_id"}, 400)
    result = await _run(medical_files.list_documents, admin["user_id"], uid)
    if result is None:
        return _medical_response({"error": "not_found"}, 404)
    return _medical_response(result)


@routes.post('/api/admin/medbook/documents/{employee_id}')
async def handle_medical_document_upload(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if not _can_read_medbooks(admin):
        return denied(403)
    perm_err = require_perm(admin, "medbook_edit")
    if perm_err:
        return perm_err
    uid = _medical_employee_id(request)
    if uid is None:
        return _medical_response({"error": "invalid_id"}, 400)
    kind = request.headers.get("X-Medical-Reference-Kind")
    raw_ref = request.headers.get("X-Medical-Reference-Id")
    replaces = request.headers.get("X-Medical-Replaces")
    ref = None
    if kind is not None or raw_ref is not None:
        if kind not in medical_files.REFERENCE_TABLES or not raw_ref or not raw_ref.isascii() or not raw_ref.isdecimal() or len(raw_ref)>10:
            return _medical_response({"error": "invalid_reference"}, 400)
        ref = int(raw_ref)
        if not 0 < ref < 2**31:
            return _medical_response({"error": "invalid_reference"}, 400)
    if replaces is not None:
        try:
            replaces = str(UUID(replaces))
        except (ValueError, TypeError):
            return _medical_response({"error": "invalid_replacement"}, 400)
    if request.content_type not in medical_files.MEDIA_EXTENSIONS:
        return _medical_response({"error": "invalid_file_type"}, 415)
    if request.content_length is not None and request.content_length > medical_files.MAX_MEDICAL_BYTES:
        return _medical_response({"error": "file_too_large"}, 413)
    data = bytearray()
    async for chunk in request.content.iter_chunked(65536):
        if len(data) + len(chunk) > medical_files.MAX_MEDICAL_BYTES:
            return _medical_response({"error": "file_too_large"}, 413)
        data.extend(chunk)
    payload = bytes(data)
    if not medical_files.valid_document(request.content_type, payload):
        return _medical_response({"error": "invalid_file"}, 400)
    try:
        doc_id = await _run(medical_files.store_document, admin["user_id"], uid, request.content_type, payload, kind, ref, replaces)
    except MedicalEncryptionError:
        return _medical_response({"error": "medical_storage_unavailable"}, 503)
    if isinstance(doc_id, medical_files.ScanRejected):
        return _medical_scan_rejected(doc_id)
    if doc_id is None:
        return _medical_response({"error": "not_found"}, 404)
    return _medical_response({"ok": True, "id": doc_id}, 201)


@routes.get('/api/admin/medbook/documents/{employee_id}/{document_id}')
async def handle_medical_document_download(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if not _can_read_medbooks(admin):
        return denied(403)
    uid = _medical_employee_id(request)
    try:
        doc_id = str(UUID(request.match_info.get("document_id", "")))
    except (ValueError, TypeError, AttributeError):
        return _medical_response({"error": "not_found"}, 404)
    if uid is None:
        return _medical_response({"error": "not_found"}, 404)
    try:
        result = await _run(medical_files.download_document, admin["user_id"], uid, doc_id)
    except MedicalEncryptionError:
        return _medical_response({"error": "medical_storage_unavailable"}, 503)
    if result is None:
        return _medical_response({"error": "not_found"}, 404)
    if isinstance(result, medical_files.ScanRejected):
        return _medical_scan_rejected(result)
    media_type, payload = result
    return web.Response(body=payload, content_type="application/octet-stream", headers={
        "Content-Disposition": 'attachment; filename="medical-document' + medical_files.MEDIA_EXTENSIONS[media_type] + '"',
        "Cache-Control": "private, no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    })


def _medical_scan_rejected(result):
    if result.verdict == "blocked":
        return _medical_response({"error": "medical_file_blocked"}, 422)
    return _medical_response({"error": "medical_scanner_unavailable"}, 503)
