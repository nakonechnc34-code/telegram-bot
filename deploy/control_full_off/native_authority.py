"""Private-only exact native request context. No browser / bearer authority."""
from dataclasses import dataclass
from aiohttp import web
import hashlib,json,re
PRIVATE=web.AppKey("control_private_sidecar",bool)
POOL=web.AppKey("control_private_pool",object)
AUTH=web.AppKey("control_private_authority",object)
SENTINEL="CONTROL_NATIVE_PRIVATE_FORM_V1"
FIELDS=frozenset({"user_id","login","full_name","position","is_admin","is_super_admin","is_blocked","is_fired","permissions","restaurant_key","additional_restaurant_keys","office_employee"})
def canonical(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def is_private(req):
    app=getattr(req,"app",None)
    return app is not None and hasattr(app,"get") and app.get(PRIVATE) is True
def pool_for(app):
    if app is not None and hasattr(app,"get") and app.get(PRIVATE) is True:
        if POOL not in app:raise RuntimeError("HOLD missing private pool")
        return app[POOL]
    return None
def need(ok):
    if not ok:raise RuntimeError("HOLD_CONTROL_NATIVE_AUTHORITY")
@dataclass(frozen=True)
class Authority:
    user: dict
    client: str
    scope: tuple|None
    pin: str
def authorize(user,client,restaurant_keys):
    # Resolver is local worker authority; no user projection enters from wire.
    from routes.control import control_allowed,portal_control_desktop_allowed,is_mystery_guest
    from routes.portal_control_mobile import executor_kind
    need(type(user)is dict and set(user)<=FIELDS and type(user.get("user_id"))is int and user["user_id"]>0
         and user.get("is_blocked") is not True and user.get("is_fired") is not True
         and not is_mystery_guest(user) and control_allowed(user))
    need(client in ("desktop","mobile"))
    keys=None
    if restaurant_keys is not None:
        need(type(restaurant_keys) in (tuple,list) and len(restaurant_keys)<=500 and all(type(k)is str and 0<len(k)<=128 for k in restaurant_keys) and len(set(restaurant_keys))==len(restaurant_keys))
        keys=tuple(sorted(restaurant_keys))
    local=dict(user,control_client_kind=client)
    if client=="desktop":
        need(portal_control_desktop_allowed(user) and keys is None)
    else:
        kind=executor_kind(user);need(kind in ("owner","territory","own","network"))
        local["control_portal_bound"]=True
        if kind=="owner":need(keys is None)
        else:
            need((keys is not None)==(kind in ("territory","own")))
            if kind=="own":need(set(keys)<= {user.get("restaurant_key")})
            local.update(control_portal_audit_only=True,control_portal_execution_kind=kind,control_portal_execution_scope=list(keys) if keys is not None else None)
    pin=hashlib.sha256(canonical({"principal":user,"client":client,"scope":keys})).hexdigest()
    return Authority(local,client,keys,pin)
def private_user(request,session_digest=None):
    if not is_private(request) or AUTH not in request:return None
    if session_digest not in (None,SENTINEL):return None
    a=request[AUTH]
    from routes.control import MOBILE_PATHS,EXECUTION_PATHS,portal_audit_only
    from routes.portal_control_mobile import AUDIT_PATHS
    if a.client=="mobile":
        if request.path not in MOBILE_PATHS:return None
        if portal_audit_only(a.user) and request.path not in AUDIT_PATHS:return None
    elif request.path in EXECUTION_PATHS:return None
    return dict(a.user)
async def private_form(request):
    if not is_private(request) or not private_user(request) or request.content_type!="application/x-www-form-urlencoded" or not 0<(request.content_length or 0)<=1024:return None
    from routes.control import receipt_id
    try:
        body=await request.post()
        if len(body)!=3 or set(body)!={"id","kind","session_hint"} or any(len(body.getall(k))!=1 for k in body):return None
        a=request[AUTH];kind=body["kind"]
        if kind not in (a.client,"control-mobile") or (kind=="control-mobile" and a.client!="mobile"):return None
        # The native gateway must verify the browser form against the native session
        # before signing the exact body. This field is never accepted as auth here.
        if not isinstance(body["session_hint"],str) or not 1<=len(body["session_hint"])<=64:return None
        return SENTINEL,a.client,receipt_id(body["id"])
    except (ValueError,TypeError,KeyError):return None
