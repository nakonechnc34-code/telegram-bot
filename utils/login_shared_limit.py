"""Shared, opt-in rolling login quota. Legacy mode remains unchanged."""
import hashlib
import hmac
import os
import re
from datetime import timedelta
from uuid import uuid4

from db import _run
from utils.quota_scoped_pool import login_connection as get_conn

FLAG = "WOKKER_LOGIN_SHARED_LIMIT"
KEY = "WOKKER_LOGIN_LIMIT_HMAC_KEY"


def mode():
    value = os.getenv(FLAG, "0")
    return "legacy" if value in ("", "0") else "shared" if value == "1" else "invalid"


def _key():
    value = os.getenv(KEY, "")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", value):
        raise ValueError("invalid login quota key")
    return bytes.fromhex(value)


def _digest(key, value):
    return hmac.new(key, value, hashlib.sha256).hexdigest()


def _prepare(cur):
    key = _key()
    cur.execute("SET LOCAL lock_timeout='1500ms'")
    cur.execute("SET LOCAL statement_timeout='2500ms'")
    cur.execute("SELECT key_fingerprint FROM public.wokker_login_limit_config WHERE singleton=TRUE")
    row = cur.fetchone()
    if not row or not hmac.compare_digest(row[0], _digest(key, b"wokker-login-key-v1")):
        raise ValueError("login quota configuration mismatch")
    return key


def reserve(ip):
    # IP is exactly the already validated get_client_ip result; no raw IP stored.
    # An unparseable peer is still the existing shared 'unknown' bucket.
    with get_conn() as db, db.cursor() as cur:
        key = _prepare(cur)
        bucket = _digest(key, b"wokker-login-ip-v1\x00" + ip.encode("utf-8"))
        # Bounded opportunistic cleanup; never remove a live 60-second bucket.
        cur.execute("""DELETE FROM public.wokker_login_attempts
            WHERE bucket IN (SELECT bucket FROM public.wokker_login_attempts
                WHERE updated_at < clock_timestamp()-interval '2 minutes'
                ORDER BY updated_at LIMIT 32 FOR UPDATE SKIP LOCKED)""")
        cur.execute("""INSERT INTO public.wokker_login_attempts(bucket)
            VALUES(%s) ON CONFLICT DO NOTHING""", (bucket,))
        cur.execute("""SELECT attempt_ids::text[],attempted_at,updated_at
            FROM public.wokker_login_attempts WHERE bucket=%s FOR UPDATE""", (bucket,))
        ids, times, updated = cur.fetchone()
        cur.execute("SELECT clock_timestamp()")
        now = max(cur.fetchone()[0], updated)
        recent = [(i,t) for i,t in zip(ids,times) if t > now-timedelta(seconds=60)]
        if len(recent) >= 5:
            return None
        ident = str(uuid4())
        recent.append((ident, now))
        cur.execute("""UPDATE public.wokker_login_attempts SET attempt_ids=%s::uuid[],
            attempted_at=%s::timestamptz[],updated_at=%s WHERE bucket=%s""",
            ([i for i,t in recent], [t for i,t in recent], now, bucket))
        return bucket, ident


def reset(reservation):
    bucket, ident = reservation
    with get_conn() as db, db.cursor() as cur:
        _prepare(cur)
        cur.execute("""SELECT attempt_ids::text[],attempted_at
            FROM public.wokker_login_attempts WHERE bucket=%s FOR UPDATE""", (bucket,))
        row = cur.fetchone()
        if not row or ident not in row[0]:
            return
        ids, times = row
        # A stale valid login must not clear more recent attempts reserved
        # while it was verifying its password/permissions.
        keep = ids.index(ident)+1
        cur.execute("""UPDATE public.wokker_login_attempts
            SET attempt_ids=%s::uuid[],attempted_at=%s::timestamptz[]
            WHERE bucket=%s""", (ids[keep:], times[keep:], bucket))


async def admit(ip, legacy_check):
    selected = mode()
    if selected == "legacy":
        return legacy_check(ip), None, False
    try:
        if selected != "shared":
            raise ValueError("invalid shared login mode")
        reservation = await _run(reserve, ip)
        return reservation is not None, reservation, False
    except Exception:
        return False, None, True


async def succeeded(reservation):
    if reservation is not None:
        try:
            await _run(reset, reservation)
        except Exception:
            # Valid session already issued: retain the stricter quota.
            pass
