"""Opt-in verified TLS for the existing primary Supabase pool target.

No DSN or credential is returned/logged. No target, role or port substitution.
This module is inert until explicit startup mode or separately authorized
owner preflight; it does not change Supabase enforcement.
"""
from dataclasses import dataclass
import asyncio
import os
import re
import ssl
import psycopg2
from psycopg2.extensions import parse_dsn
import asyncpg
from utils import iiko_supabase_ca as ca

MODE="WOKKER_LEGACY_DATABASE_VERIFY_FULL"
PREFLIGHT="WOKKER_STOPLIST_LEGACY_TLS_STRICT_PREFLIGHT"
HOST_ENV="WOKKER_IIKO_SHARED_ADMISSION_POOLER_HOST"
PROJECT_ENV="WOKKER_IIKO_SHARED_ADMISSION_POOLER_PROJECT_REF"
DB_ENV="WOKKER_IIKO_SHARED_ADMISSION_DB"
_REASONS=frozenset(("configuration_unqualified","mode_active","sync_unavailable",
                    "async_unavailable","identity_unqualified","verified"))
_ALLOWED=frozenset(("host","port","dbname","user","password","sslmode","sslrootcert"))
# A libpq/asyncpg environment override not represented in the existing DSN is
# not silently carried across. Preflight must refuse rather than guess.
_OVERRIDES=frozenset(("PGHOST","PGHOSTADDR","PGPORT","PGDATABASE","PGUSER","PGPASSWORD",
    "PGPASSFILE","PGSERVICE","PGSERVICEFILE","PGOPTIONS","PGAPPNAME","PGSSLMODE",
    "PGSSLROOTCERT","PGSSLCERT","PGSSLKEY","PGSSLCRL","PGSSLCRLDIR","PGSSLSNI",
    "PGSSLPASSWORD","PGSSLNEGOTIATION","PGSSLMINPROTOCOLVERSION","PGSSLMAXPROTOCOLVERSION",
    "PGGSSENCMODE","PGGSSLIB","PGKRBSRVNAME","PGREQUIRESSL","PGCONNECT_TIMEOUT",
    "PGTARGETSESSIONATTRS","PGLOADBALANCEHOSTS","PGREQUIREAUTH"))

def enabled():
    return os.getenv(MODE)=="1"

@dataclass(frozen=True,repr=False)
class _Target:
    host: str
    port: int
    database: str
    user: str
    password: str
    ca_file: str
    expected_role: str

    def sync_kwargs(self):
        return dict(host=self.host,port=self.port,dbname=self.database,user=self.user,
                    password=self.password,sslmode="verify-full",sslrootcert=self.ca_file,
                    ssl_min_protocol_version="TLSv1.2",gssencmode="disable",connect_timeout=3)

    def async_kwargs(self):
        tls=ssl.create_default_context(cafile=self.ca_file)
        tls.minimum_version=ssl.TLSVersion.TLSv1_2
        if not tls.check_hostname or tls.verify_mode!=ssl.CERT_REQUIRED:
            raise RuntimeError("verified legacy pool unavailable")
        return dict(host=self.host,port=self.port,database=self.database,user=self.user,
                    password=self.password,ssl=tls,timeout=3)

def _target(raw):
    try:
        if any(os.getenv(k) for k in _OVERRIDES):raise ValueError()
        cfg=parse_dsn(raw)
        host=os.getenv(HOST_ENV,"")
        project=os.getenv(PROJECT_ENV,"")
        database=os.getenv(DB_ENV,"")
        if (set(cfg)-_ALLOWED or not re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com",host)
                or not re.fullmatch(r"[a-z0-9]{20}",project)
                or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}",database)
                or cfg.get("host")!=host or cfg.get("dbname")!=database
                or cfg.get("user")!="postgres."+project
                or cfg.get("port","5432") not in ("5432","6543")
                or not cfg.get("password") or len(cfg["password"])>4096
                or cfg.get("sslmode","prefer") not in ("prefer","require","verify-ca","verify-full")):
            raise ValueError()
        path=ca.validated_path()
        if cfg.get("sslrootcert",path)!=path:raise ValueError()
        return _Target(host,int(cfg.get("port","5432")),database,cfg["user"],cfg["password"],path,"postgres")
    except Exception:
        raise RuntimeError("verified legacy pool unavailable") from None

def sync_pool(raw,constructor):
    try:
        return constructor(2,20,**_target(raw).sync_kwargs())
    except Exception:
        raise RuntimeError("verified legacy pool unavailable") from None

async def async_pool(raw,constructor):
    try:
        return await constructor(**_target(raw).async_kwargs(),min_size=2,max_size=10,statement_cache_size=0)
    except Exception:
        raise RuntimeError("verified legacy pool unavailable") from None

_QUERY="""SELECT current_database()::text,current_user::text,session_user::text,
    (SELECT ssl FROM pg_catalog.pg_stat_ssl WHERE pid=pg_backend_pid()),
    current_setting('transaction_read_only')='on'"""

def _result(reason,*,qualified=False,sync=False,asynchronous=False,sync_backend="unverified",
            async_backend="unverified",identity=False):
    return {"reason":reason,"configuration_qualified":qualified,"sync_verified":sync,
        "async_verified":asynchronous,"sync_backend_tls":sync_backend,"async_backend_tls":async_backend,
        "principal_verified":identity,"provider_calls":0,"publication_allowed":False}

def _state(value):
    return "yes" if value is True else "no" if value is False else "unverified"

def _identity(target,row):
    return (row is not None and len(row)==5 and row[0]==target.database
            and row[1]==row[2]==target.expected_role and row[4] is True)

def _sync_read(target,actor_id,owner_sql):
    conn=psycopg2.connect(**target.sync_kwargs())
    try:
        if conn.info.ssl_in_use is not True:raise RuntimeError("verified legacy pool unavailable")
        with conn,conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cur.execute("SET LOCAL statement_timeout='2s'")
            cur.execute("SET LOCAL lock_timeout='1s'")
            cur.execute(owner_sql,(actor_id,))
            if cur.fetchone() is None:raise PermissionError()
            cur.execute(_QUERY)
            row=cur.fetchone()
            return (_identity(target,row),_state(row[3]) if row is not None else "unverified")
    finally:
        conn.close()

async def _async_read(target,actor_id,owner_sql):
    # Successful connection with a hostname-verifying SSLContext and no ssl
    # fallback attests client configuration/handshake, not a private driver field.
    conn=await asyncpg.connect(**target.async_kwargs(),statement_cache_size=0,command_timeout=3)
    try:
        async with conn.transaction(isolation="repeatable_read",readonly=True):
            await conn.execute("SET LOCAL statement_timeout='2s'",timeout=3)
            await conn.execute("SET LOCAL lock_timeout='1s'",timeout=3)
            if await conn.fetchval(owner_sql.replace("%s","$1"),actor_id,timeout=3) is None:
                raise PermissionError()
            row=await conn.fetchrow(_QUERY,timeout=3)
            return (_identity(target,row),_state(row[3]) if row is not None else "unverified")
    finally:
        await conn.close(timeout=2)

async def preflight(raw,actor_id,owner_sql):
    """One bounded proposed-mode check. Existing pools are untouched."""
    if enabled():return _result("mode_active")
    try:
        target=_target(raw)
    except Exception:
        return _result("configuration_unqualified")
    try:
        same,sync_backend=await asyncio.wait_for(asyncio.to_thread(_sync_read,target,actor_id,owner_sql),timeout=7)
    except PermissionError:
        raise
    except Exception:
        return _result("sync_unavailable",qualified=True)
    if not same:return _result("identity_unqualified",qualified=True,sync=True,sync_backend=sync_backend)
    try:
        same,async_backend=await asyncio.wait_for(_async_read(target,actor_id,owner_sql),timeout=7)
    except PermissionError:
        raise
    except Exception:
        return _result("async_unavailable",qualified=True,sync=True,sync_backend=sync_backend)
    return _result("verified" if same else "identity_unqualified",qualified=True,sync=True,
        asynchronous=True,sync_backend=sync_backend,async_backend=async_backend,identity=same)
