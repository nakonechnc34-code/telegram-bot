"""Synthetic-only group invoice state machine; deliberately no production route/adapters."""
from dataclasses import dataclass
from enum import Enum
import hashlib
import hmac
import json
import re
import sqlite3

from utils.telegram_invoice_ocr import (
    canonical_photo, no_forward, normalize_result, pick_photo,
)


class Stage(str, Enum):
    RECEIVED = "received"
    OCR = "ocr"
    REVIEW = "needs_review"
    VERIFIED = "read_only_verified"
    READY = "ready_not_posted"
    POSTING = "posting_attempted"
    POSTED = "confirmed_posted"
    UNKNOWN = "posting_unknown"
    DUPLICATE = "duplicate"
    CORRECTION = "correction_review"
    NOTICE = "owner_notice_attempted"
    NOTICE_SENT = "owner_notice_sent"
    NOTICE_UNKNOWN = "owner_notice_unknown"


ROLES = {"employee", "shift_manager", "manager"}
OPAQUE = re.compile(r"[a-zA-Z0-9_-]{1,80}")


@dataclass(frozen=True)
class Grant:
    role: str
    scope: str


@dataclass(frozen=True)
class Policy:
    group: int
    topic: int | None
    owner: int
    grants: dict[int, Grant]

    def __post_init__(self):
        if (type(self.group) is not int or self.group >= 0
                or type(self.owner) is not int or not 0 < self.owner < 2**52
                or self.topic is not None and (type(self.topic) is not int or self.topic <= 0)
                or not self.grants or any(type(uid) is not int or not 0 < uid < 2**52
                    or type(g) is not Grant or g.role not in ROLES
                    or not OPAQUE.fullmatch(g.scope) for uid, g in self.grants.items())):
            raise ValueError("invalid synthetic policy")


@dataclass(frozen=True)
class Invoice:
    number: str
    date: str
    amount: str
    supplier: str
    item_count: int

    @classmethod
    def from_ocr(cls, result):
        clean = normalize_result(result)
        if clean["status"] != "ok":
            raise ValueError
        return cls(**{k: v for k, v in clean.items() if k != "status"})


@dataclass(frozen=True)
class ReadProof:
    # Provider read-only identity mapping plus exact matching document facts.
    scope: str
    invoice: Invoice
    supplier_key: str
    status: str  # ready | exists


@dataclass(frozen=True)
class PostProof:
    scope: str
    invoice: Invoice
    supplier_key: str
    operation: str
    provider_receipt: str
    status: str  # posted only


class SyntheticJournal:
    """SQLite rehearsal only, no WOKKER DB. Stores no IDs/names/images/amounts."""
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS invoice_fixture_events(
                sequence INTEGER PRIMARY KEY,
                receipt TEXT NOT NULL, state TEXT NOT NULL,
                occurred_at INTEGER NOT NULL, proof_digest TEXT);
            CREATE TABLE IF NOT EXISTS invoice_fixture_keys(
                kind TEXT NOT NULL, digest TEXT NOT NULL, receipt TEXT NOT NULL,
                PRIMARY KEY(kind,digest));
        """)

    def receive(self, receipt, now):
        with self.db:
            if self.db.execute("INSERT OR IGNORE INTO invoice_fixture_keys VALUES (?,?,?)",
                               ("source", receipt, receipt)).rowcount != 1:
                return False
            self.db.execute("INSERT INTO invoice_fixture_events(receipt,state,occurred_at) VALUES (?,?,?)",
                            (receipt, Stage.RECEIVED.value, int(now)))
            return True

    def reserve(self, kind, digest, receipt):
        with self.db:
            return self.db.execute(
                "INSERT OR IGNORE INTO invoice_fixture_keys VALUES (?,?,?)",
                (kind, digest, receipt)).rowcount == 1

    def append(self, receipt, stage, now, proof_digest=None):
        if proof_digest is not None and not re.fullmatch(r"[a-f0-9]{64}", proof_digest):
            raise ValueError
        with self.db:
            self.db.execute("INSERT INTO invoice_fixture_events(receipt,state,occurred_at,proof_digest) VALUES (?,?,?,?)",
                            (receipt, stage.value, int(now), proof_digest))

    def states(self, receipt):
        return [Stage(x[0]) for x in self.db.execute(
            "SELECT state FROM invoice_fixture_events WHERE receipt=? ORDER BY sequence", (receipt,))]

    def recover(self, now):
        # Interrupted posting is ambiguous. Interrupted private reply is never
        # retried. Other in-flight items cannot be reloaded without retained photo.
        rows = self.db.execute("""SELECT e.receipt,e.state FROM invoice_fixture_events e
            JOIN (SELECT receipt,max(sequence) m FROM invoice_fixture_events GROUP BY receipt) latest
            ON e.sequence=latest.m""").fetchall()
        for receipt, state in rows:
            if state == Stage.POSTING.value:
                self.append(receipt, Stage.UNKNOWN, now)
            elif state in (Stage.POSTED.value, Stage.NOTICE.value):
                # Posting is confirmed in history, delivery is unknown/not attempted.
                self.append(receipt, Stage.NOTICE_UNKNOWN, now)
            elif state in (Stage.RECEIVED.value, Stage.OCR.value, Stage.VERIFIED.value):
                self.append(receipt, Stage.REVIEW, now)


def digest(key, purpose, value):
    if type(value) is not bytes:
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    return hmac.digest(key, purpose.encode() + b"\0" + value, hashlib.sha256).hex()


class SyntheticGroupWorkflow:
    """Explicit test harness. No env enable switch, HTTP route or real provider."""
    def __init__(self, *, policy, key, journal, telegram_fixture, ocr_fixture,
                 provider_fixture, now, simulate_post=False):
        if type(key) is not bytes or len(key) < 32 or type(simulate_post) is not bool:
            raise ValueError
        self.policy, self.key, self.journal = policy, key, journal
        self.telegram, self.ocr, self.provider = telegram_fixture, ocr_fixture, provider_fixture
        self.now, self.boot, self.simulate_post = now, int(now()), simulate_post
        journal.recover(now())

    def ident(self, purpose, value):
        return digest(self.key, purpose, value)

    def accept(self, update):
        if type(update) is not dict or set(update) != {"update_id", "message"}:
            return None
        m = update["message"]
        if (type(update["update_id"]) is not int or update["update_id"] < 0
                or type(m) is not dict or not no_forward(m)
                or "edit_date" in m or "document" in m or "text" in m
                or m.get("caption", "") not in ("", "Накладная", "Исправление")
                or type(m.get("message_id")) is not int or m["message_id"] <= 0
                or type(m.get("date")) is not int
                or not self.boot < m["date"] <= self.now()
                or self.now() - m["date"] > 120):
            return None
        chat, sender = m.get("chat"), m.get("from")
        if (type(chat) is not dict or type(chat.get("id")) is not int
                or chat["id"] != self.policy.group
                or chat.get("type") not in ("group", "supergroup")
                or type(sender) is not dict or type(sender.get("id")) is not int
                or sender.get("is_bot") is not False):
            return None
        if self.policy.topic is None:
            if chat.get("is_forum") or "message_thread_id" in m or m.get("is_topic_message"):
                return None
        elif (chat["type"] != "supergroup" or chat.get("is_forum") is not True
                or m.get("is_topic_message") is not True
                or type(m.get("message_thread_id")) is not int
                or m["message_thread_id"] != self.policy.topic):
            return None
        grant = self.policy.grants.get(sender["id"])
        if type(grant) is not Grant or grant.role not in ROLES:
            return None
        try:
            candidate = pick_photo(m.get("photo"))
        except (ValueError, TypeError):
            return None
        receipt = self.ident("source", (self.policy.group, self.policy.topic, m["message_id"]))
        return receipt, grant.scope, candidate, m.get("caption") == "Исправление"

    def process(self, update):
        admitted = self.accept(update)
        if admitted is None:
            return None
        receipt, scope, candidate, correction = admitted
        if not self.journal.receive(receipt, self.now()):
            return receipt  # identical source replay; no new work or notification
        def stage(s):
            self.journal.append(receipt, s, self.now())
        if correction:
            # Never replace or silently re-post a confirmed invoice.
            stage(Stage.CORRECTION)
            return receipt
        try:
            mime, raw = self.telegram.download_fixture(candidate)
            if len(raw) != candidate["file_size"]:
                raise ValueError
            _, pixels = canonical_photo(raw, mime)
            del raw
            # Same image in same scope, even with a new Telegram message/file ID.
            image_key = self.ident("image", (scope, self.ident("pixels", pixels)))
            if not self.journal.reserve("image", image_key, receipt):
                stage(Stage.DUPLICATE)
                return receipt
            stage(Stage.OCR)
            try:
                invoice = Invoice.from_ocr(self.ocr.scan_fixture(pixels))
            finally:
                del pixels
            verified = self.provider.read_only_fixture(scope, invoice)
            if (type(verified) is not ReadProof or verified.scope != scope
                    or verified.invoice != invoice or not OPAQUE.fullmatch(verified.supplier_key)
                    or verified.status not in ("ready", "exists")):
                raise ValueError
        except Exception:
            stage(Stage.REVIEW)
            return receipt
        stage(Stage.VERIFIED)
        document = self.ident("document", (scope, verified.supplier_key, invoice.date, invoice.number))
        if not self.journal.reserve("document", document, receipt) or verified.status == "exists":
            stage(Stage.DUPLICATE)
            return receipt
        stage(Stage.READY)
        if not self.simulate_post:
            return receipt
        operation = self.ident("operation", receipt)
        stage(Stage.POSTING)  # persist before one mock write; never retry
        try:
            submitted = self.provider.post_fixture(verified, operation)
            if not self._matches(submitted, verified, operation):
                raise ValueError
            # Separate read-back: a successful submit alone is not enough.
            readback = self.provider.read_post_fixture(operation)
            if not self._matches(readback, verified, operation) or submitted != readback:
                raise ValueError
        except Exception:
            stage(Stage.UNKNOWN)
            return receipt
        self.journal.append(receipt, Stage.POSTED, self.now(), self.ident("proof", (
            operation, readback.provider_receipt, scope, verified.supplier_key,
            invoice.number, invoice.date, invoice.amount, invoice.supplier, invoice.item_count)))
        stage(Stage.NOTICE)
        try:
            if self.telegram.owner_notice_fixture(self.policy.owner,
                    f"Накладная №{invoice.number} загружена") is not True:
                raise ValueError
        except Exception:
            stage(Stage.NOTICE_UNKNOWN)
            return receipt
        stage(Stage.NOTICE_SENT)
        return receipt

    @staticmethod
    def _matches(proof, verified, operation):
        return (type(proof) is PostProof and proof.status == "posted"
                and proof.scope == verified.scope and proof.invoice == verified.invoice
                and proof.supplier_key == verified.supplier_key and proof.operation == operation
                and type(proof.provider_receipt) is str and OPAQUE.fullmatch(proof.provider_receipt) is not None)
