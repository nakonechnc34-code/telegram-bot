"""Mobile staff views reuse the established staff ACL and scoped media routes."""
import os

from aiohttp import web
from psycopg2.extras import RealDictCursor
from db import _run, get_conn
from utils.restaurant_directory import read_public_directory
from routes.core import _auto_publish_scheduled, _portal_team_members, handle_bootstrap
from routes.medbooks import _entry_date, _medbook_dict, _read_medbook_refs, _test_required, compute_medbook_status, entry_status
from routes.portal_session import get_portal_session_user, is_mobile_portal_session
from utils.auth_helpers import operations_admin

_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
_TABLES = {
    "news": ("news", "id, title, created_at, level", "id, title, created_at, level, body, image_url"),
    "standards": ("standards", "id, title, number, group_name",
        "id, title, number, group_name, body, content_type, content_data, image_url, file_name, file_url"),
}
_SCOPE = """(NULLIF(c.restaurant_key,'') IS NULL OR (c.restaurant_key=%s
             AND r.key IS NOT NULL AND COALESCE(r.force_status,'open') <> 'closed'
             AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'))"""
_PAGE = 30


def _json(data, status=200):
    return web.json_response(data, status=status, headers=_HEADERS)


def _team_preview(cur, user):
    # The existing team scope (manager's site, TU's territory or operations).
    # Never materialize the full employee directory or medical data for Home.
    position = (user.get("position") or "").lower()
    manager = "управляющий сменой" in position
    territory = "территориальный" in position
    if user.get("is_fired") or not (manager or territory or operations_admin(user)):
        return 403, {"error": "forbidden"}
    if manager and not user.get("restaurant_key"):
        return 200, {"names": []}
    cur.execute(r"""
        SELECT parts[2] AS given, left(parts[1],1) AS initial
          FROM users u
          LEFT JOIN restaurants r ON r.key=u.restaurant_key
          CROSS JOIN LATERAL regexp_split_to_array(btrim(u.full_name), '\s+') AS names(parts)
         WHERE u.user_id <> %s AND u.login IS NOT NULL AND NOT coalesce(u.is_fired,false)
           AND NOT coalesce(u.is_admin,false)
           AND lower(regexp_replace(btrim(coalesce(u.position,'')), '\s+', ' ', 'g')) <> 'тайный гость'
           AND (r.key IS NULL OR (lower(coalesce(r.force_status,'open')) NOT IN ('closed','temporary_closed','temporarily_closed')
                AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'))
           AND (NOT %s OR u.restaurant_key=%s)
           AND (NOT %s OR r.territory_manager_id=%s)
           AND length(parts[2]) BETWEEN 2 AND 32
         ORDER BY u.full_name, u.user_id LIMIT 3
    """, (user["user_id"], manager, user.get("restaurant_key"), territory, user["user_id"]))
    names = []
    for row in cur.fetchall():
        given, initial = row.get("given") or "", row.get("initial") or ""
        if 1 < len(given) <= 32 and given.replace("-", "").isalpha() and len(initial) == 1 and initial.isalpha():
            names.append(f"{given} {initial.upper()}.")
    return 200, {"names": names}


def _team_data(user, ident=None, preview=False):
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        if preview:
            return _team_preview(cur, user)
        rows, allowed = _portal_team_members(cur, user)
        if not allowed:
            return 403, {"error": "forbidden"}
        public = ("user_id", "full_name", "position", "restaurant_key", "restaurant_name")
        if ident is None:
            return 200, {"items": [{key: row.get(key) for key in public} for row in rows]}
        found = next((row for row in rows if row["user_id"] == ident), None)
        if found is None:
            return 404, {"error": "not_found"}
        fields = (*public, "phone", "hire_date", "birth_date")
        person = {key: found.get(key) for key in fields}
        for key in ("hire_date", "birth_date"):
            if hasattr(person[key], "isoformat"):
                person[key] = person[key].isoformat()
        doctors, tests, vaccines = _read_medbook_refs(cur)
        medbook, citizenship = _medbook_dict(found.get("medbook")), found.get("citizenship_id")
        person["medbook_status"] = compute_medbook_status(medbook, doctors, tests, vaccines, citizenship)
        issues = []
        for section, refs in (("doctors", doctors), ("tests", tests), ("vaccines", vaccines)):
            for ref in refs:
                if section == "tests" and not _test_required(ref, citizenship):
                    continue
                status = entry_status(_entry_date(medbook, section, ref["id"]), ref["validity_months"])
                if status in {"missing", "invalid_date", "expired", "expiring"}:
                    issues.append({"name": ref["name"], "status": status})
        person["medbook_issues"] = issues
        return 200, {"item": person}


def _read_content(user, view, ident=None, offset=0, preview=False):
    table, listing, detail = _TABLES[view]
    # Table/column names come only from the fixed map. The scope matches staff media.
    fields = ", ".join("c." + field for field in (detail if ident else listing).split(", "))
    args = [user.get("restaurant_key")]
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        if view == "news":
            _auto_publish_scheduled(cur)
        sql = f"""SELECT {fields} FROM {table} c LEFT JOIN restaurants r ON r.key=c.restaurant_key
                  WHERE c.status='published' AND {_SCOPE}"""
        if ident:
            sql += " AND c.id=%s"
            args.append(ident)
        else:
            sql += " ORDER BY c.created_at DESC NULLS LAST, c.id DESC"
            if view == "news":
                sql += " LIMIT %s OFFSET %s"
                args.extend((1 if preview else _PAGE + 1, offset))
        cur.execute(sql, args)
        rows = [dict(row) for row in cur.fetchall()]
    if ident and not rows:
        return 404, {"error": "not_found"}
    for row in rows:
        if hasattr(row.get("created_at"), "isoformat"):
            row["created_at"] = row["created_at"].isoformat()
        for field in ("image_url", "file_url"):
            if field in row:
                kind = ("news-" if view == "news" else "standard-") + ("image" if field == "image_url" else "file")
                row[field] = f"/api/portal/employee/media/{kind}/{row['id']}" if row[field] else None
    if ident:
        return 200, {"item": rows[0]}
    if view == "news":
        return 200, {"items": rows[:_PAGE], "next_offset": offset + _PAGE if len(rows) > _PAGE else None}
    return 200, {"items": rows}


def register_mobile_content(app, frontend, can_open):
    async def allowed_user(request):
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request) or not is_mobile_portal_session(request):
            return None
        user = await get_portal_session_user(request)
        return user if user and can_open(user, "staff") else None

    async def document(request):
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request):
            return web.Response(status=404, headers=_HEADERS)
        if not await allowed_user(request):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/mobile"})
        headers = {**_HEADERS, "Content-Security-Policy": _CSP}
        return web.Response(body=(frontend / "portal-staff-mobile.html").read_bytes(),
                            content_type="text/html", charset="utf-8", headers=headers)

    async def guest_document(request):
        from routes.control import portal_guest_document_allowed
        if not await portal_guest_document_allowed(request):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/"})
        body = (frontend / "portal-staff-mobile.html").read_bytes()
        body = (body.replace(b"<body>", b"<body data-portal-guest>")
                .replace(b'href="/mobile"', b'href="/"')
                .replace(b'href="/mobile/directory"', b'href="/api/control/guest/directory"')
                .replace(b'href="/mobile/profile"', b'href="/api/control/guest/profile"'))
        return web.Response(body=body, content_type="text/html", charset="utf-8",
                            headers={**_HEADERS, "Content-Security-Policy": _CSP})

    async def asset(request):
        from routes.portal_pilot import primary_enabled
        if not primary_enabled(request):
            return web.Response(status=404, headers=_HEADERS)
        ext = request.match_info["ext"]
        mime = "text/css" if ext == "css" else "application/javascript"
        return web.Response(body=(frontend / f"portal-staff-mobile.{ext}").read_bytes(),
                            content_type=mime, charset="utf-8", headers=_HEADERS)

    async def data(request):
        user = await allowed_user(request)
        if not user:
            return _json({"error": "unauthorized"}, 401)
        view = request.match_info["view"]
        if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 128:
            return _json({"error": "invalid_request"}, 400)
        try:
            body = await request.json()
        except (ValueError, UnicodeError, RecursionError):
            return _json({"error": "invalid_request"}, 400)
        if not isinstance(body, dict):
            return _json({"error": "invalid_request"}, 400)
        if view in {"directory", "profile"}:
            if body:
                return _json({"error": "invalid_request"}, 400)
            if view == "directory":
                return _json({"items": await _run(read_public_directory)})
            response = await handle_bootstrap(request, portal_user=user, mobile_view=view)
            response.headers.update(_HEADERS)
            return response
        ident, offset, preview = body.get("id"), body.get("offset", 0), body.get("preview", False)
        max_id = 9007199254740991 if view == "team" else 2147483647
        keys = {"news": {"id", "offset", "preview"}, "team": {"id", "preview"}}
        if ("id" in body and (type(ident) is not int or not 0 < ident <= max_id)
                or type(offset) is not int or not 0 <= offset <= 100000
                or set(body) - keys.get(view, {"id"})
                or type(preview) is not bool
                or ("preview" in body and len(body) != 1)
                or ("id" in body and "offset" in body)):
            return _json({"error": "invalid_request"}, 400)
        if view == "team":
            status, payload = await _run(_team_data, user, ident, preview)
        else:
            status, payload = await _run(_read_content, user, view, ident, offset, preview)
        return _json(payload, status)

    from routes import schedule_roster

    async def team_schedule(request):
        from routes.portal_pilot import primary_enabled
        from routes.portal_session import _request_db_key, is_portal_same_origin

        if not primary_enabled(request) or not schedule_roster.enabled():
            return _json({"error": "not_found"}, 404)
        if not is_portal_same_origin(request):
            return _json({"error": "forbidden"}, 403)
        if not is_mobile_portal_session(request) or not (key := _request_db_key(request)):
            return _json({"error": "unauthorized"}, 401)
        user = await allowed_user(request)
        if user is None:
            return _json({"error": "unauthorized"}, 401)
        if not schedule_roster.candidate(user):
            return _json({"error": "forbidden"}, 403)
        if (request.content_type != "application/json"
                or request.headers.getall("Content-Encoding", []) not in ([], ["identity"])
                or not 0 < (request.content_length or 0) <= 1024):
            return _json({"error": "invalid_request"}, 400)
        try:
            body = await request.json()
        except (ValueError, RecursionError):
            return _json({"error": "invalid_request"}, 400)
        if type(body) is not dict:
            return _json({"error": "invalid_request"}, 400)
        if "check_shift_mapping" in body:
            from datetime import date
            from psycopg2 import Error as DatabaseError

            if (set(body)!={"check_shift_mapping","restaurant","work_date","mapping_plan"}
                    or body["check_shift_mapping"] is not True
                    or type(body["restaurant"]) is not str or not 1<=len(body["restaurant"])<=200
                    or any(ord(c)<32 or ord(c)==127 or 0xd800<=ord(c)<=0xdfff for c in body["restaurant"])
                    or type(body["work_date"]) is not str or len(body["work_date"])!=10
                    or type(body["mapping_plan"]) is not str or len(body["mapping_plan"])!=64
                    or any(c not in "0123456789abcdef" for c in body["mapping_plan"])):
                return _json({"error":"invalid_request"},400)
            try:
                day=date.fromisoformat(body["work_date"])
            except ValueError:
                return _json({"error":"invalid_request"},400)
            if day.isoformat()!=body["work_date"] or not 0<=(schedule_roster._today()-day).days<=7:
                return _json({"error":"invalid_request"},400)
            try:
                status,result=await _run(schedule_roster.shift_mapping,user,key,body["restaurant"],day,body["mapping_plan"])
            except (DatabaseError,ValueError):
                return _json({"error":"temporarily_unavailable"},503)
            return _json(result,status)
        if "cache_coverage" in body:
            if set(body)!={"cache_coverage"} or body["cache_coverage"] is not True:
                return _json({"error":"invalid_request"},400)
            from routes.roster_cache_coverage import report
            coverage=await report(user,key)
            return _json(coverage) if coverage is not None else _json({"error":"forbidden"},403)
        if "refresh_today_only" in body:
            from datetime import date
            from routes.schedule_iiko_refresh_day import refresh_day, enabled as refresh_enabled
            from routes.schedule_iiko_network import CachedDayUnavailable
            if (set(body)!={"restaurant","week","refresh_today_only","work_date"}
                    or body["refresh_today_only"] is not True or body["week"]!="current"
                    or type(body["restaurant"]) is not str or not 1<=len(body["restaurant"])<=200
                    or any(ord(c)<32 or ord(c)==127 for c in body["restaurant"])
                    or type(body["work_date"]) is not str or len(body["work_date"])!=10):
                return _json({"error":"invalid_request"},400)
            try:day=date.fromisoformat(body["work_date"])
            except ValueError:return _json({"error":"invalid_request"},400)
            if day.isoformat()!=body["work_date"] or day!=schedule_roster._today():
                return _json({"error":"invalid_request"},400)
            if not refresh_enabled():return _json({"error":"not_found"},404)
            try:result=await refresh_day(user,key,body["restaurant"],day)
            except CachedDayUnavailable:return _json({"error":"temporarily_unavailable"},503)
            return _json(result) if result is not None else _json({"error":"forbidden"},403)
        if "open_today" in body:
            preferred=body.get("restaurant")
            if (set(body) not in ({"open_today"},{"open_today","restaurant"}) or body["open_today"] is not True
                    or ("restaurant" in body and (type(preferred) is not str or not 1<=len(preferred)<=200
                                                    or any(ord(char)<32 for char in preferred)))):
                return _json({"error":"invalid_request"},400)
            from routes.schedule_iiko_network import cached_day_only, CachedDayUnavailable
            try:
                entry=await cached_day_only(user,key,preferred,entry=True)
            except CachedDayUnavailable:
                return _json({"error":"temporarily_unavailable"},503)
            return _json(entry) if entry is not None else _json({"error":"forbidden"},403)
        if not body:
            rows = await _run(schedule_roster.restaurants, user, key)
            if rows is None:
                return _json({"error": "forbidden"}, 403)
            return _json({"restaurants": rows})
        if (set(body) not in ({"restaurant", "week"}, {"restaurant", "week", "attendance_date"}, {"restaurant", "week", "plan_only"}, {"restaurant", "week", "snapshot_only"}, {"restaurant", "week", "refresh_snapshot"}, {"restaurant", "week", "snapshot_day_only"})
                or type(body["restaurant"]) is not str
                or not 1 <= len(body["restaurant"]) <= 200 or any(ord(char) < 32 or ord(char) == 127 for char in body["restaurant"])
                or body["week"] not in ("previous", "current", "next")):
            return _json({"error": "invalid_request"}, 400)
        plan_only = "plan_only" in body
        if plan_only and (body["plan_only"] is not True or body["week"] != "current"):
            return _json({"error":"invalid_request"}, 400)
        snapshot_only = "snapshot_only" in body
        allow_stale = "refresh_snapshot" in body
        if (snapshot_only or allow_stale) and (body["week"] != "current" or body.get("snapshot_only", body.get("refresh_snapshot")) is not True):
            return _json({"error":"invalid_request"}, 400)
        if "snapshot_day_only" in body:
            if body["week"] != "current" or body["snapshot_day_only"] is not True:
                return _json({"error":"invalid_request"},400)
            from routes.schedule_iiko_network import cached_day_only, CachedDayUnavailable
            try:
                result = await cached_day_only(user,key,body["restaurant"])
            except CachedDayUnavailable:
                return _json({"error":"temporarily_unavailable"},503)
            return _json(result) if result is not None else _json({"error":"forbidden"},403)
        previous = body["week"] == "previous"
        if previous and (os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED") != "1"
                         or not await _run(schedule_roster.private_iiko_viewer, user, key)):
            return _json({"error":"forbidden"}, 403)
        fact_date = None
        if "attendance_date" in body:
            try:
                fact_date = schedule_roster.parse_attendance_date(body["attendance_date"], body["week"])
            except ValueError:
                return _json({"error":"invalid_request"}, 400)
        week = await _run(schedule_roster.week, user, key, body["restaurant"], body["week"])
        if week is None:
            return _json({"error": "forbidden"}, 403)
        if not plan_only and (body["week"] == "current" or fact_date is not None):
            from routes.schedule_iiko_pilot import annotate_current_week

            week = await annotate_current_week(user, key, body["restaurant"], week,
                                               attendance_date=fact_date, which=body["week"],
                                               **({"snapshot_only":True} if snapshot_only else {}),
                                               **({"allow_stale":True} if allow_stale else {}))
        if week is None:
            return _json({"error": "forbidden"}, 403)
        if plan_only:
            network_enabled = os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED") == "1"
            pilot_enabled = os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED") == "1"
            if (network_enabled or pilot_enabled) and await _run(schedule_roster.private_iiko_viewer, user, key):
                week["attendance_available"] = True
                if network_enabled:
                    week["history_available"] = True
        if previous:
            if (os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED") != "1"
                    or not await _run(schedule_roster.private_iiko_viewer, user, key)):
                return _json({"error":"forbidden"}, 403)
            week["history_available"] = True
        return _json(week)

    from routes import schedule_roster_v7 as v7

    async def team_schedule_v7(request):
        from routes.portal_pilot import primary_enabled
        from routes.portal_session import _request_db_key, is_portal_same_origin
        from routes.wokker_native import _roster_body
        from psycopg2 import Error as DatabaseError
        if not primary_enabled(request) or not v7.enabled():
            return _json({"error":"not_found"},404)
        if not is_portal_same_origin(request):
            return _json({"error":"forbidden"},403)
        if not is_mobile_portal_session(request) or not (key := _request_db_key(request)):
            return _json({"error":"unauthorized"},401)
        actor=await allowed_user(request)
        if not actor:
            return _json({"error":"unauthorized"},401)
        body=await _roster_body(request)
        try:
            v7.parse_body(body,schedule_roster._today())
        except (ValueError,TypeError):
            return _json({"error":"invalid_request"},400)
        try:
            code,data=await _run(v7.read,actor,key,body)
        except (DatabaseError,ValueError):
            return _json({"error":"temporarily_unavailable"},503)
        return _json(data if code==200 else {"error":"forbidden" if code==403 else "temporarily_unavailable"},code)

    app.router.add_post(v7.API_PATH, team_schedule_v7)
    app.router.add_post(schedule_roster.API_PATH, team_schedule)
    app.router.add_get("/api/control/guest/{guest_view:directory|profile}", guest_document, allow_head=False)
    app.router.add_get("/mobile/{view:team|news|standards|directory|profile}", document)
    app.router.add_get("/portal-staff-mobile.{ext:css|js}", asset)
    app.router.add_post("/api/portal/employee/mobile/{view:team|news|standards|directory|profile}", data)
