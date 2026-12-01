"""Medical documents are not ordinary uploads. All operations use live DB authorization."""
import uuid
from dataclasses import dataclass
from utils.medical_antivirus import scan_payload

from psycopg2.extras import RealDictCursor
from psycopg2 import sql

from db import get_conn
from utils.medical_encryption import encrypt_document, decrypt_document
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


@dataclass(frozen=True)
class ScanRejected:
    verdict: str


def _scan(cur, actor_id, employee_id, document_id, operation, payload):
    verdict = scan_payload(payload)
    if verdict == "clean":
        return None
    verdict = "blocked" if verdict == "blocked" else "unavailable"
    cur.execute("""
        INSERT INTO medical_scan_audit(actor_id,employee_id,document_id,operation,verdict)
        VALUES (%s,%s,%s,%s,%s)
    """, (actor_id,employee_id,document_id,operation,verdict))
    return ScanRejected(verdict)


REFERENCE_TABLES = {"doctor": "medbook_doctors", "test": "medbook_tests", "vaccine": "medbook_vaccines"}


def store_document(actor_id, employee_id, media_type, payload, reference_kind=None,
                   reference_id=None, replaces_id=None):
    if not valid_document(media_type, payload):
        return None
    if (reference_kind is not None or reference_id is not None) and (
        reference_kind not in REFERENCE_TABLES or type(reference_id) is not int
        or not 0 < reference_id < 2**31
    ):
        return None
    document_id = str(uuid.uuid4())
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _authorized(cur, actor_id, employee_id, write=True):
                return None
            name = None
            if replaces_id is not None:
                cur.execute("""
                    SELECT reference_kind,reference_id,reference_name
                    FROM medical_documents WHERE id=%s AND employee_id=%s FOR UPDATE
                """, (replaces_id, employee_id))
                previous = cur.fetchone()
                if not previous:
                    return None
                cur.execute("SELECT id FROM medical_documents WHERE replaces_id=%s", (replaces_id,))
                if cur.fetchone():
                    return None
                if reference_kind is not None and (reference_kind, reference_id) != (
                    previous["reference_kind"], previous["reference_id"]
                ):
                    return None
                reference_kind, reference_id, name = (previous["reference_kind"],
                    previous["reference_id"], previous["reference_name"])
            elif reference_kind is not None:
                cur.execute(sql.SQL("SELECT name FROM {} WHERE id=%s FOR SHARE").format(
                    sql.Identifier(REFERENCE_TABLES[reference_kind])), (reference_id,))
                row = cur.fetchone()
                if not row:
                    return None
                name = row["name"]
            rejected = _scan(cur, actor_id, employee_id, None, "upload", payload)
            if rejected:
                return rejected
            key_id, nonce, ciphertext, size = encrypt_document(
                document_id, employee_id, media_type, payload)
            cur.execute("""
                INSERT INTO medical_documents(id,employee_id,uploaded_by,media_type,payload,
                    reference_kind,reference_id,reference_name,replaces_id,
                    encryption_key_id,encryption_nonce,plaintext_size)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (document_id, employee_id, actor_id, media_type, ciphertext,
                  reference_kind, reference_id, name, replaces_id, key_id, nonce, size))
            _audit(cur, actor_id, employee_id, document_id, "replace" if replaces_id else "upload")
    return document_id


def list_documents(actor_id, employee_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _authorized(cur, actor_id, employee_id):
                return None
            cur.execute("""
                SELECT d.id::text AS id,d.media_type,COALESCE(d.plaintext_size,octet_length(d.payload)) AS size,d.created_at,
                    d.reference_kind,d.reference_id,d.reference_name,d.replaces_id::text AS replaces_id,
                    NOT EXISTS (SELECT 1 FROM medical_documents n WHERE n.replaces_id=d.id) AS current
                FROM medical_documents d WHERE d.employee_id=%s
                ORDER BY d.created_at DESC,d.id DESC LIMIT 101
            """, (employee_id,))
            rows = cur.fetchall()
            _audit(cur, actor_id, employee_id, None, "list")
            return {"documents": [
                {"id": row["id"], "media_type": row["media_type"], "size": row["size"],
                 "created_at": row["created_at"].isoformat(), "reference_kind": row["reference_kind"],
                 "reference_id": row["reference_id"], "reference_name": row["reference_name"],
                 "replaces_id": row["replaces_id"], "current": row["current"]} for row in rows[:100]
            ], "truncated": len(rows) > 100}


def download_document(actor_id, employee_id, document_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _authorized(cur, actor_id, employee_id):
                return None
            cur.execute("""
                SELECT media_type,payload,encryption_key_id,encryption_nonce,plaintext_size FROM medical_documents
                WHERE id=%s AND employee_id=%s
            """, (document_id, employee_id))
            row = cur.fetchone()
            if not row:
                return None
            payload = decrypt_document(document_id, employee_id, row["media_type"],
                row["encryption_key_id"], row["encryption_nonce"], row["payload"], row["plaintext_size"])
            rejected = _scan(cur, actor_id, employee_id, document_id, "download", payload)
            if rejected:
                return rejected
            _audit(cur, actor_id, employee_id, document_id, "download")
            return row["media_type"], payload
