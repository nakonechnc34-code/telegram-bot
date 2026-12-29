"""Жизненный цикл Android-уведомлений о сменах, независимо от News."""
import asyncio
import logging
import os
import re
from urllib.parse import unquote, urlsplit

from aiohttp import web

from utils.schedule_access import publication_start
from utils.wokker_fcm_work_sender import prepare_work_sender
from utils.wokker_notification_batch import drain_staff
from utils.wokker_notification_contract import (
    SCHEDULE_ENQUEUE_FLAG, android_mode_valid, android_pilot_uid, cancellations_enabled, staff_audience,
)
from utils.wokker_notification_db_preflight import _verified_tls
from utils import wokker_notification_direct_tls as direct
from utils.wokker_notification_schedule_runtime import run_schedule_cycle

_TASK = web.AppKey("wokker_schedule_notification_task", asyncio.Task)
_ROLE = "wokker_push_schedule_sender"
_DSN = "WOKKER_SCHEDULE_NOTIFICATION_DATABASE_URL"
_DATABASE = "WOKKER_SCHEDULE_NOTIFICATION_DATABASE_NAME"
_EMAIL = "WOKKER_SCHEDULE_NOTIFICATION_SENDER_EMAIL"
_GATES = (
    "WOKKER_WORK_NOTIFICATION_RUNTIME_SCHEDULE",
    "WOKKER_WORK_PUSH_STAFF_DELIVERY",
    "WOKKER_FCM_WORK_SENDER_ENABLED",
    "WOKKER_FCM_DIRECT_KEY_ENABLED",
    SCHEDULE_ENQUEUE_FLAG,
)
_LOG = logging.getLogger(__name__)

_CONTRACT = """
SELECT current_user='wokker_push_schedule_sender'
    AND session_user=current_user AND current_database()=$1
    AND NOT pg_catalog.has_database_privilege(current_database(),'CREATE')
    AND EXISTS (
        SELECT FROM pg_catalog.pg_roles r WHERE r.rolname=current_user AND r.rolcanlogin
        AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication)
        AND NOT EXISTS (SELECT FROM pg_catalog.pg_roles k
            WHERE k.oid<>r.oid AND pg_catalog.pg_has_role(k.oid,'MEMBER')
                AND k.rolname<>'pg_database_owner')
    )
    AND EXISTS (
        SELECT FROM pg_catalog.pg_namespace n WHERE n.nspname='wokker_push_schedule'
        AND pg_catalog.has_schema_privilege(n.oid,'USAGE')
        AND NOT pg_catalog.has_schema_privilege(n.oid,'CREATE')
    )
    AND (SELECT count(*)=2 AND bool_and(
            p.prosecdef AND p.proconfig=ARRAY['search_path=pg_catalog']
            AND o.rolname='wokker_push_schedule_definer' AND NOT o.rolcanlogin
            AND NOT (o.rolsuper OR o.rolbypassrls OR o.rolcreaterole OR o.rolcreatedb OR o.rolreplication)
            AND NOT pg_catalog.pg_has_role(o.oid,'MEMBER')
            AND NOT pg_catalog.has_schema_privilege(o.oid,p.pronamespace,'CREATE')
            AND pg_catalog.has_function_privilege(p.oid,'EXECUTE')
            AND NOT EXISTS (SELECT FROM pg_catalog.aclexplode(
                COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
                WHERE a.privilege_type='EXECUTE' AND (a.is_grantable
                    OR a.grantee NOT IN (p.proowner,(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user)))))
        FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_roles o ON o.oid=p.proowner
        WHERE p.oid IN (pg_catalog.to_regprocedure('wokker_push_schedule.take_schedule()'),
            pg_catalog.to_regprocedure('wokker_push_schedule.finish_schedule(bigint,bigint,bigint,text)')))
    AND NOT EXISTS (
        SELECT FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE c.relkind IN ('r','p','v','m','f')
        AND n.nspname IN ('public','wokker_push_schedule','wokker_push_policy','wokker_push_runtime')
        AND (pg_catalog.has_schema_privilege(n.oid,'CREATE')
            OR pg_catalog.has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
            OR pg_catalog.has_table_privilege(c.oid,'DELETE,TRUNCATE,TRIGGER'))
    )
"""


def _enabled(env):
    return (
        android_mode_valid(env)
        and all(env.get(key) == "1" for key in _GATES)
        and env.get("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE") != "1"
        and (env.get("WOKKER_NOTIFICATION_UNIFIED") != "1" or publication_start(env) is not None)
    )


def _target(dsn, database, *, expected_role=_ROLE):
    if (not dsn or len(dsn) > 2048 or any(ord(c) < 33 or ord(c) == 127 for c in dsn)
            or not database or not re.fullmatch(r"[a-zA-Z0-9_]{1,63}", database)):
        raise ValueError("Invalid Schedule sender database configuration")
    p = urlsplit(dsn)
    role = unquote(p.username or "")
    password = unquote(p.password or "")
    host = p.hostname or ""
    if (p.scheme not in ("postgresql", "postgres") or p.port != 5432
            or not re.fullmatch(r"aws-[0-9]+-[a-z0-9-]+\.pooler\.supabase\.com", host)
            or not re.fullmatch(re.escape(expected_role) + r"\.[a-z0-9]{20}", role)
            or not password or "\x00" in password or p.path != "/" + database
            or p.query not in ("", "sslmode=verify-full") or p.fragment):
        raise ValueError("Invalid Schedule sender database configuration")
    return dict(host=host, port=5432, user=role, password=password, database=database)


async def _open_pool(dsn, database, env):
    import asyncpg

    ca_pem=env.get("WOKKER_SCHEDULE_NOTIFICATION_DB_CA_PEM")
    ca_b64=env.get("WOKKER_SCHEDULE_NOTIFICATION_DB_CA_B64")
    if direct.direct_mode(env):
        args=direct.pool_options(direct.direct_config(
            dsn,database,expected_role=_ROLE,env=env,ca_pem=ca_pem,ca_b64=ca_b64))
    else:
        args=dict(_target(dsn,database),ssl=_verified_tls({
            "WOKKER_WORK_NOTIFICATION_DB_CA_PEM":ca_pem,"WOKKER_PUSH_DB_CA_B64":ca_b64}))
    return await asyncpg.create_pool(
        **args, min_size=1, max_size=1,
        timeout=3, command_timeout=3, statement_cache_size=0,
    )


async def _admit(pool, database):
    async with pool.acquire(timeout=3) as conn:
        return await conn.fetchval(_CONTRACT, database, timeout=3) is True


def schedule_notification_startup(*, env=None, open_pool=_open_pool,
                                  prepare=prepare_work_sender, wait=asyncio.sleep):
    """Отдельный пул/Schedule ACL. Ни один старый флаг News не включает этот цикл."""
    env = os.environ if env is None else env

    async def context(app):
        dsn, database, email = (env.get(key) for key in (_DSN, _DATABASE, _EMAIL))
        if (_TASK in app or not _enabled(env) or not dsn or not database or not email
                or dsn == env.get("WOKKER_WORK_NOTIFICATION_DATABASE_URL")):
            yield
            return

        async def loop():
            pool = None
            try:
                while _enabled(env):
                    await wait(15)
                    if not _enabled(env):
                        return
                    try:
                        if pool is None:
                            pool = await asyncio.wait_for(open_pool(dsn, database, env), timeout=5)
                        if (not await asyncio.wait_for(_admit(pool, database), timeout=6)
                                or not _enabled(env)):
                            continue
                        sender = await asyncio.wait_for(prepare("wokker-62b62", email, env=env), timeout=12)
                        if callable(sender) and _enabled(env):
                            unified = env.get("WOKKER_NOTIFICATION_UNIFIED") == "1"
                            staff = staff_audience(env)

                            def deliver():
                                return run_schedule_cycle(
                                    pool, sender=sender, enabled=True, unified=unified,
                                    first_day=publication_start(env), pilot_uid=android_pilot_uid(env),
                                    staff=staff, cancellations=(cancellations_enabled(env) and
                                        env.get("WOKKER_ANDROID_SCHEDULE_CANCELLATION_SENDER") == "1"))

                            work = (drain_staff(deliver, lambda: staff_audience(env) and _enabled(env))
                                    if staff else deliver())
                            await asyncio.wait_for(work, timeout=22)
                    except Exception:
                        # Не выводить DSN, токен, данные смены или текст исключения.
                        _LOG.warning("WOKKER Schedule: ошибка цикла уведомлений")
            finally:
                if pool is not None:
                    try:
                        await asyncio.wait_for(pool.close(), timeout=5)
                    except (Exception, asyncio.CancelledError):
                        pool.terminate()
                        raise

        task = asyncio.create_task(loop(), name="wokker-schedule-notification")
        app[_TASK] = task
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return context
