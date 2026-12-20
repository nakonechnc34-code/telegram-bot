"""Employee web portal under the opt-in unified login."""
import os
import re
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from aiohttp import web

from db import _run, get_conn
from routes.core import handle_bootstrap
from routes.portal_session import PORTAL_HOST, get_portal_session_user, is_portal_host
from routes.timesheet import handle_employee_payment_summary
from utils.restaurant_directory import read_public_directory

PREFIX = "/portal-pilot/employee"
API = "/api/portal/employee"
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_MEDIA_COLUMNS = {
    "news-image": ("news", "image_url"),
    "standard-image": ("standards", "image_url"),
    "standard-file": ("standards", "file_url"),
}
_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".webp": "image/webp", ".gif": "image/gif", ".avif": "image/avif"}


def upload_filename(raw):
    try:
        url = urlsplit(raw or "")
    except ValueError:
        return None
    if (url.netloc or url.scheme) and (url.scheme != "https" or url.netloc != PORTAL_HOST):
        return None
    path = unquote(url.path)
    match = re.fullmatch(r"/(?:uploads|api/download)/([^/\\\x00-\x1f]{1,255})", path)
    return match[1] if match and match[1] not in {".", ".."} else None


def _published_media(kind, resource, restaurant):
    table, column = _MEDIA_COLUMNS[kind]
    with get_conn() as db, db.cursor() as cur:
        # table and column come only from the fixed map above.
        cur.execute(f"""SELECT c.{column} FROM {table} c LEFT JOIN restaurants r ON r.key=c.restaurant_key
            WHERE c.id=%s AND c.status='published' AND (
                NULLIF(c.restaurant_key,'') IS NULL OR (c.restaurant_key=%s
                AND COALESCE(r.force_status,'open') <> 'closed' AND r.key IS NOT NULL
                AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'))""",
            (resource, restaurant))
        row = cur.fetchone()
    return upload_filename(row[0]) if row else None


def register_staff(app, frontend, can_open, upload_dir=None):
    if upload_dir is None:
        repository = Path(__file__).resolve().parents[1]
        upload_dir = (Path("/data") if os.path.exists("/data") else repository) / "uploads"

    async def user_for(request):
        user = await get_portal_session_user(request)
        return user if user and can_open(user, "staff") else None

    async def page(request):
        if not is_portal_host(request):
            return web.Response(status=404, headers=_HEADERS)
        if await user_for(request) is None:
            return web.Response(status=303, headers={**_HEADERS, "Location": "/portal-pilot"})
        return web.Response(body=(frontend / "index.html").read_bytes(),
                            content_type="text/html", charset="utf-8", headers=_HEADERS)

    async def action(request):
        user = await user_for(request)
        if not user:
            return web.json_response({"error": "unauthorized"}, status=401, headers=_HEADERS)
        if request.match_info["action"] == "directory":
            if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 128:
                return web.json_response({"error": "invalid_request"}, status=400, headers=_HEADERS)
            try:
                payload = await request.json()
            except (ValueError, UnicodeError, RecursionError):
                return web.json_response({"error": "invalid_request"}, status=400, headers=_HEADERS)
            if payload != {}:
                return web.json_response({"error": "invalid_request"}, status=400, headers=_HEADERS)
            items = await _run(read_public_directory)
            own = user.get("restaurant_key") or ""
            return web.json_response({"items": items, "own_restaurant": own if any(
                item["key"] == own for item in items) else ""}, headers=_HEADERS)
        if request.match_info["action"] in {"bootstrap", "workdesk"}:
            response = await handle_bootstrap(request, portal_user=user,
                                              workdesk=request.match_info["action"] == "workdesk")
        else:
            response = await handle_employee_payment_summary(request, portal_user=user)
        response.headers.update(_HEADERS)
        return response

    async def media(request):
        user = await user_for(request)
        kind, ident = request.match_info["kind"], request.match_info["id"]
        if not user or len(ident) > 10 or int(ident) > 2147483647:
            return web.Response(status=404, headers=_HEADERS)
        filename = await _run(_published_media, kind, int(ident), user.get("restaurant_key"))
        if filename is None:
            return web.Response(status=404, headers=_HEADERS)
        base = upload_dir.resolve()
        path = (base / filename).resolve()
        if path.parent != base or not path.is_file():
            return web.Response(status=404, headers=_HEADERS)
        headers = {**_HEADERS, "X-Content-Type-Options": "nosniff"}
        if kind.endswith("-image"):
            mime = _IMAGE_TYPES.get(Path(filename).suffix.lower())
            if not mime:
                return web.Response(status=404, headers=_HEADERS)
            headers["Content-Type"] = mime
        else:
            headers["Content-Type"] = "application/octet-stream"
            headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(filename, safe="")
        return web.FileResponse(path, headers=headers)

    from routes.portal_staff_mobile import register_mobile_content
    register_mobile_content(app, frontend, can_open)
    app.router.add_get(PREFIX, page)
    app.router.add_post(API + "/{action:bootstrap|pay|workdesk|directory}", action)
    app.router.add_get(API + r"/media/{kind:news-image|standard-image|standard-file}/{id:[0-9]+}", media)
