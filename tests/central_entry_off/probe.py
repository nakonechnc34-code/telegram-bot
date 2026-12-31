"""Data-free private peer. No DB, login endpoints, certificates or application code."""
import asyncio
import os
from pathlib import Path
import signal
import socket
import struct
import sys

PATH = Path("/reader/entry.sock")


async def handle(reader, writer):
    try:
        sock = writer.get_extra_info("socket")
        if struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != 10003:
            return
        async with asyncio.timeout(7):
            if await reader.readline() != b"ENTRY/1\n":
                return
            # One local test barrier for revocation in flight. Never an HTTP switch.
            pause = Path("/tmp/pause")
            if pause.exists():
                Path("/tmp/waiting").touch()
                while pause.exists():
                    await asyncio.sleep(.025)
            writer.write(b"OFF/1\n")
            await writer.drain()
    except (TimeoutError, OSError, ValueError):
        pass
    finally:
        writer.close()


async def serve():
    if os.getuid() != 10002 or os.getenv("ENTRY_FIXTURE") != "1" or sys.argv[1:] not in (["4"], ["8"]):
        raise SystemExit("OFF")
    stop = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    PATH.unlink(missing_ok=True)
    async with await asyncio.start_unix_server(handle, str(PATH), limit=64, backlog=int(sys.argv[1])):
        PATH.chmod(0o660)
        await stop.wait()


if __name__ == "__main__":
    asyncio.run(serve())
