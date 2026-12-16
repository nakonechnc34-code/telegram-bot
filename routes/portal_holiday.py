"""Pure Wokker December 2026 mobile theme policy. Public policy for a non-interactive mobile decoration."""
import os
import time
from datetime import datetime, timezone
from aiohttp import web
from typing import Optional

START = int(datetime(2026, 12, 19, 21, tzinfo=timezone.utc).timestamp() * 1000)
THEME = "wokker-winter-2026-vitrine-v1"
LEASE_MS = 60_000
HEADERS = {"Cache-Control": "no-store, private"}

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

async def mobile_vitrine_policy(request):
    from routes.portal_session import is_portal_host
    if not is_portal_host(request):
        return web.json_response({"error": "unavailable"}, status=404, headers=HEADERS)
    return web.json_response(resolve(time.time_ns() // 1_000_000,
        enabled=os.getenv("WOKKER_MOBILE_VITRINE_ENABLED") == "1"), headers=HEADERS)
