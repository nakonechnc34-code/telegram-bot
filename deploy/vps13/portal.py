"""One private HTTPS origin. Mount the established portal and only the rehearsed routes."""
import os
from pathlib import Path
import ssl

from aiohttp import web
from services import DB, SOCKET, secret


def serve():
    dsn = f"postgresql://portal_fixture:{secret('portal')}@/{DB}?host={SOCKET}"
    os.environ.update(DATABASE_URL=dsn, ADMIN_PASSWORD="unused", WOKKER_PORTAL_PRIMARY="1",
                      WOKKER_PORTAL_PILOT="1", WOKKER_PORTAL_SESSION_SECRET=secret("session"))
    import db
    from psycopg2.pool import ThreadedConnectionPool
    from middleware.rate_limit import api_rate_middleware
    from routes import portal_pilot as pilot, portal_launch, portal_original, portal_sales, sales
    from routes.portal_session import PORTAL_HOST
    from utils.sales_overview_bridge import read_overview

    static = {"sales.css", "sales-v47.css", "sales.js", "portal-mobile.webmanifest",
              "portal-icon-192.png", "portal-icon-512.png", "portal-icon-maskable-512.png"}
    allowed = {
        "/", "/api/health", "/api/portal/launch", "/api/portal/login", "/api/portal/mobile/login",
        "/api/portal/session", "/api/portal/logout", "/api/portal/workspace", "/api/portal/mobile/workspace",
        "/api/portal/desktop/vitrine", "/api/portal/mobile/vitrine", "/api/portal/mobile/iphone-vitrine",
        "/sales", "/sales/mobile", portal_original.SALES_WORKSPACE, portal_original.SALES_WORKSPACE_RETURN,
        "/api/portal/sales/overview", "/api/portal/sales/restaurants", "/api/portal/sales/home-preview",
        "/api/sales/me", "/api/sales/restaurants", "/api/sales/dashboard",
        *pilot._ASSETS, *pilot._DESKTOP_HOLIDAY_ASSETS, *pilot._MOBILE_ASSETS,
        *("/sales/mobile" + path for path in portal_sales._MOBILE_ASSETS),
        *("/" + name for name in static),
    }

    # Only the original portal is an ingress. The legacy desktop Sales
    # decorators otherwise accept bearer sessions when the context is omitted.
    # This direct-TLS rehearsal trusts no intermediary forwarding headers.
    desktop_sales = {"/api/sales/me", "/api/sales/restaurants", "/api/sales/dashboard"}

    @web.middleware
    async def boundary(request, handler):
        if (not request.secure or request.headers.getall("Host", []) != [PORTAL_HOST]
                or request.path not in allowed
                or request.raw_path.partition("?")[0] != request.path
                or any(name.lower() == "forwarded" or name.lower().startswith("x-forwarded-")
                       for name in request.headers)):
            raise web.HTTPNotFound(headers={"Cache-Control": "no-store"})
        if ("Authorization" in request.headers
                or (request.path in desktop_sales
                    and request.headers.getall("X-Wokker-Portal", []) != ["sales"])):
            return web.json_response({"error": "Войди через рабочий портал."}, status=403,
                                     headers={"Cache-Control": "no-store"})
        result = await handler(request)
        result.headers["X-Content-Type-Options"] = "nosniff"
        result.headers["X-Frame-Options"] = "DENY"
        return result

    app = web.Application(middlewares=[boundary, api_rate_middleware, portal_launch.browser_portal_gate],
                          client_max_size=16384)
    app[portal_sales.OVERVIEW_READER] = read_overview
    if not pilot.register_portal_pilot(app):
        raise RuntimeError("no portal")

    async def pools(app):
        # No idle sync handles across an independent PG restart.
        db._pool = ThreadedConnectionPool(0, 20, dsn)
        await db.init_async_pool()
        try:
            yield
        finally:
            await db.close_async_pool()
            db.close_pool()

    async def ready(request):
        async with db.get_pool().acquire() as conn:
            await conn.fetch("SELECT token FROM web_sessions LIMIT 0")
        return web.json_response({"ready": True})

    async def home(request):
        return pilot.primary_portal_page(request)

    async def desktop(request):
        page = await portal_original.original_document(request, "sales")
        if page is None:
            raise web.HTTPForbidden()
        return page

    async def asset(request):
        return web.FileResponse(Path("frontend", request.path[1:]))

    app.cleanup_ctx.append(pools)
    app.router.add_get("/api/health", ready)
    app.router.add_get("/", home)
    app.router.add_get("/sales", desktop)
    app.router.add_get(portal_original.SALES_WORKSPACE, desktop, allow_head=False)
    app.router.add_post(portal_original.SALES_WORKSPACE_RETURN, portal_launch.return_from_sales)
    app.router.add_post("/api/portal/launch", portal_launch.launch_module)
    app.router.add_post("/api/sales/me", sales.sales_me)
    app.router.add_post("/api/sales/restaurants", sales.sales_restaurants)
    app.router.add_post("/api/sales/dashboard", sales.sales_dashboard)
    for name in static:
        app.router.add_get("/" + name, asset)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain("/keys/tls.crt", "/keys/tls.key")
    web.run_app(app, host="0.0.0.0", port=8443, ssl_context=tls, access_log=None, print=None)
