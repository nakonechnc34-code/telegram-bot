import asyncio

from aiohttp import web
from utils import wokker_notification_aiohttp_lifecycle_draft as lifecycle


def test_disabled_and_bad_interval_have_no_background_tasks_or_secret_reads():
    class Off(dict):
        def get(self,key,*args):
            assert key=="WOKKER_WORK_NOTIFICATION_STARTUP"
            return None

    async def unusable(*args):
        raise AssertionError("disabled lifecycle attempted work")

    async def check():
        for env in (Off(),{**dict.fromkeys(lifecycle._GATES,"1"),
                          "WOKKER_NOTIFICATION_OUTBOX_NEWS":"1","WOKKER_WORK_NOTIFICATION_INTERVAL_SECONDS":"2"}):
            app=web.Application()
            app.cleanup_ctx.append(lifecycle.build_cleanup_context(admission=unusable,cycle=unusable,
                                                                    wait=unusable,env=env))
            runner=web.AppRunner(app)
            await runner.setup()
            assert lifecycle._TASK not in app
            await runner.cleanup()
    asyncio.run(check())


def test_failed_admission_recovery_medbooks_excluded_and_cleanup_cancels():
    async def check():
        env={**dict.fromkeys(lifecycle._GATES,"1"),"WOKKER_NOTIFICATION_OUTBOX_NEWS":"1",
             "WOKKER_NOTIFICATION_OUTBOX_MEDBOOKS":"1"}
        permit=asyncio.Semaphore(0)
        denied=asyncio.Event()
        entered=asyncio.Event()
        cancelled=asyncio.Event()
        seen=[]
        async def tick(seconds):
            assert seconds==60
            await permit.acquire()
        async def admission(sources):
            seen.append(sources)
            if len(seen)==1:
                denied.set()
                return False
            return True
        async def cycle(sources):
            assert sources==("news",)
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        app=web.Application()
        ctx=lifecycle.build_cleanup_context(admission=admission,cycle=cycle,env=env,wait=tick)
        app.cleanup_ctx.extend([ctx,ctx])
        runner=web.AppRunner(app)
        await runner.setup()  # No bound socket and no provider; first cycle waits.
        assert not seen and lifecycle._TASK in app
        permit.release()
        await asyncio.wait_for(denied.wait(),1)
        assert not entered.is_set()
        permit.release()
        await asyncio.wait_for(entered.wait(),1)
        await asyncio.wait_for(runner.cleanup(),1)
        assert cancelled.is_set()
        assert seen==[("news",),("news",)]
        assert app[lifecycle._TASK].done()
    asyncio.run(check())


def test_gate_revoked_after_admission_never_runs_cycle():
    async def check():
        env={**dict.fromkeys(lifecycle._GATES,"1"),"WOKKER_NOTIFICATION_OUTBOX_ORDERS":"1"}
        ticks=asyncio.Semaphore(0)
        admitted=asyncio.Event()
        called=[]
        async def admission(sources):
            assert sources==("orders",)
            env["WOKKER_WORK_NOTIFICATION_STARTUP"]="0"
            admitted.set()
            return True
        async def cycle(sources):
            called.append(sources)
        app=web.Application()
        app.cleanup_ctx.append(lifecycle.build_cleanup_context(admission=admission,cycle=cycle,env=env,
                                                                wait=lambda _:ticks.acquire()))
        runner=web.AppRunner(app)
        await runner.setup()
        ticks.release()
        await asyncio.wait_for(admitted.wait(),1)
        ticks.release()
        await asyncio.wait_for(app[lifecycle._TASK],1)
        await runner.cleanup()
        assert called==[]
    asyncio.run(check())
