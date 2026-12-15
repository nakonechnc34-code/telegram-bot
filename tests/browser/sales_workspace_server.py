"""Local-browser fixture: real portal middleware, synthetic session lookup, no Sales data."""
import os
import ssl
import subprocess
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from aiohttp import web
from multidict import CIMultiDict

from routes import portal_launch as launch, portal_original as originals
from routes.portal_session import PORTAL_COOKIE_NAME, PORTAL_HOST, PORTAL_ORIGIN

os.environ.update(WOKKER_PORTAL_PILOT="1", WOKKER_PORTAL_PRIMARY="1",
                  WOKKER_PORTAL_SESSION_SECRET="8f" * 32)
ORIGIN = "https://localhost:8891"
minute = 0
start = int(time.time())
launch.time = SimpleNamespace(time=lambda: start + 60 * minute)


async def current_user(request):
    name = request.cookies.get(PORTAL_COOKIE_NAME)
    if name not in ("a" * 43, "m." + "b" * 43, "c" * 43):
        return None
    return {"user_id": 41, "position": "Администратор" if name != "c" * 43 else "Повар",
            "is_super_admin": name != "c" * 43}


launch.get_portal_session_user = current_user
originals.get_portal_session_user = current_user


@web.middleware
async def fixture_host(request, handler):
    # The browser genuinely uses TLS, redirects and its cookie jar; translate only
    # the loopback host for the production canonical-host check.
    headers = CIMultiDict(request.headers)
    if headers.get("Origin") == ORIGIN:
        headers["Origin"] = PORTAL_ORIGIN
    return await handler(request.clone(host=PORTAL_HOST, headers=headers))


async def portal(request):
    return web.Response(text='<title>Портал Wokker</title><form method="post" action="/api/portal/launch">'
                             '<input type="hidden" name="destination" value="/sales">'
                             '<button type="submit">Sales</button></form>', content_type="text/html")


async def workspace(request):
    return await originals.original_document(request, "sales")


async def asset(request):
    name = request.match_info["name"]
    if name not in {"sales.js","sales.css","sales-v47.css","portal-module.js","portal-module.css"}:
        raise web.HTTPNotFound()
    return web.FileResponse(Path(__file__).resolve().parents[2] / "frontend" / name)


async def sales_api(request):
    if not await current_user(request):
        return web.json_response({"error":"unauthorized"}, status=401)
    if request.match_info["operation"] == "me":
        return web.json_response({"full_name":"Тестовый владелец"})
    return web.json_response({"success":True,"data":[]})


async def fixture_clock(request):
    global minute
    value = (await request.json()).get("minute")
    if type(value) is not int or value not in (0,29,31):
        raise web.HTTPBadRequest()
    minute = value
    return web.json_response({"minute": minute})


app = web.Application(middlewares=[fixture_host, launch.browser_portal_gate, originals.retire_pilot_documents])
app.router.add_get("/", portal)
app.router.add_get("/mobile", portal)
app.router.add_get("/sales{tail:/?}", workspace)
app.router.add_get(originals.SALES_WORKSPACE, workspace)
app.router.add_post("/api/portal/launch", launch.launch_module)
app.router.add_post(originals.SALES_WORKSPACE_RETURN, launch.return_from_sales)
app.router.add_post("/__fixture_clock", fixture_clock)
app.router.add_post("/api/sales/{operation:me|restaurants|dashboard}", sales_api)
app.router.add_get("/{name:[A-Za-z0-9._-]+\\.(?:js|css)}", asset)

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        cert, key = str(Path(temp) / "cert.pem"), str(Path(temp) / "key.pem")
        subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048",
                        "-subj", "/CN=localhost", "-days", "1", "-keyout", key, "-out", cert],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        web.run_app(app, host="127.0.0.1", port=8891, ssl_context=tls)
