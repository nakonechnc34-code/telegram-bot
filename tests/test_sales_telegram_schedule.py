from datetime import datetime

import pytest

from scripts.sales_telegram_demo import DemoError
from utils import sales_telegram_schedule as schedule


@pytest.mark.parametrize("link,target", [
    ("https://t.me/c/1234567890/3/88", (-1001234567890, 3)),
    ("https://t.me/c/1234567890/88?thread=3&single", (-1001234567890, 3)),
    ("https://t.me/sample_forum/3/88", ("@sample_forum", 3)),
])
def test_topic_must_be_explicit(link, target):
    assert schedule.parse_link(link) == target


@pytest.mark.parametrize("link", [
    "https://t.me/+invite", "https://t.me/c/1234567890/88",
    "https://t.me/c/1234567890/1/88", "https://t.me/c/1234567890/3/88?thread=4",
    "https://t.me.evil.org/c/1234567890/3/88", "https://t.me/c/1234567890/3/88?comment=4",
    "https://t.me/c/99999999999999999/3/88",
])
def test_no_implicit_or_ambiguous_destinations(link):
    with pytest.raises(ValueError):
        schedule.parse_link(link)


def test_only_latest_due_slot_today_in_moscow_is_eligible_for_catchup():
    slots = schedule.parse_slots(["20:00", "12:02"])
    assert slots == ["12:02", "20:00"]
    now = datetime(2026, 12, 6, 12, 4, 59, tzinfo=schedule.CLOCK)
    assert schedule.due_slot(slots, now).strftime("%H:%M") == "12:02"
    assert schedule.due_slot(slots, now.replace(minute=42)).strftime("%H:%M") == "12:02"
    assert schedule.due_slot(slots, now.replace(hour=21)).strftime("%H:%M") == "20:00"
    assert schedule.due_slot(slots, now.replace(day=7, hour=0)) is None
    with pytest.raises(ValueError):
        schedule.parse_slots(["12:02", "12:02"])
    with pytest.raises(ValueError):
        schedule.parse_slots(["24:00"])


def test_late_report_distinguishes_planned_time_from_actual_send():
    at = datetime(2026, 12, 6, 12, 0, tzinfo=schedule.CLOCK)
    assert "отправлено позднее" not in schedule.render(at, [], [], now=at)
    msg = schedule.render(at, [at.replace(minute=30)], [], now=at.replace(minute=37))
    assert "12:00 МСК · отправлено позднее в 12:37 МСК" in msg
    assert "Данные по точкам: 12:30 МСК" in msg


def test_send_never_falls_back_to_general_or_accepts_unexpected_topic():
    calls = []

    class Bot:
        def call(self, method, **body):
            calls.append((method, body))
            return {"chat": {"id": -10012345, "type": "supergroup"}, "message_id": 88, "message_thread_id": 9}

    with pytest.raises(DemoError, match="точную тему"):
        schedule.send(Bot(), -10012345, 3, "Тест")
    assert len(calls) == 1
    assert calls[0][1]["message_thread_id"] == 3
    with pytest.raises(DemoError):
        schedule.send(Bot(), -10012345, 1, "Тест")
    assert len(calls) == 1


def test_render_keeps_actual_zero_distinct_from_missing():
    at = datetime(2026, 12, 6, 12, 0, tzinfo=schedule.CLOCK)
    msg = schedule.render(at, [], [("Топпинг", 15, [
        {"name": "Москва Сити", "quantity": 14}, {"name": "<Ноль>", "quantity": 0},
        {"name": "Нет загрузки", "quantity": None},
    ])])
    assert "Москва Сити — <b>14 шт.</b> ✅" in msg
    assert "&lt;Ноль&gt; — <b>0 шт.</b> 🆘" in msg
    assert "Нет загрузки — <b>Нет данных</b> 🆘" in msg


def test_retry_before_send_but_never_retry_uncertain_delivery(monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager
    from datetime import timedelta
    from unittest.mock import AsyncMock, Mock

    now = datetime(2026, 12, 6, 14, 14, tzinfo=schedule.CLOCK)
    saved = {}

    class Pool:
        @asynccontextmanager
        async def acquire(self):
            yield self

        @asynccontextmanager
        async def transaction(self, **kwargs):
            yield

        async def fetch(self, query):
            return [{"slots": ["14:00"], "enabled_at": now.replace(hour=13), "chat_id": -10012,
                     "topic_id": 3, "territory_id": 5, "revision": "current"}]

        async def fetchval(self, query, *args):
            if "SELECT EXISTS" in query:
                return args in saved
            if "INSERT INTO" in query:
                assert args[:3] not in saved
                saved[args[:3]] = "attempted"
                return True
            assert "SELECT enabled" in query
            return True

        async def execute(self, query, *args):
            assert "UPDATE sales_telegram_dispatches" in query
            saved[args[:3]] = args[3]

    async def scenario():
        call = Mock(side_effect=[TimeoutError(), None])
        publish = Mock(side_effect=TimeoutError())
        monkeypatch.setattr(schedule, "report", AsyncMock(return_value="Test report"))
        monkeypatch.setattr(schedule, "api", lambda: object())
        monkeypatch.setattr(schedule, "verify_group", call)
        monkeypatch.setattr(schedule, "send", publish)
        retries = {}
        await schedule.tick(Pool(), now, retries)
        await schedule.tick(Pool(), now + timedelta(seconds=15), retries)
        assert call.call_count == 1 and not saved
        publish.assert_not_called()
        await schedule.tick(Pool(), now + timedelta(minutes=1), retries)
        assert list(saved.values()) == ["unconfirmed"]
        await schedule.tick(Pool(), now + timedelta(minutes=2), {})
        assert call.call_count == 2 and publish.call_count == 1

    asyncio.run(scenario())
