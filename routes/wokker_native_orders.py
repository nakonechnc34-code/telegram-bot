"""Native Orders commands with the same transactional business rules as the portal."""
import json

import db
from aiohttp import web
from routes import procurement
from routes.portal_access import role_for
from utils.portal_policy import Role

ACTION_FIELDS = {
    "owner_queue": (frozenset(), frozenset({"offset"})),
    "setup": (frozenset(), frozenset()),
    "history": (frozenset(), frozenset({"offset"})),
    "supplier_choices": (frozenset({"restaurant", "date"}), frozenset()),
    "form": (frozenset({"restaurant", "date", "supplier"}), frozenset({"batch"})),
    "submit": (frozenset({"restaurant", "date", "supplier", "quantities", "version", "replacement_of"}),
               frozenset()),
}
MAX_BODY = 160000
NO_CACHE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def manager_position(position):
    return " ".join((position or "").casefold().split()) == "управляющий сменой"


def queue_reader(account):
    if not account or account.get("is_fired"):
        return None
    role = role_for(account.get("position"), account.get("is_super_admin") is True)
    return role if role in (Role.OWNER, Role.TERRITORY) else None


async def dispatch_order(conn, account, action, body):
    # 'owner_queue' is the existing 0.1.5 wire name for a read-only
    # territorial summary. It never gives the caller an owner role.
    if action == "owner_queue":
        reader = queue_reader(account)
        if not reader or not isinstance(body, dict) or set(body) - {"offset"}:
            raise procurement.denied()
        actor = await conn.fetchrow(
            "SELECT position,is_super_admin,is_fired FROM users WHERE user_id=$1 FOR SHARE",
            account["user_id"])
        if queue_reader(actor) is not reader:
            raise procurement.denied()
        configure, territory, _ = await procurement.access(
            conn, account["user_id"], from_portal=True, lock=reader is Role.TERRITORY)
        if bool(configure) != (reader is Role.OWNER):
            raise procurement.denied()
        offset = procurement.integer(body.get("offset", 0), 0, 100000)
        if not territory:
            return {"orders": [], "next_offset": None, "assigned": False}
        result = await procurement.territory_queue(
            conn, account["user_id"], {"status": "all", "offset": offset}, territory,
            current_only=reader is Role.TERRITORY)
        return {"orders": [{key: row[key] for key in ("name", "date", "status", "received", "missing_count")}
                           for row in result["orders"]],
                "next_offset": result["next_offset"], "assigned": True}
    if action not in ACTION_FIELDS or account.get("is_super_admin") is True or not manager_position(account.get("position")):
        raise procurement.denied()
    required, optional = ACTION_FIELDS[action]
    if not isinstance(body, dict) or not required <= body.keys() <= required | optional:
        raise ValueError()
    uid = account["user_id"]
    # Recheck title inside the transaction; hold it stable across submit.
    actor = await conn.fetchrow(
        "SELECT position,is_fired FROM users WHERE user_id=$1" +
        (" FOR SHARE" if action == "submit" else ""), uid)
    if not actor or actor["is_fired"] or not manager_position(actor["position"]):
        raise procurement.denied()
    if action == "setup":
        _, _, own = await procurement.access(conn, uid, from_portal=True)
        if not own:
            raise procurement.denied()
        return {"restaurants": [{"key": row["key"], "name": row["name"]} for row in own],
                "today": procurement.today().isoformat()}
    # No generic privileged actions and no role/scope assertions from Android.
    if action == "supplier_choices":
        body = {**body, "detail": True}
    return await procurement.operation(conn, uid, action, body, from_portal=True)


async def serve_order(request, account):
    action = request.match_info.get("action")
    if action not in ACTION_FIELDS:
        return web.json_response({"error": "not_found"}, status=404, headers=NO_CACHE)
    if request.content_type != "application/json":
        return web.json_response({"error": "invalid_json"}, status=400, headers=NO_CACHE)
    try:
        raw = bytearray()
        async for part in request.content.iter_chunked(16384):
            raw.extend(part)
            if len(raw) > MAX_BODY:
                raise procurement.OrderError("Слишком большой запрос.", 413)
        body = json.loads(raw)
        async with db.get_pool(request.app).acquire() as conn:
            async with conn.transaction():
                data = await dispatch_order(conn, account, action, body)
        return web.json_response({"data": data}, headers=NO_CACHE)
    except procurement.OrderError as exc:
        return web.json_response({"error": str(exc)}, status=exc.status, headers=NO_CACHE)
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        return web.json_response({"error": "Проверьте заполнение формы."}, status=400, headers=NO_CACHE)
