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


def test_header_uses_scheduled_moscow_time_and_has_no_extra_lines():
    from datetime import timezone

    at = datetime(2026, 12, 6, 13, 10, tzinfo=timezone.utc)
    assert schedule.render(at, []) == (
        "<b>WOKKER · Рейтинг продаж</b>\n6 декабря · сводка на 16:10 МСК"
    )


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
    msg = schedule.render(at, [("Топпинг", 15, [
        {"name": "Москва-Сити", "quantity": 14}, {"name": "<Ноль>", "quantity": 0},
        {"name": "Щёлковская", "quantity": 6},
        {"name": "Нет загрузки", "quantity": None},
    ])])
    assert "✅ Москва Сити — <b>14</b>" in msg
    assert "🆘 &lt;Ноль&gt; — <b>0</b>" in msg
    assert "🟡 Щёлковская — <b>6</b>" in msg
    assert "🆘 Нет загрузки — <b>Нет данных</b>" in msg
    assert "шт." not in msg and "Данные по точкам" not in msg


def test_all_four_sections_follow_approved_order_and_fit_typical_territory():
    at = datetime(2026, 12, 6, 16, 10, tzinfo=schedule.CLOCK)
    rows = [{"name": f"Ресторан {i}", "quantity": 16-i} for i in range(1, 16)]
    msg = schedule.render(at, [(label, 15, rows) for _, label in schedule.CATEGORIES])
    titles = [line for line in msg.splitlines() if "· план" in line]
    assert titles == [f"<b>{label}</b> · план 15" for label in ("ТОППИНГ", "ДОПЫ", "ЗАКУСКИ", "ЛИМОНАДЫ")]
    assert len(msg.encode("utf-16-le")) // 2 <= 4096
    assert msg.count("Ресторан 15") == 4


def test_retry_before_send_but_never_retry_uncertain_delivery(monkeypatch, caplog):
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
                return args[:3] in saved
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
        assert "stage=telegram_send reason=timeout http_status=- send_confirmed=False" in caplog.text

    asyncio.run(scenario())

def test_partial_is_labelled_and_never_awarded_goal_status():
    from utils import sales_telegram_schedule as schedule
    from datetime import datetime
    text = schedule.render(datetime(2026, 12, 6, 14, 10, tzinfo=schedule.CLOCK), [
        ("Топпинг", 15, [
            {"name": "Кузьминки", "quantity": None, "confirmed_quantity": 16},
            {"name": "Метрополис", "quantity": None, "last_known_quantity": 8},
        ]),
    ])
    assert "⚠️ Кузьминки — <b>16*</b>" in text
    assert "* Неполные данные" in text
    assert "🆘 Метрополис — <b>Нет данных</b>" in text
    assert "✅" not in text


@pytest.mark.parametrize("kind,expected", [
    ("http", ("http_error", 429)),
    ("timeout", ("timeout", "-")),
    ("network", ("network_error", "-")),
    ("json", ("invalid_json", "-")),
    ("api", ("api_rejected", "-")),
])
def test_transport_diagnostics_no_provider_or_raw_metadata(kind, expected):
    from io import BytesIO
    from urllib import error
    from unittest.mock import Mock
    from scripts.sales_telegram_demo import Telegram

    # Synthetic token and body; opener is replaced before any network call.
    client = Telegram("12345:synthetic_token_not_real")
    open_result = {
        "http": error.HTTPError("https://example.test/synthetic_token_not_real", 429, "private text", {}, None),
        "timeout": TimeoutError("private text"),
        "network": OSError("private text"),
        "json": BytesIO(b"private malformed text"),
        "api": BytesIO(b'{"ok":false,"description":"private text"}'),
    }[kind]
    opener = Mock()
    if isinstance(open_result, Exception):
        opener.open.side_effect = open_result
    else:
        opener.open.return_value = open_result
    client.opener = opener
    with pytest.raises(DemoError) as caught:
        client.call("sendMessage", text="private synthetic report")
    opener.open.assert_called_once()
    assert schedule._delivery_diagnostic(caught.value) == expected
    assert "private" not in str(caught.value)
    assert "synthetic_token" not in str(caught.value)
    assert schedule._delivery_diagnostic(DemoError("private", diagnostic="private", http_status=999)) == ("unclassified", "-")
    assert schedule._delivery_diagnostic(DemoError("private", diagnostic="http_error", http_status="429")) == ("http_error", "-")


@pytest.mark.parametrize("failure,expected_stage,confirmed,calls", [
    ("revalidate", "schedule_revalidate", False, 0),
    ("commit", "transaction_commit", True, 1),
])
def test_db_failure_stage_preserves_unconfirmed_and_no_retry(monkeypatch, caplog, failure, expected_stage, confirmed, calls):
    import asyncio
    from contextlib import asynccontextmanager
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
            if failure == "commit" and not kwargs.get("readonly"):
                raise RuntimeError("private database detail")

        async def fetch(self, query):
            return [{"slots": ["14:00"], "enabled_at": now.replace(hour=13), "chat_id": -10012,
                     "topic_id": 3, "territory_id": 5, "revision": "current"}]

        async def fetchval(self, query, *args):
            if "SELECT EXISTS" in query:
                return args[:3] in saved
            if "INSERT INTO" in query:
                assert args[:3] not in saved
                saved[args[:3]] = "attempted"
                return True
            assert "SELECT enabled" in query
            if failure == "revalidate":
                raise RuntimeError("private database detail")
            return True

        async def execute(self, query, *args):
            saved[args[:3]] = args[3]

    async def scenario():
        publish = Mock()
        monkeypatch.setattr(schedule, "report", AsyncMock(return_value="private synthetic report"))
        monkeypatch.setattr(schedule, "api", lambda: object())
        monkeypatch.setattr(schedule, "verify_group", Mock())
        monkeypatch.setattr(schedule, "send", publish)
        await schedule.tick(Pool(), now)
        await schedule.tick(Pool(), now)
        assert list(saved.values()) == ["unconfirmed"]
        assert publish.call_count == calls
        assert f"stage={expected_stage} reason=unclassified http_status=- send_confirmed={confirmed}" in caplog.text
        assert "private" not in caplog.text

    asyncio.run(scenario())

@pytest.mark.parametrize("failure", ["delivery", "finalization"])
def test_uncertain_slot_does_not_block_independent_next_slot(monkeypatch, caplog, failure):
    import asyncio
    from contextlib import asynccontextmanager
    from datetime import timedelta
    from unittest.mock import AsyncMock, Mock

    now = datetime(2026, 12, 6, 14, 14, tzinfo=schedule.CLOCK)
    saved = {}
    fail_finalize = failure == "finalization"

    class Pool:
        @asynccontextmanager
        async def acquire(self):
            yield self

        @asynccontextmanager
        async def transaction(self, **kwargs):
            yield

        async def fetch(self, query):
            return [{"slots": ["14:00", "16:00"], "enabled_at": now.replace(hour=13),
                     "chat_id": -10012, "topic_id": 3, "territory_id": 5, "revision": "current"}]

        async def fetchval(self, query, *args):
            if "SELECT EXISTS" in query:
                return args[:3] in saved
            if "INSERT INTO" in query:
                assert args[:3] not in saved
                saved[args[:3]] = "attempted"
                return True
            assert "SELECT enabled" in query
            return True

        async def execute(self, query, *args):
            assert "UPDATE sales_telegram_dispatches" in query
            nonlocal fail_finalize
            if fail_finalize:
                fail_finalize = False
                raise RuntimeError("private database detail")
            saved[args[:3]] = args[3]

    async def scenario():
        publish = Mock(side_effect=[TimeoutError(), 123] if failure == "delivery" else [123, 124])
        monkeypatch.setattr(schedule, "report", AsyncMock(return_value="private synthetic report"))
        monkeypatch.setattr(schedule, "api", lambda: object())
        monkeypatch.setattr(schedule, "verify_group", Mock())
        monkeypatch.setattr(schedule, "send", publish)
        if failure == "finalization":
            with pytest.raises(RuntimeError):
                await schedule.tick(Pool(), now)
            assert "intended_state=sent send_confirmed=True" in caplog.text
            assert list(saved.values()) == ["attempted"]
        else:
            await schedule.tick(Pool(), now)
            assert list(saved.values()) == ["unconfirmed"]
        # A fresh worker/restart may not claim the same slot again.
        await schedule.tick(Pool(), now + timedelta(minutes=1), {})
        assert publish.call_count == 1
        await schedule.tick(Pool(), now + timedelta(hours=2), {})
        assert list(saved.values()) == ["attempted" if failure == "finalization" else "unconfirmed", "sent"]
        await schedule.tick(Pool(), now + timedelta(hours=2, minutes=1), {})
        assert publish.call_count == 2
        assert "private" not in caplog.text

    asyncio.run(scenario())

@pytest.mark.parametrize("old_state", ["attempted", "unconfirmed", "sent", "skipped"])
def test_real_dispatch_keys_skip_preflight_after_topic_changes(monkeypatch, old_state):
    """Actual 048 SQL in disposable PostgreSQL; every Telegram call is a mock."""
    import asyncio
    import os
    from contextlib import asynccontextmanager
    from datetime import timedelta
    from pathlib import Path
    from urllib.parse import urlsplit
    from uuid import uuid4
    from unittest.mock import AsyncMock, Mock, call

    import asyncpg

    dsn = os.getenv("SALES_TEST_DSN")
    if not dsn:
        pytest.skip("requires disposable Sales PostgreSQL")
    parsed = urlsplit(dsn)
    assert parsed.scheme == "postgresql" and parsed.hostname == "127.0.0.1" and parsed.path == "/sales_test"
    now = datetime(2026, 12, 6, 14, 14, tzinfo=schedule.CLOCK)
    slot = now.replace(minute=0)
    next_slot = slot + timedelta(hours=2)
    old_chat, moved_chat, independent_chat = -10011, -10012, -10013
    report = AsyncMock(return_value="private synthetic report")
    client = object()
    verify = Mock()
    publish = Mock(return_value=123)
    monkeypatch.setattr(schedule, "report", report)
    monkeypatch.setattr(schedule, "api", lambda: client)
    monkeypatch.setattr(schedule, "verify_group", verify)
    monkeypatch.setattr(schedule, "send", publish)

    async def scenario():
        conn = await asyncpg.connect(dsn)
        schema = "sales_telegram_schedule_" + uuid4().hex

        class Pool:
            @asynccontextmanager
            async def acquire(self):
                yield conn

        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"; SET search_path TO "{schema}"')
            await conn.execute("CREATE TABLE users(user_id bigint PRIMARY KEY); INSERT INTO users VALUES (1),(2),(3)")
            ddl = (Path(__file__).resolve().parents[1] / "database/048_sales_telegram_schedule.sql").read_text()
            await conn.execute(ddl)
            await conn.execute(ddl)
            for territory, chat in ((1, moved_chat), (2, old_chat), (3, independent_chat)):
                await conn.execute("""
                    INSERT INTO sales_telegram_schedules
                      (territory_id,chat_id,topic_id,chat_title,topic_link,slots,enabled,
                       revision,test_state,enabled_at,changed_by)
                    VALUES ($1,$2,3,'synthetic','synthetic',ARRAY['14:00','16:00'],true,$3,
                            'sent',$4,1)
                """, territory, chat, uuid4(), slot - timedelta(hours=1))
            # Territory 1 has moved to a new topic; territory 2 now owns its
            # old destination. Either unique key alone would reject a claim.
            await conn.execute("""
                INSERT INTO sales_telegram_dispatches(chat_id,topic_id,scheduled_at,territory_id,state)
                VALUES($1,3,$2,1,$3)
            """, old_chat, slot, old_state)
            await schedule.tick(Pool(), now, {})
            await schedule.tick(Pool(), now + timedelta(seconds=15), {})
            report.assert_awaited_once()
            assert report.await_args.args[1] == 3
            verify.assert_called_once_with(client, independent_chat)
            publish.assert_called_once_with(client, independent_chat, 3, "private synthetic report")
            rows = await conn.fetch("""
                SELECT territory_id,state,chat_id FROM sales_telegram_dispatches
                WHERE scheduled_at=$1 ORDER BY territory_id
            """, slot)
            assert [tuple(row) for row in rows] == [(1, old_state, old_chat), (3, "sent", independent_chat)]

            # A different time is not a replay: every currently eligible
            # territory may send exactly once for this independent slot.
            await schedule.tick(Pool(), now + timedelta(hours=2), {})
            await schedule.tick(Pool(), now + timedelta(hours=2, seconds=15), {})
            assert report.await_count == 4
            assert verify.call_args_list == [call(client, chat) for chat in
                                            (independent_chat, moved_chat, old_chat, independent_chat)]
            assert publish.call_args_list == [call(client, chat, 3, "private synthetic report") for chat in
                                             (independent_chat, moved_chat, old_chat, independent_chat)]
            rows = await conn.fetch("""
                SELECT territory_id,state,chat_id FROM sales_telegram_dispatches
                WHERE scheduled_at=$1 ORDER BY territory_id
            """, next_slot)
            assert [tuple(row) for row in rows] == [(1,"sent",moved_chat),(2,"sent",old_chat),(3,"sent",independent_chat)]
            assert await conn.fetchval("SELECT count(*) FROM sales_telegram_dispatches") == 5
        finally:
            await conn.execute("RESET search_path")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()

    asyncio.run(scenario())
