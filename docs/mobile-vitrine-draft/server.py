"""Pure Wokker December 2026 mobile theme policy. Not mounted in any app."""
from datetime import datetime, timezone
from typing import Optional

START = int(datetime(2026, 12, 19, 21, tzinfo=timezone.utc).timestamp() * 1000)
THEME = "wokker-winter-2026-vitrine-v1"
LEASE_MS = 60_000
HEADERS = {"Cache-Control": "no-store, private", "Content-Type": "application/json"}

def resolve(now_ms: int, *, enabled: bool = False, end_ms: Optional[int] = None) -> dict:
    """Acquire now_ms from server clock, not the client or a forwarded header."""
    valid_end = end_ms is None or (type(end_ms) is int and end_ms > START)
    stop = end_ms if valid_end else None
    authorized = enabled is True and valid_end and (stop is None or now_ms < stop)
    return {
        "version": 1,
        "theme": THEME,
        "enabled": authorized,
        "serverNowMs": now_ms,
        "startsAtMs": START,
        "endsAtMs": stop,
        "validUntilMs": min(now_ms + LEASE_MS, stop) if stop is not None and authorized else now_ms + LEASE_MS,
    }
