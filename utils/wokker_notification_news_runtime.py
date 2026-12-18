"""Штатная очередь общесетевых новостей через изолированную роль PostgreSQL."""
import asyncio
import re

from utils.wokker_notification_db_audit import audit_notification_role
from utils.wokker_notification_delivery import ProviderOutcome


_ROLE = "wokker_push_news_sender"
_OWNER = "wokker_push_news_definer"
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


async def admit_news_runtime(pool, sources, database):
    if sources != ("news",) or not database:
        return False
    async with pool.acquire(timeout=3) as conn:
        result = await audit_notification_role(conn, expected_role=_ROLE, expected_database=database)
        return all(result.values()) and await conn.fetchval(_CONTRACT, _OWNER, timeout=3) is True


async def run_news_cycle(pool, *, sender, enabled=False):
    """Отправлять только после COMMIT; не повторять неясный результат."""
    if enabled is not True:
        return None
    async with pool.acquire(timeout=3) as conn, conn.transaction(isolation="read_committed"):
        row = await conn.fetchrow("SELECT * FROM wokker_push_runtime.take_news()", timeout=3)
    if row is None:
        return None
    fence = tuple(row[name] for name in ("outbox_id", "user_id", "generation"))
    token = row["provider_token"]
    del row
    state = "uncertain"
    try:
        if isinstance(token,str) and re.fullmatch(r"[A-Za-z0-9_:.-]{20,4096}",token):
            result = await asyncio.wait_for(sender(token), timeout=8)
            if result.outcome is ProviderOutcome.ACCEPTED:
                state = "accepted"
            elif result.outcome in (ProviderOutcome.REJECTED, ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION):
                # Эта версия не повторяет ни одной уже начатой отправки.
                state = "rejected"
    except Exception:
        pass
    finally:
        del token
    async with pool.acquire(timeout=3) as conn:
        return await conn.fetchval(
            "SELECT wokker_push_runtime.finish_news($1,$2,$3,$4)", *fence, state, timeout=3,
        )
