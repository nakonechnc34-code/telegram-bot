"""Separate, opt-in Apple Web Push worker. Never consumes APK releases."""
import asyncio
import logging
import os
import re

from aiohttp import web

from utils.schedule_access import publication_start
from utils.wokker_notification_batch import drain_staff
from utils import wokker_staff_provider_drain as provider_drain
from utils import wokker_ios_provider_gate as ios_gate
from utils.wokker_notification_contract import (
    AUDIENCE, IOS_PILOT, STAFF_TRANSACTION, v7_point_transaction, v7_point_enabled, cancellations_enabled, staff_audience,
)
from utils.wokker_notification_db_preflight import _verified_tls
from utils import wokker_notification_direct_tls as direct
from utils.wokker_notification_schedule_startup import _target

_ROLE = "wokker_push_ios_sender"
_TASK = web.AppKey("ios_work_notifications", asyncio.Task)
_LOG = logging.getLogger(__name__)
_TOPICS = {
    "news": ("WOKKER_IOS_NEWS_SENDER", "WOKKER_NOTIFICATION_OUTBOX_NEWS"),
    "schedule": ("WOKKER_IOS_SCHEDULE_SENDER", "WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE",
                 "WOKKER_IOS_SCHEDULE_ENROLLMENT"),
}


def topics(env):
    pilot = env.get(IOS_PILOT, "").strip().lower()
    if AUDIENCE in env and not staff_audience(env):
        return ()
    if (env.get("WOKKER_NOTIFICATION_UNIFIED") != "1"
            or env.get("WOKKER_IOS_NEWS_ENROLLMENT") != "1"
            or (not staff_audience(env) and not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", pilot))):
        return ()
    return tuple(topic for topic, flags in _TOPICS.items() if all(env.get(k) == "1" for k in flags)
                 and (topic != "schedule" or (publication_start(env) is not None
                      and env.get("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE") != "1")))


async def run_ios_cycle(pool, topic, env, *, transport_factory=None):
    if topic not in topics(env):
        return None
    from utils.ios_news_transport import Outcome, build_vapid, new_pool, send_once
    pem = env.get("WOKKER_IOS_NEWS_PRIVATE_PEM")
    subject = env.get("WOKKER_IOS_NEWS_VAPID_SUBJECT")
    if not isinstance(pem, str):
        return None
    signer = build_vapid(pem.encode(), env.get("WOKKER_IOS_NEWS_PUBLIC_KEY"), subject)
    if signer is None:
        return None
    staff = staff_audience(env)
    if not provider_drain.can_claim(staff):
        return None
    pilot = None if staff else env[IOS_PILOT].strip().lower()
    try:
        permit=ios_gate.new_permit(staff)
    except provider_drain.AdmissionClosed:
        provider_drain.ledger.mark_unknown()
        return None
    try:
        async with pool.acquire(timeout=3) as conn, conn.transaction(isolation="read_committed"):
            if permit and not await permit.reserve(conn):
                provider_drain.ledger.mark_unknown()
                return None
            if staff:
                await conn.execute(STAFF_TRANSACTION, timeout=3)
                if topic == 'schedule' and v7_point_enabled(env):
                    await conn.execute(v7_point_transaction(env), timeout=3)
            if (topic == "schedule" and cancellations_enabled(env)
                    and env.get("WOKKER_IOS_SCHEDULE_CANCELLATION_SENDER") == "1"):
                await conn.execute("SET LOCAL wokker_work.allow_cancellation = 'on'", timeout=3)
            row = await conn.fetchrow("SELECT * FROM wokker_work.ios_take($1,$2,$3)",
                                      topic + ".published", pilot, publication_start(env), timeout=3)
            if row is None and permit:
                await permit.finish(conn,"terminal")
    except BaseException:
        if permit:
            provider_drain.ledger.mark_unknown()
        raise
    if row is None:
        return None
    # The attempt is durable before provider I/O. A lost receipt is never retried.
    state = "uncertain"
    if (topic in topics(env) and staff_audience(env) == staff
            and (staff or env.get(IOS_PILOT, "").strip().lower() == pilot)):
        def send():
            transport = (transport_factory or new_pool)()
            try:
                return send_once(transport, signer, subject, row["endpoint"], row["p256dh"],
                                 row["auth"], topic=topic, handle=row["handle"])
            finally:
                transport.clear()

        try:
            result = await provider_drain.provider_call(
                staff, lambda: asyncio.to_thread(send), timeout=10,
                terminal=lambda value: value in (Outcome.ACCEPTED, Outcome.EXPIRED,
                                                  Outcome.REJECTED, Outcome.INVALID, Outcome.RATE_LIMITED),
            )
            if result is Outcome.ACCEPTED:
                state = "accepted"
            elif result in (Outcome.EXPIRED, Outcome.REJECTED, Outcome.INVALID, Outcome.RATE_LIMITED):
                state = "rejected"
        except Exception:
            pass
    try:
        async with pool.acquire(timeout=3) as conn:
            if permit:
                async with conn.transaction(isolation="read_committed"):
                    result=await conn.fetchval("SELECT wokker_work.ios_finish($1,$2)", row["handle"], state, timeout=3)
                    terminal=state in ("accepted","rejected") and result==state
                    await permit.finish(conn,"terminal" if terminal else "unknown")
                    if not terminal:
                        provider_drain.ledger.mark_unknown()
                    return result
            return await conn.fetchval("SELECT wokker_work.ios_finish($1,$2)", row["handle"], state, timeout=3)
    except BaseException:
        provider_drain.uncertain_finish(staff)
        raise


_ADMIT = """
SELECT current_user='wokker_push_ios_sender' AND session_user=current_user AND current_database()=$1
 AND NOT has_database_privilege(current_database(),'CREATE')
 AND EXISTS (SELECT FROM pg_roles WHERE rolname=current_user AND rolcanlogin AND NOT
    (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls))
 AND NOT EXISTS (SELECT FROM pg_roles WHERE rolname<>current_user AND pg_has_role(oid,'MEMBER'))
 AND NOT EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname IN ('public','wokker_work','wokker_ios_news','wokker_ios_news_queue','wokker_push_policy')
      AND c.relkind IN ('r','p','v','m','f') AND (has_schema_privilege(n.oid,'CREATE')
        OR has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
        OR has_table_privilege(c.oid,'DELETE,TRUNCATE,TRIGGER')))
 AND (SELECT count(*)=2 AND bool_and(p.prosecdef AND p.proconfig=ARRAY['search_path=pg_catalog']
        AND has_function_privilege(p.oid,'EXECUTE')
        AND NOT EXISTS (SELECT FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
          WHERE a.privilege_type='EXECUTE' AND (a.is_grantable OR a.grantee NOT IN
              (p.proowner,(SELECT oid FROM pg_roles WHERE rolname=current_user)))))
      FROM pg_proc p WHERE p.oid IN (to_regprocedure('wokker_work.ios_take(text,text,date)'),
                                    to_regprocedure('wokker_work.ios_finish(uuid,text)')))
"""


async def _open_pool(dsn,database,env):
    import asyncpg
    ca_pem=env.get("WOKKER_IOS_NOTIFICATION_DB_CA_PEM")
    ca_b64=env.get("WOKKER_IOS_NOTIFICATION_DB_CA_B64")
    if direct.direct_mode(env):
        args=direct.pool_options(direct.direct_config(
            dsn,database,expected_role=_ROLE,env=env,ca_pem=ca_pem,ca_b64=ca_b64))
    else:
        args=dict(_target(dsn,database,expected_role=_ROLE),ssl=_verified_tls({
            "WOKKER_WORK_NOTIFICATION_DB_CA_PEM":ca_pem,"WOKKER_PUSH_DB_CA_B64":ca_b64}))
    return await asyncpg.create_pool(**args,min_size=1,max_size=1,
        timeout=3,command_timeout=3,statement_cache_size=0)


def ios_notification_startup(*, env=None, wait=asyncio.sleep):
    env = os.environ if env is None else env

    async def context(app):
        dsn = env.get("WOKKER_IOS_NOTIFICATION_DATABASE_URL")
        database = env.get("WOKKER_IOS_NOTIFICATION_DATABASE_NAME")
        if not topics(env) or not database or not dsn or _TASK in app:
            yield
            return

        async def loop():
            pool = None
            try:
                while topics(env):
                    await wait(15)
                    try:
                        if pool is None:
                            pool = await _open_pool(dsn,database,env)
                        async with pool.acquire(timeout=3) as conn:
                            if await conn.fetchval(_ADMIT, database, timeout=3) is not True:
                                continue
                        for topic in topics(env):
                            if staff_audience(env):
                                await drain_staff(lambda: run_ios_cycle(pool, topic, env),
                                                  lambda: staff_audience(env) and topic in topics(env))
                            else:
                                await run_ios_cycle(pool, topic, env)
                    except Exception:
                        _LOG.warning("Не завершён цикл уведомлений iPhone")
            finally:
                if pool is not None:
                    pool.terminate()

        task = asyncio.create_task(loop(), name="wokker-ios-work")
        app[_TASK] = task
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    return context
