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


def test_slots_are_exact_moscow_minutes_and_no_late_catchup():
    slots = schedule.parse_slots(["20:00", "12:02"])
    assert slots == ["12:02", "20:00"]
    now = datetime(2026, 12, 6, 12, 4, 59, tzinfo=schedule.CLOCK)
    assert [t.strftime("%H:%M") for t in schedule.due_slots(slots, now)] == ["12:02"]
    assert not list(schedule.due_slots(slots, now.replace(minute=5)))
    with pytest.raises(ValueError):
        schedule.parse_slots(["12:02", "12:02"])
    with pytest.raises(ValueError):
        schedule.parse_slots(["24:00"])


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
