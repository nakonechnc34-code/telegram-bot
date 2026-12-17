from dataclasses import replace
from utils.wokker_notification_contract import Event, Kind, LiveAccess, eligible, enqueue, claim_recipient, DESTINATION


def test_audience_fail_closed():
    worker = LiveAccess(active_staff=True, role="employee", primary_restaurant="point-a", can_read_personal_schedule=True)
    schedule = Event(Kind.SCHEDULE_PUBLISHED, "pub:7:2026-12-20:3", "point-a")
    assert eligible(schedule, worker)
    assert not eligible(schedule, replace(worker, primary_restaurant="point-b"))
    assert eligible(schedule, replace(worker, role="other"))
    assert not eligible(schedule, replace(worker, role="other", can_read_personal_schedule=False))
    assert not eligible(schedule, replace(worker, role="mystery_guest"))
    assert not eligible(schedule, replace(worker, active_staff=False))
    assert not eligible(schedule, replace(worker, role="manager"))
    assert eligible(schedule, replace(worker, role="manager", assigned_shift_manager=True))
    assert not eligible(schedule, replace(worker, role="territory_manager", assigned_shift_manager=True))
    order = Event(Kind.ORDER_SUBMITTED, "order:52", "point-a")
    territory = replace(worker, role="territory_manager")
    assert not eligible(order, territory)
    assert eligible(order, replace(territory, manages_source_order_restaurant=True))
    news = Event(Kind.NEWS_PUBLISHED, "news:8", "point-a")
    assert not eligible(news, worker)
    assert eligible(news, replace(worker, can_read_current_news=True))
    assert not eligible(news, replace(worker, can_read_current_news=True, primary_restaurant="point-b"))
    medbook = Event(Kind.MEDBOOK_EXPIRED, "opaque:episode-2")
    assert not eligible(medbook, replace(worker, role="owner", can_read_medbooks=True))
    assert not eligible(medbook, replace(worker, role="hr"))
    assert eligible(medbook, replace(worker, role="hr", can_read_medbooks=True))
    update = Event(Kind.ANDROID_RELEASE, "build:9")
    assert not eligible(update, worker)
    assert eligible(update, replace(worker, can_install_release=True))
    assert all("/" not in local_target for local_target in DESTINATION.values())


def test_per_event_and_recipient_idempotency_contract():
    class Spy:
        def __init__(self):
            self.occurrences, self.receipts = set(), set()
        def execute(self, query, values):
            seen = self.occurrences if "INSERT INTO wokker_notification_outbox" in query else self.receipts
            key = values[:2]
            self.result = None if key in seen else (1,)
            seen.add(key)
            assert "ON CONFLICT" in query
        def fetchone(self):
            return self.result
    cur = Spy()
    event = Event(Kind.SCHEDULE_PUBLISHED, "pub:3", "point-a")
    assert enqueue(cur, event) == 1
    assert enqueue(cur, event) is None
    assert enqueue(cur, Event(Kind.SCHEDULE_PUBLISHED, "pub:4", "point-a")) == 1
    assert claim_recipient(cur, 1, 21)
    assert not claim_recipient(cur, 1, 21)
    assert claim_recipient(cur, 1, 22)
    assert claim_recipient(cur, 2, 21)

def test_disabled_source_does_not_touch_transaction(monkeypatch):
    from utils.wokker_notification_contract import enqueue_if_enabled
    monkeypatch.delenv("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE", raising=False)
    assert enqueue_if_enabled(None, Event(Kind.SCHEDULE_PUBLISHED, "pub:3", "point-a")) is None

def test_medbook_baseline_silent_until_a_real_expiration(monkeypatch):
    from utils.wokker_notification_contract import observe_medbook_expiry
    monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_MEDBOOKS", "1")
    class Cursor:
        status = None
        occurrences = []
        def execute(self, query, values):
            if "INSERT INTO wokker_notification_medbook_state" in query:
                if self.status is None:
                    self.status = {"expired": values[1], "generation": 0}
            elif "SELECT expired" in query:
                self.row = self.status
            elif "UPDATE wokker_notification_medbook_state" in query:
                self.status = {"expired": values[0], "generation": values[1]}
            elif "INSERT INTO wokker_notification_outbox" in query:
                self.occurrences.append(values[1])
                self.row = {"id": len(self.occurrences)}
        def fetchone(self):
            return self.row
    cursor = Cursor()
    ref = "a" * 64
    assert observe_medbook_expiry(cursor, ref, True) is None
    assert observe_medbook_expiry(cursor, ref, True) is None
    assert observe_medbook_expiry(cursor, ref, False) is None
    assert observe_medbook_expiry(cursor, ref, True) == 1
    assert observe_medbook_expiry(cursor, ref, True) is None
    assert observe_medbook_expiry(cursor, ref, False) is None
    assert observe_medbook_expiry(cursor, ref, True) == 2
    assert cursor.occurrences == [f"episode:{ref}:1", f"episode:{ref}:2"]
