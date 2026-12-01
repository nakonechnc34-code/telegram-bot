"""Medical documents are not ordinary uploads. All operations use live DB authorization."""
import uuid

from psycopg2.extras import RealDictCursor

from db import get_conn
from utils.auth_helpers import _is_hr_or_super, _is_tu, _sync_user_has_perm

MAX_MEDICAL_BYTES = 10 * 1024 * 1024
MEDIA_EXTENSIONS = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png"}


def valid_document(media_type, payload):
    if media_type not in MEDIA_EXTENSIONS or not isinstance(payload, bytes):
        return False
    if not 0 < len(payload) <= MAX_MEDICAL_BYTES:
        return False
    if media_type == "application/pdf":
        return payload.startswith(b"%PDF-")
    if media_type == "image/jpeg":
        return payload.startswith(b"\xff\xd8\xff")
    return payload.startswith(b"\x89PNG\r\n\x1a\n")


def _authorized(cur, actor_id, employee_id, write=False):
    cur.execute("""
        SELECT user_id,is_admin,is_super_admin,is_fired,position,restaurant_key,permissions
        FROM users WHERE user_id=%s FOR SHARE
    """, (actor_id,))
    actor = cur.fetchone()
    if not actor or actor["is_fired"] or not (actor["is_admin"] or actor["is_super_admin"]):
        return False
    if (actor["position"] or "").strip().casefold() == "тайный гость":
        return False
    privileged = _is_hr_or_super(actor)
    edit = _sync_user_has_perm(actor, "medbook_edit")
    if write and not edit:
        return False
    if not (privileged or _is_tu(actor) or (edit and actor["restaurant_key"])):
        return False
    cur.execute("""
        SELECT user_id,restaurant_key,position FROM users
        WHERE user_id=%s AND login IS NOT NULL AND NOT COALESCE(is_fired,FALSE)
          AND NOT COALESCE(is_admin,FALSE) AND NOT COALESCE(is_super_admin,FALSE)
        FOR SHARE
    """, (employee_id,))
    employee = cur.fetchone()
    if not employee:
        return False
    if privileged:
        return True
    if (employee["position"] or "").strip().casefold() == "тайный гость":
        return False
    if _is_tu(actor):
        cur.execute("SELECT territory_manager_id FROM restaurants WHERE key=%s FOR SHARE",
                    (employee["restaurant_key"],))
        restaurant = cur.fetchone()
        return bool(restaurant and restaurant["territory_manager_id"] == actor_id)
    return bool(actor["restaurant_key"] and actor["restaurant_key"] == employee["restaurant_key"])


def _audit(cur, actor_id, employee_id, document_id, action):
    cur.execute("""
        INSERT INTO medical_document_audit(actor_id,employee_id,document_id,action)
        VALUES (%s,%s,%s,%s)
    """, (actor_id, employee_id, document_id, action))


def store_document(actor_id, employee_id, media_type, payload):
    if not valid_document(media_type, payload):
        return None
    document_id = str(uuid.uuid4())
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _authorized(cur, actor_id, employee_id, write=True):
                return None
            cur.execute("""
                INSERT INTO medical_documents(id,employee_id,uploaded_by,media_type,payload)
                VALUES (%s,%s,%s,%s,%s)
            """, (document_id, employee_id, actor_id, media_type, payload))
            _audit(cur, actor_id, employee_id, document_id, "upload")
    return document_id


def list_documents(actor_id, employee_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _authorized(cur, actor_id, employee_id):
                return None
            cur.execute("""
                SELECT id::text AS id,media_type,octet_length(payload) AS size,created_at
                FROM medical_documents WHERE employee_id=%s
                ORDER BY created_at DESC,id DESC LIMIT 101
            """, (employee_id,))
            rows = cur.fetchall()
            _audit(cur, actor_id, employee_id, None, "list")
            return {"documents": [
                {"id": row["id"], "media_type": row["media_type"], "size": row["size"],
                 "created_at": row["created_at"].isoformat()} for row in rows[:100]
            ], "truncated": len(rows) > 100}


def download_document(actor_id, employee_id, document_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _authorized(cur, actor_id, employee_id):
                return None
            cur.execute("""
                SELECT media_type,payload FROM medical_documents
                WHERE id=%s AND employee_id=%s
            """, (document_id, employee_id))
            row = cur.fetchone()
            if not row:
                return None
            _audit(cur, actor_id, employee_id, document_id, "download")
            return row["media_type"], bytes(row["payload"])
