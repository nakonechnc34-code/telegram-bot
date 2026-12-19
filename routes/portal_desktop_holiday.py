"""Presentation-only holiday window for the primary desktop portal."""
from datetime import datetime, timezone
import os
import re
import time

from routes.portal_holiday import WEB_START

MARKER = b"<!-- wokker-desktop-holiday -->"


def desktop_holiday_window(now_ms):
    if os.getenv("WOKKER_DESKTOP_VITRINE_ENABLED") != "1":
        return None
    configured = os.getenv("WOKKER_DESKTOP_VITRINE_END_UTC", "")
    if not configured:
        return WEB_START, None
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", configured):
        return None
    try:
        until = datetime.strptime(configured, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        stop_ms = int(until.timestamp()) * 1000
    except (ValueError, OverflowError):
        return None
    if stop_ms <= WEB_START or now_ms >= stop_ms:
        return None
    return WEB_START, stop_ms


def with_desktop_holiday(document):
    now = time.time_ns() // 1_000_000
    window = desktop_holiday_window(now)
    if window is None:
        return document, False
    start, stop = window
    # Integers from the validated server window; never embed an environment
    # string or a request parameter. Use external CSS/JS under the normal CSP.
    markup = (
        '<meta name="wokker-desktop-holiday" '
        f'content="{now},{start},{stop or 0}">\n'
        '  <link rel="stylesheet" href="/portal-desktop-holiday-v1.css">\n'
        '  <script defer src="/portal-desktop-holiday-v1.js"></script>'
    ).encode("ascii")
    rendered = document.replace(MARKER, markup, 1)
    return rendered, rendered != document
