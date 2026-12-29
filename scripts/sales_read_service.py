"""Manual, explicitly OFF-by-default Sales Bearer directory process.

Not a full Sales site. No app, config, db pool, migrations, session
issuance/refresh, provider integrations, or background workers imported.
"""
import asyncio
from datetime import datetime
import hashlib
import logging
import os
import signal
from zoneinfo import ZoneInfo

from aiohttp import web
from utils import sales_read_service_db as database
from utils.operations_roles import _is_tu
from utils.sales_directory import _sales_allowed, scope_query, filter_scope, parse_directory, directory_response

PATH = "/api/sales/restaurants"
HOST = "wokkeruser.ru"
ORIGIN = "https://" + HOST
PORT = 18098


def reply(data, status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store"})


@web.middleware
async def boundary(request, handler):
    if request.raw_path == "/readyz" and request.method == "GET":
        pass
    elif (request.raw_path != PATH or request.method != "POST" or request.host.lower() != HOST
          or "X-Wokker-Portal" in request.headers or "Cookie" in request.headers
          or request.headers.getall("Origin", []) not in ([], [ORIGIN])
          or request.headers.getall("Sec-Fetch-Site", []) not in ([], ["same-origin"])
          or len(request.headers.getall("Authorization",[])) != 1
          or request.content_type != "application/json"):
        return reply({"error":"forbidden"},403)
    try:
        response = await handler(request)
    except web.HTTPRequestEntityTooLarge:
        response = reply({"error":"invalid_json"},413)
    except (ValueError,TypeError):
        response = reply({"error":"invalid_json"},400)
    except Exception:
        response = reply({"error":"sales_read_unavailable"},503)
    response.headers["Cache-Control"]="no-store"
    response.headers["X-Content-Type-Options"]="nosniff"
    return response


def create_app(pool, cfg):
    if not database.enabled():
        raise RuntimeError(database.ERROR)
    app = web.Application(middlewares=[boundary],client_max_size=16*1024)
    admission = asyncio.Semaphore(3)

    async def ready(request):
        if admission.locked():
            return reply({"status":"unavailable"},503)
        async with admission, pool.acquire(timeout=2) as conn:
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                await database.attest(conn,cfg)
        return reply({"status":"ready"})

    async def directory(request):
        token = request.headers["Authorization"]
        if not token.startswith("Bearer ") or not 32 <= len(token[7:].strip()) <= 256:
            return reply({"error":"forbidden"},403)
        if admission.locked():
            return reply({"error":"sales_read_busy"},503)
        token_hash=hashlib.sha256(token[7:].strip().encode("utf-8")).hexdigest()
        async with admission, pool.acquire(timeout=2) as conn:
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                await database.attest(conn,cfg)
                user = await conn.fetchrow("""SELECT u.user_id,u.is_admin,u.is_super_admin,u.is_fired,u.position,u.permissions
                    FROM sales_sessions ss JOIN users u ON u.user_id=ss.user_id
                    WHERE ss.token_hash=$1 AND ss.expires_at>NOW()""",token_hash)
                current = dict(user) if user else None
                if not _sales_allowed(current):
                    return reply({"error":"Sales: требуется вход или право доступа"},403)
                parsed = parse_directory(await request.json())
                if isinstance(parsed,web.Response):
                    return parsed
                directory_only,start,end=parsed
                allowed=None
                if _is_tu(current):
                    allowed=[r["key"] for r in await conn.fetch(
                        "SELECT key FROM restaurants WHERE territory_manager_id=$1",current["user_id"])]
                query, params=scope_query(active_only=start is None,
                    period=(start,end) if start is not None else None,
                    today=datetime.now(ZoneInfo("Europe/Moscow")).date())
                scoped=filter_scope(await conn.fetch(query,*params),allowed)
                return await directory_response(conn,scoped,directory_only)
    app.router.add_get("/readyz",ready,allow_head=False)
    app.router.add_post(PATH,directory)
    return app


async def main():
    if not database.enabled():
        return 0
    # Native VPS process deliberately binds only loopback, not all interfaces.
    if os.geteuid()==0:
        raise RuntimeError(database.ERROR)
    cfg=database.target()
    pool=await database.open_pool(cfg)
    runner=web.AppRunner(create_app(pool,cfg),access_log=None,shutdown_timeout=8)
    try:
        await runner.setup()
        await web.TCPSite(runner,"127.0.0.1",PORT).start()
        done=asyncio.Event()
        loop=asyncio.get_running_loop()
        for sig in (signal.SIGTERM,signal.SIGINT):
            loop.add_signal_handler(sig,done.set)
        await done.wait()
        return 0
    finally:
        try:
            await runner.cleanup()
        finally:
            try:
                await asyncio.wait_for(pool.close(),timeout=8)
            except TimeoutError:
                pool.terminate()


if __name__=="__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except Exception:
        logging.getLogger(__name__).error(database.ERROR)
        raise SystemExit(1) from None
