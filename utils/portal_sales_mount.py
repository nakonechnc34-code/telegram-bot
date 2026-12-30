"""Explicit fixture-only attachment to the existing portal; never environment-activated."""
import inspect
import os

from routes import portal_launch, portal_original, portal_pilot, portal_sales, portal_session, sales


def route_inventory(app):
    """Complete registered HTTP inventory, including legacy/native and other modules."""
    return tuple(sorted((r.method, r.resource.canonical) for r in app.router.routes()))


def mount_fixture_reader(app, reader):
    """Validate the real entrypoint before attaching the isolated read-only fixture.

    Not a production switch: the normal application never invokes this function.
    Production needs a separately qualified source/reader, trust boundary and approval.
    """
    if (app.frozen or portal_sales.OVERVIEW_READER in app
            or not inspect.iscoroutinefunction(reader)
            or not portal_pilot.pilot_enabled()
            or os.getenv("WOKKER_PORTAL_PRIMARY") != "1"):
        raise RuntimeError("Закрытая репетиция Sales: несовместимая конфигурация портала.")
    middleware = tuple(app.middlewares)
    if (portal_launch.browser_portal_gate not in middleware
            or portal_original.retire_pilot_documents not in middleware
            or middleware.index(portal_launch.browser_portal_gate) >=
            middleware.index(portal_original.retire_pilot_documents)):
        raise RuntimeError("Закрытая репетиция Sales: нет исходной границы входа.")
    registered = {(r.method, r.resource.canonical): r.handler for r in app.router.routes()}
    exact_handlers = {
        ("POST", "/api/portal/launch"): portal_launch.launch_module,
        ("GET", "/api/portal/session"): portal_session.handle_portal_session,
        ("POST", "/api/portal/logout"): portal_session.handle_portal_logout,
        ("POST", "/api/sales/dashboard"): sales.sales_dashboard,
    }
    required = {
        ("GET", "/"), ("GET", "/employer"), ("GET", "/admin"),
        ("GET", "/control"), ("GET", "/schedule"), ("GET", "/timesheet"),
        ("GET", "/sales"), ("GET", portal_original.SALES_WORKSPACE),
        ("GET", "/sales/mobile"),
        ("POST", "/api/portal/login"), ("POST", "/api/portal/mobile/login"),
        ("POST", "/api/portal/sales/{operation}"),
        ("POST", "/api/sales/android-mobile/{operation}"),
    }
    if (not required <= registered.keys()
            or any(registered.get(key) is not handler for key, handler in exact_handlers.items())):
        raise RuntimeError("Закрытая репетиция Sales: маршруты исходного портала не совпадают.")
    app[portal_sales.OVERVIEW_READER] = reader
