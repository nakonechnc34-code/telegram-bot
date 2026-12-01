"""Read-only inventory of protected uploads. No grants, deletes or file reads.

Run from repository root with DATABASE_URL and --uploads-dir.
Reports contain internal filenames and material IDs, not file contents.
"""
import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import sys

import psycopg2


LOCAL_REFERENCE = re.compile(r"^/(?:uploads|api/download)/([^/?#\\\x00-\x1f\x7f]+)$")
LESSON_SPLIT = re.compile(r"[\s<]+")
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".pdf", ".doc",
                      ".docx", ".xls", ".xlsx", ".txt", ".csv"}


def reference_name(value):
    match = LOCAL_REFERENCE.fullmatch(value or "")
    if not match:
        return None
    filename = match.group(1)
    if len(filename) > 255 or Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        return None
    return filename


def collect_inventory(root, registered, references, approvals):
    """Return metadata only. A matching reference is a candidate, never approval."""
    records = []
    observed = set()
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        name = entry.name
        observed.add(name)
        refs = references.get(name, [])
        if entry.is_symlink() or not entry.is_file() or reference_name("/uploads/" + name) != name:
            status = "unsafe_entry"
        elif name in registered:
            status = "registered" if registered[name] is not None else "deleted_owner"
        elif refs:
            status = "legacy_review_required"
        else:
            status = "unreferenced_review_required"
        records.append({"filename": name, "status": status, "references": refs,
                        "existing_grants": approvals.get(name, [])})
    for name in sorted((set(registered) | set(references) | set(approvals)) - observed):
        records.append({"filename": name, "status": "missing_file",
                        "references": references.get(name, []),
                        "existing_grants": approvals.get(name, [])})
    return {"summary": dict(Counter(r["status"] for r in records)), "files": records}


def snapshot(conn):
    registered, refs, approvals = {}, defaultdict(list), defaultdict(list)
    with conn.cursor() as cur:
        cur.execute("SELECT filename, owner_id FROM protected_uploads")
        registered.update(cur.fetchall())
        cur.execute("""
            SELECT 'news', id, status, image_url FROM news
            UNION ALL
            SELECT 'standard', id, status, file_url FROM standards
            UNION ALL
            SELECT 'standard', id, status, image_url FROM standards
        """)
        for kind, mid, status, url in cur.fetchall():
            name = reference_name(url)
            if name:
                item = {"kind": kind, "id": mid, "status": status}
                if item not in refs[name]:
                    refs[name].append(item)
        cur.execute("""
            SELECT l.id, COALESCE(c.is_published, TRUE), l.content
            FROM academy_lessons l JOIN academy_courses c ON c.id=l.course_id
        """)
        for mid, published, content in cur.fetchall():
            names = {reference_name(part) for part in LESSON_SPLIT.split(content or "")}
            for name in names - {None}:
                refs[name].append({"kind": "academy", "id": mid,
                                   "status": "published" if published else "draft"})
        cur.execute("SELECT filename, material_kind, material_id, approved_by IS NOT NULL FROM protected_legacy_upload_grants")
        for name, kind, mid, active in cur.fetchall():
            approvals[name].append({"kind": kind, "id": mid, "approver_present": active})
    return registered, refs, approvals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uploads-dir", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path,
                        help="New private JSON file outside repository and uploads")
    args = parser.parse_args()
    root = args.uploads_dir.resolve(strict=True)
    if not root.is_dir():
        parser.error("uploads-dir must be a directory")
    report = args.report.resolve()
    repo = Path(__file__).resolve().parents[1]
    if report.is_relative_to(root) or report.is_relative_to(repo):
        parser.error("report must be outside repository and uploads")
    if args.report.exists() or args.report.is_symlink():
        parser.error("report already exists")
    if not os.environ.get("DATABASE_URL"):
        parser.error("DATABASE_URL is required")
    with psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=10) as conn:
        conn.set_session(readonly=True, isolation_level="REPEATABLE READ")
        with conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout = '30s'")
        data = collect_inventory(root, *snapshot(conn))
    fd = os.open(report, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(json.dumps(data["summary"], sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, psycopg2.Error, ValueError):
        sys.exit("Inventory failed; no database or upload changes performed.")
