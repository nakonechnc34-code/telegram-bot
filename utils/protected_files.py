"""Common filesystem checks for authenticated uploads and downloads."""
import os
from pathlib import Path

from aiohttp import web
from aiohttp.helpers import content_disposition_header

from config import ALLOWED_EXTENSIONS
from db import get_conn, _run
from utils.auth_helpers import get_auth_user, denied, _is_hr_or_super, _is_tu, _sync_user_has_perm


IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def upload_directory():
    default = "/data" if os.path.isdir("/data") else str(Path(__file__).resolve().parents[1])
    return Path(os.getenv("DATA_DIR", default)) / "uploads"


def resolve_upload_file(filename):
    if not isinstance(filename, str) or not filename or len(filename) > 255:
        return None
    if "/" in filename or "\\" in filename or any(ord(c) < 32 or ord(c) == 127 for c in filename):
        return None
    if filename in (".", "..") or Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        return None
    try:
        root = upload_directory().resolve()
        candidate = root / filename
        if candidate.is_symlink() or candidate.resolve().parent != root or not candidate.is_file():
            return None
        return candidate
    except (OSError, RuntimeError, ValueError):
        return None


def register_upload_owner(filename, owner_id):
    """Record the authenticated uploader, never a client-supplied owner."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO protected_uploads (filename, owner_id) VALUES (%s, %s)",
                (filename, owner_id),
            )


def _can_read_upload(user, owner, references, territory):
    """Match existing network-wide published material visibility; drafts are scoped."""
    if owner is not None and owner == user["user_id"]:
        return True
    privileged = _is_hr_or_super(user)
    for kind, status, author, restaurant in references:
        # New files may be shared only via a material attributed to their uploader.
        # Academy lacks author attribution; registered files need an explicit grant.
        if owner is not None and (kind == "academy" or owner != author):
            continue
        if status == "published":
            return True
        if privileged:
            return True
        # Do not let arbitrary legacy draft references grant file access.
        if owner is None:
            continue
        if not user.get("is_admin"):
            continue
        if _is_tu(user) and restaurant not in territory:
            continue
        permission = "news_edit" if kind == "news" else "standards_edit"
        if kind != "academy" and _sync_user_has_perm(user, permission):
            return True
    return False


def can_read_upload(user, filename):
    # Recognize only exact local file references, never substring matches.
    paths = ["/uploads/" + filename, "/api/download/" + filename]
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT owner_id FROM protected_uploads WHERE filename = %s", (filename,))
            registered = cur.fetchone()
            owner = registered[0] if registered else None
            if registered and owner is None:
                return False
            if owner == user["user_id"]:
                return True
            if registered and _is_hr_or_super(user):
                return True
            if registered:
                cur.execute(
                    """
                    SELECT 'news', status, author_id, restaurant_key FROM news
                    WHERE image_url = ANY(%s)
                    UNION ALL
                    SELECT 'standard', status, author_id, restaurant_key FROM standards
                    WHERE image_url = ANY(%s) OR file_url = ANY(%s)
                    """,
                    (paths, paths, paths),
                )
            else:
                cur.execute(
                    """
                    SELECT 'news', n.status, n.author_id, n.restaurant_key
                    FROM protected_legacy_upload_grants g JOIN news n ON n.id = g.material_id
                    WHERE g.filename = %s AND g.material_kind = 'news' AND g.approved_by IS NOT NULL
                      AND n.status = 'published' AND n.image_url = ANY(%s)
                    UNION ALL
                    SELECT 'standard', s.status, s.author_id, s.restaurant_key
                    FROM protected_legacy_upload_grants g JOIN standards s ON s.id = g.material_id
                    WHERE g.filename = %s AND g.material_kind = 'standard' AND g.approved_by IS NOT NULL
                      AND s.status = 'published' AND (s.image_url = ANY(%s) OR s.file_url = ANY(%s))
                    UNION ALL
                    SELECT 'academy', 'published', NULL::bigint, NULL::text
                    FROM protected_legacy_upload_grants g
                    JOIN academy_lessons l ON l.id = g.material_id
                    JOIN academy_courses c ON c.id = l.course_id
                    WHERE g.filename = %s AND g.material_kind = 'academy' AND g.approved_by IS NOT NULL
                      AND COALESCE(c.is_published, TRUE)
                      AND EXISTS (
                        SELECT 1 FROM regexp_split_to_table(COALESCE(l.content, ''), '[[:space:]<]+') AS parts(value)
                        WHERE parts.value = ANY(%s)
                      )
                    """,
                    (filename, paths, filename, paths, paths, filename, paths),
                )
            references = cur.fetchall()
            territory = []
            if user.get("is_admin") and _is_tu(user):
                cur.execute("SELECT key FROM restaurants WHERE territory_manager_id = %s", (user["user_id"],))
                territory = [row[0] for row in cur.fetchall()]
            return _can_read_upload(user, owner, references, territory)


async def serve_protected_upload(request):
    user, err = await get_auth_user(request)
    if err:
        return denied(err)
    path = resolve_upload_file(request.match_info.get("filename"))
    if path is None or not await _run(can_read_upload, user, path.name):
        return web.Response(status=404, text="File not found")
    headers = {
        "Cache-Control": "private, no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }
    mime = IMAGE_TYPES.get(path.suffix.lower())
    if mime:
        headers["Content-Type"] = mime
    else:
        headers["Content-Type"] = "application/octet-stream"
        headers["Content-Disposition"] = content_disposition_header("attachment", filename=path.name)
    return web.FileResponse(path, headers=headers)


def valid_grant_target(filename, kind, material_id):
    return (
        isinstance(filename, str) and 0 < len(filename) <= 255
        and not any(c in filename for c in "/\\")
        and not any(ord(c) < 32 or ord(c) == 127 for c in filename)
        and Path(filename).suffix.lower() in ALLOWED_EXTENSIONS
        and kind in ("news", "standard", "academy")
        and type(material_id) is int and 0 < material_id < 2**63
    )


def change_legacy_grant(actor_id, filename, kind, material_id, action):
    """Privileged explicit grant/revocation. Audit and change share a transaction."""
    if not valid_grant_target(filename, kind, material_id) or action not in ("approve", "revoke"):
        return "invalid_target"
    paths = ["/uploads/" + filename, "/api/download/" + filename]
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT is_admin,is_super_admin,is_fired,position FROM users WHERE user_id=%s FOR SHARE", (actor_id,))
            actor = cur.fetchone()
            if not actor or actor[2] or (actor[3] or "").strip().casefold() == "тайный гость":
                return "forbidden"
            if not _is_hr_or_super(dict(zip(("is_admin","is_super_admin","is_fired","position"), actor))):
                return "forbidden"
            if action == "approve":
                if resolve_upload_file(filename) is None:
                    return "not_found"
                cur.execute("SELECT 1 FROM protected_uploads WHERE filename=%s", (filename,))
                if cur.fetchone():
                    return "registered_file"
                if kind == "news":
                    cur.execute("SELECT id FROM news WHERE id=%s AND status='published' AND image_url=ANY(%s) FOR SHARE", (material_id, paths))
                elif kind == "standard":
                    cur.execute("SELECT id FROM standards WHERE id=%s AND status='published' AND (image_url=ANY(%s) OR file_url=ANY(%s)) FOR SHARE", (material_id, paths, paths))
                else:
                    cur.execute("""
                        SELECT l.id FROM academy_lessons l JOIN academy_courses c ON c.id=l.course_id
                        WHERE l.id=%s AND COALESCE(c.is_published,TRUE)
                        AND EXISTS (SELECT 1 FROM regexp_split_to_table(COALESCE(l.content,''), '[[:space:]<]+') AS parts(value)
                                    WHERE parts.value=ANY(%s))
                        FOR SHARE OF l,c
                    """, (material_id, paths))
                if not cur.fetchone():
                    return "not_found"
                cur.execute("""
                    INSERT INTO protected_legacy_upload_grants(filename,material_kind,material_id,approved_by)
                    VALUES (%s,%s,%s,%s)
                    ON CONFLICT (filename,material_kind,material_id) DO UPDATE
                    SET approved_by=EXCLUDED.approved_by,approved_at=NOW()
                    WHERE protected_legacy_upload_grants.approved_by IS NULL
                    RETURNING filename
                """, (filename,kind,material_id,actor_id))
            else:
                cur.execute("""
                    DELETE FROM protected_legacy_upload_grants
                    WHERE filename=%s AND material_kind=%s AND material_id=%s RETURNING filename
                """, (filename,kind,material_id))
            if not cur.fetchone():
                return "unchanged"
            cur.execute("""
                INSERT INTO protected_legacy_upload_audit(actor_id,filename,material_kind,material_id,action)
                VALUES (%s,%s,%s,%s,%s)
            """, (actor_id,filename,kind,material_id,action))
            return "changed"


def inspect_legacy_grants(actor_id, filename):
    """Privileged metadata-only review; never returns file bytes or grants access."""
    if not valid_grant_target(filename, "news", 1):
        return None
    paths = ["/uploads/" + filename, "/api/download/" + filename]
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT is_admin,is_super_admin,is_fired,position FROM users WHERE user_id=%s FOR SHARE", (actor_id,))
            actor = cur.fetchone()
            if not actor or actor[2] or (actor[3] or "").strip().casefold() == "тайный гость":
                return None
            if not _is_hr_or_super(dict(zip(("is_admin","is_super_admin","is_fired","position"), actor))):
                return None
            cur.execute("SELECT 1 FROM protected_uploads WHERE filename=%s", (filename,))
            registered = cur.fetchone() is not None
            cur.execute("""
                WITH refs AS (
                    SELECT 'news' AS kind, id::bigint AS material_id, status FROM news
                    WHERE image_url=ANY(%s)
                    UNION
                    SELECT 'standard', id::bigint, status FROM standards
                    WHERE image_url=ANY(%s) OR file_url=ANY(%s)
                    UNION
                    SELECT 'academy', l.id::bigint, CASE WHEN COALESCE(c.is_published,TRUE)
                        THEN 'published' ELSE 'draft' END
                    FROM academy_lessons l JOIN academy_courses c ON c.id=l.course_id
                    WHERE EXISTS (SELECT 1 FROM regexp_split_to_table(COALESCE(l.content,''), '[[:space:]<]+') AS parts(value)
                                  WHERE parts.value=ANY(%s))
                ), grants AS (
                    SELECT material_kind AS kind, material_id, approved_by, approved_at
                    FROM protected_legacy_upload_grants WHERE filename=%s
                )
                SELECT COALESCE(r.kind,g.kind),COALESCE(r.material_id,g.material_id),
                    r.status,g.approved_by,g.approved_at,g.material_id IS NOT NULL
                FROM refs r FULL OUTER JOIN grants g USING(kind,material_id)
                ORDER BY 1,2 LIMIT 201
            """, (paths,paths,paths,paths,filename))
            rows = cur.fetchall()
            cur.execute("""
                SELECT actor_id,material_kind,material_id,action,created_at
                FROM protected_legacy_upload_audit WHERE filename=%s ORDER BY id DESC LIMIT 101
            """, (filename,))
            audit = cur.fetchall()
    return {
        "filename": filename, "registered": registered,
        "exists": resolve_upload_file(filename) is not None,
        "references": [{"kind": k, "material_id": str(mid), "status": status,
                        "approved_by": str(by) if by is not None else None,
                        "approved_at": at.isoformat() if at else None,
                        "has_grant": grant}
                       for k,mid,status,by,at,grant in rows[:200]],
        "references_truncated": len(rows)>200,
        "history": [{"actor_id": str(actor) if actor is not None else None, "kind": k, "material_id": str(mid),
                     "action": action, "created_at": at.isoformat()}
                    for actor,k,mid,action,at in audit[:100]],
        "history_truncated": len(audit)>100,
    }
