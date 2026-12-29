"""Explicitly OFF narrow current Sales portal directory reader (Unix only)."""
import asyncio
import json
import logging
import os
import signal
from aiohttp import web
from utils import sales_portal_directory_bridge as protocol,sales_portal_directory_db as database

HEADERS={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}


def reply(data,status=200):
    return web.json_response(data,status=status,headers=HEADERS)


async def projected_directory(conn,scope):
    rows=await conn.fetch("""SELECT key,name,address,territory_manager_id,territory_manager_name
        FROM wokker_sales_portal_directory_v1.visible_restaurants
        WHERE key=ANY($1::text[]) ORDER BY sort NULLS FIRST,name""",scope)
    data=[{"key":r["key"],"name":r["name"],"address":r["address"],
        "territory_manager_id":str(r["territory_manager_id"]) if r["territory_manager_id"] is not None else None,
        "territory_manager_name":r["territory_manager_name"]} for r in rows]
    if {r["key"] for r in data}!=set(scope) or len(data)!=len(scope):
        raise ValueError()
    return {"success":True,"data":data}


def create_app(pool,cfg,db_cfg):
    if not protocol.enabled(protocol.READER):
        raise RuntimeError(protocol.ERROR)
    challenges=protocol.Challenges(cfg.key)
    admission=asyncio.Semaphore(2)

    @web.middleware
    async def boundary(request,handler):
        if (not cfg.peer(request) or request.host!="wokker-internal" or "Cookie" in request.headers
            or "Authorization" in request.headers or "X-Wokker-Portal" in request.headers
            or (request.method,request.raw_path) not in (("GET","/readyz"),("POST","/challenge"),("POST",protocol.PATH))):
            return reply({"error":"forbidden"},403)
        try:
            return await handler(request)
        except web.HTTPRequestEntityTooLarge:
            return reply({"error":"invalid_request"},413)
        except Exception:
            return reply({"error":"directory_unavailable"},503)

    async def ready(request):
        if admission.locked():return reply({"status":"unavailable"},503)
        async with admission,pool.acquire(timeout=2) as conn,conn.transaction(isolation="repeatable_read",readonly=True):
            await database.attest(conn,db_cfg)
        return reply({"status":"ready"})

    async def challenge(request):
        if request.content_length not in (None,0) or protocol.TICKET in request.headers or admission.locked():
            return reply({"error":"invalid_request"},403)
        try:return reply(challenges.issue())
        except Exception:return reply({"error":"busy"},503)

    async def read(request):
        if len(request.headers.getall(protocol.TICKET,[]))!=1 or request.content_type!="application/json" or not 0<(request.content_length or 0)<=8192:
            return reply({"error":"forbidden"},403)
        raw=await request.read()
        try:
            scope=challenges.consume(request.headers[protocol.TICKET],raw,request.raw_path,request.method)
            obj=json.loads(raw)
            if not isinstance(obj,dict) or set(obj)!={"directory_only"} or obj["directory_only"] is not True:
                raise ValueError()
        except Exception:
            return reply({"error":"forbidden"},403)
        if admission.locked():return reply({"error":"busy"},503)
        async with admission,pool.acquire(timeout=2) as conn,conn.transaction(isolation="repeatable_read",readonly=True):
            await database.attest(conn,db_cfg)
            return reply(await projected_directory(conn,scope))

    instance=web.Application(client_max_size=8192,middlewares=[boundary])
    instance.router.add_get("/readyz",ready,allow_head=False)
    instance.router.add_post("/challenge",challenge)
    instance.router.add_post(protocol.PATH,read)
    return instance


async def main():
    if not protocol.enabled(protocol.READER):
        return 0
    try:
        cfg=protocol.config(protocol.READER)
        cfg.directory()
    except Exception:
        logging.getLogger(__name__).error("Sales portal directory startup refused: private_socket_config")
        raise
    if cfg.path.exists() or cfg.path.is_symlink():
        raise RuntimeError(protocol.ERROR)  # never unlink another live/stale socket blindly
    try:
        db_cfg=database.target()
    except Exception:
        logging.getLogger(__name__).error("Sales portal directory startup refused: database_config")
        raise
    try:
        pool=await database.open_pool(db_cfg)
    except Exception:
        logging.getLogger(__name__).error("Sales portal directory startup refused: database_pool")
        raise
    runner=web.AppRunner(create_app(pool,cfg,db_cfg),access_log=None,shutdown_timeout=8)
    inode=None
    try:
        await runner.setup()
        old=os.umask(0o117)
        try:
            await web.UnixSite(runner,str(cfg.path)).start()
        finally:
            os.umask(old)
        a=cfg.socket_stat()
        inode=(a.st_dev,a.st_ino)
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
            if inode:
                try:
                    a=cfg.socket_stat()
                    if (a.st_dev,a.st_ino)==inode:
                        cfg.path.unlink()
                except FileNotFoundError:
                    pass
            try:
                await asyncio.wait_for(pool.close(),timeout=8)
            except TimeoutError:
                pool.terminate()


if __name__=="__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except Exception:
        logging.getLogger(__name__).error(protocol.ERROR)
        raise SystemExit(1) from None
