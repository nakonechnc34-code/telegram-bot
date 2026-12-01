"""Scan medical bytes through a trusted local clamd socket, never a public service."""
import os
import socket
import struct
import threading
import time

_slots = threading.BoundedSemaphore(2)


def scan_payload(payload):
    path = os.environ.get("MEDICAL_CLAMD_SOCKET", "")
    if not path.startswith("/") or not 0 < len(payload) <= 10 * 1024 * 1024:
        return "unavailable"
    if not _slots.acquire(blocking=False):
        return "unavailable"
    deadline = time.monotonic() + 15
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            def remaining():
                seconds = deadline - time.monotonic()
                if seconds <= 0:
                    raise TimeoutError()
                sock.settimeout(seconds)
            remaining()
            sock.connect(path)
            remaining()
            sock.sendall(b"zINSTREAM\0")
            for offset in range(0, len(payload), 65536):
                chunk = payload[offset:offset + 65536]
                remaining()
                sock.sendall(struct.pack("!I", len(chunk)) + chunk)
            remaining()
            sock.sendall(b"\0" * 4)
            reply = bytearray()
            while len(reply) < 4096:
                remaining()
                part = sock.recv(4096 - len(reply))
                if not part:
                    return "unavailable"
                reply.extend(part)
                if b"\0" in reply:
                    if bytes(reply) == b"stream: OK\0":
                        return "clean"
                    if (reply.startswith(b"stream: ") and reply.endswith(b" FOUND\0")
                            and reply.count(0) == 1):
                        return "blocked"
                    return "unavailable"
            return "unavailable"
    except (OSError, ValueError):
        return "unavailable"
    finally:
        _slots.release()
