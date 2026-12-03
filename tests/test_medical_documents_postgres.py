import os
import base64
import json
import secrets
from contextlib import contextmanager
from pathlib import Path

import psycopg2
from psycopg2 import sql
import pytest

from utils import medical_documents as docs
from utils.medical_encryption import MedicalEncryptionError


@pytest.fixture
def medical_db(monkeypatch):
    dsn = os.getenv("WEB_SESSION_TEST_DSN")
    if not dsn:
        pytest.skip("WEB_SESSION_TEST_DSN is not configured")
    monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS", json.dumps({"fixture-v1": base64.b64encode(secrets.token_bytes(32)).decode("ascii")}))
    monkeypatch.setenv("MEDICAL_ENCRYPTION_ACTIVE_KEY", "fixture-v1")
    schema = "medical_test_" + secrets.token_hex(8)
    conn = psycopg2.connect(dsn)
    migrations = Path(__file__).resolve().parents[1] / "database"
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
                cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                cur.execute((migrations / "000_create_core_tables.sql").read_text())
                for _ in range(2):
                    cur.execute((migrations / "033_medical_documents.sql").read_text())
                    cur.execute((migrations / "034_medical_document_versions.sql").read_text())
                    cur.execute((migrations / "035_medical_encryption.sql").read_text())
                    cur.execute((migrations / "036_medical_scan_audit.sql").read_text())
                    cur.execute((migrations / "037_security_incidents.sql").read_text())
                    cur.execute((migrations / "038_security_response_targets.sql").read_text())
                cur.execute("""
                    INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_admin,is_super_admin,permissions)
                    VALUES
                    (1,'HR','hr001','HR','a',TRUE,FALSE,'{}'),
                    (2,'TU','tu001','Территориальный управляющий','a',TRUE,FALSE,'{"medbook_edit":true}'),
                    (3,'Local','loc01','Manager','a',TRUE,FALSE,'{"medbook_edit":true}'),
                    (4,'Other','oth01','Manager','b',TRUE,FALSE,'{"medbook_edit":true}'),
                    (5,'Staff A','sta01','Cook','a',FALSE,FALSE,'{}'),
                    (6,'Staff B','stb01','Cook','b',FALSE,FALSE,'{}'),
                    (7,'Guest','gst01','Тайный гость','a',FALSE,FALSE,'{}'),
                    (8,'Super','sup01','Admin',NULL,TRUE,TRUE,'{}'),
                    (9,'Read TU','tu002','Территориальный управляющий','b',TRUE,FALSE,'{}');
                    INSERT INTO restaurants(key,name,territory_manager_id) VALUES ('a','A',2),('b','B',9);
                """)

        @contextmanager
        def get_conn():
            with conn:
                yield conn

        monkeypatch.setattr(docs, "get_conn", get_conn)
        monkeypatch.setattr(docs, "scan_payload", lambda payload: "clean")
        yield conn
    finally:
        conn.rollback()
        with conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        conn.close()


def execute(conn, statement, params=()):
    with conn:
        with conn.cursor() as cur:
            cur.execute(statement, params)


@pytest.mark.parametrize("mime,payload,valid", [
    ("application/pdf", b"%PDF-1.7", True),
    ("image/jpeg", b"\xff\xd8\xfffixture", True),
    ("image/png", b"\x89PNG\r\n\x1a\nfixture", True),
    ("text/html", b"<html>", False),
    ("application/pdf", b"<html>", False),
    ("image/png", b"", False),
])
def test_document_type_validation(mime,payload,valid):
    assert docs.valid_document(mime,payload) is valid


def test_medical_document_size_limit():
    assert not docs.valid_document("application/pdf", b"%PDF-" + b"x"*docs.MAX_MEDICAL_BYTES)


def test_medical_documents_scope_and_live_role_changes(medical_db):
    data = b"%PDF-1.7 synthetic fixture"
    doc = docs.store_document(3,5,"application/pdf",data)
    assert doc
    assert docs.store_document(3,6,"application/pdf",data) is None
    assert docs.store_document(2,7,"application/pdf",data) is None
    assert docs.store_document(9,6,"application/pdf",data) is None
    assert docs.download_document(1,5,doc) == ("application/pdf",data)
    assert docs.download_document(2,5,doc) == ("application/pdf",data)
    assert docs.download_document(3,5,doc) == ("application/pdf",data)
    assert docs.download_document(8,5,doc) == ("application/pdf",data)
    for actor in (4,5,7,9):
        assert docs.download_document(actor,5,doc) is None
    assert docs.download_document(1,6,doc) is None
    assert docs.list_documents(4,5) is None
    assert docs.list_documents(3,5)["documents"][0]["id"] == doc
    execute(medical_db,"UPDATE users SET restaurant_key='b' WHERE user_id=5")
    assert docs.download_document(2,5,doc) is None
    assert docs.download_document(3,5,doc) is None
    assert docs.download_document(9,5,doc) == ("application/pdf",data)
    execute(medical_db,"UPDATE users SET is_fired=TRUE WHERE user_id=5")
    assert docs.download_document(1,5,doc) is None
    with medical_db:
        with medical_db.cursor() as cur:
            cur.execute("SELECT action,COUNT(*) FROM medical_document_audit GROUP BY action")
            assert dict(cur.fetchall()) == {"upload":1,"download":5,"list":1}


def test_upload_rolls_back_if_medical_audit_fails(medical_db):
    execute(medical_db,"ALTER TABLE medical_document_audit ADD CHECK (action <> 'upload')")
    with pytest.raises(psycopg2.Error):
        docs.store_document(1,5,"application/pdf",b"%PDF-1.7 fixture")
    assert docs.list_documents(1,5)["documents"] == []


def test_medical_version_chain_preserves_reference_and_old_payload(medical_db):
    execute(medical_db,"INSERT INTO medbook_doctors(id,name) VALUES (10,'Fixture doctor')")
    execute(medical_db,"INSERT INTO medbook_tests(id,name) VALUES (10,'Fixture test')")
    old = docs.store_document(3,5,"application/pdf",b"%PDF-old","doctor",10)
    assert old
    assert docs.store_document(3,5,"application/pdf",b"%PDF-invalid","doctor",999) is None
    assert docs.store_document(3,5,"application/pdf",b"%PDF-invalid","unknown",10) is None
    assert docs.store_document(3,6,"application/pdf",b"%PDF-invalid",replaces_id=old) is None
    assert docs.store_document(4,5,"application/pdf",b"%PDF-invalid",replaces_id=old) is None
    assert docs.store_document(3,5,"application/pdf",b"%PDF-invalid","test",10,old) is None
    execute(medical_db,"UPDATE medbook_doctors SET name='Renamed' WHERE id=10")
    new = docs.store_document(3,5,"application/pdf",b"%PDF-new",replaces_id=old)
    assert new and new != old
    assert docs.store_document(3,5,"application/pdf",b"%PDF-duplicate",replaces_id=old) is None
    rows = {r["id"]:r for r in docs.list_documents(1,5)["documents"]}
    assert rows[old]["current"] is False
    assert rows[new]["current"] is True
    assert rows[new]["replaces_id"] == old
    assert rows[new]["reference_name"] == "Fixture doctor"
    assert docs.download_document(1,5,old) == ("application/pdf",b"%PDF-old")
    assert docs.download_document(1,5,new) == ("application/pdf",b"%PDF-new")
    with medical_db:
        with medical_db.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM medical_document_audit WHERE action='replace'")
            assert cur.fetchone()[0] == 1


def test_database_contains_only_ciphertext_and_detects_tampering(medical_db):
    payload = b"%PDF-1.7 synthetic fixture"
    doc = docs.store_document(1,5,"application/pdf",payload)
    with medical_db:
        with medical_db.cursor() as cur:
            cur.execute("SELECT payload,encryption_key_id,encryption_nonce,plaintext_size FROM medical_documents WHERE id=%s",(doc,))
            encrypted,key,nonce,size = cur.fetchone()
            assert bytes(encrypted) != payload
            assert len(encrypted) == len(payload)+16
            assert key == "fixture-v1" and len(nonce)==12 and size==len(payload)
    assert docs.download_document(1,5,doc)==("application/pdf",payload)
    execute(medical_db,"UPDATE medical_documents SET payload=set_byte(payload,0,get_byte(payload,0)#1) WHERE id=%s",(doc,))
    with pytest.raises(MedicalEncryptionError):
        docs.download_document(1,5,doc)


def test_missing_key_prevents_writes_and_plaintext_reads(medical_db, monkeypatch):
    monkeypatch.delenv("MEDICAL_ENCRYPTION_KEYS")
    with pytest.raises(MedicalEncryptionError):
        docs.store_document(1,5,"application/pdf",b"%PDF-fixture")
    assert docs.list_documents(1,5)["documents"] == []
    execute(medical_db,"INSERT INTO medical_documents(id,employee_id,media_type,payload) VALUES (%s,5,'application/pdf',%s)",
            ("12345678-1234-4234-8234-123456789abc",b"%PDF-old"))
    with pytest.raises(MedicalEncryptionError):
        docs.download_document(1,5,"12345678-1234-4234-8234-123456789abc")


def test_rotation_preserves_versions_and_legacy_payloads(medical_db, monkeypatch):
    from scripts.rotate_medical_documents import rotate
    old = docs.store_document(1,5,"application/pdf",b"%PDF-old")
    new = docs.store_document(1,5,"application/pdf",b"%PDF-new",replaces_id=old)
    legacy = "12345678-1234-4234-8234-123456789abc"
    execute(medical_db,"INSERT INTO medical_documents(id,employee_id,media_type,payload) VALUES (%s,5,'application/pdf',%s)",
            (legacy,b"%PDF-legacy"))
    keys = json.loads(os.environ["MEDICAL_ENCRYPTION_KEYS"])
    keys["fixture-v2"] = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS",json.dumps(keys))
    monkeypatch.setenv("MEDICAL_ENCRYPTION_ACTIVE_KEY","fixture-v2")
    with medical_db:
        report = rotate(medical_db,batch_size=1)
    assert report == {"verified":2,"already_current":0,"legacy_plaintext":1,"rotation_candidates":3,"converted":0}
    with pytest.raises(MedicalEncryptionError):
        with medical_db:
            rotate(medical_db,apply=True,batch_size=1)
    with medical_db:
        assert rotate(medical_db,batch_size=1)==report
    with medical_db:
        assert rotate(medical_db,apply=True,allow_plaintext=True,batch_size=1)["converted"]==3
    with medical_db:
        assert rotate(medical_db,apply=True)["converted"]==0
    monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS",json.dumps({"fixture-v2":keys["fixture-v2"]}))
    assert docs.download_document(1,5,old)==("application/pdf",b"%PDF-old")
    assert docs.download_document(1,5,new)==("application/pdf",b"%PDF-new")
    assert docs.download_document(1,5,legacy)==("application/pdf",b"%PDF-legacy")
    rows={r["id"]:r for r in docs.list_documents(1,5)["documents"]}
    assert rows[old]["current"] is False
    assert rows[new]["replaces_id"]==old
    assert rows[new]["current"] is True


def test_rotation_rolls_back_on_late_integrity_failure(medical_db, monkeypatch):
    from scripts.rotate_medical_documents import rotate
    from utils.medical_encryption import encrypt_document
    first="00000000-0000-4000-8000-000000000001"
    second="00000000-0000-4000-8000-000000000002"
    for doc in (first,second):
        key,nonce,payload,size=encrypt_document(doc,5,"application/pdf",b"%PDF-fixture")
        execute(medical_db,"INSERT INTO medical_documents(id,employee_id,media_type,payload,encryption_key_id,encryption_nonce,plaintext_size) VALUES (%s,5,'application/pdf',%s,%s,%s,%s)",
                (doc,payload,key,nonce,size))
    execute(medical_db,"UPDATE medical_documents SET payload=set_byte(payload,0,get_byte(payload,0)#1) WHERE id=%s",(second,))
    keys=json.loads(os.environ["MEDICAL_ENCRYPTION_KEYS"])
    keys["fixture-v2"]=base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS",json.dumps(keys))
    monkeypatch.setenv("MEDICAL_ENCRYPTION_ACTIVE_KEY","fixture-v2")
    with pytest.raises(MedicalEncryptionError):
        with medical_db:
            rotate(medical_db,apply=True,batch_size=1)
    with medical_db:
        with medical_db.cursor() as cur:
            cur.execute("SELECT encryption_key_id FROM medical_documents ORDER BY id")
            assert cur.fetchall()==[("fixture-v1",),("fixture-v1",)]
    assert docs.download_document(1,5,first)==("application/pdf",b"%PDF-fixture")


@pytest.mark.parametrize("verdict", ["blocked", "unavailable"])
def test_medical_scans_fail_closed_and_record_rejections(medical_db, monkeypatch, verdict):
    payload = b"%PDF-fixture"
    doc = docs.store_document(1,5,"application/pdf",payload)
    monkeypatch.setattr(docs,"scan_payload",lambda _: verdict)
    assert docs.store_document(1,5,"application/pdf",payload) == docs.ScanRejected(verdict)
    assert docs.store_document(1,5,"application/pdf",payload,replaces_id=doc) == docs.ScanRejected(verdict)
    assert docs.download_document(1,5,doc) == docs.ScanRejected(verdict)
    assert docs.download_document(4,5,doc) is None
    rows = docs.list_documents(1,5)["documents"]
    assert len(rows)==1 and rows[0]["id"]==doc and rows[0]["current"]
    with medical_db:
        with medical_db.cursor() as cur:
            cur.execute("SELECT operation,verdict FROM medical_scan_audit ORDER BY id")
            assert cur.fetchall()==[("upload",verdict),("upload",verdict),("download",verdict)]


def test_security_overview_current_roles_and_minimized_events(medical_db, monkeypatch):
    from utils import security_monitoring as monitoring
    from contextlib import contextmanager
    @contextmanager
    def connect():
        with medical_db:
            yield medical_db
    monkeypatch.setattr(monitoring,"get_conn",connect)
    monkeypatch.setattr(monitoring,"scanner_status",lambda:{"availability":"not_configured"})
    execute(medical_db,"INSERT INTO medical_scan_audit(actor_id,employee_id,operation,verdict) VALUES (3,5,'upload','blocked'),(3,5,'download','unavailable')")
    assert monitoring.security_overview(2) is None
    assert monitoring.security_overview(3) is None
    assert monitoring.security_overview(7) is None
    for actor in (1,8):
        result=monitoring.security_overview(actor)
        assert result["last_24h"]=={"blocked":1,"unavailable":1}
        assert len(result["events"])==2
        assert set(result["events"][0])=={"id","operation","verdict","created_at"}
    execute(medical_db,"UPDATE users SET is_fired=TRUE WHERE user_id=1")
    assert monitoring.security_overview(1) is None


def test_incident_lifecycle_and_current_privileges(medical_db, monkeypatch):
    from utils import security_incidents as incidents
    @contextmanager
    def connect():
        with medical_db:
            yield medical_db
    monkeypatch.setattr(incidents,"get_conn",connect)
    execute(medical_db,"INSERT INTO medical_scan_audit(actor_id,employee_id,operation,verdict) VALUES (3,5,'upload','blocked'),(3,5,'download','unavailable')")
    assert incidents.list_incidents(2) is None
    blocked, = incidents.list_incidents(1)["incidents"]
    bid=int(blocked["id"])
    assert blocked["kind"]=="blocked_file"
    assert incidents.transition_incident(3,bid,"acknowledged")=="forbidden"
    assert incidents.transition_incident(1,bid,"resolved")=="conflict"
    assert incidents.transition_incident(1,bid,"acknowledged")=="changed"
    assert incidents.transition_incident(8,bid,"acknowledged")=="unchanged"
    assert incidents.transition_incident(8,bid,"resolved")=="changed"
    assert incidents.transition_incident(1,bid,"acknowledged")=="conflict"
    assert [r["action"] for r in incidents.incident_history(1,bid)["history"]]==["resolved","acknowledged","created"]
    assert incidents.incident_history(2,bid) is None
    execute(medical_db,"UPDATE users SET is_fired=TRUE WHERE user_id=1")
    assert incidents.list_incidents(1) is None


def test_scanner_incident_deduplication_recovery_and_recurrence(medical_db,monkeypatch):
    from utils import security_incidents as incidents
    @contextmanager
    def connect():
        with medical_db:
            yield medical_db
    monkeypatch.setattr(incidents,"get_conn",connect)
    state={"availability":"unavailable","freshness":"unknown"}
    monkeypatch.setattr(incidents,"scanner_status",lambda:state)
    incidents.reconcile_scanner()
    incidents.reconcile_scanner()
    row, = incidents.list_incidents(8)["incidents"]
    iid=int(row["id"])
    assert row["kind"]=="scanner_unavailable"
    assert incidents.transition_incident(8,iid,"acknowledged")=="changed"
    assert incidents.transition_incident(8,iid,"resolved")=="conflict"
    state.update(availability="busy")
    incidents.reconcile_scanner()
    assert incidents.transition_incident(8,iid,"resolved")=="conflict"
    state.update(availability="available",freshness="stale")
    incidents.reconcile_scanner()
    rows=incidents.list_incidents(8)["incidents"]
    assert len(rows)==2
    assert next(r for r in rows if r["id"]==str(iid))["recovered_at"]
    state.update(availability="unavailable",freshness="unknown")
    incidents.reconcile_scanner()
    assert incidents.transition_incident(8,iid,"resolved")=="conflict"
    state.update(availability="available",freshness="fresh")
    incidents.reconcile_scanner()
    assert incidents.transition_incident(8,iid,"resolved")=="changed"
    assert [r["action"] for r in incidents.incident_history(8,iid)["history"]]==[
        "resolved","recovered","recurred","recovered","acknowledged","created"]


def test_notification_targets_and_late_acknowledgement(medical_db,monkeypatch):
    from utils import security_incidents as incidents
    @contextmanager
    def connect():
        with medical_db:
            yield medical_db
    monkeypatch.setattr(incidents,"get_conn",connect)
    execute(medical_db,"INSERT INTO security_incidents(kind,created_at) VALUES ('scanner_unavailable',NOW()-INTERVAL '16 minutes'),('signature_stale',NOW()-INTERVAL '30 minutes')")
    execute(medical_db,"INSERT INTO medical_scan_audit(actor_id,employee_id,operation,verdict) VALUES (3,5,'upload','blocked')")
    assert incidents.notification_counts(2) is None
    assert incidents.notification_counts(3) is None
    assert incidents.notification_counts(1)=={"open":3,"critical":1,"overdue":1}
    rows=incidents.list_incidents(8)["incidents"]
    assert rows[0]["kind"]=="scanner_unavailable"
    assert rows[0]["severity"]=="critical"
    assert rows[0]["response_state"]=="overdue"
    assert rows[1]["response_state"]=="pending"
    assert incidents.transition_incident(1,int(rows[0]["id"]),"acknowledged")=="changed"
    assert incidents.notification_counts(8)=={"open":2,"critical":0,"overdue":0}
    row=next(r for r in incidents.list_incidents(8)["incidents"] if r["id"]==rows[0]["id"])
    assert row["response_state"]=="late" and row["acknowledged_at"]
    execute(medical_db,"UPDATE users SET is_fired=TRUE WHERE user_id=1")
    assert incidents.notification_counts(1) is None


def test_encrypted_medical_backup_restore(medical_db, monkeypatch):
    """Real pg_dump/pg_restore of synthetic documents in disposable CI PostgreSQL."""
    import re
    import subprocess
    from psycopg2.extensions import make_dsn, parse_dsn

    container = os.getenv("MEDICAL_BACKUP_CI_CONTAINER")
    if not container:
        pytest.skip("Medical backup rehearsal requires disposable CI container")
    dsn = os.environ["WEB_SESSION_TEST_DSN"]
    options = parse_dsn(dsn)
    assert os.getenv("GITHUB_ACTIONS") == "true"
    assert re.fullmatch(r"[a-f0-9]{64}", container)
    assert options.get("host") == "127.0.0.1"
    assert options.get("dbname") == "attendance_test"
    assert options.get("user") == "attendance"

    old_data = b"%PDF-1.7 synthetic backup original"
    new_data = b"%PDF-1.7 synthetic backup replacement"
    old = docs.store_document(1, 5, "application/pdf", old_data)
    keys = json.loads(os.environ["MEDICAL_ENCRYPTION_KEYS"])
    keys["fixture-v2"] = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS", json.dumps(keys))
    monkeypatch.setenv("MEDICAL_ENCRYPTION_ACTIVE_KEY", "fixture-v2")
    new = docs.store_document(1, 5, "application/pdf", new_data, replaces_id=old)
    assert old and new and old != new
    with medical_db:
        with medical_db.cursor() as cur:
            cur.execute("SELECT current_schema()")
            schema = cur.fetchone()[0]
            assert re.fullmatch(r"medical_test_[a-f0-9]{16}", schema)
            cur.execute("SELECT id::text, encryption_key_id, payload FROM medical_documents ORDER BY id")
            original_rows = [(i, k, bytes(p)) for i, k, p in cur.fetchall()]
            assert {k for _, k, _ in original_rows} == {"fixture-v1", "fixture-v2"}
            assert all(p not in (old_data, new_data) for _, _, p in original_rows)
            cur.execute("SELECT action, count(*) FROM medical_document_audit GROUP BY action")
            original_audit = dict(cur.fetchall())

    # Database and keys never share a backup artifact. All fixtures are synthetic;
    # the custom-format dump stays in process memory, not CI logs or artifacts.
    def docker(*args, data=None):
        command = ["docker", "exec"]
        if data is not None:
            command.append("-i")
        command.extend([container, *args])
        result = subprocess.run(command, input=data, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=60, check=False)
        assert result.returncode == 0, "Isolated medical backup command failed"
        return result.stdout

    dump = docker("pg_dump", "-U", "attendance", "-Fc", "--no-owner", "--no-acl",
                  "--schema", schema, "attendance_test")
    assert dump.startswith(b"PGDMP")
    restore_db = "medical_restore_" + secrets.token_hex(8)
    admin = psycopg2.connect(dsn)
    admin.autocommit = True
    restored = None
    created = False
    try:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(restore_db)))
            created = True
        docker("pg_restore", "--exit-on-error", "--no-owner", "--no-acl", "-U",
               "attendance", "-d", restore_db, data=dump)
        restored = psycopg2.connect(make_dsn(dsn, dbname=restore_db))
        with restored:
            with restored.cursor() as cur:
                cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                cur.execute("SELECT id::text, encryption_key_id, payload FROM medical_documents ORDER BY id")
                assert [(i, k, bytes(p)) for i, k, p in cur.fetchall()] == original_rows
                cur.execute("SELECT action, count(*) FROM medical_document_audit GROUP BY action")
                assert dict(cur.fetchall()) == original_audit

        @contextmanager
        def restored_connection():
            with restored:
                yield restored

        monkeypatch.setattr(docs, "get_conn", restored_connection)
        rows = {r["id"]: r for r in docs.list_documents(1, 5)["documents"]}
        assert rows[old]["current"] is False
        assert rows[new]["current"] is True
        assert rows[new]["replaces_id"] == old
        assert docs.download_document(1, 5, old) == ("application/pdf", old_data)
        assert docs.download_document(1, 5, new) == ("application/pdf", new_data)
        assert docs.download_document(4, 5, new) is None
        monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS", json.dumps({"fixture-v2": keys["fixture-v2"]}))
        with pytest.raises(MedicalEncryptionError):
            docs.download_document(1, 5, old)
        assert docs.download_document(1, 5, new) == ("application/pdf", new_data)
        monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS", json.dumps(keys))
        assert docs.download_document(1, 5, old) == ("application/pdf", old_data)
    finally:
        if restored is not None:
            restored.close()
        try:
            if created:
                with admin.cursor() as cur:
                    cur.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(restore_db)))
        finally:
            admin.close()
