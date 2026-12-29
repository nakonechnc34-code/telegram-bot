"""Штатная очередь общесетевых новостей через изолированную роль PostgreSQL."""
import asyncio
import os
import re

from utils.wokker_notification_db_audit import audit_notification_role
from utils.wokker_notification_contract import STAFF_TRANSACTION, valid_target
from utils.wokker_notification_delivery import ProviderOutcome
from utils import wokker_staff_provider_drain as provider_drain
from utils import wokker_news_provider_gate as news_gate


_ROLE = "wokker_push_news_sender"
_OWNER = "wokker_push_news_definer"
_POSITION_FLAG = "WOKKER_WORK_NOTIFICATION_NEWS_POSITION_POLICY"
_POSITION_LOCK = (681327401,74110392)


def position_policy_enabled(env=None):
    return (os.environ if env is None else env).get(_POSITION_FLAG) == "1"

_CONTRACT = """
SELECT count(*)=2 AND bool_and(p.prosecdef AND o.rolname=$1 AND NOT o.rolcanlogin
    AND NOT (o.rolsuper OR o.rolbypassrls OR o.rolcreaterole OR o.rolcreatedb OR o.rolreplication)
    AND NOT pg_catalog.pg_has_role(o.oid,'MEMBER')
    AND p.proconfig=ARRAY['search_path=pg_catalog']
    AND pg_catalog.has_function_privilege(p.oid,'EXECUTE')
    AND NOT EXISTS (SELECT FROM pg_catalog.aclexplode(
        COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
        WHERE a.grantee=0 AND a.privilege_type='EXECUTE'))
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
JOIN pg_catalog.pg_roles o ON o.oid=p.proowner
WHERE n.nspname='wokker_push_runtime'
  AND NOT pg_catalog.has_schema_privilege(n.oid,'CREATE')
  AND p.oid IN (pg_catalog.to_regprocedure('wokker_push_runtime.take_news()'),
                pg_catalog.to_regprocedure('wokker_push_runtime.finish_news(bigint,bigint,bigint,text)'))
  AND NOT EXISTS (
      SELECT FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace b ON b.oid=c.relnamespace
      WHERE b.nspname='public' AND c.relkind IN ('r','p','v','m','f')
        AND pg_catalog.has_any_column_privilege(c.oid,'SELECT')
  )
  AND NOT EXISTS (
      SELECT FROM pg_catalog.pg_class c WHERE c.relnamespace=n.oid AND c.relkind IN ('r','p','v','m','f')
        AND (pg_catalog.has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE')
            OR pg_catalog.has_table_privilege(c.oid,'DELETE,TRUNCATE,TRIGGER'))
  )
"""



_POSITION_CONTRACT = """
SELECT COALESCE((
    SELECT p.prosecdef AND o.rolname=$1 AND NOT o.rolcanlogin
      AND NOT (o.rolsuper OR o.rolbypassrls OR o.rolcreaterole OR o.rolcreatedb OR o.rolreplication)
      AND NOT pg_catalog.pg_has_role(o.oid,'MEMBER')
      AND p.proconfig=ARRAY['search_path=pg_catalog']
      AND pg_catalog.has_function_privilege(p.oid,'EXECUTE')
      AND NOT EXISTS (SELECT FROM pg_catalog.aclexplode(
          COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
          WHERE a.privilege_type='EXECUTE' AND a.grantee NOT IN (
              o.oid,(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user)))
    FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_roles o ON o.oid=p.proowner
    WHERE p.oid=pg_catalog.to_regprocedure('wokker_push_runtime.take_news_with_position_policy()')
),false) AND EXISTS (
    SELECT FROM pg_catalog.pg_namespace n WHERE n.nspname='wokker_push_policy'
      AND NOT pg_catalog.has_schema_privilege(n.oid,'USAGE,CREATE')
      AND NOT pg_catalog.has_schema_privilege($1,n.oid,'CREATE')
      AND (SELECT count(*)=3 FROM pg_catalog.pg_class c WHERE c.relnamespace=n.oid
          AND c.relkind='r' AND c.relrowsecurity
          AND c.relname IN ('position_denials','news_position_resume','news_rollout'))
      AND NOT EXISTS (
          SELECT FROM pg_catalog.pg_class c WHERE c.relnamespace=n.oid AND c.relkind IN ('r','p','v','m','f')
          AND (pg_catalog.has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
            OR pg_catalog.has_table_privilege(c.oid,'DELETE,TRUNCATE,TRIGGER')
            OR pg_catalog.has_any_column_privilege($1,c.oid,'INSERT,UPDATE,REFERENCES')
            OR pg_catalog.has_table_privilege($1,c.oid,'DELETE,TRUNCATE,TRIGGER'))
      )
)
"""

async def admit_news_runtime(pool, sources, database, *, position_policy=False):
    if sources != ("news",) or not database:
        return False
    async with pool.acquire(timeout=3) as conn:
        result = await audit_notification_role(conn, expected_role=_ROLE, expected_database=database)
        if not (all(result.values()) and await conn.fetchval(_CONTRACT, _OWNER, timeout=3) is True):
            return False
        return not position_policy or await conn.fetchval(_POSITION_CONTRACT, _OWNER, timeout=3) is True


async def run_news_cycle(pool, *, sender, enabled=False, position_policy=False, unified=False, pilot_uid=None, staff=False):
    """Отправлять только после COMMIT; не повторять неясный результат."""
    if (enabled is not True or not valid_target(unified, pilot_uid, staff)
            or (unified and position_policy is not True)):
        return None
    if not provider_drain.can_claim(staff):
        return None
    try:
        permit=news_gate.new_permit(staff)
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
            statement = ("SELECT * FROM wokker_push_runtime.take_news_with_position_policy()" if position_policy
                         else "SELECT * FROM wokker_push_runtime.take_news()")
            if unified:
                statement = "SELECT * FROM wokker_work.android_news($1)"
            args = (pilot_uid,) if unified else ()
            row = await conn.fetchrow(statement, *args, timeout=3)
            if unified and not staff and row is not None and row["user_id"] != pilot_uid:
                raise RuntimeError("Unexpected Android recipient")
            if row is None and permit:
                # No provider was called and no durable delivery was claimed.
                await permit.finish(conn,"terminal")
    except BaseException:
        if permit:
            provider_drain.ledger.mark_unknown()
        raise
    if row is None:
        return None
    fence = tuple(row[name] for name in ("outbox_id", "user_id", "generation"))
    token = row["provider_token"]
    del row
    state = "uncertain"
    try:
        if isinstance(token,str) and re.fullmatch(r"[A-Za-z0-9_:.-]{20,4096}",token):
            result = await provider_drain.provider_call(
                staff, lambda: sender(token), timeout=8,
                terminal=lambda value: value.outcome in (
                    ProviderOutcome.ACCEPTED, ProviderOutcome.REJECTED,
                    ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION),
            )
            if result.outcome is ProviderOutcome.ACCEPTED:
                state = "accepted"
            elif result.outcome in (ProviderOutcome.REJECTED, ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION):
                # Эта версия не повторяет ни одной уже начатой отправки.
                state = "rejected"
    except Exception:
        pass
    finally:
        del token
    try:
        async with pool.acquire(timeout=3) as conn:
            if permit:
                async with conn.transaction(isolation="read_committed"):
                    result=await conn.fetchval(
                        "SELECT wokker_push_runtime.finish_news($1,$2,$3,$4)", *fence, state, timeout=3,
                    )
                    # Preserve unknown if the durable delivery result did not
                    # confirm the exact provider classification.
                    terminal=state in ("accepted","rejected") and result==state
                    await permit.finish(conn,"terminal" if terminal else "unknown")
                    if not terminal:
                        provider_drain.ledger.mark_unknown()
                    return result
            return await conn.fetchval(
                "SELECT wokker_push_runtime.finish_news($1,$2,$3,$4)", *fence, state, timeout=3,
            )
    except BaseException:
        provider_drain.uncertain_finish(staff)
        raise
