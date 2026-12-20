"""Opt-in desktop-superadmin editor; deliberately not wired to dispatch."""
import json
import os

from aiohttp import web
from psycopg2 import errors

from db import _run, get_conn
from routes.portal_session import is_mobile_portal_session
from utils.auth_helpers import denied, get_admin_user, portal_admin_request
from utils.wokker_notification_position_policy import (
    denial_payload, matrix_document, validate_denials,
)

routes = web.RouteTableDef()
FLAG = "WOKKER_NOTIFICATION_POSITION_MATRIX_ADMIN"
_MAX_REVISION = 2**31 - 1


class Conflict(Exception):
    pass


def edit_matrix(actor_id, proposed=None, revision=None):
    with get_conn() as db, db.cursor() as cur:
        # Keep editor and role revocation ordered within one database transaction.
        cur.execute("""SELECT 1 FROM public.users WHERE user_id=%s AND is_super_admin IS TRUE
                       AND NOT COALESCE(is_fired,FALSE)
                       AND lower(btrim(COALESCE(position,''))) <> 'тайный гость' FOR SHARE""", (actor_id,))
        if cur.fetchone() is None:
            raise PermissionError()
        # Always read/write policy state under the singleton lock. The number of rows is bounded.
        cur.execute("""SELECT revision FROM wokker_push_policy.position_matrix
                       WHERE singleton IS TRUE """ + ("FOR UPDATE" if proposed is not None else "FOR SHARE"))
        row = cur.fetchone()
        if row is None:
            raise RuntimeError("position matrix singleton not installed")
        version = row[0]
        if proposed is not None and revision != version:
            raise Conflict()
        cur.execute("""SELECT position_key,kind FROM wokker_push_policy.position_denials
                       ORDER BY position_key,kind""")
        current = tuple(cur.fetchall())
        if proposed is not None and proposed != current:
            if version == _MAX_REVISION:
                raise Conflict()
            cur.execute("DELETE FROM wokker_push_policy.position_denials")
            if proposed:
                cur.executemany("INSERT INTO wokker_push_policy.position_denials(position_key,kind) VALUES (%s,%s)", proposed)
            version += 1
            cur.execute("""UPDATE wokker_push_policy.position_matrix SET revision=%s
                           WHERE singleton IS TRUE""", (version,))
            details = json.dumps({"draft": True, "revision": version, "before": denial_payload(current),
                                  "after": denial_payload(proposed)}, ensure_ascii=False, separators=(",",":"))
            cur.execute("""INSERT INTO public.admin_audit(admin_id,action,target_type,target_id,details)
                           VALUES (%s,'notification_position_matrix','notification_policy','positions',%s)""",
                        (actor_id, details))
            current = proposed
        return matrix_document(version, current)


def result(body, status=200):
    return web.json_response(body, status=status, headers={"Cache-Control": "no-store"})


def parse_update(body):
    if (not isinstance(body, dict) or set(body) != {"revision", "denied"}
            or type(body["revision"]) is not int or not 0 <= body["revision"] <= _MAX_REVISION):
        raise ValueError("invalid_matrix")
    return validate_denials(body["denied"]), body["revision"]


@routes.post("/api/admin/notification-positions/{operation:read|save}")
async def handle_matrix(request):
    if os.getenv(FLAG) != "1":
        return result({"error":"notification_matrix_unavailable"},404)
    if not portal_admin_request(request) or is_mobile_portal_session(request):
        return result({"error":"forbidden"},403)
    admin, err = await get_admin_user(request)
    if err:
        response = denied(err)
        response.headers["Cache-Control"] = "no-store"
        return response
    if not admin or admin.get("is_super_admin") is not True:
        return result({"error":"forbidden"},403)
    try:
        proposed = revision = None
        if request.match_info["operation"] == "save":
            if (request.content_type != "application/json" or request.content_length is None
                    or not 0 < request.content_length <= 4096):
                raise ValueError("invalid_matrix")
            proposed, revision = parse_update(await request.json())
        return result({"data":await _run(edit_matrix, admin["user_id"], proposed, revision)})
    except ValueError:
        return result({"error":"invalid_matrix"},400)
    except Conflict:
        return result({"error":"matrix_conflict"},409)
    except PermissionError:
        return result({"error":"forbidden"},403)
    except (errors.UndefinedTable, errors.InvalidSchemaName, errors.InsufficientPrivilege, RuntimeError):
        return result({"error":"notification_matrix_unavailable"},503)
