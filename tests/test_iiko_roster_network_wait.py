"""Local Wokker throttling is separate from upstream unavailability."""
import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from routes import schedule_iiko_network as net


def test_new_point_waits_for_app_window_but_provider_failure_does_not_retry(monkeypatch):
    async def exercise():
        clock = [100.0]
        monkeypatch.setattr(net, "time", SimpleNamespace(monotonic=lambda: clock[0]))
        monkeypatch.setattr(net, "_last_app_attempt", None)
        monkeypatch.setattr(net, "_point_attempts", {})
        monkeypatch.setattr(net, "_cache", {})
        monkeypatch.setattr(net, "_gate", asyncio.Lock())
        provider = AsyncMock(return_value=None)
        monkeypatch.setattr(net, "read_network_attendance", provider)
        now = datetime(2026, 12, 22, 7, tzinfo=timezone.utc)

        def point(key):
            return SimpleNamespace(restaurant_key=key, date=date(2026, 12, 22),
                                   organization_id=key, attendance_types=(3,), employees=((1, 2),))

        entered, release = asyncio.Event(), asyncio.Event()

        async def answer(**kwargs):
            entered.set()
            await release.wait()

        provider.side_effect = answer
        first = asyncio.create_task(net._snapshot(point("first"), (1,), now))
        await entered.wait()
        assert await net._snapshot(point("first"), (1,), now) == net._Waiting(30)
        assert provider.await_count == 1
        release.set()
        assert await first is None
        clock[0] = 106.3
        assert await net._snapshot(point("second"), (1,), now) == net._Waiting(24)
        assert provider.await_count == 1
        assert await net._snapshot(point("first"), (1,), now) is None
        clock[0] = 129.9
        assert await net._snapshot(point("second"), (1,), now) == net._Waiting(1)
        clock[0] = 130.0
        assert await net._snapshot(point("second"), (1,), now) is None
        assert provider.await_count == 2
        clock[0] = 160.0
        assert await net._snapshot(point("second"), (1,), now) is None
        assert provider.await_count == 2

    asyncio.run(exercise())
