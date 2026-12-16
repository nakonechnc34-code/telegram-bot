"""Read-only delivery from an operator-configured private immutable directory."""
import asyncio
import json
import os
from pathlib import Path
import re
import stat

from aiohttp import web

_PACKAGE = "ru.wokker.nativepilot"
_MAX_APK = 80 * 1024 * 1024
_MAX_METADATA = 4096
_SHA256 = re.compile(r"[a-f0-9]{64}")


def _open_regular(directory, name):
    flags = os.O_NOFOLLOW
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | flags)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | flags, dir_fd=directory_fd)
    finally:
        os.close(directory_fd)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular update artifact")
        return os.fdopen(fd, "rb"), info.st_size
    except Exception:
        os.close(fd)
        raise


def _load(directory, requested):
    with _open_regular(directory, "latest.json")[0] as metadata:
        raw = metadata.read(_MAX_METADATA + 1)
    if len(raw) > _MAX_METADATA:
        raise ValueError("metadata size")
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"packageName", "versionCode", "size", "sha256"}:
        raise ValueError("metadata format")
    version, size, digest = data["versionCode"], data["size"], data["sha256"]
    if (data["packageName"] != _PACKAGE or type(version) is not int or not 1 <= version <= 2100000000
            or type(size) is not int or not 0 < size <= _MAX_APK
            or not isinstance(digest, str) or not _SHA256.fullmatch(digest)):
        raise ValueError("metadata values")
    if requested is not None and requested != str(version):
        raise ValueError("version is not eligible")
    stream, actual_size = _open_regular(directory, f"wokker-{version}.apk")
    if actual_size != size:
        stream.close()
        raise ValueError("artifact size mismatch")
    if requested is None:
        stream.close()
        stream = None
    return data, stream


async def serve_update(request, headers):
    headers = {**headers, "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    base = os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_DIR", "")
    if not base or not Path(base).is_absolute():
        return web.json_response({"error": "update_unavailable"}, status=404, headers=headers)
    # This operator-specified directory must be mounted read-only and outside all
    # static roots. File names never come from the HTTP request.
    requested = request.match_info.get("version")
    try:
        data, stream = await asyncio.to_thread(_load, base, requested)
    except (OSError, ValueError, RecursionError):
        return web.json_response({"error": "update_unavailable"}, status=404, headers=headers)
    if stream is None:
        return web.json_response(data, headers=headers)
    with stream:
        response = web.StreamResponse(headers={**headers, "Content-Type": "application/vnd.android.package-archive",
                                             "Content-Length": str(data["size"])})
        await response.prepare(request)
        remaining = data["size"]
        while remaining:
            chunk = await asyncio.to_thread(stream.read, min(65536, remaining))
            if not chunk:
                raise IOError("immutable update artifact became truncated")
            remaining -= len(chunk)
            await response.write(chunk)
        await response.write_eof()
        return response
