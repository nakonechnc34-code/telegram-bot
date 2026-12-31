"""Data-free module-specific IPC peer. No app, DB, keys or provider."""
import asyncio
import os
from pathlib import Path
import signal
import socket
import struct
import sys

UIDS = {"control": 10005, "tabell": 10006, "orders": 10007}

def uid(sock):
    return struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]

async def serve(module):
    assert os.getuid() == UIDS[module] and os.getenv("ENTRY_FIXTURE") == "1"
    path = Path("/reader") / "entry.sock"
    path.unlink(missing_ok=True)
    async def handle(reader, writer):
        try:
            if uid(writer.get_extra_info("socket")) != 10003:
                return
            async with asyncio.timeout(5):
                if await reader.readline() != (module + "/ENTRY/1\n").encode():
                    return
                while Path("/tmp/pause").exists():
                    Path("/tmp/waiting").touch()
                    await asyncio.sleep(.025)
                writer.write((module + "/OFF/1\n").encode())
                await writer.drain()
        except (OSError, ValueError, TimeoutError):
            pass
        finally:
            writer.close()
    stop = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    async with await asyncio.start_unix_server(handle, str(path), limit=64):
        path.chmod(0o660)
        await stop.wait()

if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2 or sys.argv[1] not in UIDS:
        raise SystemExit("OFF")
    asyncio.run(serve(sys.argv[1]))
