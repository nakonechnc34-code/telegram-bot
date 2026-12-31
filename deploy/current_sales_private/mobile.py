"""Server-owned current-only variant of the original /sales/mobile route."""
from routes.portal_sales import CURRENT_ONLY_MOBILE,CurrentOnlyMobile,MOBILE
from deploy.central_entry_off import gate
from deploy.current_sales_private import route
from deploy.current_sales_private.contract import PortalBinding,need


def mount(app,binding=None):
    if binding is None:return
    need(type(binding) is PortalBinding and CURRENT_ONLY_MOBILE not in app
         and not any(r.resource.canonical==MOBILE for r in app.router.routes()))
    binding.current()
    route.mount(app,binding)
    app[CURRENT_ONLY_MOBILE]=CurrentOnlyMobile(
        authorize=lambda req:route.authorized(req,binding),
        boundary=gate.boundary,current=binding.current)


def verify_private_routes(app):
    """Call after gateway registration, before start. No legacy fallback."""
    need(CURRENT_ONLY_MOBILE in app)
    paths={r.resource.canonical for r in app.router.routes()}
    need(MOBILE in paths and route.PATH in paths
         and not any(p.startswith(("/api/sales","/api/portal/sales","/portal-pilot/sales"))
                     or p in ("/sales","/sales/workspace") for p in paths))
