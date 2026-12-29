"""Explicit owner-only migration /data aggregates, default OFF."""
import asyncio
import os

from aiohttp import web
from db import get_conn
from config import SESSION_TTL_DAYS
from routes.portal_session import is_mobile_portal_session,is_portal_same_origin,_request_db_key
from utils.auth_helpers import portal_admin_request
from utils.migration_data_inventory import inspect_inventory

routes=web.RouteTableDef()
FLAG="WOKKER_MIGRATION_DATA_INVENTORY_ENABLED"
PATH="/api/admin/migration/data-inventory"


def _reply(data,status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store"})


def _owner_session(key):
    if not isinstance(key,str) or len(key)!=64:
        return "unauthorized"
    # Same keyed browser-cookie digest, expiry and live owner predicates as
    # portal auth, but deliberately no SELECT * or session touch/UPDATE in this
    # metadata-only endpoint. No legacy bearer fallback and no account details.
    with get_conn() as db:
        try:
            with db.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cur.execute("SET LOCAL statement_timeout='2s'")
                cur.execute("SET LOCAL lock_timeout='1s'")
                cur.execute("""SELECT CASE WHEN u.is_super_admin IS TRUE
                    AND NOT COALESCE(u.is_fired,FALSE)
                    AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'
                    THEN 'owner' ELSE 'forbidden' END
                    FROM public.web_sessions s JOIN public.users u ON u.user_id=s.user_id
                    WHERE s.token=%s AND s.last_used_at>NOW()-%s*INTERVAL '1 day'""",
                    (key,SESSION_TTL_DAYS))
                row=cur.fetchone()
                return row[0] if row is not None else "unauthorized"
        finally:
            db.rollback()


@routes.post(PATH)
async def inventory(request):
    if os.getenv(FLAG)!="1":
        return _reply({"error":"migration_inventory_unavailable"},404)
    from routes.portal_pilot import primary_enabled
    if (not portal_admin_request(request) or not primary_enabled(request)
            or not is_portal_same_origin(request) or is_mobile_portal_session(request)):
        return _reply({"error":"forbidden"},403)
    key=_request_db_key(request)
    if key is None:
        return _reply({"error":"unauthorized"},401)
    try:
        if request.content_type!="application/json" or request.content_length is None or not 0<request.content_length<=32:
            return _reply({"error":"invalid_request"},400)
        if await request.json()!={}:
            return _reply({"error":"invalid_request"},400)
    except Exception:
        return _reply({"error":"invalid_request"},400)
    try:
        state=await asyncio.wait_for(asyncio.to_thread(_owner_session,key),timeout=4)
        if state!="owner":
            return _reply({"error":"unauthorized" if state=="unauthorized" else "forbidden"},
                          401 if state=="unauthorized" else 403)
        result=await asyncio.wait_for(asyncio.to_thread(inspect_inventory),timeout=5)
        if os.getenv(FLAG)!="1":
            return _reply({"error":"migration_inventory_unavailable"},404)
        state=await asyncio.wait_for(asyncio.to_thread(_owner_session,key),timeout=4)
        if state!="owner":
            return _reply({"error":"unauthorized" if state=="unauthorized" else "forbidden"},
                          401 if state=="unauthorized" else 403)
        if os.getenv(FLAG)!="1":
            return _reply({"error":"migration_inventory_unavailable"},404)
        return _reply({"data":result})
    except Exception:
        # Never disclose paths, entry names, storage errors, credentials or body.
        return _reply({"error":"migration_inventory_unavailable"},503)
