import asyncio
from unittest.mock import AsyncMock

from aiohttp import web

from utils.wokker_notification_aiohttp_lifecycle_draft import _GATES
from utils.wokker_notification_firebase_assembly import build_firebase_cleanup_context


def test_firebase_assembly_gates_schema_and_refresh_before_dispatch():
    async def scenario():
        env = dict.fromkeys(_GATES, "1")
        env["WOKKER_NOTIFICATION_OUTBOX_SCHEDULE"] = "1"
        release = asyncio.Semaphore(0)
        reached = asyncio.Queue()
        pool = object()
        sender = AsyncMock()
        admission = AsyncMock(side_effect=(False, True, True, True))
        prepare = AsyncMock(side_effect=(None, sender, sender))

        async def wait(_):
            reached.put_nowait(None)
            await release.acquire()

        dispatch = AsyncMock()

        def app_for(config):
            app = web.Application()
            app.cleanup_ctx.append(build_firebase_cleanup_context(
                pool=pool, expected_email="synthetic", admission=admission,
                env=config, prepare=prepare, dispatch=dispatch, wait=wait))
            return web.AppRunner(app)

        off = app_for({})
        await off.setup()
        await off.cleanup()
        admission.assert_not_awaited()
        prepare.assert_not_awaited()

        active = app_for(env)
        await active.setup()
        try:
            async def tick():
                release.release()
                await asyncio.wait_for(reached.get(), 1)

            await asyncio.wait_for(reached.get(), 1)
            await tick()
            prepare.assert_not_awaited()
            await tick()
            dispatch.assert_not_awaited()
            await tick()
            dispatch.assert_awaited_once_with(pool, sender=sender, enabled=True)
            await tick()
            assert dispatch.await_count == 2
            assert prepare.await_count == 3
        finally:
            await active.cleanup()

    asyncio.run(scenario())
