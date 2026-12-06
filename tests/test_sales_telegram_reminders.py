import asyncio
import hashlib
import hmac
import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlencode
from uuid import uuid4

import asyncpg
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import telegram_group_reminders as ui
from utils import telegram_group_reminders as worker

TOKEN = "10:synthetic"
OWNER = 101
TERRITORY = 102
EDITOR = 103
CHAT = -1001234567890
NOW = 1_798_500_000
URL = "/api/telegram/reminders"
RULE = {"title": "Инвентаризация", "body": "Вечером пересчитайте: овощи & соусы.", "weekdays": [7],
        "time": "16:10", "topic": "https://t.me/c/1234567890/3/1455"}


def signed(uid=OWNER, issued=NOW, scope="private"):
    fields = {"user": json.dumps({"id": uid}), "auth_date": str(issued), "chat_type": scope,
              "signature": "fixture-_base64url"}
    check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def test_require_signed_fresh_private_identity():
    assert ui.authenticate(signed(), TOKEN, NOW) == OWNER
    assert ui.authenticate(signed(scope="sender"), TOKEN, NOW) == OWNER
    for raw in (signed(issued=NOW-1801), signed(scope="supergroup"), signed()+"&auth_date=0",
                signed().replace("101", "222"), "user=%7B%22id%22%3A101%7D"):
        with pytest.raises(ValueError):
            ui.authenticate(raw, TOKEN, NOW)
    with pytest.raises(ValueError):
        ui.authenticate(signed(), "12:other-bot", NOW)


@pytest.mark.parametrize("changes", [
    {"topic": "https://t.me/c/4321/3/4"},
    {"topic": "https://t.me/c/1234567890/1/4"},
    {"topic": "https://t.me/example_public/3/4"},
    {"time": "24:00"}, {"weekdays": [7, 7]}, {"weekdays": [True]}, {"body": ""},
])
def test_rule_does_not_accept_other_groups_or_invalid_data(changes):
    with pytest.raises(ValueError):
        worker.parse_rule(dict(RULE, **changes), CHAT)


def test_clock_is_weekly_moscow_no_unexpected_backfill():
    at = datetime(2026, 12, 6, 16, 10, tzinfo=worker.CLOCK)
    rule = {"weekdays": [7], "at_time": "16:10", "enabled_at": at - timedelta(hours=1)}
    assert worker.parse_rule(RULE, CHAT)[-1] == 3
    assert worker.occurrence(rule, at + timedelta(minutes=4)) == at
    assert worker.occurrence(rule, at + timedelta(minutes=5)) is None
    assert worker.occurrence(rule, at + timedelta(days=1)) is None
    assert worker.occurrence(dict(rule, enabled_at=at+timedelta(seconds=1)), at+timedelta(minutes=1)) is None


@pytest.mark.skipif(not os.getenv("SALES_TEST_DSN"), reason="requires PostgreSQL")
def test_owner_access_topic_binding_and_one_scheduled_send(monkeypatch):
    async def scenario():
        conn = await asyncpg.connect(os.environ["SALES_TEST_DSN"])
        schema = "telegram_reminders_" + uuid4().hex

        class Pool:
            @asynccontextmanager
            async def acquire(self):
                yield conn

        at = datetime(2026, 12, 6, 16, 10, tzinfo=worker.CLOCK)
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return at + timedelta(seconds=10)

        sandbox = Mock()
        preflight = Mock(side_effect=[TimeoutError(), None])
        monkeypatch.setattr(ui.time, "time", lambda: NOW)
        monkeypatch.setattr(ui.db, "get_pool", lambda _app: Pool())
        monkeypatch.setattr(worker, "config", lambda: (OWNER, TERRITORY, TOKEN))
        monkeypatch.setattr(worker, "datetime", Clock)
        monkeypatch.setattr(worker, "api", lambda: sandbox)
        monkeypatch.setattr(worker, "verify_group", preflight)
        send = Mock()
        monkeypatch.setattr(worker, "send", send)
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"; SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE sales_telegram_schedules(territory_id bigint, chat_id bigint, test_state text);
                INSERT INTO sales_telegram_schedules VALUES (102,-1001234567890,'sent');
            """)
            ddl = (Path(__file__).resolve().parents[1] / "database/050_telegram_group_reminders.sql").read_text()
            await conn.execute(ddl)
            await conn.execute(ddl)
            app = web.Application()
            app.add_routes(ui.routes)
            async with TestClient(TestServer(app)) as client:
                def headers(uid):
                    return {"Authorization": "tma " + signed(uid)}
                async def post(uid, body, status=200):
                    r = await client.post(URL, headers=headers(uid), json=body)
                    assert r.status == status, await r.text()
                    return await r.json()
                r = await client.get(URL, headers=headers(EDITOR))
                assert r.status == 403
                await post(OWNER, {"action":"grant", "telegram_id":str(EDITOR)})
                await post(EDITOR, {"action":"grant", "telegram_id":"104"}, 403)
                rule = await post(EDITOR, {"action":"save", "id":None, "rule":RULE})
                result = await (await client.get(URL, headers=headers(OWNER))).json()
                assert result["rules"][0]["enabled"] is False
                await worker.tick(Pool(), at)
                send.assert_not_called()
                await post(OWNER, {"action":"enable", "id":rule["id"]})
                await post(OWNER, {"action":"revoke", "telegram_id":str(EDITOR)})
                await post(EDITOR, {"action":"disable", "id":rule["id"]}, 403)
                await conn.execute("UPDATE telegram_group_reminders SET enabled_at=$1", at-timedelta(hours=1))
                backoff = {}
                await worker.tick(Pool(), at, backoff)
                await worker.tick(Pool(), at+timedelta(seconds=15), backoff)
                send.assert_not_called()
                assert preflight.call_count == 1
                await worker.tick(Pool(), at+timedelta(minutes=1), backoff)
                await worker.tick(Pool(), at+timedelta(minutes=2), {})
                send.assert_called_once_with(sandbox, CHAT, 3, "Вечером пересчитайте: овощи &amp; соусы.")
                assert await conn.fetchval("SELECT state FROM telegram_reminder_dispatches") == "sent"
                await post(OWNER, {"action":"save", "id":rule["id"], "rule":RULE})
                assert await conn.fetchval("SELECT enabled_at FROM telegram_group_reminders") is None
        finally:
            await conn.execute("RESET search_path")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()
    asyncio.run(scenario())
