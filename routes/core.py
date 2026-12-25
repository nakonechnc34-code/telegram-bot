from utils.schedule_directory_hours import format_weekly_hours
from routes.news_outbox import enabled as news_outbox_enabled, published as enqueue_published_news
import asyncio
import time
import os
import uuid
import json
import logging
import re
from aiohttp import web
from psycopg2.extras import RealDictCursor, Json
from psycopg2 import sql, errors
from db import get_conn, _run
from config import (
    ALLOWED_EXTENSIONS, IMAGE_EXTENSIONS, ENABLE_PUSH, VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, VAPID_CLAIMS, PERM_KEYS, PERMISSIONS_LIST,
    CACHE_TTL_RESTAURANTS, CACHE_TTL_MEDBOOK_REF, CACHE_TTL_NEWS
)
from utils.auth_helpers import (
    get_admin_user, get_auth_user, denied, require_perm, _is_hr_or_super, _is_tu, _sync_get_tu_rests,
    admin_panel_allowed, operations_admin, portal_admin_request
)
from utils.security import hash_password, verify_password
from routes.medbooks import (
    compute_medbook_status, entry_status, _mb_items, _read_medbook_refs, _test_required, _medbook_dict, _entry_date
)
from routes.users import _sync_dashboard_stats
from routes.control_email import email_address
from utils.iiko_sales import verify_restaurant_identity
from scripts.check_iiko_sales_access import ProbeError
from utils.workspace_permissions import workspace_permission_summary
from routes.timesheet import timesheet_allowed
from utils.common import safe_int, safe_int as _safe_int
from middleware.cache import get_cached, set_cached, clear_cache

try:
    from pywebpush import webpush, WebPushException
except ImportError:
    webpush = None
    WebPushException = Exception

routes = web.RouteTableDef()


def _medbook_missing_count(medbook, doctors, tests, vaccines, citizenship_id=None):
    items = _mb_items(medbook, doctors, tests, vaccines, citizenship_id)
    missing = sum(1 for date_str, v in items if entry_status(date_str, v) in ("missing", "invalid_date", "expired"))
    return missing, len(items)


def _auto_publish_scheduled(cur):
    sql = "UPDATE news SET status = 'published' WHERE status = 'scheduled' AND publish_at IS NOT NULL AND publish_at <= NOW()"
    if not news_outbox_enabled():
        cur.execute(sql)
        return
    cur.execute(sql + " RETURNING id, restaurant_key")
    for row in cur.fetchall():
        enqueue_published_news(cur, row["id"], row["restaurant_key"])


def _portal_team_members(cur, user):
    user_id = user['user_id']
    pos_lower = (user.get("position") or "").lower()
    is_hr = _is_hr_or_super(user)
    is_tu = "территориальный" in pos_lower
    is_us = "управляющий сменой" in pos_lower
    can_see_team = operations_admin(user) or is_tu or is_us

    team_rows = []
    if can_see_team:
        cur.execute("""
            SELECT u.user_id, u.full_name, u.position, u.phone, u.restaurant_key, r.name AS restaurant_name,
                   COALESCE(u.is_certified, FALSE) AS is_certified, u.medbook, CASE WHEN %s OR lower(btrim(COALESCE(mgr.position, ''))) <> 'тайный гость' THEN mgr.full_name ELSE NULL END AS manager_name,
                   c.name AS citizenship_name, u.citizenship_id, u.hire_date, u.birth_date
            FROM users u
            LEFT JOIN restaurants r ON u.restaurant_key = r.key
            LEFT JOIN users mgr ON r.territory_manager_id = mgr.user_id
            LEFT JOIN citizenships c ON u.citizenship_id = c.id
            WHERE (r.key IS NULL OR (COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис')) AND u.user_id != %s AND COALESCE(u.is_fired, FALSE) = FALSE AND COALESCE(u.is_admin, FALSE) = FALSE AND u.login IS NOT NULL
            AND (%s OR lower(btrim(COALESCE(u.position, ''))) <> 'тайный гость')
            ORDER BY u.full_name
        """, (is_hr, user_id, is_hr))
        all_staff = [dict(r) for r in cur.fetchall()]

        if is_us:
            my_rest = user.get("restaurant_key")
            team_rows = [s for s in all_staff if my_rest and s.get("restaurant_key") == my_rest]
        elif is_tu:
            cur.execute("SELECT key FROM restaurants WHERE territory_manager_id = %s", (user_id,))
            my_rests = {r["key"] for r in cur.fetchall()}
            team_rows = [s for s in all_staff if s.get("restaurant_key") in my_rests]
        else:
            team_rows = all_staff
    return team_rows, can_see_team


def _sync_bootstrap(user_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("UPDATE users SET last_seen_at = NOW() WHERE user_id = %s", (user_id,))
            cur.execute("SELECT u.*, c.name AS citizenship_name FROM users u LEFT JOIN citizenships c ON u.citizenship_id = c.id WHERE u.user_id = %s", (user_id,))
            row = cur.fetchone()
            if not row:
                return None
            user = dict(row)
            _auto_publish_scheduled(cur)

            cur.execute("SELECT n.* FROM news n LEFT JOIN restaurants r ON n.restaurant_key = r.key WHERE n.status = 'published' AND (r.key IS NULL OR (COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис')) ORDER BY n.created_at DESC LIMIT 50")
            news_rows = [dict(r) for r in cur.fetchall()]

            cur.execute("SELECT s.* FROM standards s LEFT JOIN restaurants r ON s.restaurant_key = r.key WHERE s.status = 'published' AND (r.key IS NULL OR (COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис')) ORDER BY s.created_at DESC")
            std_rows = [dict(r) for r in cur.fetchall()]

            cur.execute("SELECT * FROM faq ORDER BY id")
            faq_rows = [dict(r) for r in cur.fetchall()]

            if _is_tu(user):
                cur.execute("SELECT r.*, CASE WHEN EXISTS (SELECT 1 FROM users g WHERE g.user_id = r.territory_manager_id AND lower(btrim(COALESCE(g.position, ''))) = 'тайный гость') THEN NULL ELSE r.territory_manager_id END AS territory_manager_id FROM restaurants r WHERE COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис' AND territory_manager_id = %s ORDER BY sort, name", (user_id,))
            else:
                cur.execute("SELECT r.*, CASE WHEN EXISTS (SELECT 1 FROM users g WHERE g.user_id = r.territory_manager_id AND lower(btrim(COALESCE(g.position, ''))) = 'тайный гость') THEN NULL ELSE r.territory_manager_id END AS territory_manager_id FROM restaurants r WHERE COALESCE(r.force_status, 'open') <> 'closed' AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис' ORDER BY sort, name")
            rest_rows = [dict(r) for r in cur.fetchall()]

            doctors, tests, vaccines = _read_medbook_refs(cur)

            team_rows, can_see_team = _portal_team_members(cur, user)

    user.pop("password_hash", None)
    return (user, news_rows, std_rows, faq_rows, rest_rows, doctors, tests, vaccines, team_rows, can_see_team)


def _workdesk_personal_context(user_id):
    """Only the account's own current assignment and approved monthly minutes."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from utils.schedule_access import publication_start
    from routes import mobile_week
    now = datetime.now(ZoneInfo("Europe/Moscow"))
    expanded = mobile_week.broader_enabled()
    columns = ", user_id, office_employee" if expanded else ""
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""SELECT restaurant_key, position, is_fired, is_admin, is_super_admin{columns}
                        FROM users WHERE user_id=%s FOR SHARE""", (user_id,))
        account = cur.fetchone()
        if not account or account["is_fired"] or account["is_admin"] or account["is_super_admin"]:
            return None
        position = (account["position"] or "").strip().casefold()
        if position == "тайный гость" or any(word in position for word in
                ("управляющ", "руководител", "hr", "администратор")):
            return None
        if expanded:
            shift = mobile_week.next_published_shift(cur, account, now)
        else:
            rest = account["restaurant_key"]
            current_minute = now.hour * 60 + now.minute
            start = publication_start()
            source = "schedule_days"
            params = ()
            if start is not None:
                source = """(
                    SELECT restaurant_key,work_date,shifts FROM schedule_days WHERE work_date < %s
                    UNION ALL
                    SELECT restaurant_key,work_date,shifts FROM (
                        SELECT DISTINCT ON (restaurant_key,work_date)
                               restaurant_key,work_date,shifts
                        FROM schedule_day_publications WHERE work_date >= %s AND restaurant_key = %s
                        ORDER BY restaurant_key,work_date,revision DESC
                    ) published
                )"""
                params = (start,start,rest)
            cur.execute(f"""SELECT d.work_date, s.shift->>'start' AS start, s.shift->>'end' AS stop,
                                  r.name AS restaurant
                           FROM {source} d JOIN restaurants r ON r.key=d.restaurant_key
                           CROSS JOIN LATERAL jsonb_array_elements(d.shifts) s(shift)
                           WHERE d.restaurant_key=%s AND d.work_date BETWEEN %s AND %s + 31
                             AND lower(btrim(COALESCE(r.force_status,'open'))) NOT IN ('closed','temporary_closed','temporarily_closed')
                             AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
                             AND s.shift->>'employee_id'=%s
                             AND CASE WHEN s.shift->>'start' ~ '^[0-9]{{1,4}}$'
                                           AND s.shift->>'end' ~ '^[0-9]{{1,4}}$'
                                      THEN (s.shift->>'start')::int BETWEEN 0 AND 1439
                                       AND (s.shift->>'end')::int BETWEEN 1 AND 1440
                                       AND (s.shift->>'start')::int < (s.shift->>'end')::int
                                       AND (d.work_date > %s OR (s.shift->>'start')::int >= %s)
                                      ELSE FALSE END
                           ORDER BY d.work_date,(s.shift->>'start')::int LIMIT 1""",
                        (*params, rest, now.date(), now.date(), str(user_id), now.date(), current_minute))
            shift = cur.fetchone()
        cur.execute("""SELECT SUM(s.worked_minutes) AS minutes
                       FROM timesheet_accrual_snapshots s
                       JOIN timesheet_approvals a ON a.restaurant_key=s.restaurant_key
                         AND a.month_start=s.month_start AND a.revision=s.revision
                       WHERE s.user_id=%s AND s.month_start=%s AND a.status='approved'""",
                    (user_id, now.date().replace(day=1)))
        minutes = cur.fetchone()["minutes"]
        return {"shift": {"date":shift["work_date"].isoformat(), "start":int(shift["start"]),
                          "end":int(shift["stop"]), "restaurant":shift["restaurant"]} if shift else None,
                "approved_minutes": int(minutes) if minutes is not None else None}


@routes.post('/api/bootstrap')
async def handle_bootstrap(request, *, portal_user=None, workdesk=False, mobile_view=None):
    user, err = (portal_user, None) if portal_user is not None else await get_auth_user(request)
    if err:
        return denied(err)
    result = await _run(_sync_bootstrap, user["user_id"])
    if not result:
        return web.json_response({"error": "not_found"}, status=404)
    (u, news_rows, std_rows, faq_rows, rest_rows, doctors, tests, vaccines, team_rows, can_see_team) = result

    restaurant_name = ""
    restaurant_key = u.get("restaurant_key") or ""
    if workdesk:
        from routes.portal_session import is_mobile_portal_session
        if (portal_user is None or u.get("is_fired")
                or (u.get("position") or "").strip().casefold() == "тайный гость"
                or u.get("restaurant_key") != portal_user.get("restaurant_key")):
            return denied(403)
        active_rest = any(row["key"] == restaurant_key for row in rest_rows)
        return web.json_response({
            "profile": True,
            "can_see_team": can_see_team,
            # Mobile clients use the publication-only reader, not the legacy draft preview.
            "personal": None if is_mobile_portal_session(request) else await _run(_workdesk_personal_context, u["user_id"]),
            "news": [{"title": item["title"], "status": "published"} for item in news_rows
                     if not item.get("restaurant_key") or
                     (active_rest and item["restaurant_key"] == restaurant_key)][:3],
        })
    for r in rest_rows:
        if r["key"] == restaurant_key:
            restaurant_name = r["name"]
            break

    primary = next((r for r in rest_rows if r["key"]==restaurant_key),None)
    mobile_locations = []
    not_active = {"closed","temporarily_closed","temporary_closed"}
    if (primary and primary.get("territory_manager_id") and primary.get("force_status") not in not_active
            and not u.get("office_employee")):
        extra = set(u.get("additional_restaurant_keys") or ())
        mobile_locations = [r["name"] for r in rest_rows if r["key"] in extra
            and r.get("territory_manager_id")==primary["territory_manager_id"]
            and r.get("force_status") not in not_active]
    profile = {
        "user_id": u["user_id"],
        "full_name": u.get("full_name") or "",
        "first_name": (u.get("full_name") or "").split()[0] if u.get("full_name") else "",
        "phone": u.get("phone") or "",
        "birth_date": u.get("birth_date") or "",
        "position": u.get("position") or "—",
        "restaurant": restaurant_name or "—",
        **({"work_restaurants": [restaurant_name,*mobile_locations]} if mobile_locations else {}),
        "restaurant_key": restaurant_key,
        "is_certified": bool(u.get("is_certified")),
        "is_admin": admin_panel_allowed(u),
        "hire_date": u.get("hire_date") or "—",
        "citizenship_name": u.get("citizenship_name") or "—",
        "can_access_timesheet": timesheet_allowed(u),
    }

    mb = _medbook_dict(u.get("medbook"))
    citizenship_id = u.get("citizenship_id")

    def build_section(items, source):
        out = []
        for it in items:
            date_str = _entry_date(mb, source, it["id"])
            st = entry_status(date_str, it["validity_months"])
            out.append({
                "id": it["id"],
                "name": it["name"],
                "required": _test_required(it, citizenship_id) if source == "tests" else bool(it.get("required")),
                "validity_months": it["validity_months"],
                "date": date_str,
                "status": st,
            })
        return out

    medbook_status = compute_medbook_status(mb, doctors, tests, vaccines, citizenship_id)
    missing, total = _medbook_missing_count(mb, doctors, tests, vaccines, citizenship_id)

    medbook_payload = {
        "status": medbook_status,
        "missing": missing,
        "total": total,
        "doctors": build_section(doctors, "doctors"),
        "tests": build_section(tests, "tests"),
        "vaccines": build_section(vaccines, "vaccines"),
    }

    if mobile_view in {"directory", "profile"}:
        if (portal_user is None or u.get("is_fired")
                or (u.get("position") or "").strip().casefold() == "тайный гость"
                or u.get("restaurant_key") != portal_user.get("restaurant_key")):
            return denied(403)
        if mobile_view == "directory":
            public = ("key", "name", "address", "hours", "phone", "org", "force_status")
            return web.json_response({"items": [{key: row.get(key) for key in public} for row in rest_rows],
                                      "own_restaurant": restaurant_key})
        public = ("full_name", "position", "phone", "birth_date", "restaurant", "work_restaurants", "hire_date")
        return web.json_response({"profile": {key: profile[key] for key in public if key in profile},
                                  "medbook": None if profile["is_admin"] else medbook_payload})

    team_list = []
    for t in team_rows:
        team_list.append({
            "user_id": t["user_id"],
            "full_name": t["full_name"] or "",
            "position": t["position"] or "",
            "phone": t["phone"] or "",
            "restaurant_key": t.get("restaurant_key") or "",
            "restaurant_name": t.get("restaurant_name") or "",
            "manager_name": t.get("manager_name") or "",
            "is_certified": bool(t.get("is_certified")),
            "medbook_status": compute_medbook_status(t.get("medbook"), doctors, tests, vaccines, t.get("citizenship_id")),
            "hire_date": t.get("hire_date") or "—",
            "citizenship_name": t.get("citizenship_name") or "—",
        })

    if portal_user is not None:
        if u.get("is_fired") or (u.get("position") or "").strip().casefold()=="тайный гость":
            return denied(403)
        if u.get("restaurant_key") != portal_user.get("restaurant_key"):
            return denied(403)
        for public, row in zip(team_list, team_rows):
            mb = _medbook_dict(row.get("medbook"))
            issues = []
            for section, refs in (("doctors", doctors), ("tests", tests), ("vaccines", vaccines)):
                for ref in refs:
                    if section == "tests" and not _test_required(ref, row.get("citizenship_id")):
                        continue
                    status = entry_status(_entry_date(mb, section, ref["id"]), ref["validity_months"])
                    if status in {"missing", "invalid_date", "expired", "expiring"}:
                        issues.append({"name": ref["name"], "status": status})
            public["birth_date"] = row.get("birth_date") or ""
            public["medbook_issues"] = issues

        profile["can_access_timesheet"] = False  # This legacy module is not bridged yet.
        def media_rows(rows, fields, allowed):
            output = []
            for item in rows:
                if item.get("restaurant_key") and (
                    item["restaurant_key"] != restaurant_key or not restaurant_name
                ):
                    continue
                row = {key: item[key] for key in allowed if key in item}
                if hasattr(row.get("created_at"), "isoformat"):
                    row["created_at"] = row["created_at"].isoformat()
                for field, kind in fields.items():
                    row[field] = (f"/api/portal/employee/media/{kind}/{item['id']}"
                                  if item.get(field) else None)
                output.append(row)
            return output
        news_rows = media_rows(news_rows, {"image_url": "news-image"},
                               ("id","title","body","created_at","status","level"))
        std_rows = media_rows(std_rows, {"image_url": "standard-image", "file_url": "standard-file"},
                              ("id","title","body","number","group_name","content_type","content_data","file_name"))
        rest_rows = [{key: row.get(key) for key in
                      ("key","name","address","hours","phone","org","force_status")} for row in rest_rows]

    return web.json_response({
        "profile": profile,
        "medbook": medbook_payload,
        "news": news_rows,
        "standards": std_rows,
        "faq": faq_rows,
        "restaurants": rest_rows,
        "team": team_list,
        "can_see_team": can_see_team,
        # Only the public key is sent to clients; rotation does not require a frontend rebuild.
        "push_public_key": VAPID_PUBLIC_KEY if ENABLE_PUSH and portal_user is None else None,
    })


def _sync_restaurants():
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT r.*, (SELECT pr.window_text FROM procurement_receiving pr WHERE pr.restaurant_key=r.key) AS receiving_window, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id FROM restaurants r LEFT JOIN users u ON r.territory_manager_id = u.user_id ORDER BY r.sort, r.name")
            result = [dict(r) for r in cur.fetchall()]
    return result


def _sync_restaurants_by_tu(user_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT r.*, (SELECT pr.window_text FROM procurement_receiving pr WHERE pr.restaurant_key=r.key) AS receiving_window, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name, CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id FROM restaurants r "
                "LEFT JOIN users u ON r.territory_manager_id = u.user_id "
                "WHERE r.territory_manager_id = %s AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис' ORDER BY r.sort, r.name",
                (user_id,)
            )
            result = [dict(r) for r in cur.fetchall()]
    return result


def _sync_tu_candidates():
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT user_id, full_name FROM users WHERE COALESCE(is_fired, FALSE) = FALSE AND LOWER(COALESCE(position,'')) LIKE '%территориальный%' ORDER BY full_name")
            return [dict(r) for r in cur.fetchall()]


@routes.post('/api/admin/restaurants')
async def handle_admin_restaurants(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if _is_tu(admin):
        restaurants = await _run(_sync_restaurants_by_tu, admin["user_id"])
    else:
        restaurants = await _run(_sync_restaurants)
    # The territorial UI needs only these restaurant fields, never integration
    # credentials or a directory of other managers.
    if _is_tu(admin):
        safe_fields = {"key","name","address","phone","hours","org","lat","lon",
                       "force_status","territory_manager_id","territory_manager_name","receiving_window"}
        return web.json_response({"restaurants":[{k:v for k,v in row.items() if k in safe_fields}
                                                  for row in restaurants], "tu_candidates":[]},
                                 headers={"Cache-Control":"no-store"})
    tu = await _run(_sync_tu_candidates)
    return web.json_response({"restaurants": restaurants, "tu_candidates": tu})


@routes.post('/api/admin/restaurant/add')
async def handle_admin_restaurant_add(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "restaurant_create")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    key = (body.get("key") or "").strip().lower().replace(" ", "_")
    name = (body.get("name") or "").strip()
    if not key or not name or len(name) > 100:
        return web.json_response({"error": "invalid"}, status=400)

    try:
        hours = format_weekly_hours(body["work_hours_week"]) if "work_hours_week" in body else body.get("hours", "")
    except ValueError:
        return web.json_response({"error": "Проверь часы работы по всем семи дням."}, status=400)

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT key FROM restaurants WHERE key = %s", (key,))
                if cur.fetchone():
                    return "duplicate"
                cur.execute(
                    "INSERT INTO restaurants (key, name, address, hours, phone, org, lat, lon, force_status, sort) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'open', 100)",
                    (key, name, body.get("address", ""), hours, body.get("phone", ""),
                     body.get("org", ""), body.get("lat"), body.get("lon"))
                )
                cur.execute(
                    "INSERT INTO admin_audit (admin_id, action, target_type, target_id, details) VALUES (%s,%s,%s,%s,%s)",
                    (admin["user_id"], "restaurant_create", "restaurant", key, f"name={name}")
                )
    res = await _run(_sync)
    if res == "duplicate":
        return web.json_response({"error": "duplicate"}, status=409)
    clear_cache("restaurants_all")
    return web.json_response({"ok": True})


def _receiving_window(value):
    if not isinstance(value,str):
        raise ValueError()
    v=value.strip()
    if not v:
        return None
    m=re.fullmatch(r"((?:[01][0-9]|2[0-3]):[0-5][0-9])\s*[–-]\s*((?:[01][0-9]|2[0-3]):[0-5][0-9])",v)
    if not m or m[1]==m[2]:
        raise ValueError()
    return m[1]+"–"+m[2]


@routes.post('/api/admin/restaurant/update')
async def handle_admin_restaurant_update(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "restaurant_edit")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    key = body.get("key") or ""
    updates = body.get("updates") or {}
    if not isinstance(updates,dict):
        return web.json_response({"error":"Некорректные данные."},status=400)
    if "work_hours_week" in updates:
        try:
            updates["hours"] = format_weekly_hours(updates.pop("work_hours_week"))
        except ValueError:
            return web.json_response({"error": "Проверь часы работы по всем семи дням."}, status=400)
    allowed = {"name", "address", "phone", "hours", "org", "lat", "lon"}
    receiving = "receiving_window" in updates
    value = None
    if receiving:
        if admin.get("is_super_admin") is not True:
            return web.json_response({"error":"forbidden"},status=403)
        try:
            value = _receiving_window(updates["receiving_window"])
        except ValueError:
            return web.json_response({"error":"Укажи начало и конец приёмки в формате ЧЧ:ММ."},status=400)

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                if receiving:
                    cur.execute("""SELECT 1 FROM restaurants WHERE key=%s
                        AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'
                        FOR NO KEY UPDATE""",(key,))
                    if not cur.fetchone():
                        return False
                for k, v in updates.items():
                    if k in allowed:
                        query = sql.SQL("UPDATE restaurants SET {} = %s WHERE key = %s").format(sql.Identifier(k))
                        cur.execute(query, (v, key))
                if receiving and value:
                    cur.execute("""INSERT INTO procurement_receiving (restaurant_key,window_text,actor_id)
                        VALUES (%s,%s,%s) ON CONFLICT (restaurant_key) DO UPDATE SET
                        window_text=EXCLUDED.window_text, actor_id=EXCLUDED.actor_id, updated_at=now()""",
                        (key,value,admin["user_id"]))
                elif receiving:
                    cur.execute("DELETE FROM procurement_receiving WHERE restaurant_key=%s",(key,))
                cur.execute(
                    "INSERT INTO admin_audit (admin_id, action, target_type, target_id, details) VALUES (%s,%s,%s,%s,%s)",
                    (admin["user_id"], "restaurant_update", "restaurant", key,
                     "fields="+",".join(k for k in updates if k in allowed or k=="receiving_window"))
                )
        return True
    if not await _run(_sync):
        return web.json_response({"error":"Ресторан не найден или недоступен."},status=404)
    clear_cache("restaurants_all")
    return web.json_response({"ok": True})


_RESTAURANT_INTEGRATIONS_HEADERS = {"Cache-Control": "no-store"}
_IIKO_IDENTITY_NEXT_CHECK = 0.0


def _optional_setting(value, limit):
    if not isinstance(value, str) or len(value) > limit or any(not c.isprintable() for c in value):
        raise ValueError
    return value.strip() or None


def _restaurant_integration_values(action, body):
    if action == "save_iiko":
        name = _optional_setting(body["iiko_name"], 150)
        code = _optional_setting(body["iiko_code"], 40)
        if (name is None) != (code is None):
            raise ValueError
        return name, code
    if action == "save_email":
        value = _optional_setting(body["restaurant_email"], 254)
        return (email_address(value) if value else None,)
    return ()


def _sync_restaurant_integrations(key, action, values, user_id):
    opts = {
        "save_iiko": (("iiko_name", "iiko_code"), "restaurant_iiko_settings"),
        "save_email": (("restaurant_email",), "restaurant_email_settings"),
    }
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""SELECT key FROM restaurants WHERE key = %s
                AND lower(btrim(key)) <> 'office' AND lower(btrim(name)) <> 'офис'
                FOR KEY SHARE""", (key,))
            if cur.fetchone() is None:
                return None
            if action in opts:
                columns, audit_action = opts[action]
                assignments = sql.SQL(", ").join(sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(col))
                                                 for col in columns)
                cur.execute(sql.SQL("""
                    INSERT INTO restaurant_integrations (restaurant_key, {columns})
                    VALUES ({params})
                    ON CONFLICT (restaurant_key) DO UPDATE SET {assignments}
                """).format(
                    columns=sql.SQL(", ").join(map(sql.Identifier, columns)),
                    params=sql.SQL(", ").join(sql.Placeholder() for _ in range(len(values) + 1)),
                    assignments=assignments,
                ), (key, *values))
                cur.execute("""
                    INSERT INTO admin_audit (admin_id, action, target_type, target_id, details)
                    VALUES (%s, %s, 'restaurant', %s, %s)
                """, (user_id, audit_action, key, "fields=" + ",".join(columns)))
            fields = "iiko_name, iiko_code" if action == "check_iiko" else "iiko_name, iiko_code, restaurant_email"
            cur.execute(sql.SQL("SELECT {} FROM restaurant_integrations WHERE restaurant_key = %s").format(
                sql.SQL(fields)
            ), (key,))
            return dict(cur.fetchone() or {})


@routes.post('/api/admin/restaurant/integrations')
async def handle_admin_restaurant_integrations(request):
    global _IIKO_IDENTITY_NEXT_CHECK
    headers = _RESTAURANT_INTEGRATIONS_HEADERS
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if admin.get("is_super_admin") is not True:
        return web.json_response({"error": "forbidden"}, status=403, headers=headers)
    try:
        body = await request.json()
        action, key = body["action"], body["key"]
        if action not in ("read", "save_iiko", "save_email", "check_iiko") or not _optional_setting(key, 150):
            raise ValueError
        if key.strip() != key:
            raise ValueError
        values = _restaurant_integration_values(action, body)
    except (KeyError, TypeError, ValueError):
        return web.json_response({"error": "Проверь название и код точки либо адрес электронной почты."},
                                 status=400, headers=headers)
    try:
        data = await _run(_sync_restaurant_integrations, key, action, values, admin["user_id"])
    except errors.UniqueViolation as exc:
        if exc.diag.constraint_name != "restaurant_integrations_iiko_code_unique":
            raise
        return web.json_response({"error": "Этот код iiko уже привязан к другому ресторану."},
                                 status=409, headers=headers)
    if data is None:
        return web.json_response({"error": "Ресторан не найден или недоступен."}, status=404, headers=headers)
    if action != "check_iiko":
        return web.json_response({"ok": True, "settings": data}, headers=headers)
    if not data.get("iiko_name") or not data.get("iiko_code"):
        return web.json_response({"error": "Сначала сохрани название и код точки iiko."}, status=409, headers=headers)
    now = time.monotonic()
    if now < _IIKO_IDENTITY_NEXT_CHECK:
        return web.json_response({"error": "Повтори проверку через минуту."}, status=429,
                                 headers={**headers, "Retry-After": "60"})
    _IIKO_IDENTITY_NEXT_CHECK = now + 60
    try:
        await asyncio.wait_for(_run(verify_restaurant_identity, data["iiko_name"], data["iiko_code"]), timeout=28)
    except (ProbeError, TimeoutError) as error:
        return web.json_response({"error": str(error) or "iiko не ответил вовремя."}, status=502, headers=headers)
    return web.json_response({"ok": True, "matched": True}, headers=headers)


@routes.post('/api/admin/restaurant/tu')
async def handle_admin_restaurant_tu(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "restaurant_tu")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    key = body.get("key") or ""
    tu = _safe_int(body.get("territory_manager_id")) if body.get("territory_manager_id") else None
    if tu is not None and tu <= 0:
        tu = None

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                if tu is not None:
                    cur.execute(
                        "SELECT user_id FROM users WHERE user_id = %s AND LOWER(COALESCE(position,'')) LIKE '%территориальный%' AND COALESCE(is_fired, FALSE) = FALSE",
                        (tu,)
                    )
                    if not cur.fetchone():
                        return "invalid_tu"
                cur.execute("UPDATE restaurants SET territory_manager_id = %s WHERE key = %s", (tu, key))
    res = await _run(_sync)
    if res == "invalid_tu":
        return web.json_response({"error": "invalid_tu"}, status=400)
    clear_cache("restaurants_all")
    return web.json_response({"ok": True})


@routes.post('/api/admin/restaurant/status')
async def handle_admin_restaurant_status(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "restaurant_edit")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    key = body.get("key") or ""
    st = body.get("status") or "open"
    if st == "auto":
        st = "open"

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE restaurants SET force_status = %s WHERE key = %s", (st, key))
    await _run(_sync)
    clear_cache("restaurants_all")
    return web.json_response({"ok": True})


@routes.post('/api/admin/citizenships')
async def handle_admin_citizenships(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)

    def _sync():
        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM citizenships ORDER BY name")
                return [dict(r) for r in cur.fetchall()]
    return web.json_response({"citizenships": await _run(_sync)})


@routes.post('/api/admin/citizenship/add')
async def handle_admin_citizenship_add(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "citizenships_edit")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    name = (body.get("name") or "").strip()
    if not name or len(name) > 50:
        return web.json_response({"error": "invalid"}, status=400)

    def _sync():
        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "INSERT INTO citizenships (name) VALUES (%s) ON CONFLICT (name) DO NOTHING RETURNING *",
                    (name,)
                )
                return cur.fetchone()
    new_c = await _run(_sync)
    if not new_c:
        return web.json_response({"ok": False, "error": "duplicate"}, status=409)
    return web.json_response({"ok": True, "citizenship": dict(new_c)})


@routes.post('/api/admin/citizenship/delete')
async def handle_admin_citizenship_delete(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    perm_err = require_perm(admin, "citizenships_edit")
    if perm_err:
        return perm_err
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    cid = safe_int(body.get("id")) if isinstance(body, dict) else 0
    if cid <= 0:
        return web.json_response({"error": "invalid_id"}, status=400)

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM citizenships WHERE id = %s", (cid,))
    try:
        await _run(_sync)
    except errors.ForeignKeyViolation as exc:
        error = ("citizenship_used_in_medbook_rules"
                 if exc.diag.constraint_name == "medbook_test_citizenships_citizenship_fk"
                 else "citizenship_in_use")
        return web.json_response({"error": error}, status=409)
    return web.json_response({"ok": True})


def _sync_list_admins():
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT user_id, login, full_name, position, permissions, "
                "COALESCE(is_admin, FALSE) AS is_admin, COALESCE(is_super_admin, FALSE) AS is_super_admin "
                "FROM users WHERE (COALESCE(is_admin, FALSE) OR COALESCE(is_super_admin, FALSE)) "
                "AND COALESCE(is_fired, FALSE) = FALSE "
                "AND LOWER(BTRIM(COALESCE(position, ''))) <> 'тайный гость' ORDER BY user_id"
            )
            return [dict(r) for r in cur.fetchall()]


@routes.post('/api/admin/admins')
async def handle_admin_admins(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if not admin["is_super_admin"]:
        return web.json_response({"error": "forbidden"}, status=403)
    admins = await _run(_sync_list_admins)
    for row in admins:
        row["workspace_permissions"] = workspace_permission_summary(row)
    return web.json_response({"admins": admins})


@routes.post('/api/admin/permissions-list')
async def handle_permissions_list(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if not admin["is_super_admin"]:
        return web.json_response({"error": "forbidden"}, status=403)
    return web.json_response({"permissions": PERMISSIONS_LIST})


@routes.post('/api/admin/set-permissions')
async def handle_admin_set_permissions(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    if not admin["is_super_admin"]:
        return web.json_response({"error": "forbidden"}, status=403)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_json"}, status=400)
    raw_uid = body.get("user_id")
    if type(raw_uid) is not int and not (isinstance(raw_uid, str) and raw_uid.isascii() and raw_uid.isdecimal()):
        return web.json_response({"error": "invalid_id"}, status=400)
    uid = _safe_int(raw_uid)
    if not 0 < uid <= 9223372036854775807:
        return web.json_response({"error": "invalid_id"}, status=400)
    perms = body.get("permissions")
    if not isinstance(perms, dict) or any(k not in PERM_KEYS or type(v) is not bool for k, v in perms.items()):
        return web.json_response({"error": "invalid_permissions"}, status=400)
    cleaned = {k: True for k in PERM_KEYS if perms.get(k) is True}
    # The desktop editor compares its original personal grants, not effective
    # (role-derived) permissions. Preserve the old write contract for legacy clients.
    compare = "expected_permissions" in body
    expected = body.get("expected_permissions")
    if compare:
        if not isinstance(expected, dict) or any(
            k not in PERM_KEYS and k not in ("mobile_medbooks_network", "mobile_medbooks_network_flagged")
            for k in expected
        ):
            return web.json_response({"error": "invalid_expected_permissions"}, status=400)
        # Compare as JSONB (so True is not the number 1). Accept the legacy scalar
        # values the existing editor can display; no values from this field are saved.
        for value in expected.values():
            if value is None or type(value) is bool:
                continue
            if type(value) is int and -(2**63) <= value < 2**63:
                continue
            if type(value) is float and float("-inf") < value < float("inf"):
                continue
            if isinstance(value, str) and "\x00" not in value:
                try:
                    value.encode("utf-8")
                    continue
                except UnicodeEncodeError:
                    pass
            return web.json_response({"error": "invalid_expected_permissions"}, status=400)

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                target_filter = (
                    "user_id = %s "
                    "AND COALESCE(is_admin, FALSE) = TRUE "
                    "AND COALESCE(is_super_admin, FALSE) = FALSE "
                    "AND COALESCE(is_fired, FALSE) = FALSE "
                    "AND LOWER(BTRIM(COALESCE(position, ''))) <> 'тайный гость'"
                )
                if compare:
                    # Serialize concurrent saves; JSONB comparison and the row lock
                    # cover both independent medbooks grants too. No stale update/audit.
                    cur.execute(
                        "SELECT COALESCE(NULLIF(permissions, 'null'::jsonb), '{}'::jsonb) = %s::jsonb "
                        "FROM users WHERE " + target_filter + " FOR UPDATE",
                        (Json(expected), uid),
                    )
                    current = cur.fetchone()
                    if current is None:
                        return "not_found"
                    if current[0] is not True:
                        return "permissions_changed"
                # Preserve grants managed by the independent medbooks editor.
                cur.execute(
                    "UPDATE users SET permissions = %s::jsonb "
                    "|| (CASE WHEN permissions ? 'mobile_medbooks_network' "
                    "THEN jsonb_build_object('mobile_medbooks_network',permissions->'mobile_medbooks_network') ELSE '{}'::jsonb END) "
                    "|| (CASE WHEN permissions ? 'mobile_medbooks_network_flagged' "
                    "THEN jsonb_build_object('mobile_medbooks_network_flagged',permissions->'mobile_medbooks_network_flagged') ELSE '{}'::jsonb END) "
                    "WHERE " + target_filter,
                    (Json(cleaned), uid),
                )
                if cur.rowcount != 1:
                    return "not_found"
                cur.execute(
                    "INSERT INTO admin_audit (admin_id, action, target_type, target_id, details) VALUES (%s,%s,%s,%s,%s)",
                    (admin["user_id"], "set_permissions", "user", str(uid), ",".join(sorted(cleaned)))
                )
                return True
    result = await _run(_sync)
    if result == "permissions_changed":
        return web.json_response({"error": result}, status=409)
    if result is not True:
        return web.json_response({"error": "not_found"}, status=404)
    return web.json_response({"ok": True})


@routes.post('/api/admin/reports')
async def handle_admin_reports(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    stats = await _run(_sync_dashboard_stats, admin)
    return web.json_response({"report": stats})


@routes.post('/api/admin/audit')
async def handle_admin_audit(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)

    def _sync():
        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("""
                    SELECT a.* FROM admin_audit a
                    WHERE %s OR NOT EXISTS (
                        SELECT 1 FROM control_guest_identity_history u
                        WHERE (u.user_id = a.admin_id OR
                               (a.target_type = 'user' AND u.user_id::text = a.target_id::text)
                               OR (NULLIF(btrim(u.full_name), '') IS NOT NULL AND
                                   strpos(lower(COALESCE(a.details::text, '')), lower(btrim(u.full_name))) > 0)
                               OR (NULLIF(btrim(u.login), '') IS NOT NULL AND
                                   strpos(lower(COALESCE(a.details::text, '')), lower(btrim(u.login))) > 0))
                    )
                    ORDER BY a.created_at DESC LIMIT 300
                """, (_is_hr_or_super(admin),))
                return [dict(r) for r in cur.fetchall()]
    return web.json_response({"audit": await _run(_sync)})


@routes.post('/api/admin/change-password')
async def handle_admin_change_password(request):
    admin, err = await get_admin_user(request)
    if err:
        return denied(err)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    old = body.get("old_password") or ""
    new = body.get("new_password") or ""
    if not verify_password(old, admin.get("password_hash") or ""):
        return web.json_response({"error": "wrong_password"}, status=401)
    if len(new) < 8:
        return web.json_response({"error": "password_too_short"}, status=400)

    # Определяем текущий токен, чтобы его не удалять
    current_token = None
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        current_token = auth_header[7:].strip()

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET password_hash = %s WHERE user_id = %s",
                    (hash_password(new), admin["user_id"])
                )
                if current_token:
                    cur.execute(
                        "DELETE FROM web_sessions WHERE user_id = %s AND token != %s",
                        (admin["user_id"], current_token)
                    )
                else:
                    cur.execute(
                        "DELETE FROM web_sessions WHERE user_id = %s",
                        (admin["user_id"],)
                    )
                cur.execute(
                    "INSERT INTO admin_audit (admin_id, action, target_type, target_id, details) VALUES (%s,%s,%s,%s,%s)",
                    (admin["user_id"], "change_password", "user", str(admin["user_id"]), "")
                )
    await _run(_sync)
    return web.json_response({"ok": True})


@routes.post('/api/admin/upload')
async def handle_admin_upload(request):
    if portal_admin_request(request):
        admin, err = await get_admin_user(request)
    else:
        token = request.query.get('webToken') or request.headers.get('X-Token')
        if not token and request.headers.get('Authorization', '').startswith('Bearer '):
            token = request.headers['Authorization'].split(' ', 1)[1]

        if not token:
            return web.json_response({"error": "Unauthorized: No token provided"}, status=401)

        from multidict import CIMultiDict

        class TokenRequest:
            def __init__(self, orig, tok):
                self._orig = orig
                self._token = tok
                self.headers = CIMultiDict(orig.headers)
                self.headers['Authorization'] = f'Bearer {tok}'
                self.query = orig.query
                self.match_info = orig.match_info

            async def json(self):
                return {"webToken": self._token}

            def __getattr__(self, name):
                return getattr(self._orig, name)

        auth_req = TokenRequest(request, token)
        admin, err = await get_admin_user(auth_req)
    if err:
        return denied(err)

    try:
        reader = await request.multipart()
        field = await reader.next()
        if not field or field.name != 'file':
            return web.json_response({"error": "invalid_file"}, status=400)
        filename = field.filename
        if not filename:
            return web.json_response({"error": "filename_required"}, status=400)
        ext = os.path.splitext(filename)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            return web.json_response({"error": "invalid_file_type"}, status=400)

        new_name = f"{uuid.uuid4().hex}{ext}"
        data_dir = os.getenv("DATA_DIR", "/data")
        upload_dir = os.path.join(data_dir, "uploads")
        os.makedirs(upload_dir, exist_ok=True)
        file_path = os.path.join(upload_dir, new_name)

        with open(file_path, "wb") as f:
            while True:
                chunk = await field.read_chunk()
                if not chunk:
                    break
                f.write(chunk)
        return web.json_response({"ok": True, "url": f"/uploads/{new_name}", "name": filename})
    except Exception as e:
        logging.error(f"Upload error: {e}")
        return web.json_response({"error": "upload_failed"}, status=500)


@routes.get('/uploads/{filename}')
async def handle_uploaded_file(request):
    user, err = await get_auth_user(request)
    if err:
        return web.Response(status=401, text="Unauthorized")

    filename = request.match_info['filename']
    data_dir = os.getenv("DATA_DIR", "/data")
    upload_dir = os.path.abspath(os.path.join(data_dir, "uploads"))
    safe_path = os.path.abspath(os.path.join(upload_dir, os.path.basename(filename)))

    if not safe_path.startswith(upload_dir + os.sep):
        return web.Response(status=403)
    if not os.path.exists(safe_path):
        return web.Response(status=404)

    ext = os.path.splitext(safe_path)[1].lower()
    headers = {}
    if ext not in IMAGE_EXTENSIONS:
        orig_name = request.query.get("name") or os.path.basename(filename)
        headers["Content-Disposition"] = f'attachment; filename="{orig_name}"'
    else:
        if ext in ('.jpg', '.jpeg'):
            headers["Content-Type"] = "image/jpeg"
        elif ext == '.png':
            headers["Content-Type"] = "image/png"
        elif ext == '.gif':
            headers["Content-Type"] = "image/gif"
        elif ext == '.webp':
            headers["Content-Type"] = "image/webp"
    return web.FileResponse(safe_path, headers=headers)


def _sync_get_user(user_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE user_id = %s", (user_id,))
            return cur.fetchone()


def _sync_get_session_user(token):
    from utils.auth_helpers import _sync_get_session_user as gs
    return gs(token)


@routes.post('/api/push/subscribe')
async def handle_push_subscribe(request):
    user, err = await get_auth_user(request)
    if err:
        return denied(err)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    subscription = body.get("subscription")
    if not subscription:
        return web.json_response({"error": "invalid_sub"}, status=400)
    endpoint = subscription.get("endpoint")
    if not endpoint:
        return web.json_response({"error": "no_endpoint"}, status=400)

    def _sync():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM push_subscriptions WHERE user_id = %s AND subscription->>'endpoint' = %s",
                    (user["user_id"], endpoint)
                )
                row = cur.fetchone()
                if row:
                    cur.execute(
                        "UPDATE push_subscriptions SET subscription = %s WHERE id = %s",
                        (Json(subscription), row[0])
                    )
                else:
                    cur.execute(
                        "INSERT INTO push_subscriptions (user_id, subscription) VALUES (%s, %s)",
                        (user["user_id"], Json(subscription))
                    )
    await _run(_sync)
    return web.json_response({"ok": True})
