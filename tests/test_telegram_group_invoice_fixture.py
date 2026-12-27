"""Fully synthetic: no real group, Telegram API, iiko, DocsInBox or WOKKER DB."""
from dataclasses import replace
from io import BytesIO
import json
import sqlite3

from PIL import Image
import pytest

from utils.telegram_group_invoice_fixture import (
    Grant, Invoice, Policy, PostProof, ReadProof, Stage,
    SyntheticGroupWorkflow, SyntheticJournal,
)


GROUP, TOPIC, OWNER, STAFF = -10012345, 99, 721, 222
RESULT = {"status":"ok","number":"DEMO-0008","date":"2026-12-27",
          "amount":"240.00","supplier":"Fixture Supplier","item_count":2}


def image(color="white"):
    out = BytesIO()
    Image.new("RGB", (20, 20), color).save(out, "PNG")
    return out.getvalue()


class Clock:
    def __init__(self):
        self.now = 100000
    def __call__(self):
        return self.now


class TelegramFixture:
    def __init__(self):
        self.downloads, self.notices = [], []
        self.raw = image()
        self.notice_ok = True
    def download_fixture(self, candidate):
        self.downloads.append(candidate["file_id"])
        return "image/png", self.raw
    def owner_notice_fixture(self, owner, text):
        self.notices.append((owner, text))
        return self.notice_ok


class OCRFixture:
    def __init__(self):
        self.result = RESULT
        self.scans = 0
    def scan_fixture(self, pixels):
        self.scans += 1
        assert pixels.startswith(b"\x89PNG")
        return self.result


class ProviderFixture:
    def __init__(self):
        self.calls = []
        self.proof = None
        self.read_scope = None
        self.read_status = "ready"
        self.readback_change = {}
        self.interrupt = False
    def read_only_fixture(self, scope, invoice):
        self.calls.append("read_only")
        return ReadProof(self.read_scope or scope, invoice, "fixture-supplier", self.read_status)
    def post_fixture(self, verified, operation):
        self.calls.append("post")
        self.proof = PostProof(verified.scope, verified.invoice, verified.supplier_key,
                               operation, "fixture-provider-receipt", "posted")
        if self.interrupt:
            raise KeyboardInterrupt
        return self.proof
    def read_post_fixture(self, operation):
        self.calls.append("read_back")
        return replace(self.proof, **self.readback_change)


def harness(db=None, post=False, clock=None, telegram=None, ocr=None, provider=None):
    if db is None:
        db = sqlite3.connect(":memory:")
    clock = clock or Clock()
    telegram, ocr, provider = telegram or TelegramFixture(), ocr or OCRFixture(), provider or ProviderFixture()
    journal = SyntheticJournal(db)
    policy = Policy(GROUP, TOPIC, OWNER, {STAFF:Grant("employee","point-1"),
                                         223:Grant("manager","point-2")})
    workflow = SyntheticGroupWorkflow(policy=policy, key=b"x"*32, journal=journal,
        telegram_fixture=telegram, ocr_fixture=ocr, provider_fixture=provider,
        now=clock, simulate_post=post)
    clock.now += 1
    return workflow, journal, clock, telegram, ocr, provider


def update(clock, tg, mid=1, **change):
    return {"update_id":mid,"message":{"message_id":mid,"date":clock(),
            "chat":{"id":GROUP,"type":"supergroup","is_forum":True},
            "message_thread_id":TOPIC,"is_topic_message":True,
            "from":{"id":STAFF,"is_bot":False},
            "photo":[{"file_id":"fixture_file","file_size":len(tg.raw),"width":20,"height":20}],
            **change}}


def test_default_ready_not_posted_and_private_mode_untouched():
    f,j,c,t,o,p = harness()
    r = f.process(update(c,t))
    assert j.states(r) == [Stage.RECEIVED, Stage.OCR, Stage.VERIFIED, Stage.READY]
    assert p.calls == ["read_only"] and not t.notices
    # Neither the production routing factory nor CLI knows the fixture.
    from routes.telegram_invoice_ocr import create_app
    assert not any("group" in str(route.resource) for route in create_app().router.routes())


@pytest.mark.parametrize("change", [
    {"chat":{"id":-111,"type":"supergroup","is_forum":True}},
    {"chat":{"id":GROUP,"type":"private"}},
    {"message_thread_id":100},
    {"is_topic_message":False},
    {"from":{"id":999,"is_bot":False}},
    {"from":{"id":STAFF,"is_bot":True}},
    {"sender_chat":{"id":GROUP}},
    {"forward_origin":{}},
    {"media_group_id":"x"},
    {"reply_to_message":{}},
    {"caption":"unrelated"},
    {"document":{}},
    {"edit_date":100000},
])
def test_wrong_group_topic_staff_context_is_silent(change):
    f,j,c,t,o,p = harness(post=True)
    assert f.process(update(c,t, **change)) is None
    assert not t.downloads and not t.notices and not p.calls
    assert not list(j.db.execute("SELECT * FROM invoice_fixture_events"))


def test_confirmed_post_only_private_notice_and_duplicate():
    f,j,c,t,o,p = harness(post=True)
    u = update(c,t)
    r = f.process(u)
    assert j.states(r) == [Stage.RECEIVED, Stage.OCR, Stage.VERIFIED, Stage.READY,
                           Stage.POSTING, Stage.POSTED, Stage.NOTICE, Stage.NOTICE_SENT]
    assert t.notices == [(OWNER,"Накладная №DEMO-0008 загружена")]
    assert p.calls == ["read_only","post","read_back"]
    assert f.process(u) == r
    duplicate = f.process(update(c,t,2))
    assert j.states(duplicate)[-1] == Stage.DUPLICATE
    # Different pixels, same verified accounting document: do not re-post.
    t.raw = image("red")
    duplicate = f.process(update(c,t,3))
    assert j.states(duplicate)[-1] == Stage.DUPLICATE
    correction = f.process(update(c,t,4,caption="Исправление"))
    assert j.states(correction)[-1] == Stage.CORRECTION
    assert p.calls.count("post") == 1 and len(t.notices) == 1
    proof = j.db.execute("SELECT proof_digest FROM invoice_fixture_events WHERE receipt=? AND state=?",
                         (r, Stage.POSTED.value)).fetchone()[0]
    assert len(proof) == 64
    dump = "\n".join(j.db.iterdump())
    for forbidden in ("DEMO-0008","Fixture Supplier","fixture_file","240.00",
                      str(GROUP),"point-1","fixture-provider-receipt"):
        assert forbidden not in dump


def test_ocr_review_and_read_only_mismatch_are_not_loaded():
    f,j,c,t,o,p = harness(post=True)
    o.result = {**RESULT,"status":"needs_review"}
    r = f.process(update(c,t))
    assert j.states(r)[-1] == Stage.REVIEW and not p.calls
    t.raw = image("blue")
    o.result = RESULT
    p.read_scope = "other"
    r = f.process(update(c,t,2))
    assert j.states(r)[-1] == Stage.REVIEW
    assert p.calls == ["read_only"] and not t.notices


@pytest.mark.parametrize("change", [
    {"status":"draft"}, {"scope":"wrong"}, {"operation":"wrong"},
    {"invoice":Invoice("wrong","2026-12-27","240.00","Fixture Supplier",2)},
    {"provider_receipt":"other"},
])
def test_submit_without_exact_final_readback_is_unknown_no_retry(change):
    f,j,c,t,o,p = harness(post=True)
    p.readback_change = change
    u = update(c,t)
    r = f.process(u)
    assert j.states(r)[-1] == Stage.UNKNOWN
    assert Stage.POSTED not in j.states(r) and not t.notices
    assert f.process(u) == r and p.calls.count("post") == 1
    # New photo of the same invoice cannot retry an ambiguous operation.
    t.raw = image("red")
    assert j.states(f.process(update(c,t,2)))[-1] == Stage.DUPLICATE
    assert p.calls.count("post") == 1


def test_interrupted_mock_post_recovers_unknown_after_sqlite_reopen(tmp_path):
    path = tmp_path / "synthetic-only.sqlite3"
    db = sqlite3.connect(path)
    f,j,c,t,o,p = harness(db, post=True)
    p.interrupt = True
    u = update(c,t)
    with pytest.raises(KeyboardInterrupt):
        f.process(u)
    receipt = f.ident("source", (GROUP, TOPIC, 1))
    assert j.states(receipt)[-1] == Stage.POSTING
    db.close()
    with sqlite3.connect(path) as restored:
        f2,j2,c,t,o,p = harness(restored,post=True,clock=c,telegram=t,ocr=o,provider=p)
        assert j2.states(receipt)[-1] == Stage.UNKNOWN
        assert f2.process(u) is None  # pre-boot source
        t.raw = image("red")
        assert j2.states(f2.process(update(c,t,2)))[-1] == Stage.DUPLICATE
        assert p.calls.count("post") == 1 and not t.notices


def test_already_posted_and_unknown_notice_never_report_new_success_twice():
    f,j,c,t,o,p = harness(post=True)
    p.read_status = "exists"
    r = f.process(update(c,t))
    assert j.states(r)[-1] == Stage.DUPLICATE
    assert not t.notices and "post" not in p.calls
    # New scope, separate exact staff grant; fixture notice ambiguity preserved.
    p.read_status = "ready"
    t.notice_ok = False
    r = f.process(update(c,t,2, **{"from":{"id":223,"is_bot":False}}))
    assert Stage.POSTED in j.states(r) and j.states(r)[-1] == Stage.NOTICE_UNKNOWN
    assert len(t.notices) == 1 and t.notices[0][0] == OWNER
    assert f.process(update(c,t,2, **{"from":{"id":223,"is_bot":False}})) == r
    assert len(t.notices) == 1
