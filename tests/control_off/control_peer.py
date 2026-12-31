"""Portal to ordinary Control over AF_UNIX only. Synthetic protocol from #936/939."""
import asyncio
import hmac
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import struct
import sys

import asyncpg
from aiohttp import web

import contract
from services import secret, SOCKET

PATH = Path("/ctrl/read.sock")
LIMIT = 256 * 1024
PORTAL = 10003
CONTROL = 10005


def peer(writer):
    sock = writer.get_extra_info("socket")
    return struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]


def key():
    return bytes.fromhex(secret("control-peer"))


def encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()


async def exchange(path, payload, *, override=None):
    reader, writer = await asyncio.open_unix_connection(str(PATH), limit=LIMIT)
    try:
        if peer(writer) != CONTROL:
            raise ConnectionError()
        nonce = (await reader.readexactly(32)).decode("ascii")
        proof = contract.make_proof(key(), nonce, path, "", payload)
        writer.write(encode([path, proof if override is None else override]) + b"\n" + payload + b"\n")
        await writer.drain()
        status, data = json.loads(await reader.readline())
        return status, data, proof
    finally:
        writer.close()
        await writer.wait_closed()


async def forward(request, user, scope, body):
    # Never trust a client-supplied actor or forward credentials, headers or cookies.
    actor = {k: user.get(k) for k in ("user_id", "position", "is_admin", "is_super_admin")}
    try:
        async with asyncio.timeout(6):
            status, data, _ = await exchange(request.path, encode([actor, scope.value, body]))
        if status in (200, 400, 404):
            return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})
    except (OSError, EOFError, ValueError, TimeoutError):
        pass
    return web.json_response({"error": "Control временно недоступен."}, status=503,
                             headers={"Cache-Control": "no-store"})


async def dispatch(pool, reader, writer):
    from routes import portal_control as api

    if peer(writer) != PORTAL:
        return 403, {}
    # One server challenge per connection. No reusable grants across restarts.
    nonce = secrets.token_hex(16)
    writer.write(nonce.encode())
    await writer.drain()
    path, proof = json.loads(await reader.readline())
    payload = (await reader.readline()).removesuffix(b"\n")
    if path not in contract.PATHS:
        return 404, {}
    if not hmac.compare_digest(proof, contract.peer_proof(key(), nonce, path, "", payload)):
        return 403, {}
    user, scope, body = json.loads(payload)
    if scope not in ("territory", "network") or type(user.get("user_id")) is not int or user["user_id"] <= 0:
        return 403, {}
    handler = api.registry if path == contract.REGISTRY else api.report
    async with pool.acquire() as conn:
        result = await handler(conn, user, api.Scope(scope), body)
    return result.status, json.loads(result.body)


async def serve():
    if (os.getuid() != CONTROL or os.getenv("WOKKER_VPS_SYNTHETIC") != "1" or os.getenv("DATABASE_URL")
            or os.getenv("WOKKER_PORTAL_SESSION_SECRET") or sys.argv[1:] not in (["2"], ["3"])):
        raise SystemExit("fixture refused")
    os.environ.update(DATABASE_URL="unused", ADMIN_PASSWORD="unused")
    from routes import portal_control  # load before binding the socket
    assert "app" not in sys.modules and portal_control.API == "/api/portal/control"
    async with asyncpg.create_pool(host=SOCKET, database=contract.SCHEMA, user=contract.READER,
                                   password=secret("control"), min_size=1, max_size=int(sys.argv[1]),
                                   command_timeout=4) as pool:
        async with pool.acquire() as conn:
            assert await conn.fetchval("SELECT session_user") == contract.READER
            assert await conn.fetchval("SHOW default_transaction_read_only") == "on"
            assert await conn.fetchval("SELECT count(*) FROM control_checks") == 3

        async def handle(reader, writer):
            try:
                async with asyncio.timeout(5):
                    try:
                        result = await dispatch(pool, reader, writer)
                    except (ValueError, TypeError, RecursionError):
                        result = (400, {})
                    except asyncpg.PostgresError:
                        result = (503, {})
                    writer.write(encode(result) + b"\n")
                    await writer.drain()
            except (TimeoutError, OSError, EOFError):
                pass
            finally:
                writer.close()

        stop = asyncio.Event()
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
        PATH.unlink(missing_ok=True)
        async with await asyncio.start_unix_server(handle, str(PATH), limit=LIMIT):
            PATH.chmod(0o660)
            await stop.wait()


if __name__ == "__main__":
    asyncio.run(serve())
