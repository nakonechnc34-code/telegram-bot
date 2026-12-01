import asyncio

from utils import login_rate_limits as limits


def test_cleanup_retries_after_database_error_and_stops(monkeypatch, caplog):
    calls = []

    async def scenario():
        stop = asyncio.Event()

        async def run(fn):
            calls.append(fn)
            if len(calls) == 1:
                raise RuntimeError("internal detail")
            stop.set()

        monkeypatch.setattr(limits, "_run", run)
        await asyncio.wait_for(limits.login_rate_cleanup_worker(stop, 0.001), timeout=1)

    asyncio.run(scenario())
    assert calls == [limits.prune_login_attempts, limits.prune_login_attempts]
    assert "Login counter cleanup failed (RuntimeError)" in caplog.text
    assert "internal detail" not in caplog.text


def test_cleanup_stops_without_new_database_work(monkeypatch):
    async def scenario():
        stop = asyncio.Event()
        stop.set()

        async def run(fn):
            raise AssertionError("database work after stop")

        monkeypatch.setattr(limits, "_run", run)
        await limits.login_rate_cleanup_worker(stop)

    asyncio.run(scenario())
