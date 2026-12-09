"""Academy adapter for the browser pilot; existing Academy routes stay independent."""
import os
import re
from pathlib import Path
from urllib.parse import quote

from aiohttp import web

from db import _run, get_conn
from routes import academy
from routes.portal_session import get_portal_session_user, is_portal_host


PREFIX = "/portal-pilot/academy"
API = "/api/portal/academy"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
ACTIONS = {
    "courses": academy.handle_academy_courses,
    "course": academy.handle_academy_course_detail,
    "submit": academy.handle_academy_submit_test,
}
_ATTACHMENT = re.compile(r"/uploads/([^\s<>\x00-\x1f]+)")


def _published_attachment(lesson_id, filename):
    with get_conn() as db, db.cursor() as cur:
        cur.execute("""SELECT l.content FROM academy_lessons l
            JOIN academy_courses c ON c.id=l.course_id
            WHERE l.id=%s AND COALESCE(c.is_published, TRUE)""", (lesson_id,))
        row = cur.fetchone()
    return bool(row and filename in _ATTACHMENT.findall(row[0] or ""))


def register_academy(app, frontend, can_open, upload_dir=None):
    if upload_dir is None:
        repository = Path(__file__).resolve().parents[1]
        upload_dir = (Path("/data") if os.path.exists("/data") else repository) / "uploads"

    async def find_user(request):
        user = await get_portal_session_user(request)
        return user if user and can_open(user, "academy") else None

    async def page(request):
        if not is_portal_host(request):
            return web.Response(status=404, headers=HEADERS)
        if await find_user(request) is None:
            return web.Response(status=303, headers={**HEADERS, "Location": "/portal-pilot"})
        return web.Response(body=(frontend / "academy.html").read_bytes(),
                            content_type="text/html", charset="utf-8", headers=HEADERS)

    async def action(request):
        user = await get_portal_session_user(request)
        if not user:
            return web.json_response({"error": "unauthorized"}, status=401, headers=HEADERS)
        if not can_open(user, "academy"):
            return web.json_response({"error": "forbidden"}, status=403, headers=HEADERS)
        response = await ACTIONS[request.match_info["action"]](request, portal_user=user)
        response.headers.update(HEADERS)
        return response

    async def attachment(request):
        if await find_user(request) is None:
            return web.Response(status=404, headers=HEADERS)
        filename = request.query.get("file", "")
        raw_id = request.match_info["lesson_id"]
        if (len(raw_id) > 18 or not 1 <= len(filename) <= 255 or
                filename in {".", ".."} or
                not re.fullmatch(r"[^/\\\s<>\x00-\x1f]+", filename)):
            return web.Response(status=404, headers=HEADERS)
        if not await _run(_published_attachment, int(raw_id), filename):
            return web.Response(status=404, headers=HEADERS)
        base = upload_dir.resolve()
        path = (base / filename).resolve()
        if path.parent != base or not path.is_file():
            return web.Response(status=404, headers=HEADERS)
        return web.FileResponse(path, headers={
            **HEADERS, "Content-Type": "application/octet-stream",
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
        })

    app.router.add_get(PREFIX, page)
    app.router.add_post(API + "/{action:courses|course|submit}", action)
    app.router.add_get(API + r"/lessons/{lesson_id:[0-9]+}/attachment", attachment)
