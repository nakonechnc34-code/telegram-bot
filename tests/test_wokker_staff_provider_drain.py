"""Offline provider lifecycle tests: fake transport, no credentials or DB."""
import asyncio
import threading

import pytest

from utils import wokker_staff_provider_drain as drain


def test_default_and_invalid_gate(monkeypatch):
    monkeypatch.delenv(drain.FLAG, raising=False)
    assert drain.readiness_ok() and drain.can_claim(True)
    monkeypatch.setenv(drain.FLAG, "invalid")
    assert not drain.readiness_ok() and not drain.can_claim(True)
    assert drain.can_claim(False)  # unrelated legacy operation unchanged
    async def case():
        async def fake():
            raise AssertionError("invalid mode started provider")
        with pytest.raises(drain.AdmissionClosed):
            await drain.provider_call(True, fake, timeout=.1, terminal=lambda _: True)
    asyncio.run(case())


def test_default_off_preserves_wait_for_cancellation(monkeypatch):
    monkeypatch.setenv(drain.FLAG, "0")
    async def case():
        cancelled = asyncio.Event()
        async def fake():
            try:
                await asyncio.sleep(10)
            finally:
                cancelled.set()
        with pytest.raises(asyncio.TimeoutError):
            await drain.provider_call(True, fake, timeout=.01, terminal=lambda _: True)
        assert cancelled.is_set()
    asyncio.run(case())


def test_timeout_and_cancel_leave_blocking_provider_tracked():
    async def case():
        ledger = drain.ProviderLedger()
        reached = threading.Event()
        release = threading.Event()
        accepted = []
        def fake():
            reached.set()
            assert release.wait(5)
            accepted.append(True)
            return "accepted"
        try:
            call = asyncio.create_task(ledger.run(lambda: asyncio.to_thread(fake),
                                                   timeout=2, terminal=lambda v: v == "accepted"))
            assert await asyncio.to_thread(reached.wait, 1)
            call.cancel()
            with pytest.raises(asyncio.CancelledError):
                await call
            assert ledger.active_count == 1 and not ledger.ready
            assert not await ledger.drain(timeout=.01)
            with pytest.raises(drain.AdmissionClosed):
                await ledger.run(lambda: asyncio.to_thread(fake), timeout=.02, terminal=bool)
        finally:
            release.set()
        assert await ledger.drain(timeout=2)
        assert accepted == [True]
        assert ledger.active_count == 0 and not ledger.ready and ledger.uncertain
    asyncio.run(case())


def test_timeout_and_unknown_result_are_sticky():
    async def case():
        ledger = drain.ProviderLedger()
        release = asyncio.Event()
        async def fake():
            await release.wait()
            return "accepted"
        try:
            with pytest.raises(asyncio.TimeoutError):
                await ledger.run(fake, timeout=.01, terminal=lambda v: v == "accepted")
            assert ledger.active_count == 1 and ledger.uncertain
        finally:
            release.set()
        assert await ledger.drain(timeout=1)
        assert not ledger.ready
        other = drain.ProviderLedger()
        async def unknown():
            return "unknown"
        assert await other.run(unknown, timeout=.1, terminal=lambda v: v == "accepted") == "unknown"
        assert other.uncertain and not other.ready
    asyncio.run(case())


def test_normal_and_shutdown_admission(monkeypatch):
    monkeypatch.setenv(drain.FLAG, "1")
    ledger = drain.ProviderLedger()
    monkeypatch.setattr(drain, "ledger", ledger)
    async def case():
        async def accepted():
            return "accepted"
        assert drain.readiness_ok() and drain.can_claim(True)
        assert await drain.provider_call(True, accepted, timeout=.1, terminal=lambda v: v == "accepted") == "accepted"
        assert drain.readiness_ok() and ledger.active_count == 0
        drain.uncertain_finish(True)
        assert not drain.readiness_ok() and not drain.can_claim(True)
        await drain.begin_shutdown(None)
        assert ledger.closing and await ledger.drain(timeout=.1)
    asyncio.run(case())
