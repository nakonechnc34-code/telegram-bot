"""Unwired, opt-in OPEN-only notification connection. No claim/consent/HTTP routes."""
import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
import os
from pathlib import Path
import re
from uuid import UUID

from utils.wokker_notification_db_preflight import _verified_tls
from utils.wokker_notification_schedule_startup import _target

ROLE = "wokker_push_open_reader"
ENABLE = "WOKKER_PUSH_OPEN_RUNTIME_ENABLED"
VALIDATE = "WOKKER_PUSH_OPEN_VALIDATE_ONLY"
DSN = "WOKKER_PUSH_OPEN_DATABASE_URL"
DATABASE = "WOKKER_PUSH_OPEN_DATABASE_NAME"
_SQL_FILE = Path(__file__).resolve().parents[1] / "docs/sql/wokker-notification-unified.sql"
_SIGNATURES = {"windows": "", "android_open": "bigint, bigint, text",
               "ios_open": "uuid, text, text", "v7_android_open": "bigint, bigint, text",
               "v7_ios_open": "uuid, text"}
# android_open has an exact predecessor and replacement; all others one body.
_EXPECTED_DEFINITIONS = {**{k:1 for k in _SIGNATURES},"android_open":2}

_ROLE_SQL = """
WITH me AS (SELECT * FROM pg_catalog.pg_roles WHERE rolname=current_user),
 ns AS (
   SELECT oid,nspname FROM pg_catalog.pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema')
      AND nspname NOT LIKE 'pg_toast%' AND nspname NOT LIKE 'pg_temp_%'
 ), allowed(name,args) AS (VALUES ('windows',''),('android_open','bigint, bigint, text'),
    ('ios_open','uuid, text, text'),('v7_android_open','bigint, bigint, text'),('v7_ios_open','uuid, text')),
 entries AS (
   SELECT p.oid FROM pg_catalog.pg_proc p JOIN ns n ON n.oid=p.pronamespace
   JOIN allowed a ON a.name=p.proname AND a.args=pg_catalog.oidvectortypes(p.proargtypes)
   WHERE n.nspname='wokker_work' AND p.prokind='f'
 )
SELECT current_user=$1 AND session_user=$1 AND current_database()=$2 AS identity,
 (SELECT rolcanlogin AND NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
   FROM me) AS role_safe,
 NOT EXISTS(SELECT FROM me JOIN pg_catalog.pg_roles g ON g.oid<>me.oid
   WHERE pg_catalog.pg_has_role(me.oid,g.oid,'MEMBER') OR pg_catalog.pg_has_role(me.oid,g.oid,'SET')) AS no_membership,
 NOT pg_catalog.has_database_privilege(current_database(),'CREATE')
   AND NOT EXISTS(SELECT FROM ns WHERE pg_catalog.has_schema_privilege(oid,'CREATE')) AS no_create,
 EXISTS(SELECT FROM ns WHERE nspname='wokker_work' AND pg_catalog.has_schema_privilege(oid,'USAGE')) AS work_usage,
 NOT EXISTS(
   SELECT FROM pg_catalog.pg_class c JOIN ns n ON n.oid=c.relnamespace
   WHERE CASE WHEN c.relkind='S' THEN pg_catalog.has_sequence_privilege(c.oid,'SELECT,UPDATE,USAGE')
     WHEN c.relkind IN ('r','p','v','m','f') THEN
       pg_catalog.has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
       OR pg_catalog.has_table_privilege(c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
       OR CASE WHEN current_setting('server_version_num')::int>=170000
            THEN pg_catalog.has_table_privilege(c.oid,'MAINTAIN') ELSE false END
     ELSE false END
 ) AS no_direct_data,
 NOT EXISTS(
   SELECT FROM pg_catalog.pg_proc p JOIN ns n ON n.oid=p.pronamespace
   WHERE (n.nspname LIKE 'wokker_%' OR p.prosecdef)
      AND p.oid NOT IN(SELECT oid FROM entries)
      AND pg_catalog.has_schema_privilege(n.oid,'USAGE')
      AND pg_catalog.has_function_privilege(p.oid,'EXECUTE')
 ) AS no_extra_execute
"""
_FN_SQL = """
WITH allowed(name,args) AS (VALUES ('windows',''),('android_open','bigint, bigint, text'),
 ('ios_open','uuid, text, text'),('v7_android_open','bigint, bigint, text'),('v7_ios_open','uuid, text'))
SELECT p.proname AS name,pg_catalog.oidvectortypes(p.proargtypes) AS args,
 encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') AS source_digest,
 p.prosecdef AND p.proconfig=ARRAY['search_path=pg_catalog'] AS fixed_definer,
 n.nspowner=p.proowner AND NOT (o.rolcanlogin OR o.rolsuper OR o.rolbypassrls OR
    o.rolcreaterole OR o.rolcreatedb OR o.rolreplication)
    AND NOT EXISTS(SELECT FROM pg_catalog.pg_roles g WHERE g.oid<>o.oid
        AND pg_catalog.pg_has_role(o.oid,g.oid,'MEMBER')) AS owner_safe,
 pg_catalog.has_function_privilege(p.oid,'EXECUTE') AS executable,
 EXISTS(SELECT FROM pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
    WHERE a.privilege_type='EXECUTE' AND a.grantee=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user)
      AND NOT a.is_grantable) AS direct_grant,
 NOT EXISTS(SELECT FROM pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
    WHERE a.privilege_type='EXECUTE' AND (a.grantee=0 OR (a.grantee<>p.proowner AND
      (a.is_grantable OR a.grantee NOT IN(SELECT oid FROM pg_catalog.pg_roles
          WHERE rolname IN(current_user,'wokker_work_portal')))))) AS bounded_acl
FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
 JOIN pg_catalog.pg_roles o ON o.oid=p.proowner
 JOIN allowed a ON a.name=p.proname AND a.args=pg_catalog.oidvectortypes(p.proargtypes)
WHERE n.nspname='wokker_work' AND p.prokind='f'
"""
_ROLE_FIELDS=("identity","role_safe","no_membership","no_create","work_usage","no_direct_data","no_extra_execute")
_FN_FIELDS=("fixed_definer","owner_safe","executable","direct_grant","bounded_acl")


class OpenUnavailable(RuntimeError):
    """Fixed public error; no DSN, role credentials, input or DB error details."""


def _source_digests():
    sql=_SQL_FILE.read_text(encoding="utf-8")
    result={}
    for name in _SIGNATURES:
        matches=re.findall(r"^CREATE(?: OR REPLACE)? FUNCTION wokker_work\."+name+
                           r"\([^)]*\)[\s\S]*? AS \$\$([\s\S]*?)\$\$;",sql,re.MULTILINE)
        if len(matches)!=_EXPECTED_DEFINITIONS[name]:
            raise OpenUnavailable("OPEN catalog contract unavailable")
        result[name]=sha256(matches[-1].encode("utf-8")).hexdigest()
    return result


def _config(env):
    raw=env.get(DSN)
    if not raw or any(raw==env.get(k) for k in (
            "DATABASE_URL","WOKKER_WORK_NOTIFICATION_DATABASE_URL",
            "WOKKER_SCHEDULE_NOTIFICATION_DATABASE_URL","WOKKER_IOS_NOTIFICATION_DATABASE_URL")):
        raise ValueError("OPEN pool unavailable")
    params=_target(raw,env.get(DATABASE),expected_role=ROLE)
    tls=_verified_tls({"WOKKER_WORK_NOTIFICATION_DB_CA_PEM":env.get("WOKKER_PUSH_OPEN_DB_CA_PEM"),
                       "WOKKER_PUSH_DB_CA_B64":env.get("WOKKER_PUSH_OPEN_DB_CA_B64")})
    return params,tls


async def inspect_catalogue(conn,database):
    """Only call within a read-only transaction. Fixed booleans, no identity strings."""
    if await conn.fetchval("SHOW transaction_read_only",timeout=3)!="on":
        return {"status":"blocked_transaction","functions_verified":0}
    await conn.execute("SET LOCAL statement_timeout = '2s'",timeout=3)
    await conn.execute("SET LOCAL lock_timeout = '1s'",timeout=3)
    await conn.execute("SET LOCAL search_path = pg_catalog",timeout=3)
    role=await conn.fetchrow(_ROLE_SQL,ROLE,database,timeout=3)
    role_checks={k:bool(role is not None and role[k] is True) for k in _ROLE_FIELDS}
    if not all(role_checks.values()):
        return {"status":"blocked_role_or_privileges","role":role_checks,"functions_verified":0}
    expected=_source_digests()
    rows=await conn.fetch(_FN_SQL,timeout=3)
    verified={row["name"] for row in rows
              if row["name"] in expected and row["args"]==_SIGNATURES[row["name"]]
              and row["source_digest"]==expected[row["name"]]
              and all(row[k] is True for k in _FN_FIELDS)}
    good=len(rows)==len(_SIGNATURES) and verified==set(_SIGNATURES)
    return {"status":"open_catalogue_verified" if good else "blocked_function_contract",
            "role":role_checks,"functions_verified":len(verified)}


async def preflight(*,env=None,connect=None):
    """One explicit, read-only isolated connection; never starts a sender or pool."""
    env=os.environ if env is None else env
    if env.get(VALIDATE)!="1":
        return {"status":"off"}
    if env.get(ENABLE)=="1":
        return {"status":"blocked_configuration"}
    try:
        params,tls=_config(env)
    except Exception:
        return {"status":"blocked_configuration"}
    conn=None
    try:
        if connect is None:
            import asyncpg
            connect=asyncpg.connect
        conn=await asyncio.wait_for(connect(**params,ssl=tls,timeout=4,command_timeout=3,
                                            statement_cache_size=0),timeout=5)
        async def run():
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                return await inspect_catalogue(conn,params["database"])
        return await asyncio.wait_for(run(),timeout=8)
    except Exception:
        return {"status":"unavailable"}
    finally:
        if conn is not None:
            try:await conn.close(timeout=2)
            except asyncio.CancelledError:
                conn.terminate()
                raise
            except Exception:
                conn.terminate()


def _positive_id(value):
    if type(value) is not int or not 1<=value<=9223372036854775807:
        raise OpenUnavailable("invalid OPEN argument")
    return value


def _session(value):
    if not isinstance(value,str) or not 1<=len(value)<=512 or any(not 33<=ord(c)<=126 for c in value):
        raise OpenUnavailable("invalid OPEN argument")
    return value


def _reference(value):
    try:
        if isinstance(value,UUID):
            return value
        parsed=UUID(value)
        if str(parsed)==value:
            return parsed
    except (ValueError,TypeError,AttributeError):
        pass
    raise OpenUnavailable("invalid OPEN argument")


class _OpenCapability:
    """Trusted internal caller only; never use to split enrollment or projection transactions."""
    def __init__(self,pool,database,env):
        self._pool=pool
        self._database=database
        self._env=env

    def _enabled(self):
        return self._env.get(ENABLE)=="1" and self._env.get(VALIDATE)!="1"

    async def _read(self,operation,*args):
        # No arbitrary caller-provided SQL. This also rechecks actual pool role
        # and grants for the same read-only connection used for the function.
        sql={
            "windows":"SELECT kind,channel FROM wokker_work.windows()",
            "android_open":"SELECT wokker_work.android_open($1,$2,$3) AS allowed",
            "ios_open":"SELECT kind,work_date,revision,uid FROM wokker_work.ios_open($1,$2,$3)",
            "v7_android_open":"SELECT restaurant_key,work_date,revision,cancelled_from FROM wokker_work.v7_android_open($1,$2,$3)",
            "v7_ios_open":"SELECT restaurant_key,work_date,revision,cancelled_from,uid FROM wokker_work.v7_ios_open($1,$2)",
        }.get(operation)
        if sql is None or not self._enabled():
            raise OpenUnavailable("invalid or disabled OPEN operation")
        async def run():
            async with self._pool.acquire(timeout=3) as conn, conn.transaction(isolation="repeatable_read",readonly=True):
                result=await inspect_catalogue(conn,self._database)
                if result["status"]!="open_catalogue_verified" or not self._enabled():
                    raise OpenUnavailable("OPEN catalogue rejected")
                return tuple(dict(row) for row in await conn.fetch(sql,*args,timeout=3))
        try:return await asyncio.wait_for(run(),timeout=10)
        except Exception:raise OpenUnavailable("OPEN operation unavailable") from None

    async def windows(self):
        return await self._read("windows")

    async def android_open(self,event_id,employee,session_key):
        rows=await self._read("android_open",_positive_id(event_id),_positive_id(employee),_session(session_key))
        if len(rows)!=1 or type(rows[0]["allowed"]) is not bool:
            raise OpenUnavailable("OPEN result unavailable")
        return rows[0]["allowed"]

    async def ios_open(self,ref,session_key,pilot=None):
        if pilot is not None and (not isinstance(pilot,str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}",pilot)):
            raise OpenUnavailable("invalid OPEN argument")
        return self._one(await self._read("ios_open",_reference(ref),_session(session_key),pilot))

    async def v7_android_open(self,event_id,employee,session_key):
        return self._one(await self._read("v7_android_open",_positive_id(event_id),_positive_id(employee),_session(session_key)))

    async def v7_ios_open(self,ref,session_key):
        return self._one(await self._read("v7_ios_open",_reference(ref),_session(session_key)))

    @staticmethod
    def _one(rows):
        if len(rows)>1:
            raise OpenUnavailable("OPEN result unavailable")
        return rows[0] if rows else None


@asynccontextmanager
async def open_runtime(*,env=None,create_pool=None):
    """Default OFF; separate verified-TLS pool, no global DB_URL fallback."""
    env=os.environ if env is None else env
    if env.get(ENABLE)!="1":
        yield None
        return
    if env.get(VALIDATE)=="1":
        raise OpenUnavailable("OPEN configuration unavailable")
    pool=None
    try:
        params,tls=_config(env)
        if create_pool is None:
            import asyncpg
            create_pool=asyncpg.create_pool
        pool=await asyncio.wait_for(create_pool(**params,ssl=tls,min_size=1,max_size=1,
                        timeout=4,command_timeout=3,statement_cache_size=0),timeout=5)
        async def admit():
            async with pool.acquire(timeout=3) as conn, conn.transaction(isolation="repeatable_read",readonly=True):
                return await inspect_catalogue(conn,params["database"])
        if (await asyncio.wait_for(admit(),timeout=8))["status"]!="open_catalogue_verified":
            raise OpenUnavailable("OPEN configuration unavailable")
    except asyncio.CancelledError:
        if pool is not None:
            pool.terminate()
        raise
    except Exception:
        if pool is not None:
            pool.terminate()
        raise OpenUnavailable("OPEN configuration unavailable") from None
    try:
        yield _OpenCapability(pool,params["database"],env)
    finally:
        try:await asyncio.wait_for(pool.close(),timeout=3)
        except asyncio.CancelledError:
            pool.terminate()
            raise
        except Exception:
            pool.terminate()
