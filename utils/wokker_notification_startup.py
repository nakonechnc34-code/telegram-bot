"""Жизненный цикл отправщика рабочих уведомлений; по умолчанию выключен."""
import asyncio
from contextlib import asynccontextmanager
import logging
import os

from utils.wokker_notification_aiohttp_lifecycle_draft import _sources
from utils.wokker_notification_batch import drain_staff
from utils.wokker_notification_contract import android_mode_valid, android_pilot_uid, staff_audience
from utils.wokker_notification_firebase_assembly import build_firebase_cleanup_context
from utils.wokker_notification_db_preflight import _target, _verified_tls
from utils import wokker_notification_direct_tls as direct
from utils.wokker_notification_news_runtime import (
    admit_news_runtime, position_policy_enabled, run_news_cycle,
)


async def _open_pool(dsn, database, env):
    import asyncpg

    if direct.direct_mode(env):
        args=direct.pool_options(direct.direct_config(
            dsn,database,expected_role="wokker_push_news_sender",env=env,
            ca_pem=env.get("WOKKER_WORK_NOTIFICATION_DB_CA_PEM"),
            ca_b64=env.get("WOKKER_PUSH_DB_CA_B64")))
    else:
        args=dict(_target(dsn,database),ssl=_verified_tls(env))
    return await asyncpg.create_pool(
        **args,
        min_size=1, max_size=2, timeout=3, command_timeout=3, statement_cache_size=0,
    )


def notification_startup(*, admission=None, env=None, open_pool=_open_pool,
                         context_factory=build_firebase_cleanup_context):
    """Запуск рабочих новостей только с отдельной проверенной ролью БД."""
    env = os.environ if env is None else env

    async def context(app):
        dsn = env.get("WOKKER_WORK_NOTIFICATION_DATABASE_URL")
        email = env.get("WOKKER_WORK_NOTIFICATION_SENDER_EMAIL")
        database = env.get("WOKKER_WORK_NOTIFICATION_DATABASE_NAME")
        gate = admission
        options = {}
        sources = _sources(env) if android_mode_valid(env) else ()
        if gate is None and sources == ("news",) and env.get("WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS") == "1":
            if database:
                async def gate(pool, enabled_sources):
                    if (not android_mode_valid(env) or env.get("WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS") != "1"
                            or env.get("WOKKER_WORK_PUSH_STAFF_DELIVERY") != "1"):
                        return False
                    if env.get("WOKKER_NOTIFICATION_UNIFIED") == "1" and not position_policy_enabled(env):
                        return False
                    if position_policy_enabled(env):
                        return await admit_news_runtime(pool, enabled_sources, database, position_policy=True)
                    return await admit_news_runtime(pool, enabled_sources, database)

                async def dispatch(pool, *, sender, enabled):
                    if (android_mode_valid(env) and env.get("WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS") == "1"
                            and env.get("WOKKER_WORK_PUSH_STAFF_DELIVERY") == "1"):
                        if staff_audience(env):
                            await drain_staff(
                                lambda: run_news_cycle(pool, sender=sender, enabled=enabled,
                                                       position_policy=True, unified=True, staff=True),
                                lambda: (staff_audience(env) and position_policy_enabled(env)
                                         and _sources(env) == ("news",)
                                         and env.get("WOKKER_WORK_PUSH_STAFF_DELIVERY") == "1"
                                         and env.get("WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS") == "1"))
                        elif env.get("WOKKER_NOTIFICATION_UNIFIED") == "1":
                            await run_news_cycle(pool, sender=sender, enabled=enabled,
                                                 position_policy=position_policy_enabled(env), unified=True,
                                                 pilot_uid=android_pilot_uid(env))
                        elif position_policy_enabled(env):
                            await run_news_cycle(pool, sender=sender, enabled=enabled, position_policy=True)
                        else:
                            await run_news_cycle(pool, sender=sender, enabled=enabled)

                options = {"dispatch": dispatch}
        if not (sources and callable(gate) and dsn and email):
            yield
            return
        try:
            pool_request = (_open_pool(dsn, database, env) if open_pool is _open_pool else open_pool(dsn))
            pool = await asyncio.wait_for(pool_request, timeout=5)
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
