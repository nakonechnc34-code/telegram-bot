"""Shared login throttling and maintenance."""
import asyncio
import hashlib
import logging

from db import get_conn, _run


def consume_login_attempt(ip: str, login: str) -> bool:
    """Reserve an attempt atomically across workers; fixed 60-second windows."""
    account = login.strip().casefold()
    subjects = (
        ("ip", ip, 30),
        ("ip_account", ip + "|" + account, 5),
        ("account", account, 15),
    )
    with get_conn() as conn:
        with conn.cursor() as cur:
            allowed = True
            for scope, subject, limit in subjects:
                digest = hashlib.sha256(subject.encode("utf-8")).hexdigest()
                cur.execute(
                    """
                    INSERT INTO login_rate_limits AS counters
                        (scope, subject_hash, window_start, attempts)
                    VALUES (%s, %s, statement_timestamp(), 1)
                    ON CONFLICT (scope, subject_hash) DO UPDATE SET
                        attempts = CASE
                            WHEN counters.window_start <= statement_timestamp() - INTERVAL '60 seconds'
                            THEN 1 ELSE LEAST(counters.attempts + 1, 1000000) END,
                        window_start = CASE
                            WHEN counters.window_start <= statement_timestamp() - INTERVAL '60 seconds'
                            THEN statement_timestamp() ELSE counters.window_start END
                    RETURNING attempts
                    """,
                    (scope, digest),
                )
                if cur.fetchone()[0] > limit:
                    allowed = False
                if not allowed:
                    break
            return allowed


def prune_login_attempts():
    """Remove expired counters; schedule separately from authentication."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM login_rate_limits WHERE window_start < NOW() - INTERVAL '1 day'")
            return cur.rowcount


async def login_rate_cleanup_worker(stop: asyncio.Event, interval_seconds: float = 3600):
    """Prune on startup and hourly; finish active DB work before shutdown."""
    while not stop.is_set():
        try:
            await _run(prune_login_attempts)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "Login counter cleanup failed (%s)", type(exc).__name__
            )
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue
