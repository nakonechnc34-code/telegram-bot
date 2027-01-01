"""Fixture-only launcher. Mounted exclusively in isolated CI containers."""

import asyncio
import os
import sys
from pathlib import Path

import psycopg2
from channel import Channel
from contract import MODULES, need
from worker import Worker


def connection(module, folder, socket):
    need(module in MODULES and Path(socket).is_absolute())
    password = (folder / "test_password").read_text().strip()
    return psycopg2.connect(
        dbname="wk_read_test",
        user="test_" + MODULES[module],
        password=password,
        host=str(socket),
        port=55717,
        connect_timeout=3,
    )


def channel(module, folder):
    return Channel(module, folder / "peer.sock", os.getuid(), (folder / "test_key").read_bytes())


async def serve(module):
    folder = Path("/channel")
    reader = Worker(module, lambda: connection(module, folder, "/pg"))
    server = await channel(module, folder).listen(reader)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(serve(sys.argv[1]))
