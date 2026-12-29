"""Separate opt-in direct PostgreSQL legacy-pool compatibility.

This module never selects credentials from provider-specific settings. The
existing DATABASE_URL is checked against an independently pinned endpoint.
No migration, role creation, fallback, or external provider call occurs here.
"""
from dataclasses import dataclass
from hashlib import sha256
import hmac
import os
from pathlib import Path
import re
import ssl
import stat

import psycopg2
from psycopg2.extensions import connection, parse_dsn
from utils import legacy_pool_tls as supabase

MODE = "WOKKER_DIRECT_DATABASE_VERIFY_FULL"
PREFIX = "WOKKER_DIRECT_DATABASE_"
ROLE = "wokker_legacy_runtime"
ERROR = "verified direct pool unavailable"
_ALLOWED = frozenset(("host", "port", "dbname", "user", "password", "sslmode", "sslrootcert"))


def enabled():
    value = os.getenv(MODE)
    if value not in (None, "", "0", "1") or (
        value == "1" and (os.getenv(supabase.MODE) not in (None, "", "0")
                          or os.getenv("RUN_MIGRATIONS") != "false")
    ):
        raise RuntimeError(ERROR)
    return value == "1"


def _ca():
    path = Path(os.getenv(PREFIX + "CA_FILE", ""))
    expected = os.getenv(PREFIX + "CA_SHA256", "")
    if not path.is_absolute() or path.resolve() != path or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError()
    with path.open("rb") as file:
        a = os.fstat(file.fileno())
        if not stat.S_ISREG(a.st_mode) or a.st_mode & 0o022 or a.st_size > 65536:
            raise ValueError()
        body = file.read(65537)
    if not body or len(body) > 65536 or not hmac.compare_digest(sha256(body).hexdigest(), expected):
        raise ValueError()
    return str(path), body


@dataclass(frozen=True, repr=False)
class _Target:
    host: str
    port: int
    database: str
    user: str
    password: str
    ca_file: str
    ca_digest: str
    major: int

    def _checked_ca(self):
        path, body = _ca()
        if path != self.ca_file or not hmac.compare_digest(sha256(body).hexdigest(), self.ca_digest):
            raise ValueError()
        return body

    def sync_kwargs(self):
        self._checked_ca()
        return dict(host=self.host, port=self.port, dbname=self.database, user=self.user,
                    password=self.password, sslmode="verify-full", sslrootcert=self.ca_file,
                    ssl_min_protocol_version="TLSv1.2", gssencmode="disable", connect_timeout=3)

    def async_kwargs(self):
        body = self._checked_ca()
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.load_verify_locations(cadata=body.decode("ascii"))
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        if not tls.check_hostname or tls.verify_mode != ssl.CERT_REQUIRED:
            raise ValueError()
        return dict(host=self.host, port=self.port, database=self.database, user=self.user,
                    password=self.password, ssl=tls, timeout=3)


def _target(raw):
    try:
        # Exact DNS hostname, not a local socket, IP literal, multihost list,
        # provider pooler, or provider-specific fallback.
        if any(os.getenv(k) for k in supabase._OVERRIDES):
            raise ValueError()
        cfg = parse_dsn(raw)
        host = os.getenv(PREFIX + "HOST", "")
        port = os.getenv(PREFIX + "PORT", "")
        db = os.getenv(PREFIX + "DB", "")
        major = os.getenv(PREFIX + "MAJOR", "")
        if (set(cfg) - _ALLOWED or not re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?", host)
                or host.endswith((".supabase.com", ".supabase.co"))
                or not re.fullmatch(r"[1-9][0-9]{0,4}", port) or not 1 <= int(port) <= 65535
                or not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", db)
                or major not in ("16", "17")
                or cfg.get("host") != host or cfg.get("port") != port or cfg.get("dbname") != db
                or cfg.get("user") != ROLE or not cfg.get("password") or len(cfg["password"]) > 4096
                or cfg.get("sslmode") != "verify-full"):
            raise ValueError()
        path, body = _ca()
        if cfg.get("sslrootcert", path) != path:
            raise ValueError()
        return _Target(host, int(port), db, ROLE, cfg["password"], path, sha256(body).hexdigest(), int(major))
    except Exception:
        raise RuntimeError(ERROR) from None


# Verify the actual server-side connection, not just its client parameters.
# Membership is rejected even if the role is NOINHERIT: SET ROLE can still
# acquire privileges via a role grant. Never substitute a migration/DB owner.
_QUERY = """SELECT current_database()::text,current_user::text,session_user::text,
    current_setting('server_version_num')::integer / 10000,
    COALESCE((SELECT ssl AND version IN ('TLSv1.2','TLSv1.3')
              FROM pg_catalog.pg_stat_ssl WHERE pid=pg_backend_pid()),false),
    r.rolcanlogin AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls),
    NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid),
    d.datdba<>r.oid AND NOT has_database_privilege(r.oid,d.oid,'CREATE'),
    current_setting('transaction_read_only')='on',
    NOT pg_catalog.pg_is_in_recovery()
    FROM pg_catalog.pg_roles r JOIN pg_catalog.pg_database d ON d.datname=current_database()
    WHERE r.rolname=session_user"""


def _identity(target, row):
    return row is not None and tuple(row) == (
        target.database, target.user, target.user, target.major,
        True, True, True, True, True, True)


def _sync_verify(conn, target):
    if conn.info.ssl_in_use is not True:
        raise RuntimeError(ERROR)
    with conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cur.execute("SET LOCAL statement_timeout='2s'")
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute(_QUERY)
        if not _identity(target, cur.fetchone()):
            raise RuntimeError(ERROR)


def sync_pool(raw, constructor):
    try:
        if not enabled():
            raise ValueError()
        target = _target(raw)
        class VerifiedConnection(connection):
            def __init__(self, *args, **kwargs):
                try:
                    target._checked_ca()
                    super().__init__(*args, **kwargs)
                    target._checked_ca()
                    _sync_verify(self, target)
                except Exception:
                    try:
                        self.close()
                    except Exception:
                        pass
                    raise RuntimeError(ERROR) from None
        return constructor(2, 20, connection_factory=VerifiedConnection, **target.sync_kwargs())
    except Exception:
        raise RuntimeError(ERROR) from None


async def _async_verify(conn, target):
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        await conn.execute("SET LOCAL statement_timeout='2s'", timeout=3)
        await conn.execute("SET LOCAL lock_timeout='1s'", timeout=3)
        if not _identity(target, await conn.fetchrow(_QUERY, timeout=3)):
            raise RuntimeError(ERROR)


async def async_pool(raw, constructor):
    try:
        if not enabled():
            raise ValueError()
        target = _target(raw)
        async def verify(conn):
            try:
                # The SSLContext pins the actual CA bytes and verifies the DNS
                # name. The catalog query independently attests the backend.
                target._checked_ca()
                await _async_verify(conn, target)
            except Exception:
                raise RuntimeError(ERROR) from None
        return await constructor(**target.async_kwargs(), min_size=2, max_size=10,
                                 statement_cache_size=0, init=verify)
    except Exception:
        raise RuntimeError(ERROR) from None
