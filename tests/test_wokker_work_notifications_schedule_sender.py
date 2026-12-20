"""Schedule transport cannot run by default or before a durable SQL commit."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from utils.wokker_notification_delivery import ProviderOutcome
from utils.wokker_notification_schedule_runtime import run_schedule_cycle


@pytest.mark.parametrize("behavior,expected", [
    (ProviderOutcome.ACCEPTED, "accepted"), (ProviderOutcome.REJECTED, "rejected"),
    (ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION, "rejected"), (None, "uncertain"),
])
def test_cycle_commits_first_and_never_retries(behavior, expected):
    calls = []

    class Pool:
        @asynccontextmanager
        async def acquire(self, **kw):
            yield self

        @asynccontextmanager
        async def transaction(self, **kw):
            calls.append("begin")
            yield
            calls.append("commit")

        async def fetchrow(self, sql, **kw):
            assert sql == "SELECT * FROM wokker_push_schedule.take_schedule()"
            return {"outbox_id": 1, "user_id": 2, "generation": 3,
                    "provider_token": "fixture_device_token:session-2"}

        async def fetchval(self, sql, *fence, **kw):
            assert sql == "SELECT wokker_push_schedule.finish_schedule($1,$2,$3,$4)"
            assert fence[:3] == (1, 2, 3)
            calls.append(fence[-1])
            return fence[-1]

    async def provide(token):
        assert calls == ["begin", "commit"]
        assert token == "fixture_device_token:session-2"
        calls.append("send")
        if behavior is None:
            raise TimeoutError
        return SimpleNamespace(outcome=behavior)

    assert asyncio.run(run_schedule_cycle(Pool(), sender=provide)) is None
    assert calls == []
    assert asyncio.run(run_schedule_cycle(Pool(), sender=provide, enabled=True)) == expected
    assert calls == ["begin", "commit", "send", expected]
