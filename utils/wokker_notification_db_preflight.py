"""One-shot Amvera → Supabase news-role audit, default off and never dispatches."""
import asyncio
import base64
import logging
import os
import re
import ssl
from urllib.parse import unquote, urlsplit

from asyncpg import PostgresError

from utils.wokker_notification_aiohttp_lifecycle_draft import _GATES, _SOURCES
from utils.wokker_notification_db_audit import audit_notification_role
from utils import wokker_notification_direct_tls as direct
from utils.wokker_notification_news_runtime import (
    _CONTRACT, _OWNER, _POSITION_CONTRACT, _ROLE, position_policy_enabled,
)

_FLAG = "WOKKER_WORK_NOTIFICATION_DB_VALIDATE_ONLY_ON_STARTUP"
_DSN = "WOKKER_WORK_NOTIFICATION_DATABASE_URL"
_DATABASE = "WOKKER_WORK_NOTIFICATION_DATABASE_NAME"
_CA = "WOKKER_WORK_NOTIFICATION_DB_CA_PEM"
_CA_B64 = "WOKKER_PUSH_DB_CA_B64"
_FLAG_SHORT = "WOKKER_PUSH_DB_CHECK"
_LOG = logging.getLogger(__name__)


def _target(dsn, database):
    if (not dsn or len(dsn) > 2048 or any(ord(c) < 33 or ord(c) == 127 for c in dsn)
            or not database or not re.fullmatch(r"[a-zA-Z0-9_]{1,63}", database)):
        raise ValueError("Invalid notification database configuration")
    p = urlsplit(dsn)
    role = unquote(p.username or "")
    password = unquote(p.password or "")
    host = p.hostname or ""
    if (p.scheme not in ("postgresql", "postgres") or p.port != 5432
            or not re.fullmatch(r"aws-[0-9]+-[a-z0-9-]+\.pooler\.supabase\.com", host)
            or not re.fullmatch(re.escape(_ROLE) + r"\.[a-z0-9]{20}", role)
            or not password or "\x00" in password or p.path != "/" + database
            or p.query not in ("", "sslmode=verify-full") or p.fragment):
        raise ValueError("Invalid notification database configuration")
    return dict(host=host, port=5432, user=role, password=password, database=database)


def _verified_tls(env):
    ca = env.get(_CA)
    encoded = env.get(_CA_B64)
    if ca and encoded:
        raise ValueError("Specify only one notification CA source")
    if encoded:
        if len(encoded) > 43692:
            raise ValueError("Invalid CA configuration")
        ca = base64.b64decode(encoded, validate=True).decode("ascii")
    if ca and len(ca) > 32768:
        raise ValueError("Invalid CA configuration")
    return ssl.create_default_context(cadata=ca or None)


def _failure_category(error, *, connected):
    """Fixed labels only: exception text may contain credentials or DB details."""
    if isinstance(error, PostgresError):
        state = error.sqlstate
        if not connected and state in ("28000", "28P01"):
            return "database login rejected"
        if connected and state == "42501":
            return "database audit permission denied"
        if connected and state in ("42P01", "42703", "42883"):
            return "database audit schema incompatible"
        return "database audit query failed" if connected else "database rejected connection"
    if isinstance(error, TimeoutError):
        return "database audit timed out" if connected else "database connection timed out"
    if not connected:
        if isinstance(error, ssl.SSLCertVerificationError):
            return "database TLS certificate verification failed"
        if isinstance(error, ssl.SSLError):
            return "database TLS handshake failed"
        if isinstance(error, OSError):
            return "database network connection failed"
    return "database audit failed" if connected else "database connection failed"


async def _connect(**params):
    import asyncpg

    return await asyncpg.connect(**params, timeout=4, command_timeout=3,
                                 statement_cache_size=0)


def news_db_preflight_context(*, env=None, connect=_connect):
    env = os.environ if env is None else env

    def enabled():
        inactive = (*_GATES, *_SOURCES.values(), "WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS",
                    "WOKKER_WORK_PUSH_STAFF_DELIVERY")
        validate = env.get(_FLAG, env.get(_FLAG_SHORT)) == "1"
        return validate and not any(env.get(k) == "1" for k in inactive)

    async def check():
        if not enabled():
            return
        try:
            database = env.get(_DATABASE)
            direct_on=direct.direct_mode(env)
            if direct_on:
                params=direct.direct_config(env.get(_DSN),database,expected_role=_ROLE,
                    env=env,ca_pem=env.get(_CA),ca_b64=env.get(_CA_B64))
            else:
                params=dict(_target(env.get(_DSN),database),ssl=_verified_tls(env))
        except Exception:
            _LOG.warning("WOKKER news DB preflight: invalid configuration")
            return
        connection = None
        try:
            connection = await asyncio.wait_for(connect(**params), timeout=5)
            if not enabled():
                return
            if direct_on:
                await direct.attest(connection,_ROLE,database)
            async def audit():
                async with connection.transaction(readonly=True, isolation="read_committed"):
                    grants = await audit_notification_role(
                        connection, expected_role=_ROLE, expected_database=database)
                    base_ok = all(grants.values()) and (
                        await connection.fetchval(_CONTRACT, _OWNER, timeout=3) is True)
                    if base_ok and position_policy_enabled(env):
                        return await connection.fetchval(_POSITION_CONTRACT, _OWNER, timeout=3) is True
                    return base_ok
            accepted = await asyncio.wait_for(audit(), timeout=7)
            if accepted:
                if position_policy_enabled(env):
                    _LOG.info("WOKKER news DB preflight: role and position policy verified; nothing sent")
                else:
                    _LOG.info("WOKKER news DB preflight: role verified; nothing sent")
            else:
                _LOG.warning("WOKKER news DB preflight: role or schema rejected")
        except Exception as error:
            _LOG.warning("WOKKER news DB preflight: %s",
                         _failure_category(error, connected=connection is not None))
        finally:
            if connection is not None:
                try:
                    await connection.close(timeout=2)
                except asyncio.CancelledError:
                    connection.terminate()
                    raise
                except Exception:
                    connection.terminate()

    async def context(_app):
        if not enabled():
            yield
            return
        task = asyncio.create_task(check(), name="wokker-news-db-validate-only")
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return context
