"""Pure Wokker December 2026 mobile theme policy. Public policy for a non-interactive mobile decoration."""
import os
import re
import time
from datetime import datetime, timezone
from aiohttp import web
from typing import Optional

START = int(datetime(2026, 12, 19, 21, tzinfo=timezone.utc).timestamp() * 1000)
WEB_START = int(datetime(2026, 12, 19, 18, 55, tzinfo=timezone.utc).timestamp() * 1000)
THEME = "wokker-winter-2026-vitrine-v1"
LEASE_MS = 60_000
HEADERS = {"Cache-Control": "no-store, private"}

def resolve(now_ms: int, *, enabled: bool = False, end_ms: Optional[int] = None, start_ms: int = START) -> dict:
    """Acquire now_ms from server clock, not the client or a forwarded header."""
    valid_end = end_ms is None or (type(end_ms) is int and end_ms > start_ms)
    stop = end_ms if valid_end else None
    authorized = enabled is True and valid_end and (stop is None or now_ms < stop)
    return {
        "version": 1,
        "theme": THEME,
        "enabled": authorized,
        "serverNowMs": now_ms,
        "startsAtMs": start_ms,
        "endsAtMs": stop,
        "validUntilMs": min(now_ms + LEASE_MS, stop) if stop is not None and authorized else now_ms + LEASE_MS,
    }

def configured_mobile_end():
    text=os.getenv("WOKKER_MOBILE_VITRINE_END_UTC","")
    if not text:return True,None
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",text):return False,None
    try:
        until=datetime.strptime(text,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        stop=int(until.timestamp()*1000)
    except (ValueError,OverflowError):return False,None
    return (True,stop) if stop>max(START,WEB_START) else (False,None)

def mobile_vitrine_enabled(now_ms,*,android=False):
    valid,stop=configured_mobile_end()
    return valid and os.getenv("WOKKER_MOBILE_VITRINE_ENABLED")=="1" and (stop is None or now_ms<stop) and (
        not android or os.getenv("WOKKER_ANDROID_VITRINE_PAUSED")!="1")

async def mobile_vitrine_policy(request):
    from routes.portal_session import is_portal_host
    if not is_portal_host(request):
        return web.json_response({"error": "unavailable"}, status=404, headers=HEADERS)
    now=time.time_ns()//1_000_000
    _,stop=configured_mobile_end()
    policy = resolve(now, enabled=mobile_vitrine_enabled(now, android=True), end_ms=stop)
    # Installed Android v16 requires an explicit null here. The server still
    # enforces the cutoff through enabled and the short validUntilMs lease.
    policy["endsAtMs"] = None
    return web.json_response(policy, headers=HEADERS)

async def iphone_vitrine_policy(request):
    """Separate browser contract so already-installed native APKs see the original start."""
    from routes.portal_session import is_portal_host
    if not is_portal_host(request):
        return web.json_response({"error": "unavailable"}, status=404, headers=HEADERS)
    now=time.time_ns()//1_000_000
    _,stop=configured_mobile_end()
    return web.json_response(resolve(now,enabled=mobile_vitrine_enabled(now),end_ms=stop,start_ms=WEB_START),headers=HEADERS)
