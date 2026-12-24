"""Desktop-superadmin vetoes shared by enabled notification channels."""
import json
import os

from aiohttp import web
from psycopg2 import errors

from db import _run, get_conn
from routes.portal_session import is_mobile_portal_session
from utils.auth_helpers import denied, get_admin_user, portal_admin_request
from utils.wokker_notification_position_policy import (
    NEWS, SCHEDULE, denial_payload, matrix_document, validate_denials,
)

from utils.wokker_notification_news_runtime import _POSITION_LOCK, position_policy_enabled
from utils.wokker_notification_contract import staff_audience

routes = web.RouteTableDef()
FLAG = "WOKKER_NOTIFICATION_POSITION_MATRIX_ADMIN"
_MAX_REVISION = 2**31 - 1


class Conflict(Exception):
    pass


def edit_matrix(actor_id, proposed=None, revision=None):
    with get_conn() as db, db.cursor() as cur:
        # Send and tap take shared; take this before the actor/account lock.
        lock = "pg_advisory_xact_lock" if proposed is not None else "pg_advisory_xact_lock_shared"
        cur.execute("SELECT pg_catalog." + lock + "(%s,%s)", _POSITION_LOCK)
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
        unified = os.getenv("WOKKER_NOTIFICATION_UNIFIED") == "1"
        windows = {}
        if unified:
            cur.execute("SELECT FROM public.control_guest_identity_history WHERE user_id=%s", (actor_id,))
            if cur.fetchone() is not None:
                raise PermissionError()
            cur.execute("SELECT kind,channel FROM wokker_work.windows() ORDER BY channel")
            for kind, channel in cur.fetchall():
                windows.setdefault(kind, []).append(channel)
        news_active = False
        if position_policy_enabled() or unified:
            cur.execute("""SELECT EXISTS (SELECT FROM wokker_push_policy.news_rollout
                          WHERE singleton AND activated_at<=clock_timestamp())""")
            news_active = cur.fetchone()[0] is True
        if proposed is not None and proposed != current:
            if news_active:
                resumed = [(key,) for key, kind in sorted(set(current)-set(proposed)) if kind == NEWS]
                if resumed:
                    cur.executemany("""INSERT INTO wokker_push_policy.news_position_resume
                         (position_key,allow_after) VALUES (%s,clock_timestamp())
                         ON CONFLICT(position_key) DO UPDATE SET allow_after=greatest(
                            wokker_push_policy.news_position_resume.allow_after,EXCLUDED.allow_after)""", resumed)
            if version == _MAX_REVISION:
                raise Conflict()
            cur.execute("DELETE FROM wokker_push_policy.position_denials")
            if proposed:
                cur.executemany("INSERT INTO wokker_push_policy.position_denials(position_key,kind) VALUES (%s,%s)", proposed)
            version += 1
            cur.execute("""UPDATE wokker_push_policy.position_matrix SET revision=%s
                           WHERE singleton IS TRUE""", (version,))
            details = json.dumps({"draft": not (news_active or unified), "revision": version, "before": denial_payload(current),
                                  "after": denial_payload(proposed)}, ensure_ascii=False, separators=(",",":"))
            cur.execute("""INSERT INTO public.admin_audit(admin_id,action,target_type,target_id,details)
                           VALUES (%s,'notification_position_matrix','notification_policy','positions',%s)""",
                        (actor_id, details))
            current = proposed
        doc = matrix_document(version, current, news_policy_active=news_active)
        if unified:
            doc.update(unified=True, draft=False)
            for item in doc["kinds"]:
                if item["key"] in (NEWS, SCHEDULE):
                    channels = ["Android" if c == "android" else "iPhone" for c in windows.get(item["key"], [])]
                    if staff_audience(os.environ):
                        item["status"] = ("Окно для сотрудников · " + ", ".join(channels)
                                          if channels else "Окно для сотрудников закрыто")
                    else:
                        item["status"] = "Окно пилота · " + ", ".join(channels) if channels else "Пилот закрыт"
        return doc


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
