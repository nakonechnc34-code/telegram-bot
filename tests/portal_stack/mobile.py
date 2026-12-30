"""Private, read-only mobile Sales adapter for the disposable stack only."""
from collections import OrderedDict
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime
import hashlib
import os
from pathlib import Path
import socket
import struct

from aiohttp import web, ClientSession, UnixConnector, ClientTimeout, ClientError
import db
from projection import ConnectionView, version
from reader import Reader
from routes import portal_sales as api, sales
from routes.portal_session import is_mobile_portal_session
from utils.sales_overview_bridge import CLOCK, LIMIT

BASELINE = Path("/tmp/original")
SOCKET = "/reader/mobile.sock"
ENDPOINTS = ("overview", "rating", "plans", "restaurants", "home-preview")


def peer(transport):
    sock = transport.get_extra_info("socket")
    return struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]


async def forward(request, user):
    # Called only by the original cookie handler AFTER the current role check.
    # The desktop portal owns its directory even while Sales is offline.
    # This marker belongs to the already authenticated cookie, never the UA.
    if request.path == api.API + "/restaurants" and not is_mobile_portal_session(request):
        return await api._mobile_restaurants(request, user)
    keys = sorted(await sales._sales_restaurant_scope(request, user=user, active_only=True, portal_read=True))
    action = request.path.rsplit("/", 1)[-1]
    if action not in ENDPOINTS or not keys:
        return api.response({"error": "Недоступно"}, 403)
    if request.method == "POST" and (request.content_type != "application/json"
                                     or not 0 < (request.content_length or 0) <= 8192):
        return api.response({"error": "Некорректный запрос."}, 400)
    body = await request.read()
    # No forwarded cookies, arbitrary headers, URL, identity or credentials.
    headers = {"Content-Type": "application/json", "Scope": ",".join(keys),
               "Digest": hashlib.sha256(body).hexdigest()}
    try:
        async with ClientSession(connector=UnixConnector(path=SOCKET), timeout=ClientTimeout(total=45)) as client:
            async with client.post("http://localhost/" + action, data=body, headers=headers,
                                   allow_redirects=False) as response:
                if response.status not in (200, 400, 403) or not 0 < response.content_length <= LIMIT:
                    raise ValueError()
                data = await response.json()
                return api.response(data, response.status)
    except (OSError, ClientError, TimeoutError, ValueError, TypeError):
        return api.response({"error": "Sales временно недоступен."}, 503)


async def render(request, keys):
    op = request.match_info["operation"]
    if op == "restaurants":
        return await api._mobile_restaurants(request, keys)
    if op == "home-preview":
        if request.content_length > 16 or await request.json() != {}:
            return api.response({"error": "Некорректный запрос."}, 400)
        return await sales.sales_dashboard_data(request, {"period": "1d", "mobile_summary": True},
                                                portal_user=keys, home_preview=True)
    return await api._mobile_report(request, keys)


class Reports:
    def __init__(self, pool):
        self.pool = pool
        self.reuse = os.getenv("STACK_REUSE") == "1"
        self.cache = OrderedDict()

    async def serve(self, request):
        if peer(request.transport) != 10003 or request.match_info["operation"] not in ENDPOINTS:
            raise web.HTTPForbidden()
        keys = request.headers["Scope"].split(",")
        now = datetime.now(CLOCK)
        key = (now.date(), now.hour, request.path, tuple(keys), request.headers["Digest"])
        async with self.pool.acquire() as conn, conn.transaction(isolation="repeatable_read", readonly=True):
            # One snapshot covers kernel freshness, revision and original calculations.
            await Reader(conn).qualified(keys, now.date())
            epoch = await conn.fetchval("SELECT token FROM sales_history_lab.epoch WHERE singleton")
            if epoch is None:
                raise web.HTTPServiceUnavailable()
            if key in self.cache and self.cache[key][0] == epoch:
                self.cache.move_to_end(key)
                return web.Response(body=self.cache[key][1], content_type="application/json")
            # Full 180-day coverage including previous periods on every rebuild.
            await version(conn, keys, now.date(), "quarter")
            token = current.set(conn)
            try:
                result = await render(request, keys)
            finally:
                current.reset(token)
            if self.reuse and result.status == 200 and len(result.body) <= LIMIT:
                self.cache[key] = (epoch, result.body)
                if len(self.cache) > 64:
                    self.cache.popitem(last=False)
            return result


current = ContextVar("report_connection")


class Snapshot:
    def acquire(self):
        return ConnectionView(current.get()).acquire()


@asynccontextmanager
async def site(pool):
    # Only in the Sales process. No session table or server-side login here.
    async def authorized(request, conn=None, *, user, portal_read, active_only):
        if not (portal_read and active_only and type(user) is list):
            raise web.HTTPForbidden()
        return user

    sales._sales_restaurant_scope = api._sales_restaurant_scope = authorized
    db._async_pool = Snapshot()
    app = web.Application(client_max_size=8192)
    app.router.add_post("/{operation}", Reports(pool).serve)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.UnixSite(runner, SOCKET).start()
        yield
    finally:
        await runner.cleanup()
        Path(SOCKET).unlink(missing_ok=True)
