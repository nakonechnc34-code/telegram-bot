"""Dedicated quota DB capabilities, lazy and fail closed. No general DB fallback."""
import asyncio
from contextlib import contextmanager, asynccontextmanager
import os
import threading

import asyncpg
import psycopg2

# Separate roles are intentional; each can only operate its own quota.
# SQL uses exact effective privileges, not claimed role names or SET ROLE.
CHECK = """
WITH expected AS (SELECT $1::text AS db, $2::text AS role_name, $3::text AS kind),
identity AS (
 SELECT r.oid FROM pg_roles r, expected e
 WHERE r.rolname=current_user AND current_user=session_user
 AND current_user=e.role_name AND current_database()=e.db
 AND current_setting('server_version_num')::int BETWEEN 170000 AND 179999
 AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication)
 AND r.rolname NOT IN ('anon','authenticated','service_role','authenticator')
 AND has_schema_privilege(r.oid,'public','USAGE')
 AND NOT has_schema_privilege(r.oid,'public','CREATE')
 AND NOT EXISTS (SELECT 1 FROM pg_roles x WHERE x.oid<>r.oid AND
    (pg_has_role(r.oid,x.oid,'MEMBER') OR
      (NOT x.rolsuper AND pg_has_role(x.oid,r.oid,'MEMBER'))))
),
targets AS (
 SELECT c.oid,c.relowner,c.relrowsecurity,c.relforcerowsecurity,c.relname,
    c.relname=('wokker_'||e.kind||'_limit_config') AS cfg
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace CROSS JOIN expected e
 WHERE n.nspname='public' AND c.relkind='r'
 AND c.relname IN ('wokker_'||e.kind||'_limit_config','wokker_'||e.kind||'_attempts')
)
SELECT EXISTS (SELECT 1 FROM identity i WHERE
 (SELECT count(*) FROM targets)=2 AND NOT EXISTS (
   SELECT 1 FROM targets t WHERE t.relowner=i.oid OR NOT t.relrowsecurity OR NOT t.relforcerowsecurity
   OR EXISTS (SELECT 1 FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER','MAINTAIN']) p
     WHERE has_table_privilege(i.oid,t.oid,p) <>
       (p='SELECT' OR (NOT t.cfg AND p IN ('INSERT','UPDATE','DELETE'))))
   OR EXISTS (SELECT 1 FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER','MAINTAIN']) p
     WHERE has_table_privilege(i.oid,t.oid,p||' WITH GRANT OPTION'))
 )
 AND NOT EXISTS (
   SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='public' AND c.relname IN
    ('wokker_login_limit_config','wokker_login_attempts','wokker_post_limit_config','wokker_post_attempts')
   AND c.oid NOT IN (SELECT oid FROM targets)
   AND (c.relowner=i.oid OR has_table_privilege(i.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
     OR has_any_column_privilege(i.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))
 ))
"""

_sync_lock=threading.Condition()
_sync_idle=[]
_sync_active=0
_sync_settings=None
_async_lock=asyncio.Lock()
_async_pool=None
_async_settings=None
_closed=False


def _settings(kind):
    prefix="WOKKER_"+kind.upper()+"_QUOTA_"
    dsn,role,database=(os.getenv(prefix+s,"") for s in ("DSN","ROLE","DATABASE"))
    if not dsn or not role or not database or any(
        not 0<len(s.encode("utf-8"))<=63 or "\x00" in s for s in (role,database)
    ):
        raise ValueError("scoped quota configuration missing")
    return dsn,role,database


@contextmanager
def login_connection():
    global _sync_active,_sync_settings
    settings=_settings("login")
    with _sync_lock:
        if _closed:
            raise ValueError("quota pool closed")
        if _sync_settings is None:
            _sync_settings=settings
        if _sync_settings!=settings:
            raise ValueError("quota pool unavailable")
        if not _sync_lock.wait_for(lambda: _closed or _sync_active<4,timeout=.75) or _closed:
            raise ValueError("quota pool exhausted")
        _sync_active+=1
        conn=_sync_idle.pop() if _sync_idle else None
    try:
        if conn is None:
            conn=psycopg2.connect(settings[0],connect_timeout=2)
    except BaseException:
        with _sync_lock:
            _sync_active-=1
            _sync_lock.notify() 
        raise
    failed=False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout='1500ms'")
                cur.execute(CHECK.replace("$1","%s").replace("$2","%s").replace("$3","%s"),
                            (settings[2],settings[1],"login"))
                if cur.fetchone()!=(True,):
                    raise ValueError("quota capability mismatch")
            yield conn
    except BaseException:
        failed=True
        raise
    finally:
        with _sync_lock:
            _sync_active-=1
            _sync_lock.notify() 
            if _closed or conn.closed or failed:
                conn.close()
            else:
                _sync_idle.append(conn)


@asynccontextmanager
async def post_connection():
    global _async_pool,_async_settings
    settings=_settings("post")
    async with _async_lock:
        if _closed:
            raise ValueError("quota pool closed")
        if _async_pool is None:
            _async_pool=await asyncpg.create_pool(settings[0],min_size=1,max_size=4,
                                                  timeout=2,statement_cache_size=0)
            _async_settings=settings
        if _async_settings!=settings:
            raise ValueError("quota pool settings changed")
        pool=_async_pool
    async with pool.acquire(timeout=.75) as con:
        async with con.transaction():
            await con.execute("SET LOCAL statement_timeout='1500ms'")
            if await con.fetchval(CHECK,settings[2],settings[1],"post") is not True:
                raise ValueError("quota capability mismatch")
            yield con


async def cleanup(_app=None):
    """Stop acquiring new capabilities and close dedicated pools only."""
    global _closed,_async_pool
    with _sync_lock:
        _closed=True
        _sync_lock.notify_all()
        # A cancelled to_thread may still own a checked-out connection.
        # It closes itself on return; only idle connections are closed here.
        for conn in _sync_idle:
            conn.close()
        _sync_idle.clear()
    async with _async_lock:
        if _async_pool is not None:
            pool,_async_pool=_async_pool,None
            try:
                await asyncio.wait_for(pool.close(),timeout=3)
            except Exception:
                pool.terminate()
