"""Private, one-request Unix transport. No routing switch or listener in app.py."""
import asyncio
import json
import secrets
import socket
import struct
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from aiohttp import web

SOCKET = "/reader/sales.sock"
CLOCK = ZoneInfo("Europe/Moscow")
LIMIT = 512 * 1024
HISTORY_WINDOWS = {"week": 7, "month": 30, "quarter": 90}


def peer_uid(writer):
    sock = writer.get_extra_info("socket")
    return struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]


def validate_scope(report, keys, view, refresh, day, hour):
    def exact(rows):
        if len(rows) != len(keys) or {r["key"] for r in rows} != set(keys):
            raise ValueError("unexpected restaurant scope")

    desktop = view == "desktop"
    if desktop and report["success"] is not True:
        raise ValueError()
    body = report["data"] if desktop else report
    if refresh:
        if set(body) != {"live_today"} or body["live_today"]["date"] != day:
            raise ValueError()
    elif view in HISTORY_WINDOWS:
        d = date.fromisoformat(day)
        days = HISTORY_WINDOWS[view]
        if (body["date_from"] != str(d-timedelta(days=days)) or body["date_to"] != str(d-timedelta(days=1))
                or body["previous_date_from"] != str(d-timedelta(days=2*days))
                or body["previous_date_to"] != str(d-timedelta(days=days+1))
                or body["cutoff_hour"] is not None or body["live_today"] is not None):
            raise ValueError()
        exact(body["restaurants"])
        exact(body["comparisons"])
        if body["discount_month"] is not None:
            exact(body["discount_month"]["restaurants"])
    elif desktop:
        exact(body["by_restaurant"])
        exact(body["executive_restaurants"])
        if (body["overview"]["live_today"]["date"] != day or body["overview"]["cutoff_hour"] != hour
                or not set(body["restaurant_channels"]) <= set(keys)
                or any(row["restaurant_key"] not in keys for row in body["imports"])):
            raise ValueError()
    else:
        exact(body["restaurants"])
        if body["date_from"] != day or body["date_to"] != day or body["cutoff_hour"] != hour:
            raise ValueError()
        if view == "mobile":
            if body["live_today"]["date"] != day:
                raise ValueError()
            exact(body["comparisons"])
            if body["discount_month"] is not None:
                exact(body["discount_month"]["restaurants"])


async def read_overview(keys, now, view, refresh):
    """Called only after central authentication, validation and scope selection."""
    try:
        async with asyncio.timeout(5):
            ticket = {"id": secrets.token_hex(16), "keys": sorted(keys), "view": view,
                      "refresh": refresh, "day": now.date().isoformat(), "hour": now.hour}
            reader, writer = await asyncio.open_unix_connection(SOCKET, limit=LIMIT)
            try:
                if peer_uid(writer) != 10002:
                    raise ValueError()
                writer.write(json.dumps(ticket).encode() + b"\n")
                await writer.drain()
                reply = json.loads(await reader.readline())
            finally:
                writer.close()
                await writer.wait_closed()
            current = datetime.now(CLOCK)
            if (reply["request"] != ticket or current.date() != now.date() or current.hour != now.hour):
                raise ValueError()
            report = reply["report"]
            validate_scope(report, keys, view, refresh, ticket["day"], now.hour)
            return web.json_response(report, dumps=lambda obj: json.dumps(obj, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, RecursionError, asyncio.IncompleteReadError):
        return web.json_response({"error": "Отчёт Sales временно недоступен."}, status=503)
