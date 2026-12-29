"""Strict dedicated async-only Sales directory pool (no legacy fallback)."""
from dataclasses import dataclass
from hashlib import sha256
import hmac
import os
from pathlib import Path
import re
import ssl
import stat

import asyncpg
from psycopg2.extensions import parse_dsn
from utils import direct_database_tls as direct, legacy_pool_tls as supabase

PREFIX = "WOKKER_SALES_READ_SERVICE_"
MODE = PREFIX + "ENABLED"
ROLE = "wokker_sales_read_runtime"
ERROR = "Sales read service unavailable"
COLUMNS = {
    "users": {"user_id", "is_admin", "is_super_admin", "is_fired", "position", "permissions", "full_name"},
    "sales_sessions": {"token_hash", "user_id", "expires_at"},
    "restaurants": {"key", "name", "address", "territory_manager_id", "force_status", "sort"},
    "sales_records": {"restaurant_key", "sale_date", "total_amount"},
}


def enabled():
    mode = os.getenv(MODE)
    if mode not in (None, "", "0", "1"):
        raise RuntimeError(ERROR)
    if mode == "1" and (os.getenv("RUN_MIGRATIONS") != "false"
                        or os.getenv("DATABASE_URL")
                        or os.getenv(direct.MODE) not in (None, "", "0")
                        or os.getenv(supabase.MODE) not in (None, "", "0")):
        raise RuntimeError(ERROR)
    return mode == "1"


def ca_bytes():
    p = Path(os.getenv(PREFIX+"CA_FILE", ""))
    expected = os.getenv(PREFIX+"CA_SHA256", "")
    if not p.is_absolute() or p.resolve() != p or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError()
    with p.open("rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or info.st_size > 65536:
            raise ValueError()
        body = f.read(65537)
    if not body or len(body)>65536 or not hmac.compare_digest(sha256(body).hexdigest(), expected):
        raise ValueError()
    return str(p), body


@dataclass(frozen=True, repr=False)
class Target:
    host: str
    database: str
    password: str
    major: int
    ca_file: str
    ca_digest: str
    user: str = ROLE
    port: int = 5432

    def ca(self):
        path, body = ca_bytes()
        if path != self.ca_file or not hmac.compare_digest(sha256(body).hexdigest(), self.ca_digest):
            raise ValueError()
        return body

    def kwargs(self):
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.load_verify_locations(cadata=self.ca().decode("ascii"))
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        return dict(host=self.host, port=self.port, database=self.database, user=self.user,
                    password=self.password, ssl=tls, timeout=3, command_timeout=5,
                    server_settings={"search_path":"pg_catalog,public","default_transaction_read_only":"on"})


def target():
    try:
        if not enabled() or any(os.getenv(k) for k in supabase._OVERRIDES):
            raise ValueError()
        cfg = parse_dsn(os.getenv(PREFIX+"DATABASE_URL", ""))
        host, db, major = (os.getenv(PREFIX+k, "") for k in ("HOST", "DB", "MAJOR"))
        if (set(cfg) - direct._ALLOWED
            or not re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?", host)
            or host.endswith((".supabase.com", ".supabase.co"))
            or not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", db) or major not in ("16","17")
            or cfg.get("host") != host or cfg.get("dbname") != db or cfg.get("port") != "5432"
            or cfg.get("user") != ROLE or not cfg.get("password") or len(cfg["password"]) > 4096
            or cfg.get("sslmode") != "verify-full"):
            raise ValueError()
        path, body = ca_bytes()
        if cfg.get("sslrootcert", path) != path:
            raise ValueError()
        return Target(host, db, cfg["password"], int(major), path, sha256(body).hexdigest())
    except Exception:
        raise RuntimeError(ERROR) from None


async def attest(conn, cfg):
    """Call inside an explicitly read-only transaction before accessing user data."""
    try:
        cfg.ca()
        await conn.execute("SET LOCAL statement_timeout='2s'")
        await conn.execute("SET LOCAL lock_timeout='1s'")
        if not direct._identity(cfg, await conn.fetchrow(direct._QUERY)):
            raise ValueError()
        if not await conn.fetchval("""SELECT NOT has_database_privilege(current_database(),'TEMP')
            AND NOT EXISTS (
              SELECT FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
              AND (n.nspowner=(SELECT oid FROM pg_roles WHERE rolname=current_user) OR has_schema_privilege(n.oid,'CREATE')))
            AND NOT EXISTS (
              SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
              WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
              AND (p.proowner=(SELECT oid FROM pg_roles WHERE rolname=current_user) OR has_function_privilege(p.oid,'EXECUTE')))
            AND NOT EXISTS (
              SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
              WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
              AND (c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user)
                OR CASE WHEN c.relkind='S' THEN has_sequence_privilege(c.oid,'USAGE,SELECT,UPDATE')
                   WHEN c.relkind IN ('r','p','v','m','f') THEN has_table_privilege(c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                   ELSE false END))"""):
            raise ValueError()
        rows = await conn.fetch("""SELECT n.nspname,c.relname,a.attname,
             has_column_privilege(c.oid,a.attnum,'SELECT') AS read,
             has_column_privilege(c.oid,a.attnum,'INSERT,UPDATE,REFERENCES') AS write
             FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
             JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
             WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
             AND c.relkind IN ('r','p','v','m','f')
             AND has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES')""")
        expected={( "public", table, col) for table, cols in COLUMNS.items() for col in cols}
        actual={(r["nspname"],r["relname"],r["attname"]) for r in rows if r["read"]}
        if actual != expected or any(r["write"] for r in rows):
            raise ValueError()
    except Exception:
        raise RuntimeError(ERROR) from None


async def open_pool(cfg):
    try:
        async def verify(conn):
            async with conn.transaction(isolation="repeatable_read", readonly=True):
                await attest(conn,cfg)
        return await asyncpg.create_pool(**cfg.kwargs(), min_size=1,max_size=3,
                                         statement_cache_size=0, init=verify)
    except Exception:
        raise RuntimeError(ERROR) from None
