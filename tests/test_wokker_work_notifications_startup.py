import asyncio
import os
import subprocess
import sys
from unittest.mock import AsyncMock

from aiohttp import web

from utils.wokker_notification_aiohttp_lifecycle_draft import _GATES
from utils.wokker_notification_firebase_assembly import build_firebase_cleanup_context
from utils.wokker_notification_startup import notification_startup


def _flags():
    return dict(dict.fromkeys(_GATES, "1"),
                WOKKER_NOTIFICATION_OUTBOX_SCHEDULE="1",
                WOKKER_WORK_NOTIFICATION_DATABASE_URL="synthetic",
                WOKKER_WORK_NOTIFICATION_SENDER_EMAIL="synthetic")


def test_actual_app_runner_keeps_pushes_inert_even_with_flags():
    # aiohttp freezes the global app and binds it to a loop. Isolate that
    # state from other tests and never inherit real DSNs or credentials.
    env = {"PATH": os.defpath, "PYTHONPATH": os.getenv("PYTHONPATH", ""),
           "DATABASE_URL": "postgresql://test:test@127.0.0.1:1/test",
           "ADMIN_PASSWORD": "Local-Synthetic-Not-For-Login-922!",
           "ENV": "test", **_flags()}
    subprocess.run([sys.executable, "-c", """
import asyncio
from unittest.mock import AsyncMock, patch
from aiohttp import web
from app import app
from utils.wokker_notification_aiohttp_lifecycle_draft import _TASK

async def verify():
    unexpected = AsyncMock(side_effect=AssertionError("unexpected notification DB connection"))
    with patch("asyncpg.create_pool", unexpected):
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        try:
            assert any(ctx.__module__ == "utils.wokker_notification_startup"
                       for ctx in app.cleanup_ctx)
            assert _TASK not in app
            unexpected.assert_not_awaited()
        finally:
            await runner.cleanup()

asyncio.run(verify())
"""], env=env, check=True, timeout=15)


def test_notification_pool_closed_after_dispatch_is_cancelled():
    async def verify():
        flags = _flags()
        order = []
        entered = asyncio.Event()
        stopped = asyncio.Event()
        dispatched = asyncio.Event()

        class Pool:
            async def close(self):
                assert stopped.is_set()
                order.append("close")

        pool = Pool()
        open_pool = AsyncMock(return_value=pool)
        admission = AsyncMock(return_value=True)
        prepare = AsyncMock(return_value=AsyncMock())

        async def dispatch(*args, **kwargs):
            dispatched.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()
                order.append("stopped")

        async def wait(_):
            await asyncio.sleep(0)

        def factory(**kwargs):
            entered.set()
            return build_firebase_cleanup_context(
                **kwargs, prepare=prepare, dispatch=dispatch, wait=wait,
            )

        async def start(settings, gate):
            app = web.Application()
            app.cleanup_ctx.append(notification_startup(
                env=settings, admission=gate, open_pool=open_pool, context_factory=factory,
            ))
            runner = web.AppRunner(app)
            await runner.setup()
            return runner

        for settings, gate in (({}, admission), (flags, None)):
            runner = await start(settings, gate)
            await runner.cleanup()
        open_pool.assert_not_awaited()
        admission.assert_not_awaited()
        prepare.assert_not_awaited()
        assert not entered.is_set()

        runner = await start(flags, admission)
        try:
            await asyncio.wait_for(dispatched.wait(), timeout=1)
            open_pool.assert_awaited_once_with("synthetic")
            admission.assert_awaited_once_with(pool, ("schedule",))
            prepare.assert_awaited_once()
        finally:
            await runner.cleanup()
        assert order == ["stopped", "close"]

    asyncio.run(verify())
