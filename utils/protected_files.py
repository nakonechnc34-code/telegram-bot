"""Common filesystem checks for authenticated uploads and downloads."""
import os
from pathlib import Path

from aiohttp import web
from aiohttp.helpers import content_disposition_header

from config import ALLOWED_EXTENSIONS
from utils.auth_helpers import get_auth_user, denied


IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def upload_directory():
    default = "/data" if os.path.isdir("/data") else str(Path(__file__).resolve().parents[1])
    return Path(os.getenv("DATA_DIR", default)) / "uploads"


def resolve_upload_file(filename):
    if not isinstance(filename, str) or not filename or len(filename) > 255:
        return None
    if "/" in filename or "\\" in filename or any(ord(c) < 32 or ord(c) == 127 for c in filename):
        return None
    if filename in (".", "..") or Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        return None
    try:
        root = upload_directory().resolve()
        candidate = root / filename
        if candidate.is_symlink() or candidate.resolve().parent != root or not candidate.is_file():
            return None
        return candidate
    except (OSError, RuntimeError, ValueError):
        return None


async def serve_protected_upload(request):
    user, err = await get_auth_user(request)
    if err:
        return denied(err)
    path = resolve_upload_file(request.match_info.get("filename"))
    if path is None:
        return web.Response(status=404, text="File not found")
    headers = {
        "Cache-Control": "private, no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }
    mime = IMAGE_TYPES.get(path.suffix.lower())
    if mime:
        headers["Content-Type"] = mime
    else:
        headers["Content-Type"] = "application/octet-stream"
        headers["Content-Disposition"] = content_disposition_header("attachment", filename=path.name)
    return web.FileResponse(path, headers=headers)
