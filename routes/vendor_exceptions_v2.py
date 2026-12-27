"""OFF-gated owner-only read-only V2 review exception projection.

No actual source, send/claim endpoint, worker, startup migration or V1 change.
Only registered by explicit feature flag at application startup.
"""
from datetime import datetime,timezone
import hmac
import json
from pathlib import Path

from aiohttp import web
from psycopg2 import Error as DatabaseError

from db import _run
from routes import vendor_reviews as old_owner
from routes.portal_session import is_portal_same_origin
from utils import vendor_v2_reader_db as reader
from labs import vendor_v2_protocol as v2
from labs import vendor_v2_exception_projection as projection

ROOT=Path(__file__).resolve().parents[1]/"routes"/"vendor_v2_assets"
PAGE="/admin/vendor-exceptions-v2"
API="/api/admin/vendor-exceptions-v2/read"
routes=web.RouteTableDef()


def mount(app):
    """No route/asset mount unless explicit flag; handlers also fail closed."""
    if reader.enabled():app.add_routes(routes)


def _reply(data,status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})


def _filters(body):
    if type(body) is not dict or set(body)!={"route","state","limit"}:raise ValueError
    route,state,limit=body["route"],body["state"],body["limit"]
    if route is not None and (type(route) is not str or len(route)>32):raise ValueError
    if state is not None and state not in ("pending_unclaimed","attempted","unconfirmed","unknown_result","unqualified_witness","inconsistent"):raise ValueError
    if type(limit) is not int or not 1<=limit<=projection.MAX_PAGE:raise ValueError
    return {"route":route,"state":state,"limit":limit}


def _owner(key,uid):
    if not reader.enabled():raise PermissionError
    # Actual existing exact portal owner/session guard, no client owner input.
    old_owner.verify_identity(key,uid)
    if old_owner.owner()!=uid:raise PermissionError
    return uid


def read(key,uid,filters,now=None):
    _owner(key,uid) # before any V2 secret/config/DB read
    sealed=reader.seal_config()
    seal,sig,seal_key,selector_key,fingerprint=sealed
    def verify(session):
        if not isinstance(session,str) or not hmac.compare_digest(session,key):raise PermissionError
        return _owner(key,uid)
    with reader.connection() as (db,attest):
        result=projection.read_owner_exceptions(db,key,verify,selector_key,seal,sig,seal_key,
            now or datetime.now(timezone.utc),attest=attest,**filters)
    # Detect file/key/config revocation or drift before returning any result.
    latest=reader.seal_config()
    if not (hmac.compare_digest(fingerprint,latest[4]) and hmac.compare_digest(seal_key,latest[2])
            and hmac.compare_digest(selector_key,latest[3])):raise reader.Unavailable
    _owner(key,uid)
    # No result is a manual action capability.
    return result


@routes.post(API)
async def read_route(request):
    if not reader.enabled():return _reply({"error":"unavailable"},404)
    if not is_portal_same_origin(request):return _reply({"error":"forbidden"},403)
    try:
        key,uid=old_owner.request_identity(request)
        if request.content_type!="application/json":raise ValueError
        raw=bytearray()
        async for part in request.content.iter_chunked(1024):
            raw.extend(part)
            if len(raw)>2048:raise ValueError
        filters=_filters(json.loads(raw,object_pairs_hook=old_owner.unique_pairs))
        return _reply(await _run(read,key,uid,filters))
    except PermissionError:return _reply({"error":"forbidden"},403)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):return _reply({"error":"invalid_input"},400)
    except v2.Reject:return _reply({"error":"conflict_or_not_ready"},409)
    except (DatabaseError,reader.Unavailable):return _reply({"error":"database_unavailable"},503)


async def _asset(request,name):
    if not reader.enabled():raise web.HTTPNotFound()
    try:
        key,uid=old_owner.request_identity(request)
        await _run(_owner,key,uid)
    except PermissionError:raise web.HTTPNotFound()
    except DatabaseError:raise web.HTTPServiceUnavailable()
    return web.FileResponse(ROOT/name,headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})


@routes.get(PAGE)
async def page(request):return await _asset(request,"index.html")


@routes.get(PAGE+".css")
async def css(request):return await _asset(request,"page.css")


@routes.get(PAGE+".js")
async def script(request):return await _asset(request,"page.js")
