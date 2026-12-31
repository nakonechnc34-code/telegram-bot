"""Opt-in entry check on the central portal only. No account, grant or Sales data."""
import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timezone
import socket
import struct

from aiohttp import web
from routes import portal_session as central, portal_sales, sales
from deploy.sales_history_pilot_off.policy import review_scope

PATH = "/api/portal/closed/sales-entry"
SOCKET = "/reader/entry.sock"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


@dataclass(frozen=True)
class Approval:
    principal: int
    key: str
    day: date


def peer(sock):
    return struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]


def boundary(request):
    """Apply before any session lookup, including on the private login listener."""
    transport = request.transport
    sock = transport and transport.get_extra_info("socket")
    if (not sock or sock.family != socket.AF_UNIX or not request.secure
            or not transport.get_extra_info("ssl_object") or peer(sock) != 10003
            or request.headers.getall("Host", []) != [central.PORTAL_HOST]
            or request.raw_path != request.path):
        return 404
    if (any(k.lower() in {"forwarded", "authorization", "proxy-authorization", "x-token", "x-real-ip"}
            or k.lower().startswith(("x-forwarded-", "x-wokker-", "x-auth-", "x-user-"))
            for k in request.headers)
            or (request.method != "GET" and not central.is_portal_same_origin(request))):
        return 403
    cookies = request.headers.getall("Cookie", [])
    if len(cookies) > 1:
        return 401
    if cookies:
        values = [part.strip().partition("=")[2] for part in cookies[0].split(";")
                  if part.strip().partition("=")[0].strip() == central.PORTAL_COOKIE_NAME]
        if len(values) > 1 or (values and (not central._COOKIE_VALUE_RE.fullmatch(values[0])
                                           or request.cookies.get(central.PORTAL_COOKIE_NAME) != values[0])):
            return 401
        if not values and request.cookies.get(central.PORTAL_COOKIE_NAME):
            return 401
    return 0


async def ready():
    # A fixed liveness exchange. No token, identity, scope or user input crosses IPC.
    async with asyncio.timeout(8):
        reader, writer = await asyncio.open_unix_connection(SOCKET, limit=64)
        try:
            if peer(writer.get_extra_info("socket")) != 10002:
                return False
            writer.write(b"ENTRY/1\n")
            await writer.drain()
            return await reader.readline() == b"OFF/1\n"
        finally:
            writer.close()
            await writer.wait_closed()


def mount(app, approval=None):
    """Call explicitly inside a private central listener. No registration by default."""
    if approval is None:
        return
    if type(approval) is not Approval or type(approval.day) is not date:
        raise ValueError("invalid binding")
    day = approval.day.isoformat()
    # The #953 owner-only rehearsal constraint is additional to the live matrix.
    # Browser input can never select an identity, restaurant, day or channel.
    fixed = dict(channel="all", period="custom", restaurant_key=approval.key,
                 date_from=day, date_to=day)

    async def authorize(request):
        user = await central.get_portal_session_user(request)
        if user is None:
            return 401
        if (user.get("is_super_admin") is not True or user["user_id"] != approval.principal
                or not portal_sales.sales_allowed(user)):
            return 403
        scope = await sales._sales_restaurant_scope(request, user=user, active_only=True, portal_read=True)
        allowed = review_scope(central_user=dict(user), current_scope=scope, approved_principal=approval.principal,
                               approved_key=approval.key, approved_date=approval.day, body=fixed,
                               now=datetime.now(timezone.utc))
        return 0 if allowed == "SCOPE_REVIEW_OK" else 403

    async def check(request):
        denial = boundary(request)
        if denial:
            return web.Response(status=denial, headers=HEADERS)
        if request.content_type != "application/json" or request.content_length != 2 or await request.read() != b"{}":
            return web.Response(status=400, headers=HEADERS)
        try:
            status = await authorize(request)
            if not status:
                status = (await authorize(request) or 204) if await ready() else 503
        except Exception:
            status = 503
        return web.Response(status=status, headers=HEADERS)

    app.router.add_post(PATH, check)
