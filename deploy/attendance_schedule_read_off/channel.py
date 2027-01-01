"""One request per private Unix connection. Kernel UID plus per-module challenge MAC."""

import asyncio
import hashlib
import hmac
import json
import os
import socket
import struct
from datetime import date
from decimal import Decimal

from contract import BOUND, MODULES, Hold, need, strict
from psycopg2 import Error as DatabaseError


def wire(value):
    def default(obj):
        if isinstance(obj, date):
            return obj.isoformat()
        if isinstance(obj, Decimal):
            return float(obj)
        raise TypeError

    return json.dumps(
        value, default=default, allow_nan=False, ensure_ascii=False, separators=(",", ":")
    ).encode()


def peer(stream, uid):
    sock = stream.get_extra_info("socket")
    need(sock.family == socket.AF_UNIX)
    _, actual, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    need(actual == uid)


class Channel:
    def __init__(self, module, path, peer_uid, secret):
        need(module in MODULES and type(peer_uid) is int and peer_uid > 0)
        need(type(secret) is bytes and len(secret) == 32)
        self.module, self.path, self.uid, self.secret = module, str(path), peer_uid, secret

    def sign(self, kind, nonce, body):
        return hmac.digest(self.secret, self.module.encode() + kind + nonce + body, hashlib.sha256)

    async def send(self, stream, kind, nonce, body, limit):
        need(0 < len(body) <= limit)
        stream.write(struct.pack("!I", len(body)) + self.sign(kind, nonce, body) + body)
        await stream.drain()

    async def receive(self, reader, kind, nonce, limit):
        (size,) = struct.unpack("!I", await reader.readexactly(4))
        need(0 < size <= limit)
        tag = await reader.readexactly(32)
        raw = await reader.readexactly(size)
        need(hmac.compare_digest(self.sign(kind, nonce, raw), tag))
        return strict(raw)

    async def request(self, scope, op, args):
        async with asyncio.timeout(7):
            reader, stream = await asyncio.open_unix_connection(self.path)
            try:
                peer(stream, self.uid)
                nonce = await reader.readexactly(32)
                await self.send(stream, b"request", nonce, wire([scope, op, args]), 32768)
                result = await self.receive(reader, b"reply", nonce, BOUND)
                need(type(result) is dict and "error" not in result)
                return result
            finally:
                stream.close()

    async def listen(self, serve):
        need(not os.path.lexists(self.path))

        async def handler(reader, stream):
            try:
                async with asyncio.timeout(7):
                    peer(stream, self.uid)
                    nonce = os.urandom(32)
                    stream.write(nonce)
                    await stream.drain()
                    scope, op, args = await self.receive(reader, b"request", nonce, 32768)
                    result = await serve(scope, op, args)
                    await self.send(stream, b"reply", nonce, wire(result), BOUND)
            except (
                Hold,
                DatabaseError,
                OSError,
                EOFError,
                ValueError,
                TypeError,
                LookupError,
                RecursionError,
                ArithmeticError,
                struct.error,
            ):
                # Close on denial, timeout, malformed requests or backend error.
                return
            finally:
                stream.close()

        server = await asyncio.start_unix_server(handler, self.path, backlog=8)
        os.chmod(self.path, 0o660)
        return server
