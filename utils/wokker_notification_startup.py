"""Жизненный цикл отправщика рабочих уведомлений; по умолчанию выключен."""
import asyncio
from contextlib import asynccontextmanager
import logging
import os

from utils.wokker_notification_aiohttp_lifecycle_draft import _sources
from utils.wokker_notification_firebase_assembly import build_firebase_cleanup_context
from utils.wokker_notification_news_runtime import admit_news_runtime, run_news_cycle


async def _open_pool(dsn):
    import asyncpg

    return await asyncpg.create_pool(
        dsn, min_size=1, max_size=2, timeout=3, command_timeout=3,
        statement_cache_size=0,
    )


def notification_startup(*, admission=None, env=None, open_pool=_open_pool,
                         context_factory=build_firebase_cleanup_context):
    """Запуск рабочих новостей только с отдельной проверенной ролью БД."""
    env = os.environ if env is None else env

    async def context(app):
        dsn = env.get("WOKKER_WORK_NOTIFICATION_DATABASE_URL")
        email = env.get("WOKKER_WORK_NOTIFICATION_SENDER_EMAIL")
        gate = admission
        options = {}
        sources = _sources(env)
        if gate is None and sources == ("news",) and env.get("WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS") == "1":
            database = env.get("WOKKER_WORK_NOTIFICATION_DATABASE_NAME")
            if database:
                async def gate(pool, enabled_sources):
                    if (env.get("WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS") != "1"
                            or env.get("WOKKER_WORK_PUSH_STAFF_DELIVERY") != "1"):
                        return False
                    return await admit_news_runtime(pool, enabled_sources, database)

                async def dispatch(pool, *, sender, enabled):
                    if (env.get("WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS") == "1"
                            and env.get("WOKKER_WORK_PUSH_STAFF_DELIVERY") == "1"):
                        await run_news_cycle(pool, sender=sender, enabled=enabled)

                options = {"dispatch": dispatch}
        if not (sources and callable(gate) and dsn and email):
            yield
            return
        try:
            pool = await asyncio.wait_for(open_pool(dsn), timeout=5)
        except Exception:
            logging.warning("Не удалось запустить отдельный пул уведомлений")
            yield
            return
        try:
            async def check(sources):
                return await gate(pool, sources)

            worker = context_factory(pool=pool, expected_email=email, admission=check, env=env, **options)
            async with asynccontextmanager(worker)(app):
                yield
        finally:
            try:
                await asyncio.wait_for(pool.close(), timeout=5)
            except asyncio.CancelledError:
                pool.terminate()
                raise
            except Exception:
                pool.terminate()

    return context
