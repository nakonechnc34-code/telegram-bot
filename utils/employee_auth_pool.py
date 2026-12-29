"""Dedicated employee campaign auth pools. OFF by default, no legacy fallback.

The scoped feature role owns only four password tables and has explicit
column grants on the existing users/session stores. Never modify DB_URL,
provision roles, grant privileges, migrate schema or start a campaign here.
"""
import asyncio
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import ssl
from urllib.parse import urlsplit, parse_qsl, unquote

import psycopg2
from psycopg2.pool import ThreadedConnectionPool
from psycopg2.extensions import connection, make_dsn

from utils import dedicated_direct_pg as direct, direct_database_tls as primary_direct

LOG = logging.getLogger(__name__)
ENABLE = "WOKKER_EMPLOYEE_AUTH_POOL_ENABLED"
DSN = "WOKKER_EMPLOYEE_AUTH_DATABASE_URL"
CAMPAIGN = "WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN"
DIRECT = "WOKKER_EMPLOYEE_AUTH_DIRECT_ENABLED"
DIRECT_HOST = "WOKKER_EMPLOYEE_AUTH_DIRECT_HOST"
DIRECT_DB = "WOKKER_EMPLOYEE_AUTH_DIRECT_DB"
DIRECT_ROLE = "WOKKER_EMPLOYEE_AUTH_DIRECT_ROLE"
DIRECT_CA = "WOKKER_EMPLOYEE_AUTH_DIRECT_CA_FILE"
DIRECT_PIN = "WOKKER_EMPLOYEE_AUTH_DIRECT_CA_SHA256"
_DIRECT_PINS = (DIRECT_HOST, DIRECT_DB, DIRECT_ROLE, DIRECT_CA, DIRECT_PIN)
MIXED = ("WOKKER_EMPLOYEE_FIRST_LOGIN", "WOKKER_EMPLOYEE_DELEGATED_RESETS")
ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / "ops/employee_password_campaign/dedicated_pool_audit.sql"
CA = ROOT / "certs/supabase-prod-ca-2021.crt"
CA_SHA256 = "700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7"
TRIGGER = ROOT / "database/022_control_session_revocation.sql"

USER_AUTH_COLUMNS = ("user_id", "login", "password_hash", "is_fired", "is_super_admin",
                     "is_admin", "position", "permissions", "restaurant_key")
# SELECT * is forbidden on users; Control uses exactly the projection above.
COLUMNS = {
    "users": {"select": set(USER_AUTH_COLUMNS), "insert": set(), "update": {"password_hash"}},
    "web_sessions": {"select": {"token", "user_id", "last_used_at"},
                     "insert": {"token", "user_id", "last_used_at"}, "update": set()},
    "sales_sessions": {"select": {"token_hash", "user_id"}, "insert": {"token_hash", "user_id"}, "update": set()},
    "timesheet_sessions": {"select": {"token_hash", "user_id"}, "insert": {"token_hash", "user_id"}, "update": set()},
    "control_sessions": {"select": {"token_hash", "user_id", "client_kind"},
                         "insert": {"token_hash", "user_id", "client_kind"}, "update": set()},
}
FEATURE = {
    "wokker_employee_first_login": {"user_id", "login", "temporary_hash", "expires_at"},
    "wokker_employee_password_campaign": {"singleton", "started_at"},
    "wokker_employee_password_campaign_members": {"user_id", "completed_at"},
    "wokker_employee_browser_challenge": {"user_id", "token_digest", "state_digest", "expires_at"},
}

_sync_pool = None
_async_pool = None
_identity = None
_audit_sql = None
_trigger_hash = None
_direct_transport = None


class Unavailable(RuntimeError):
    """Fixed public failure, no provider/driver details."""


def campaign_requested():
    return os.getenv(CAMPAIGN) == "1"


def _mode_valid():
    return os.getenv(ENABLE) == "1" and not any(os.getenv(k) == "1" for k in MIXED)


def _connection_parameters(raw):
    """Only direct TLS-verified parameters; no arbitrary DSN options."""
    try:
        p = urlsplit(raw)
        if p.scheme not in ("postgresql", "postgres") or not p.username or not p.password or not p.hostname:
            raise ValueError
        if p.fragment:
            raise ValueError
        # A Session pooler on 5432 is permitted; transaction port is excluded
        # because this contract expects connection identity and safe pooling.
        if p.port != 5432:
            raise ValueError
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", p.hostname):
            raise ValueError
        user, password, database = unquote(p.username), unquote(p.password), unquote(p.path[1:])
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", user) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", database):
            raise ValueError
        if not password or any(ord(ch)<32 for ch in password):
            raise ValueError
        if parse_qsl(p.query, keep_blank_values=True, strict_parsing=True) != [("sslmode", "verify-full")]:
            raise ValueError
        return {"host": p.hostname, "port": p.port, "user": user, "password": password, "database": database}
    except (ValueError, TypeError, AttributeError):
        raise Unavailable("invalid employee auth connection") from None


def _trusted_ca():
    if not CA.is_file() or hashlib.sha256(CA.read_bytes()).hexdigest() != CA_SHA256:
        raise Unavailable("employee auth CA unavailable")
    context = ssl.create_default_context(cafile=str(CA))
    if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
        raise Unavailable("employee auth TLS unavailable")
    return context


@dataclass(frozen=True, repr=False)
class _DirectTarget:
    host: str
    database: str
    role: str
    major: int
    ca_file: str
    ca_sha256: str
    dsn_digest: bytes


def _direct_mode():
    value = os.getenv(DIRECT)
    if value not in (None, "", "0", "1") or (
        value != "1" and (os.getenv(primary_direct.MODE) == "1"
                          or any(os.getenv(key) for key in _DIRECT_PINS))
    ):
        raise Unavailable("employee auth direct configuration blocked")
    return value == "1"


def _custom_target(raw, parameters):
    if not _direct_mode():
        return None
    try:
        # The auth lane may never independently switch to a different
        # database. Require the exact co-located primary direct target.
        if not primary_direct.enabled() or any(
            key.startswith("PG") and value for key, value in os.environ.items()
        ):
            raise ValueError()
        primary = primary_direct._target(os.getenv("DATABASE_URL", ""))
        host, database, role, ca_file, digest = (
            os.getenv(key, "") for key in _DIRECT_PINS
        )
        direct.validate_pins(host, database, digest, actual_host=parameters["host"],
                             actual_db=parameters["database"])
        if (not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", role)
                or parameters["user"] != role or role == primary.user
                or primary.host != host or primary.database != database
                or primary.port != parameters["port"] or primary.ca_digest != digest
                or not ca_file.startswith("/") or len(ca_file) > 512
                or not raw or any(ord(char) < 32 or ord(char) == 127 for char in raw)):
            raise ValueError()
        return _DirectTarget(host, database, role, primary.major, ca_file, digest,
                             hashlib.sha256(raw.encode("utf-8")).digest())
    except Exception:
        raise Unavailable("employee auth direct configuration blocked") from None


def _direct_unchanged(expected):
    try:
        if expected is None:
            return not _direct_mode()
        raw = os.getenv(DSN, "")
        return _custom_target(raw, _connection_parameters(raw)) == expected
    except Exception:
        return False


def _custom_tls(target):
    # Load only the pinned bytes, never the default public trust bundle.
    with direct.pinned_ca(target.ca_file, target.ca_sha256) as snapshot:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.load_verify_locations(cafile=snapshot)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    if not tls.check_hostname or tls.verify_mode != ssl.CERT_REQUIRED:
        raise Unavailable("employee auth TLS unavailable")
    return tls


_DIRECT_IDENTITY_SQL = """SELECT pg_catalog.current_database()::text,current_user::text,
    session_user::text,pg_catalog.current_setting('server_version_num')::integer / 10000,
    NOT pg_catalog.pg_is_in_recovery()"""


def _direct_identity(target, row):
    return row is not None and tuple(row) == (
        target.database, target.role, target.role, target.major, True
    )


def _sync_transport(conn, cur, target):
    if conn.info.ssl_in_use is not True:
        raise Unavailable("employee auth TLS unavailable")
    direct.require_backend_tls(cur)
    cur.execute(_DIRECT_IDENTITY_SQL)
    if not _direct_identity(target, cur.fetchone()):
        raise Unavailable("employee auth identity changed")


async def _async_transport(conn, target):
    if await conn.fetchval(direct.TLS_SQL, timeout=3) is not True:
        raise Unavailable("employee auth TLS unavailable")
    if not _direct_identity(target, await conn.fetchrow(_DIRECT_IDENTITY_SQL, timeout=3)):
        raise Unavailable("employee auth identity changed")


def _trigger_source_hash():
    source = TRIGGER.read_text(encoding="utf-8")
    match = re.search(r"AS \$control_revoke\$(.*?)\$control_revoke\$;", source, re.S)
    if not match:
        raise Unavailable("employee auth trigger contract unavailable")
    return hashlib.sha256(match[1].encode("utf-8")).hexdigest()


def validate_audit(raw, trigger_hash):
    """Reject extra privileges, missing tables/columns or security drift."""
    try:
        report = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(report, dict) or set(report) != {
            "identity", "direct_safe", "no_memberships", "schema_safe",
            "outside_relation_access", "outside_callable_privilege", "password_triggers", "relations",
        }:
            raise ValueError
        identity = report["identity"]
        if not isinstance(identity, list) or len(identity) != 2 or not all(type(v) is int and v > 0 for v in identity):
            raise ValueError
        if not all(report[k] is True for k in ("direct_safe", "no_memberships", "schema_safe")):
            raise ValueError
        if any(type(report[k]) is not int or report[k] != 0
               for k in ("outside_relation_access", "outside_callable_privilege")):
            raise ValueError
        if report["password_triggers"] != [{
            "name": "control_session_revoke_user_change",
            "function": "control_revoke_sessions_on_user_change",
            "enabled": "O", "definer": False, "type": 17,
            "predicate": False, "source_sha256": trigger_hash,
        }]:
            raise ValueError
        relations = report["relations"]
        if not isinstance(relations, list) or len(relations) != len(COLUMNS) + len(FEATURE):
            raise ValueError
        if {r["name"] for r in relations} != set(COLUMNS) | set(FEATURE):
            raise ValueError
        for r in relations:
            name = r["name"]
            if r["regular"] is not True or r["forced_rls"] is not False or r["rls_active"] is not False or r["policies"] != 0:
                raise ValueError
            columns = r["columns"]
            if not isinstance(columns, list) or len({c["name"] for c in columns}) != len(columns):
                raise ValueError
            if name in FEATURE:
                if r["owner"] is not True or r["rls"] is not True:
                    raise ValueError
                if any(r[k] != 0 for k in ("nonowner_acl", "nonowner_column_acl", "sequences")):
                    raise ValueError
                if not all(r[k] is True for k in ("table_select","table_insert","table_update","table_delete")):
                    raise ValueError
                if {c["name"] for c in columns} != FEATURE[name]:
                    raise ValueError
                continue
            if r["owner"] is not False or r["rls"] is not False or r["grant_option"] is not False:
                raise ValueError
            if any(r[k] is not False for k in ("table_select","table_insert","table_update","table_extra")):
                raise ValueError
            if r["table_delete"] is not (name != "users"):
                raise ValueError
            for key, expected in COLUMNS[name].items():
                if {c["name"] for c in columns if c[key] is True} != expected:
                    raise ValueError
                if any(type(c[key]) is not bool for c in columns):
                    raise ValueError
            if any(c["references"] is not False for c in columns):
                raise ValueError
        return tuple(identity)
    except (TypeError, KeyError, ValueError, AttributeError):
        raise Unavailable("employee auth privilege preflight blocked") from None


def _sync_audit(conn, statement, trigger_hash, target=None):
    with conn.cursor() as cur:
        cur.execute("SET LOCAL search_path TO public")
        cur.execute("SET LOCAL statement_timeout = '2s'")
        if target is not None:
            _sync_transport(conn, cur, target)
        cur.execute(statement)
        row = cur.fetchone()
        result = validate_audit(row[0] if row else None, trigger_hash)
        cur.execute("SET LOCAL statement_timeout TO DEFAULT")
        return result


async def _async_audit(conn, statement, trigger_hash, target=None):
    await conn.execute("SET LOCAL search_path TO public")
    await conn.execute("SET LOCAL statement_timeout = '2s'")
    if target is not None:
        await _async_transport(conn, target)
    raw = await conn.fetchval(statement, timeout=3)
    result = validate_audit(raw, trigger_hash)
    await conn.execute("SET LOCAL statement_timeout TO DEFAULT")
    return result


def _open_sync(parameters, statement, trigger_hash, target=None):
    pool = None
    try:
        kwargs = dict(parameters)
        kwargs["dbname"] = kwargs.pop("database")
        if target is None:
            pool = ThreadedConnectionPool(1, 4, **kwargs, connect_timeout=3,
                                          sslmode="verify-full", sslrootcert=str(CA))
        else:
            class VerifiedConnection(connection):
                def __init__(self, dsn, *args, **kwargs):
                    try:
                        if not _direct_unchanged(target):
                            raise Unavailable("employee auth direct configuration blocked")
                        # A snapshot per physical connection keeps pin checking
                        # valid even when the pool expands long after startup.
                        with direct.pinned_ca(target.ca_file, target.ca_sha256) as snapshot:
                            super().__init__(make_dsn(dsn, sslrootcert=snapshot,
                                                     ssl_min_protocol_version="TLSv1.2",
                                                     gssencmode="disable"), *args, **kwargs)
                        with self, self.cursor() as cur:
                            cur.execute("SET TRANSACTION READ ONLY")
                            _sync_transport(self, cur, target)
                    except Exception:
                        try:
                            self.close()
                        except Exception:
                            pass
                        raise Unavailable("employee auth startup blocked") from None
            pool = ThreadedConnectionPool(1, 4, **kwargs, connect_timeout=3,
                                          sslmode="verify-full",
                                          connection_factory=VerifiedConnection)
        conn = pool.getconn()
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute("SET TRANSACTION READ ONLY")
                identity = _sync_audit(conn, statement, trigger_hash, target)
        finally:
            pool.putconn(conn)
        return pool, identity
    except Exception:
        if pool is not None:
            pool.closeall()
        raise Unavailable("employee auth startup blocked") from None


async def start():
    """Initialize/verify both actual roles; no role/ACL writes, even on failure."""
    global _sync_pool, _async_pool, _identity, _audit_sql, _trigger_hash, _direct_transport
    if not _mode_valid():
        return False
    if _identity is not None:
        return _direct_unchanged(_direct_transport)
    pool = async_pool = None
    try:
        raw = os.getenv(DSN, "")
        parameters = _connection_parameters(raw)
        target = _custom_target(raw, parameters)
        tls = _trusted_ca() if target is None else _custom_tls(target)
        statement = SQL.read_text(encoding="utf-8")
        trigger_hash = _trigger_source_hash()
        if target is None:
            pool, sync_identity = await asyncio.to_thread(_open_sync, parameters, statement, trigger_hash)
        else:
            opening = asyncio.create_task(asyncio.to_thread(
                _open_sync, parameters, statement, trigger_hash, target))
            try:
                pool, sync_identity = await asyncio.shield(opening)
            except asyncio.CancelledError:
                # A cancelled caller must not orphan a still-opening sync pool.
                try:
                    pool, _ = await opening
                except Exception:
                    pass
                raise
        import asyncpg
        extra = {}
        if target is not None:
            async def verify(conn):
                if not _direct_unchanged(target):
                    raise Unavailable("employee auth direct configuration blocked")
                await _async_transport(conn, target)
            extra["init"] = verify
        async_pool = await asyncpg.create_pool(**parameters, ssl=tls, timeout=5,
                                              min_size=1, max_size=4, statement_cache_size=0,
                                              **extra)
        async with async_pool.acquire(timeout=3) as conn:
            async with conn.transaction(readonly=True):
                async_identity = await _async_audit(conn, statement, trigger_hash, target)
        if sync_identity != async_identity or not _direct_unchanged(target):
            raise Unavailable("employee auth identities differ")
        _sync_pool, _async_pool = pool, async_pool
        _identity, _audit_sql, _trigger_hash = sync_identity, statement, trigger_hash
        _direct_transport = target
        LOG.info("Employee auth dedicated pool: ready")
        return True
    except asyncio.CancelledError:
        if async_pool is not None:
            async_pool.terminate()
        if pool is not None:
            await asyncio.to_thread(pool.closeall)
        raise
    except Exception:
        if async_pool is not None:
            async_pool.terminate()
        if pool is not None:
            await asyncio.to_thread(pool.closeall)
        LOG.warning("Employee auth dedicated pool: blocked")
        return False


async def stop():
    global _sync_pool, _async_pool, _identity, _audit_sql, _trigger_hash, _direct_transport
    sync_pool, async_pool = _sync_pool, _async_pool
    _sync_pool = _async_pool = _identity = _audit_sql = _trigger_hash = _direct_transport = None
    if async_pool is not None:
        async_pool.terminate()
    if sync_pool is not None:
        await asyncio.to_thread(sync_pool.closeall)


async def context(_app):
    # No partially enabled campaign: first-login creation/delegated reset are
    # not moved by phase 1; reject mixed startup before listening for requests.
    if campaign_requested() and any(os.getenv(k) == "1" for k in MIXED):
        raise Unavailable("employee auth mixed modes blocked")
    if os.getenv(ENABLE) == "1":
        await start()
    try:
        yield
    finally:
        await stop()


def _ready():
    return (_mode_valid() and _identity is not None and _sync_pool is not None
            and _async_pool is not None and _audit_sql is not None and _trigger_hash is not None
            and _direct_unchanged(_direct_transport))


@contextmanager
def sync_connection(legacy_factory):
    """Run the entire locked transaction on the dedicated lease if campaign ON."""
    if not campaign_requested():
        with legacy_factory() as conn:
            yield conn
        return
    if not _ready():
        raise Unavailable("employee auth unavailable")
    pool = _sync_pool
    conn = None
    try:
        conn = pool.getconn()
        with conn:
            if _sync_audit(conn, _audit_sql, _trigger_hash, _direct_transport) != _identity:
                raise Unavailable("employee auth identity changed")
            yield conn
    except (psycopg2.Error, OSError):
        raise Unavailable("employee auth unavailable") from None
    finally:
        if conn is not None:
            pool.putconn(conn, close=bool(conn.closed))


@asynccontextmanager
async def async_connection(legacy_pool):
    if not campaign_requested():
        async with legacy_pool.acquire() as conn:
            yield conn
        return
    if not _ready():
        raise Unavailable("employee auth unavailable")
    import asyncpg
    try:
        async with _async_pool.acquire(timeout=3) as conn:
            async with conn.transaction():
                if await _async_audit(conn, _audit_sql, _trigger_hash, _direct_transport) != _identity:
                    raise Unavailable("employee auth identity changed")
                yield conn
    except (asyncpg.PostgresError, asyncio.TimeoutError, OSError):
        raise Unavailable("employee auth unavailable") from None
