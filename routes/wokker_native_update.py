"""Verified Android pilot snapshots, even on untrusted writable artifact storage."""
import asyncio
import hashlib
import hmac
import os
from pathlib import Path
import re
import stat

from aiohttp import web

_PACKAGE = "ru.wokker.nativepilot"
_MAX_APK = 4 * 1024 * 1024
_PIN = re.compile(r"([1-9][0-9]{0,9}):([a-f0-9]{64})")
UPDATE_SLOTS = web.AppKey("native_android_update_slots", asyncio.Semaphore)


def _read_verified(directory, version, expected):
    # A configured directory can be writable and its contents can race with reads.
    # No staging file, manifest, or artifact-controlled bytes get authority.
    flags = os.O_NOFOLLOW
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | flags)
    try:
        fd = os.open(f"wokker-{version}.apk", os.O_RDONLY | os.O_NONBLOCK | flags, dir_fd=directory_fd)
    finally:
        os.close(directory_fd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= _MAX_APK:
            raise OSError("invalid APK artifact")
        data = stream.read(_MAX_APK + 1)
    if len(data) != info.st_size or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), expected):
        raise ValueError("APK pin mismatch")
    # Only the very same immutable Python bytes that matched the pin are served.
    return data


async def serve_update(request, headers):
    headers = {**headers, "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    base = os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_DIR", "")
    pin = _PIN.fullmatch(os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN", ""))
    requested = request.match_info.get("version")
    if (not base or not Path(base).is_absolute() or pin is None or
            int(pin[1]) > 2100000000 or (requested is not None and requested != pin[1])):
        return web.json_response({"error": "update_unavailable"}, status=404, headers=headers)

    slots = request.app[UPDATE_SLOTS]
    if slots.locked():
        return web.json_response({"error": "update_busy"}, status=503, headers=headers)
    async with slots:
        pending = asyncio.create_task(asyncio.to_thread(_read_verified, base, pin[1], pin[2]))
        try:
            data = await asyncio.shield(pending)
        except asyncio.CancelledError:
            # Do not release capacity until the bounded worker finishes.
            try:
                await pending
            except (OSError, ValueError):
                pass
            raise
        except (OSError, ValueError):
            return web.json_response({"error": "update_unavailable"}, status=404, headers=headers)
        if requested is None:
            return web.json_response({"packageName": _PACKAGE, "versionCode": int(pin[1]),
                                      "size": len(data), "sha256": pin[2]}, headers=headers)
        response = web.StreamResponse(headers={**headers, "Content-Type": "application/vnd.android.package-archive",
                                             "Content-Length": str(len(data))})
        await response.prepare(request)
        await response.write(data)
        await response.write_eof()
        return response
