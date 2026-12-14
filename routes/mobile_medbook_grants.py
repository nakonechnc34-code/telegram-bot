"""Owner-only desktop workflow for one mobile Medical Books access grant."""
import os
import re

from aiohttp import web
from psycopg2.extras import RealDictCursor

from db import _run, get_conn
from routes.mobile_medbooks import _PERMISSION
from routes.portal_session import is_mobile_portal_session, is_portal_same_origin
from utils.auth_helpers import get_admin_user, portal_admin_request

routes = web.RouteTableDef()
_MAX_SAFE_ID = (1 << 53) - 1
_MAX_REV = (1 << 63) - 1


def management_enabled():
    return os.getenv("WOKKER_MOBILE_MEDBOOK_GRANTS_ENABLED") == "1"


def response(value, status=200):
    return web.json_response(value, status=status, headers={
        "Cache-Control":"no-store, private", "Referrer-Policy":"no-referrer",
    })


def _apply(actor, target, save=False, enabled=False, revision=None):
    if actor == target:
        return 403, {"error":"forbidden"}
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        if save:
            cur.execute("SELECT pg_advisory_xact_lock(764250964)")
            # Coordinate with medbook edits and all concurrent owner grants.
            cur.execute("SELECT user_id FROM users WHERE user_id = ANY(%s) ORDER BY user_id FOR UPDATE",
                        ([actor, target],))
        cur.execute("""SELECT login,position,is_admin,is_super_admin,is_fired
                       FROM users WHERE user_id=%s FOR SHARE""", (actor,))
        owner = cur.fetchone()
        if (not owner or not owner["login"] or owner["is_fired"] or owner["is_super_admin"] is not True
                or " ".join((owner["position"] or "").casefold().split()) == "тайный гость"):
            return 403, {"error":"forbidden"}
        cur.execute("""SELECT login,is_admin,is_super_admin,is_fired,wokker_specialist_position(position) AS exact_role,
                       mobile_medbook_grant_revision AS revision, permissions->%s AS grant,
                       jsonb_typeof(coalesce(permissions,'{}'::jsonb)) AS permission_type
                       FROM users WHERE user_id=%s FOR SHARE""", (_PERMISSION, target))
        row = cur.fetchone()
        if not row:
            return 404, {"error":"unavailable"}
        if save and revision != row["revision"]:
            return 409, {"error":"medbook_grant_reload_required"}
        # Exactly one active canonical record; don't accept ambiguous aliases.
        cur.execute("""SELECT count(*) AS active FROM positions
                       WHERE NOT is_archived AND wokker_specialist_position(name)""")
        if (not row["login"] or row["is_fired"] or row["is_admin"] or row["is_super_admin"]
                or row["permission_type"] != "object" or not row["exact_role"] or cur.fetchone()["active"] != 1):
            return 404, {"error":"unavailable"}
        if save and enabled != (row["grant"] is True):
            if enabled:
                cur.execute("""UPDATE users SET permissions=jsonb_set(
                              coalesce(permissions,'{}'::jsonb),ARRAY[%s]::text[],'true'::jsonb,true)
                              WHERE user_id=%s RETURNING mobile_medbook_grant_revision AS revision""",
                            (_PERMISSION,target))
            else:
                cur.execute("""UPDATE users SET permissions=permissions - %s
                               WHERE user_id=%s RETURNING mobile_medbook_grant_revision AS revision""",
                            (_PERMISSION,target))
            row.update(cur.fetchone())
            row["grant"] = enabled
            cur.execute("""INSERT INTO mobile_medbook_grant_audit (actor_user_id,target_user_id,action)
                           VALUES (%s,%s,%s)""", (actor,target,"granted" if enabled else "revoked"))
        return 200, {"enabled":row["grant"] is True, "revision":str(row["revision"])}


@routes.post("/api/admin/mobile-medbook-grant/{operation:read|save}")
async def handle(request):
    if not management_enabled():
        return response({"error":"unavailable"},404)
    if (not portal_admin_request(request) or not is_portal_same_origin(request)
            or is_mobile_portal_session(request)):
        return response({"error":"forbidden"},403)
    owner, error = await get_admin_user(request)
    if error or not owner or owner.get("is_super_admin") is not True:
        return response({"error":"forbidden"},403)
    save = request.match_info["operation"] == "save"
    if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 256:
        return response({"error":"invalid_request"},400)
    try:
        body = await request.json()
    except (ValueError, UnicodeError, RecursionError):
        return response({"error":"invalid_request"},400)
    if (not isinstance(body,dict) or set(body) != ({"user_id","enabled","revision"} if save else {"user_id"})
            or type(body.get("user_id")) is not int or not 0 < body["user_id"] <= _MAX_SAFE_ID):
        return response({"error":"invalid_request"},400)
    revision = body.get("revision")
    if save and (type(body.get("enabled")) is not bool or not isinstance(revision,str)
                 or not re.fullmatch(r"0|[1-9][0-9]{0,18}",revision) or int(revision) > _MAX_REV):
        return response({"error":"invalid_request"},400)
    status, payload = await _run(_apply,owner["user_id"],body["user_id"],save,
                                 body.get("enabled"),int(revision) if save else None)
    return response(payload,status)
