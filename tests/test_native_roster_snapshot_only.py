from datetime import datetime, timedelta
from types import SimpleNamespace
import asyncio
from unittest.mock import AsyncMock

from routes import native_roster_day_adapter as adapter
from routes import schedule_iiko_network as network
from routes import schedule_roster
from utils import iiko_roster_sync_store as store


def test_native_date_cannot_use_web_refresh_finalizer(monkeypatch):
    now = datetime.now(network._MOSCOW)
    monkeypatch.setattr(schedule_roster, "_today", lambda: now.date())
    monkeypatch.setenv("WOKKER_SCHEDULE_SUPERVISOR_ROSTER", "1")
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", "2026-01-01")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED", "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_IIKO_FACTS_ENABLED", "1")
    monkeypatch.setenv("WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED", "1")
    actor = {"position": "Руководитель проекта", "is_super_admin": True}
    assert schedule_roster.candidate(actor) and schedule_roster.native_enabled()

    def unexpected(*args):
        raise AssertionError("Native date must reject a web refresh before opening a transaction")

    monkeypatch.setattr(schedule_roster, "get_conn", unexpected)
    for read, final in ((True, unexpected), (False, None)):
        assert schedule_roster.snapshot_day_view(
            actor, "synthetic", "r", now.date(), None, now, read_snapshot=read,
            private_only=True, final=final, native_week="current",
        ) is None


def test_native_revalidates_current_generation_before_projecting(monkeypatch):
    now = datetime.now(network._MOSCOW)
    day = now.date()
    payload = {"today": day.isoformat(), "day": {"date": day.isoformat(), "shifts": []}}
    point = object()
    scope = object()
    positive = store.Result("ready", now, (SimpleNamespace(user_id=1, started_at=now, ended_at=None),))
    empty = store.Result("empty", now + timedelta(seconds=1))
    seen = []

    async def read_only(fn, *args):
        seen.append(fn)
        assert fn.func is schedule_roster.snapshot_day_view
        assert fn.keywords == {"read_snapshot": True, "native_week": "current"}
        return payload, True, scope, {}, positive if len(seen) == 1 else empty

    monkeypatch.setattr(adapter, "_run", read_only)
    monkeypatch.setattr(adapter, "enabled", lambda request: True)
    monkeypatch.setattr(network, "load_network_point", lambda *a, **kw: point)
    monkeypatch.setattr(network, "_now", lambda: now + timedelta(seconds=2))
    live = AsyncMock(side_effect=AssertionError("Unexpected iiko, ticket, or operation-budget access"))
    monkeypatch.setattr(network, "_snapshot", live)

    result = asyncio.run(adapter._read_scoped(None, {}, "synthetic", "r", "current", day))

    assert len(seen) == 2
    assert result["days"][0]["attendance"]["state"] == "empty"
    live.assert_not_awaited()
