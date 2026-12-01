"""Verify or convert medical payloads in an isolated staging database.

Dry run is the default. Never prints keys, document IDs, employee IDs or payloads.
Requires the application to be stopped during an apply operation.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

import psycopg2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.medical_encryption import (
    MedicalEncryptionError, decrypt_document, encrypt_document, load_keyring,
)


def rotate(conn, apply=False, allow_plaintext=False, batch_size=4):
    """Caller owns the transaction; any exception must roll back the entire run."""
    if type(batch_size) is not int or not 1 <= batch_size <= 10:
        raise ValueError("Invalid batch size")
    active, _ = load_keyring()
    counts = {"verified": 0, "already_current": 0, "legacy_plaintext": 0,
              "rotation_candidates": 0, "converted": 0}
    with conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='10s'")
        cur.execute("SET LOCAL statement_timeout='120s'")
        if apply:
            cur.execute("LOCK TABLE medical_documents IN SHARE ROW EXCLUSIVE MODE")
        last_id = None
        while True:
            cur.execute("""
                SELECT id::text,employee_id,media_type,payload,
                       encryption_key_id,encryption_nonce,plaintext_size
                FROM medical_documents
                WHERE (%s::uuid IS NULL OR id>%s::uuid)
                ORDER BY id LIMIT %s
            """, (last_id, last_id, batch_size))
            rows = cur.fetchall()
            if not rows:
                break
            for doc_id, employee, mime, stored, key, nonce, size in rows:
                last_id = doc_id
                if key is None:
                    if nonce is not None or size is not None:
                        raise MedicalEncryptionError("Invalid legacy metadata")
                    plain = bytes(stored)
                    if not 0 < len(plain) <= 10 * 1024 * 1024:
                        raise MedicalEncryptionError("Invalid legacy payload size")
                    counts["legacy_plaintext"] += 1
                    if apply and not allow_plaintext:
                        raise MedicalEncryptionError("Explicit legacy conversion authorization required")
                else:
                    plain = decrypt_document(doc_id, employee, mime, key, nonce, stored, size)
                    counts["verified"] += 1
                    if key == active:
                        counts["already_current"] += 1
                        continue
                counts["rotation_candidates"] += 1
                if not apply:
                    continue
                new_key, new_nonce, ciphertext, new_size = encrypt_document(doc_id, employee, mime, plain)
                if new_key != active:
                    raise MedicalEncryptionError("Active key changed during rotation")
                if decrypt_document(doc_id, employee, mime, new_key, new_nonce, ciphertext, new_size) != plain:
                    raise MedicalEncryptionError("Round-trip verification failed")
                cur.execute("""
                    UPDATE medical_documents SET payload=%s,encryption_key_id=%s,
                        encryption_nonce=%s,plaintext_size=%s
                    WHERE id=%s
                """, (ciphertext,new_key,new_nonce,new_size,doc_id))
                if cur.rowcount != 1:
                    raise MedicalEncryptionError("Unexpected update count")
                counts["converted"] += 1
        if apply:
            cur.execute("SELECT COUNT(*) FROM medical_documents WHERE encryption_key_id IS DISTINCT FROM %s", (active,))
            if cur.fetchone()[0]:
                raise MedicalEncryptionError("Rotation verification incomplete")
    return counts


def staging_dsn():
    dsn = os.environ.get("MEDICAL_ROTATION_DSN", "")
    url = urlsplit(dsn)
    if (os.environ.get("ENV") != "staging" or url.scheme not in ("postgresql", "postgres")
        or url.hostname != "cnpg-wokker-test-db-rw" or not url.username
        or not url.path.strip("/") or url.query or url.fragment):
        raise MedicalEncryptionError("Refusing non-staging database configuration")
    return dsn, url.username, url.path.lstrip("/")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--allow-plaintext", action="store_true")
    parser.add_argument("--maintenance-confirmed", action="store_true",
                        help="Confirm staging writers are stopped and backup restore verified")
    args = parser.parse_args()
    if args.apply and not args.maintenance_confirmed:
        parser.error("--apply requires --maintenance-confirmed")
    if args.allow_plaintext and not args.apply:
        parser.error("--allow-plaintext is only valid with --apply")
    dsn, expected_user, expected_db = staging_dsn()
    with closing(psycopg2.connect(dsn, connect_timeout=10)) as conn:
        conn.set_session(readonly=not args.apply,
                         isolation_level="READ COMMITTED" if args.apply else "REPEATABLE READ")
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT current_user,current_database()")
                if cur.fetchone() != (expected_user,expected_db):
                    raise MedicalEncryptionError("Unexpected database identity")
            result = rotate(conn, apply=args.apply, allow_plaintext=args.allow_plaintext)
    print(json.dumps({"mode": "apply" if args.apply else "verify", **result}, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (MedicalEncryptionError, psycopg2.Error, OSError, ValueError):
        sys.exit("Medical rotation failed; transaction not confirmed. Inspect staging state securely.")
