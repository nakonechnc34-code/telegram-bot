"""Synthetic container wiring only. Never import app or connect to a real DB."""
import asyncio
import hashlib
import json
import os
import signal
import socket
import ssl
import stat
import struct
import uuid
from pathlib import Path

import asyncpg
from aiohttp import web, ClientSession, ClientTimeout, UnixConnector

LANES = {"core": (10001, 10001), "sales": (10002, 11002), "control": (10003, 11003)}
INSTANCE = uuid.uuid4().hex
CA = Path("/fixture-ca.crt")
LANE = os.environ.get("FIXTURE_LANE")
PROJECTION = {
    "core": "fixture_projection.core_marker",
    "sales": "fixture_projection.sales_marker",
    "control": "fixture_projection.control_marker",
}


def guard():
    if (os.getenv("WOKKER_MODULE_FIXTURE") != "1" or os.getenv("RUN_MIGRATIONS") != "false"
            or LANE not in LANES or (os.getuid(), os.getgid()) != LANES[LANE]
            or any(os.getenv(k) for k in ("DATABASE_URL", "ADMIN_PASSWORD", "TELEGRAM_BOT_TOKEN",
                                          "WOKKER_CONTROL_ARCHIVE_READER_ENABLED",
                                          "WOKKER_SALES_READ_SERVICE_ENABLED"))
            or hashlib.sha256(CA.read_bytes()).hexdigest() != os.getenv("FIXTURE_CA_SHA256")):
        raise RuntimeError("fixture refused")


def socket_path(lane):
    return Path("/ipc") / lane / "reader.sock"


def check_directory(lane):
    p = socket_path(lane).parent
    st = p.lstat()
    if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o2750 or (st.st_uid, st.st_gid) != LANES[lane]:
        raise RuntimeError("private socket directory refused")


def check_socket(lane):
    check_directory(lane)
    st = socket_path(lane).lstat()
    if not stat.S_ISSOCK(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o660 or (st.st_uid, st.st_gid) != LANES[lane]:
        raise RuntimeError("private socket refused")
    return st.st_dev, st.st_ino


def peer(request):
    s = request.transport.get_extra_info("socket")
    return struct.unpack("3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]


async def marker():
    # Bound to a disposable DNS name, database and roles. No configurable DSN.
    ctx = ssl.create_default_context(cafile=str(CA))
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    role = "fixture_" + LANE
    conn = await asyncpg.connect(host="pg-fixture.wokker.test", port=5432,
                                 database="wokker_packaging_fixture", user=role,
                                 password=role + "_only", ssl=ctx, timeout=3,
                                 command_timeout=3)
    try:
        async with conn.transaction(readonly=True, isolation="repeatable_read"):
            r = await conn.fetchrow("""
              SELECT current_user::text AS role,current_database() AS db,
                     current_setting('server_version_num')::integer/10000 AS major,
                     (SELECT ssl AND version IN ('TLSv1.2','TLSv1.3')
                        FROM pg_stat_ssl WHERE pid=pg_backend_pid()) AS tls,
                     has_table_privilege('fixture_projection.private_identity','SELECT') AS private,
                     current_setting('transaction_read_only') AS ro,
                     has_database_privilege(current_database(),'CREATE,TEMP') AS elevated
            """)
            if tuple(r) != (role, "wokker_packaging_fixture", 17, True, False, "on", False):
                raise RuntimeError("fixture role refused")
            for lane, table in PROJECTION.items():
                if await conn.fetchval("SELECT has_table_privilege($1,'INSERT,UPDATE,DELETE')", table):
                    raise RuntimeError("fixture write grant")
                if bool(await conn.fetchval("SELECT has_table_privilege($1,'SELECT')", table)) != (lane == LANE):
                    raise RuntimeError("fixture cross-lane grant")
            return await conn.fetchval("SELECT label FROM " + PROJECTION[LANE])
    finally:
        await conn.close()


def response(data, status=200):
    return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})


@web.middleware
async def errors(request, handler):
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except Exception:
        return response({"error": "fixture_unavailable"}, 503)


async def ready(request):
    if request.raw_path != "/readyz" or request.method != "GET":
        return response({"error": "forbidden"}, 403)
    if LANE != "core" and peer(request) not in (10001, LANES[LANE][0]):
        return response({"error": "forbidden"}, 403)
    return response({"lane": await marker(), "instance": INSTANCE})


async def read(request):
    if (request.raw_path != "/read" or request.method != "POST" or peer(request) != 10001
            or request.host != "fixture-internal" or len(request.headers.getall("X-Fixture-Lane", [])) != 1
            or request.headers.get("X-Fixture-Lane") != LANE
            or "Cookie" in request.headers or "Authorization" in request.headers
            or request.content_length not in (None, 0)):
        return response({"error": "forbidden"}, 403)
    return response({"lane": await marker(), "instance": INSTANCE})


async def portal(request):
    # This cookie is deliberately a CI fixture marker, NOT production auth.
    # Actual central auth/revocation is independently tested in #892 and #897.
    if (request.host != "wokker-fixture.test" or request.headers.get("X-Forwarded-Proto") != "https"
            or request.raw_path not in ("/fixture/core", "/fixture/sales", "/fixture/control")
            or request.method != "GET" or "X-Fixture-Lane" in request.headers
            or "Authorization" in request.headers):
        return response({"error": "forbidden"}, 403)
    if request.cookies.get("fixture_session") != "synthetic-only":
        return response({"error": "login_required"}, 401)
    lane = request.raw_path.rsplit("/", 1)[1]
    if lane == "core":
        return response({"lane": await marker(), "instance": INSTANCE})
    check_socket(lane)
    async with ClientSession(connector=UnixConnector(path=str(socket_path(lane))),
                             timeout=ClientTimeout(total=4)) as client:
        async with client.post("http://fixture-internal/read", headers={"X-Fixture-Lane": lane},
                               allow_redirects=False) as r:
            if r.status != 200:
                return response({"error": "fixture_unavailable"}, 503)
            obj = await r.json()
            if set(obj) != {"lane", "instance"} or obj["lane"] != lane:
                raise RuntimeError("unexpected projection")
            return response(obj)


async def main():
    guard()
    await marker()
    app = web.Application(middlewares=[errors], client_max_size=1024)
    app.router.add_get("/readyz", ready, allow_head=False)
    if LANE == "core":
        app.router.add_get("/fixture/{lane}", portal, allow_head=False)
    else:
        app.router.add_post("/read", read)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=5)
    inode = None
    try:
        await runner.setup()
        if LANE == "core":
            await web.TCPSite(runner, "0.0.0.0", 8080).start()
        else:
            check_directory(LANE)
            path = socket_path(LANE)
            if path.exists() or path.is_symlink():
                raise RuntimeError("stale socket refused")
            old = os.umask(0o117)
            try:
                await web.UnixSite(runner, str(path)).start()
            finally:
                os.umask(old)
            inode = check_socket(LANE)
        stop = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        await stop.wait()
    finally:
        await runner.cleanup()
        if inode:
            try:
                if check_socket(LANE) == inode:
                    socket_path(LANE).unlink()
            except FileNotFoundError:
                pass


if __name__ == "__main__":
    asyncio.run(main())
