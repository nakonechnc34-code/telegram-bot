"""Opt-in database-backed rolling POST quota; legacy mode stays process-local."""
import asyncio
import hashlib
import hmac
import os
import re
from datetime import timedelta


FLAG = "WOKKER_POST_SHARED_LIMIT"
KEY = "WOKKER_POST_LIMIT_HMAC_KEY"
MAX_LIMIT = 10000
WINDOW = timedelta(seconds=60)


def mode():
    value = os.getenv(FLAG, "0")
    return "legacy" if value in ("", "0") else "shared" if value == "1" else "invalid"


def _key():
    value = os.getenv(KEY, "")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", value):
        raise ValueError("invalid post quota key")
    return bytes.fromhex(value)


def _digest(key, value):
    return hmac.new(key, value, hashlib.sha256).hexdigest()


async def _reserve(ip, limit):
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError("invalid post quota limit")
    key = _key()
    from db import get_pool
    pool = get_pool()
    if pool is None:
        raise ValueError("missing post quota pool")
    async with pool.acquire(timeout=0.75) as con:
        async with con.transaction():
            await con.execute("SET LOCAL lock_timeout='1000ms'")
            await con.execute("SET LOCAL statement_timeout='1500ms'")
            # Bind both key and quota across processes; no permissive fallback.
            cfg = await con.fetchrow("""SELECT key_fingerprint, requests_per_minute
                FROM public.wokker_post_limit_config WHERE singleton=TRUE""")
            if (not cfg or cfg["requests_per_minute"] != limit or
                    not hmac.compare_digest(cfg["key_fingerprint"],
                                            _digest(key, b"wokker-post-key-v1"))):
                raise ValueError("post quota config mismatch")
            bucket = _digest(key, b"wokker-post-ip-v1\x00" + ip.encode("utf-8"))
            # Delete only old, unlocked buckets, with useful index and bounded work.
            await con.execute("""DELETE FROM public.wokker_post_attempts
                WHERE bucket IN (SELECT bucket FROM public.wokker_post_attempts
                    WHERE updated_at < clock_timestamp()-interval '2 minutes'
                    ORDER BY updated_at LIMIT 32 FOR UPDATE SKIP LOCKED)""")
            await con.execute("""INSERT INTO public.wokker_post_attempts(bucket)
                VALUES($1) ON CONFLICT DO NOTHING""", bucket)
            row = await con.fetchrow("""SELECT attempted_at,updated_at
                FROM public.wokker_post_attempts WHERE bucket=$1 FOR UPDATE""", bucket)
            now = max(await con.fetchval("SELECT clock_timestamp()"), row["updated_at"])
            recent = [t for t in row["attempted_at"] if t > now-WINDOW]
            if len(recent) >= limit:
                return False
            recent.append(now)
            await con.execute("""UPDATE public.wokker_post_attempts
                SET attempted_at=$2::timestamptz[],updated_at=$3 WHERE bucket=$1""",
                bucket, recent, now)
            return True


async def admit(ip, limit):
    """Return (admitted, unavailable). No raw IP or key is logged."""
    if mode() != "shared":
        return False, True
    try:
        # A committed reservation after client cancellation is conservative:
        # the handler is not called, and quota is never erroneously refunded.
        return await asyncio.wait_for(_reserve(ip, limit), timeout=3.0), False
    except Exception:
        return False, True
