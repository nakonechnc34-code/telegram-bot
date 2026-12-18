"""Жизненный цикл отправщика рабочих уведомлений; по умолчанию выключен."""
import asyncio
from contextlib import asynccontextmanager
import logging
import os

from utils.wokker_notification_aiohttp_lifecycle_draft import _sources
from utils.wokker_notification_firebase_assembly import build_firebase_cleanup_context


async def _open_pool(dsn):
    import asyncpg

    return await asyncpg.create_pool(
        dsn, min_size=1, max_size=2, timeout=3, command_timeout=3,
        statement_cache_size=0,
    )


def notification_startup(*, admission=None, env=None, open_pool=_open_pool,
                         context_factory=build_firebase_cleanup_context):
    """Admission is async (pool, sources) -> bool; a missing adapter denies startup."""
    env = os.environ if env is None else env

    async def context(app):
        dsn = env.get("WOKKER_WORK_NOTIFICATION_DATABASE_URL")
        email = env.get("WOKKER_WORK_NOTIFICATION_SENDER_EMAIL")
        if not (_sources(env) and callable(admission) and dsn and email):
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
                return await admission(pool, sources)

            worker = context_factory(pool=pool, expected_email=email, admission=check, env=env)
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
