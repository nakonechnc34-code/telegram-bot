"""Read-only mobile projections of published content and permitted work data."""
from calendar import monthrange
from datetime import datetime, timedelta
from html import unescape
import re
from zoneinfo import ZoneInfo

import bleach
from aiohttp import web

import db
from routes.mobile_auth import PREFIX, reply
from routes.timesheet import _sync_approved_reports
from utils.mobile_access import capabilities, restaurant_rows, role_for, workspace_sections
from utils.mobile_sessions import resolve_mobile_user

routes = web.RouteTableDef()
ACTIVE_RESTAURANT = """COALESCE(r.force_status,'open') <> 'closed'
    AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'"""


def _text(markup, limit):
    text = re.sub(r"</(?:p|li|div)\s*>|<br\s*/?>", "\n", markup or "", flags=re.I)
    return unescape(bleach.clean(text, tags=[], strip=True)).strip()[:limit]


async def _published(conn, kind, scope):
    # The table and field selection are internal, never request input.
    if kind == "news":
        table, fields, limit = "news", "NULL::text AS category", 3
    else:
        table, fields, limit = "standards", "left(c.category,100) AS category", 40
    rows = await conn.fetch(f"""
        SELECT left(c.title,200) AS title,left(c.body,10000) AS body,c.created_at,{fields}
        FROM {table} c LEFT JOIN restaurants r ON r.key=c.restaurant_key
        WHERE c.status='published' AND
          (NULLIF(c.restaurant_key,'') IS NULL OR
           ({ACTIVE_RESTAURANT} AND r.key=ANY($1::text[])))
        ORDER BY c.created_at DESC NULLS LAST,c.id DESC LIMIT $2
    """, scope, limit)
    return [{"title": row["title"], "body": _text(row["body"], 400 if kind == "news" else 3000),
             "date": row["created_at"].isoformat() if row["created_at"] else None,
             "category": row["category"]} for row in rows]


async def _directory(conn, *, current=True):
    return await conn.fetch("""
        SELECT key,name,address,territory_manager_id FROM restaurants
        WHERE NOT $1 OR COALESCE(force_status,'open') <> 'closed' ORDER BY sort,name,key
    """, current)


def _rest_response(rows):
    return [{"name": row["name"], "address": row["address"] or ""} for row in rows]


async def _team(conn, scope, user_id, *, count=False):
    where = """
        FROM users u WHERE u.restaurant_key=ANY($1::text[]) AND u.user_id<>$2
          AND NOT COALESCE(u.is_fired,false) AND NOT COALESCE(u.is_admin,false)
          AND NOT COALESCE(u.is_super_admin,false) AND u.login IS NOT NULL
          AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'
    """
    if count:
        return await conn.fetchval("SELECT count(*) " + where, scope, user_id)
    rows = await conn.fetch(
        "SELECT u.full_name AS name,u.position,u.restaurant_key " + where
        + " ORDER BY u.full_name,u.user_id LIMIT 100", scope, user_id,
    )
    return rows


async def _activity(conn, scope, user_id):
    tasks = await conn.fetch(f"""
        SELECT t.description AS title,t.status,t.critical,t.due_at,r.name AS restaurant
        FROM control_tasks t JOIN control_checks c ON c.id=t.check_id
        JOIN restaurants r ON r.key=c.restaurant_key
        WHERE {ACTIVE_RESTAURANT} AND r.key=ANY($1::text[])
          AND t.assignee_id=$2 AND t.status<>'closed' AND t.report_active
          AND c.report_state='active' AND c.guest_id IS NULL
        ORDER BY t.critical DESC,t.due_at NULLS LAST,t.id DESC LIMIT 8
    """, scope, user_id)
    notifications = await conn.fetch(f"""
        SELECT n.event_kind AS kind,n.created_at,n.read_at IS NOT NULL AS read,r.name AS restaurant
        FROM control_notifications n JOIN restaurants r ON r.key=n.restaurant_key
        WHERE {ACTIVE_RESTAURANT} AND r.key=ANY($1::text[]) AND n.recipient_id=$2
          AND (
            (n.event_kind LIKE 'check_%' AND EXISTS (
                SELECT 1 FROM control_checks c WHERE c.id=n.source_id AND c.restaurant_key=r.key
                  AND c.guest_id IS NULL AND (c.self_started_by IS NULL OR c.self_started_by=$2)
                  AND (c.report_state='active' OR (c.report_state='rework' AND c.rework_by=$2))))
            OR (n.event_kind LIKE 'task_%' AND EXISTS (
                SELECT 1 FROM control_tasks t JOIN control_checks c ON c.id=t.check_id
                WHERE t.id=n.source_id AND c.restaurant_key=r.key AND c.guest_id IS NULL
                  AND c.report_state='active' AND t.report_active AND t.assignee_id=$2))
            OR (n.event_kind='haccp_deviation' AND EXISTS (
                SELECT 1 FROM control_readings cr JOIN control_equipment e ON e.id=cr.equipment_id
                WHERE cr.id=n.source_id AND e.restaurant_key=r.key))
          )
        ORDER BY n.created_at DESC,n.id DESC LIMIT 8
    """, scope, user_id)
    return {
        "tasks": [dict(row, due_at=row["due_at"].isoformat() if row["due_at"] else None) for row in tasks],
        "notifications": [dict(row, created_at=row["created_at"].isoformat()) for row in notifications],
    }


async def _control(conn, scope, guest_id, user_id):
    rows = await conn.fetch(f"""
        SELECT COALESCE(v.definition->>'title',t.title) AS title,r.name AS restaurant,
            c.due_at,c.completed_at IS NOT NULL AS complete
        FROM control_checks c
        JOIN control_template_versions v ON v.id=c.version_id
        JOIN control_templates t ON t.id=v.template_id
        JOIN restaurants r ON r.key=c.restaurant_key
        WHERE {ACTIVE_RESTAURANT}
          AND (c.report_state='active' OR (c.report_state='rework' AND c.rework_by=$3))
          AND (c.completed_at IS NOT NULL OR c.self_started_by IS NULL OR c.self_started_by=$3)
          AND (CASE WHEN $2::bigint IS NOT NULL THEN c.guest_id=$2
               AND v.definition->>'category'='mystery_guest'
               ELSE r.key=ANY($1::text[]) AND c.guest_id IS NULL END)
        ORDER BY c.completed_at IS NOT NULL,c.due_at,c.id LIMIT 40
    """, scope, guest_id, user_id)
    return {"checks": [dict(row, due_at=row["due_at"].isoformat()) for row in rows]}


@routes.get(PREFIX + "/workspace/{section:home|people|restaurants|standards|control|sales|timesheet|personal_timesheet}")
async def workspace(request):
    user = await resolve_mobile_user(request)
    if user is None:
        return reply({"error": "invalid_session"}, 401)
    section = request.match_info["section"]
    modules = capabilities(user)
    sections = workspace_sections(user, modules)
    if (section in ("control", "sales", "timesheet", "personal_timesheet") and not modules[section]
            or section in sections and not sections[section]):
        return reply({"error": "forbidden"}, 403)
    role = role_for(user)
    if role == "guest" and section != "control":
        return reply({"error": "forbidden"}, 403)

    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    if section == "personal_timesheet":
        first = today.replace(day=1)
        last = today.replace(day=monthrange(today.year, today.month)[1])
        rows = await db._run(_sync_approved_reports, user["user_id"], first.isoformat(), last.isoformat(), True)
        return reply({"month": first.isoformat(), "entries": [
            {"restaurant": row["restaurant_name"], "hours": float(row["total_hours"])} for row in rows
        ]})

    async with db.get_pool(request.app).acquire() as conn:
        if role == "guest":
            return reply(await _control(conn, [], user["user_id"], user["user_id"]))
        directory = await _directory(conn)
        allowed = restaurant_rows(directory, user, include_office=section == "timesheet")
        scope = [row["key"] for row in allowed]
        if section == "control":
            return reply(await _control(conn, scope, None, user["user_id"]))
        if section in ("restaurants", "timesheet"):
            return reply({"restaurants": _rest_response(allowed)})
        if section == "sales":
            since = today - timedelta(days=6)
            sales_scope = [row["key"] for row in restaurant_rows(await _directory(conn, current=False), user)]
            total = await conn.fetchval("""
                SELECT sum(total_amount) FROM sales_records
                WHERE restaurant_key=ANY($1::text[]) AND sale_date BETWEEN $2 AND $3
            """, sales_scope, since, today)
            return reply({"revenue": float(total) if total is not None else None, "from": since.isoformat(),
                          "to": today.isoformat(), "restaurants": _rest_response(allowed)})
        if section == "people":
            names = {row["key"]: row["name"] for row in allowed}
            people = await _team(conn, scope, user["user_id"])
            return reply({"people": [{"name": person["name"], "position": person["position"] or "",
                                      "restaurant": names[person["restaurant_key"]]} for person in people]})
        if role == "employee":
            scope = [row["key"] for row in directory if row["key"] == user.get("restaurant_key")
                     and row["key"].strip().casefold() != "office" and row["name"].strip().casefold() != "офис"]
        if section == "standards":
            return reply({"standards": await _published(conn, section, scope)})
        home = {"news": await _published(conn, "news", scope)}
        if sections["people"]:
            home["metrics"] = {"restaurants": len(scope), "people": await _team(conn, scope, user["user_id"], count=True)}
        if modules["control"]:
            home.update(await _activity(conn, scope, user["user_id"]))
        return reply(home)
