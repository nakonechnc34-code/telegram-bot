"""Orders inside the web pilot, using only the corporate portal cookie."""
from aiohttp import web

from routes.procurement import handle as handle_order
from routes import procurement_invoice_http
from routes.portal_session import get_portal_session_user, is_portal_host
from utils.portal_policy import Role

PREFIX = "/portal-pilot/orders"
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_ROLES = {Role.OWNER, Role.MANAGER, Role.TERRITORY}


def orders_role_allowed(role):
    return role in _ROLES


def register_orders(app, frontend, can_open):
    async def page(request):
        if not is_portal_host(request):
            return web.Response(status=404, headers=_HEADERS)
        user = await get_portal_session_user(request)
        if not user or not can_open(user, "orders"):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/portal-pilot"})
        html = (frontend / "procurement.html").read_text(encoding="utf-8").replace(
            '<section id="login" class="card entry">',
            '<section id="login" class="card entry" hidden>', 1,
        )
        if await procurement_invoice_http.link_allowed(request,user):
            html = html.replace('<main>', '<main><a class="bare" href="/portal-pilot/orders/invoices">Накладные</a>', 1)
        return web.Response(text=html, content_type="text/html", headers=_HEADERS)

    async def action(request):
        user = await get_portal_session_user(request)
        if not user:
            return web.json_response({"error": "Войди через рабочий портал."},
                                     status=401, headers=_HEADERS)
        if not can_open(user, "orders"):
            return web.json_response({"error": "Доступ запрещён."},
                                     status=403, headers=_HEADERS)
        return await handle_order(request, portal_user=user)

    app.router.add_get(PREFIX, page)
    app.router.add_post("/api/portal/orders/{action}", action)
    procurement_invoice_http.register(app,frontend,can_open)
