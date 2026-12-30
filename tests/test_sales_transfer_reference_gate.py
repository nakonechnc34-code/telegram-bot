"""Synthetic acceptance gate for Sales import references; no runtime registration.

Run: python -m unittest discover -s tests -p test_sales_transfer_reference_gate.py
At the separately approved frozen source, privately obtain the complete Sales
metadata projection (id, filename, file_path, status, EXISTS matching
sales_iiko_snapshots.import_id AS iiko) and the independently witnessed source
catalog (only data/uploads/sales entries). Repeat with restored database and
restored files; preserve DATA_DIR=/data and verify exact database/manifest
identity and fsync. The fixture here accepts metadata projections and exact
catalogs only; does not open a database, archive or real file. A missing row
cannot be detected if both extracts omit it: independent completeness and
source freeze must be confirmed before treating any result as meaningful.
For actual archive proof use #943 and its independent catalog and exact hash.
Output only counts/HOLD code; never print real paths or raw metadata. No
deletion, path rewrite, data activation, or broad static-file serving.

Other module gates (not verified by this fixture): control_check_photos,
control_task_photos, control_report_version_photos and receipt content are
BYTEA (database/014,015,027,029,031,032); compare inside database restore, never
copy them into uploads. Request the real registered photo/PDF handlers as
allowed and disallowed central-session actors; verify guest identity masking.
Generic routes/core.py GET /uploads/{filename} only authenticates, not per-file
scope: do not expose this on a new private-module ingress. News/standards have
scoped routes/portal_staff.py, Academy uses published lesson attachment check
in routes/portal_academy.py; exact role/scope + missing-file tests remain.
File URLs may be external or content-embedded: no blind URL fetch or copying
all uploads. Invoice SQL docs/sql/procurement-invoices-pilot.sql has opaque
media metadata and synthetic storage, not real provider or file paths. Keep
invoice OFF and forbid orphan deletion. Tabell, Orders and Control reader
proofs do not establish live deployment. Only after separately approved
restore, verify same session, per-module permissions, negative paths, and
independent restart; no legacy fallback, guest identity exposure, or writer
activation. A failure is HOLD, not a reason to delete old files.
"""
import re
import unittest

_ROOT = "/data/"
_NAME = re.compile(r"data/uploads/sales/[0-9]{8}_[0-9]{6}_[a-f0-9]{8}\.(xlsx|csv)")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_STATES = {"completed", "error", "replaced"}


def _hold(code):
    raise ValueError(code)


def _rows(rows):
    if not isinstance(rows, list) or len(rows) > 50000:
        _hold("METADATA_LIMIT")
    records, paths = {}, set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "filename", "file_path", "status", "iiko"}:
            _hold("METADATA_SHAPE")
        ident, name, path, status, iiko = (row[k] for k in ("id", "filename", "file_path", "status", "iiko"))
        if (type(ident) is not int or ident <= 0 or ident in records
                or not isinstance(name, str) or not name or len(name) > 4096
                or not isinstance(path, str) or len(path) > 1024
                or not isinstance(status, str) or status not in _STATES
                or type(iiko) is not bool):
            _hold("METADATA_INVALID_OR_BUSY")
        if iiko:
            if path != "" or name != "Автоимпорт iikoCloud" or status != "completed":
                _hold("IIKO_METADATA")
        else:
            if not path.startswith(_ROOT) or not _NAME.fullmatch(path[len(_ROOT):]):
                _hold("FILE_REFERENCE")
            path = path[len(_ROOT):]
            if path in paths:
                _hold("DUPLICATE_REFERENCE")
            paths.add(path)
        records[ident] = (name, path, status, iiko)
    return records, paths


def _catalog(entries):
    if not isinstance(entries, list) or len(entries) > 50000:
        _hold("CATALOG_LIMIT")
    records = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"path", "size", "sha256"}:
            _hold("CATALOG_SHAPE")
        path, size, digest = (entry[k] for k in ("path", "size", "sha256"))
        if (not isinstance(path, str) or not _NAME.fullmatch(path) or path in records
                or type(size) is not int or not 1 <= size <= 10 * 1024 * 1024
                or not isinstance(digest, str) or not _DIGEST.fullmatch(digest)):
            _hold("CATALOG_INVALID")
        records[path] = (size, digest)
    return records


def verify_sales_references(source_rows, restored_rows, source_catalog, restored_catalog):
    src, paths = _rows(source_rows)
    dst, _ = _rows(restored_rows)
    if src != dst:
        _hold("METADATA_MISMATCH")
    before, after = _catalog(source_catalog), _catalog(restored_catalog)
    if set(before) != paths or set(after) != paths:
        _hold("FILE_SCOPE_MISMATCH")
    if before != after:
        _hold("FILE_HASH_OR_SIZE_MISMATCH")
    return {"imports": len(src), "files": len(paths), "iiko": len(src) - len(paths)}


class TestSalesTransferReferenceGate(unittest.TestCase):
    def setUp(self):
        self.p = "data/uploads/sales/20261230_123456_0123abcd.xlsx"
        self.row = dict(id=1, filename="foo.xlsx", file_path="/data/" + self.p,
                        status="completed", iiko=False)
        self.auto = dict(id=2, filename="Автоимпорт iikoCloud", file_path="",
                         status="completed", iiko=True)
        self.entry = dict(path=self.p, size=20, sha256="a" * 64)

    def verify(self, rows=None, restored=None, source=None, target=None):
        rows = [self.row, self.auto] if rows is None else rows
        restored = rows if restored is None else restored
        source = [self.entry] if source is None else source
        target = source if target is None else target
        return verify_sales_references(rows, restored, source, target)

    def test_exact_and_reordered(self):
        self.assertEqual(self.verify(restored=[self.auto, self.row]),
                         {"imports": 2, "files": 1, "iiko": 1})

    def test_missing_extra_or_omitted_file(self):
        extra = dict(self.entry, path=self.p.replace("0123abcd", "0123abce"))
        for source, target in [([], []), ([self.entry], []), ([self.entry, extra], [self.entry, extra]),
                               ([self.entry], [self.entry, extra])]:
            with self.subTest(source=len(source), target=len(target)), self.assertRaisesRegex(ValueError, "FILE_SCOPE"):
                self.verify(source=source, target=target)

    def test_hash_and_size(self):
        for target in [dict(self.entry, sha256="b" * 64), dict(self.entry, size=21)]:
            with self.assertRaisesRegex(ValueError, "FILE_HASH_OR_SIZE_MISMATCH"):
                self.verify(target=[target])

    def test_metadata_mismatch(self):
        with self.assertRaisesRegex(ValueError, "METADATA_MISMATCH"):
            self.verify(restored=[self.row])

    def test_invalid_unsafe_reference(self):
        for path in ["", "/tmp/" + self.p, "/data/../" + self.p,
                     "/data/" + self.p.replace(".xlsx", ".pdf"), "/data/" + self.p + "/extra"]:
            with self.assertRaisesRegex(ValueError, "FILE_REFERENCE"):
                self.verify(rows=[dict(self.row, file_path=path)])

    def test_no_fake_iiko_empty(self):
        with self.assertRaisesRegex(ValueError, "FILE_REFERENCE"):
            self.verify(rows=[dict(self.auto, iiko=False)])
        with self.assertRaisesRegex(ValueError, "IIKO_METADATA"):
            self.verify(rows=[dict(self.auto, filename="manual.csv")])

    def test_processing_and_duplicate(self):
        with self.assertRaisesRegex(ValueError, "METADATA_INVALID_OR_BUSY"):
            self.verify(rows=[dict(self.row, status="processing")])
        with self.assertRaisesRegex(ValueError, "DUPLICATE_REFERENCE"):
            self.verify(rows=[self.row, dict(self.row, id=3)])
        with self.assertRaisesRegex(ValueError, "CATALOG_INVALID"):
            self.verify(target=[self.entry, self.entry])

    def test_bad_catalog(self):
        for entry in [dict(self.entry, sha256="x"*64),
                      dict(self.entry, size=True), dict(self.entry, size=0),
                      dict(self.entry, path="uploads/private.jpg")]:
            with self.assertRaisesRegex(ValueError, "CATALOG_INVALID"):
                self.verify(target=[entry])


if __name__ == "__main__":
    unittest.main()
