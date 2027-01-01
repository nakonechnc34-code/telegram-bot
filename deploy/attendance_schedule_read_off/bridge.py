"""Explicit OFF adapter for the native employee registrar. Never imported by the public portal."""

import asyncio
import re
import time
from dataclasses import dataclass

from aiohttp import web
from channel import wire
from contract import ROUTES, Hold, check, need, point, source, strict
from psycopg2 import Error as DatabaseError

HOST = "wokkeruser.ru"
ORIGIN = "https://" + HOST
WORKSPACE = "/api/portal/workspace"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "same-origin", "X-Content-Type-Options": "nosniff"}
PAGES = {"/timesheet": "time", "/schedule": "schedule"}
ASSETS = {
    "/timesheet.js": ("time", "v=password-campaign-1"),
    "/schedule.js": ("schedule", "v=shift-fast-switch-2"),
    "/schedule.css": ("schedule", "v=shift-employee-search-1"),
}


@dataclass(frozen=True)
class Receipt:
    """Trusted central callback only. Require a live grant and a certified data window."""

    uid: int
    module: str
    generation: str
    expires: float
    first: str
    last: str
    # Exact authorized subset from the directory, not browser-supplied point keys.
    points: tuple  # (key, name, current territory_manager_id)


def scope(user, module, receipt, args):
    from contract import day

    from routes.portal_access import role_for
    from routes.timesheet import portal_timesheet_allowed
    from utils.portal_policy import Role, Scope, action_scope
    from utils.schedule_access import schedule_allowed

    uid = user["user_id"]
    need(
        type(uid) is int
        and uid > 0
        and type(user["is_super_admin"]) is bool
        and user["is_fired"] is False
        and user["is_blocked"] is False
    )
    position = " ".join(user["position"].lower().split())
    need(position and position != "тайный гость")
    permitted = portal_timesheet_allowed if module == "time" else schedule_allowed
    if not permitted(user):
        return ()
    role = role_for(user["position"], user["is_super_admin"])
    limit = action_scope(role, module + ".open")
    need(limit in (Scope.NETWORK, Scope.TERRITORY))
    if not receipt:
        return ()
    need(
        type(receipt) is Receipt
        and type(receipt.uid) is int
        and receipt.uid == uid
        and receipt.module == module
        and type(receipt.generation) is str
        and 0 < len(receipt.generation) <= 128
        and 0 < receipt.expires - time.time() <= 120
    )
    first, last = day(receipt.first), day(receipt.last)
    need(first <= last)
    if "date_from" in args:
        need(first <= day(args["date_from"]) <= day(args["date_to"]) <= last)
    if "monday" in args:
        from datetime import timedelta

        need(first <= day(args["monday"]) and day(args["monday"]) + timedelta(days=6) <= last)
    if "month" in args:
        from calendar import monthrange

        start = day(args["month"])
        need(first <= start and start.replace(day=monthrange(start.year, start.month)[1]) <= last)
    rows = receipt.points
    need(type(rows) is tuple and 0 < len(rows) <= 100)
    seen = set()
    for key, name, manager in rows:
        need(point(key) not in seen and type(name) is str and 0 < len(name) <= 150)
        need(
            key.casefold() not in ("office", "офис") and name.strip().casefold() not in ("", "office", "офис")
        )
        need(manager is None or type(manager) is int and manager > 0)
        if limit == Scope.TERRITORY or role == Role.TERRITORY:
            need(role == Role.TERRITORY and manager == uid)
        seen.add(key)
    return tuple(sorted(rows))


def error(status):
    return web.json_response({"error": "Раздел недоступен."}, status=status, headers=HEADERS)


def once(text, before, after):
    need(text.count(before) == 1)
    return text.replace(before, after)


def frontend(path):
    if path in PAGES:
        file = path[1:]
        data = once(
            source("frontend/" + file + ".html"),
            "<head>",
            '<head><meta name="wokker-portal" content="' + file + '">',
        )
        hidden = (
            "[data-page]:not([data-page='0']):not([data-page='1']),#matrix-heading-actions,"
            "#home-heading-actions,#matrix-history-link,#home-approval-link,#home-supplement-link,"
            "#home-import-errors-link,#login-panel"
            if file == "timesheet"
            else "#login,#publish,#save,#add,#nav-settings"
        )
        data = once(data, "</head>", "<style>" + hidden + "{display:none!important}</style></head>")
        anchor = 'id="workspace-name"' if file == "timesheet" else 'id="portal-home"'
        need(anchor in data)
        data = once(
            data,
            "</head>",
            "<style>#"
            + anchor.split('"')[1]
            + "::after{content:' · Только просмотр';font-size:.85em}</style></head>",
        )
        return web.Response(
            text=data,
            content_type="text/html",
            headers={
                **HEADERS,
                "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
            },
        )
    raw = source("frontend" + path)
    if path == "/timesheet.js":
        # Leave original calendar, charts, territory filters and status badges intact.
        raw = once(
            raw,
            "function showPage(index) {",
            "function showPage(index) { if (![0,1].includes(index)) return;",
        )
        raw = once(
            raw,
            "function openEditor(employee, cell, date) {",
            "function openEditor(employee, cell, date) { return;",
        )
        raw = once(
            raw,
            "if(cell.imported){button.disabled=true;",
            "button.disabled=true;if(cell.imported){button.disabled=true;",
        )
        # No speculative finance/import/supplement requests, even for an owner.
        for endpoint in (
            "payment-registers/accounts",
            "import_attendance/partial_reports",
            "payment-registers/supplements",
        ):
            raw = once(
                raw,
                "        api('/api/timesheet/" + endpoint + "',{method:'GET'})",
                "        Promise.reject(new Error('HOLD'))",
            )
    if path.endswith(".js"):
        raw += "\nwindow.addEventListener('pageshow',e=>{if(e.persisted)location.reload()});\n"
    mime = "text/css" if path.endswith(".css") else "application/javascript"
    return web.Response(text=raw, content_type=mime, headers=HEADERS)


def exact(request, marker=False):
    h = request.headers
    if h.getall("Host", []) != [HOST] or request.rel_url.raw_path != request.path:
        return False
    if any(
        k.lower() in {"authorization", "forwarded", "x-real-ip", "content-encoding"}
        or k.lower().startswith(("x-forwarded-", "x-wokker-"))
        and not (marker and k.lower() == "x-wokker-portal")
        for k in h
    ):
        return False
    if len(h.getall("Cookie", [])) != 1:
        return False
    from routes.portal_session import PORTAL_COOKIE_NAME

    if sum(c.partition("=")[0].strip() == PORTAL_COOKIE_NAME for c in h["Cookie"].split(";")) != 1:
        return False
    if marker and h.getall("X-Wokker-Portal", []) != ["timesheet"]:
        return False
    return (
        h.getall("Origin", []) == [ORIGIN]
        if request.method == "POST"
        else h.getall("Origin", []) in ([], [ORIGIN])
    )


async def parse(request, module, op):
    if op == "approvals":
        need(
            not request.can_read_body
            and re.fullmatch(r"month=\d{4}-\d{2}-01", request.rel_url.raw_query_string)
        )
        args = {"month": request.query["month"]}
    else:
        need(not request.rel_url.raw_query_string)
        if module == "time" and op in ("restaurants", "workspace"):
            need(not request.can_read_body)
            args = {}
        else:
            need(
                0 < (request.content_length or 0) <= 1024
                and request.content_type == "application/json"
                and len(request.headers.getall("Content-Type", [])) == 1
            )
            args = strict(await request.read())
    check(module, op, args)
    return args


def isolated(verified_directory, channels):
    """Explicit test composition inside the dedicated registrar only, with no startup hook."""
    from routes import portal_session as central

    need(callable(verified_directory))
    need(set(channels) == {"time", "schedule"})
    need(all(ch.module == key for key, ch in channels.items()))
    need(channels["time"].path != channels["schedule"].path)
    need(channels["time"].secret != channels["schedule"].secret)

    async def resolve(request, module, args):
        user = await central.get_portal_session_user(request)
        if not user or central.is_mobile_portal_session(request):
            return None
        snapshot = wire(user)
        async with asyncio.timeout(3):
            receipt = await verified_directory(user, module)
        need(snapshot == wire(user))
        rows = scope(user, module, receipt, args)
        if not rows or args.get("restaurant_key", rows[0][0]) not in {r[0] for r in rows}:
            return None
        return snapshot, (receipt.generation, receipt.first, receipt.last), rows, receipt.expires

    async def workspace(request, handler):
        # First use the original exact gate. Its held modules are the ceiling.
        first = await central.get_portal_session_user(request)
        response = await handler(request)
        if response.status != 200 or not first:
            return response
        payload = strict(response.body)
        for link, module in PAGES.items():
            if module not in payload["held_modules"]:
                continue
            try:
                current = await resolve(request, module, {})
                if current and current[0] == wire(first):
                    payload["held_modules"].remove(module)
                    payload["connected_modules"][module] = link
                    payload["preview_modules"].append(module)
            except (Hold, KeyError, TypeError, ValueError, TimeoutError, OSError):
                # Failure of one authority leaves its tile held.
                continue
        if await central.get_portal_session_user(request) != first:
            return error(403)
        return web.json_response(payload, headers=HEADERS)

    @web.middleware
    async def bridge(request, handler):
        path = request.path
        if path in ("/portal-pilot.js", "/portal-module-launch.js"):
            if not isinstance(request.app.get(central._EMPLOYEE_PILOT), NativeEmployeePilot):
                return error(503)
            result = await handler(request)
            if result.status != 200:
                return result
            # Only the isolated copy. Preserve #1112 Sales GET and all other forms.
            if path == "/portal-module-launch.js":
                raw = once(
                    source("frontend/portal-module-launch-native-sales.js"), '"/schedule", "/timesheet", ', ""
                )
            else:
                raw = source("frontend/portal-pilot.js")
                need(result.body == raw.encode())
                raw = once(
                    raw,
                    'key === "schedule" || key === "medbooks"',
                    'key === "schedule" || key === "time" || key === "medbooks"',
                )
            return web.Response(text=raw, content_type="application/javascript", headers=HEADERS)
        if path not in PAGES and path not in ROUTES and path not in ASSETS and path != WORKSPACE:
            return await handler(request)
        try:
            if not isinstance(request.app.get(central._EMPLOYEE_PILOT), NativeEmployeePilot):
                return error(503)
            if path == WORKSPACE:
                if request.method != "GET" or not exact(request):
                    return await handler(request)
                return await workspace(request, handler)
            if path in ROUTES:
                method, module, op = ROUTES[path]
                if request.method != method:
                    return error(404)
            else:
                module, query = ASSETS[path] if path in ASSETS else (PAGES[path], "")
                op = None
                if (
                    request.method != "GET"
                    or request.rel_url.raw_query_string != query
                    or request.can_read_body
                ):
                    return error(404)
            marker = module == "time" and op is not None
            if not request.headers.get("Cookie"):
                return error(401)
            if not exact(request, marker):
                return error(403)
            try:
                args = await parse(request, module, op) if op else {}
            except (Hold, ValueError, TypeError, RecursionError):
                return error(400)
            if not await central.get_portal_session_user(request):
                return error(401)
            before = await resolve(request, module, args)
            if not before:
                return error(403)
            if op:
                value = await channels[module].request(before[2], op, args)
                result = web.Response(body=wire(value), content_type="application/json", headers=HEADERS)
            else:
                result = frontend(path)
            after = await resolve(request, module, args)
            if not after or before[:3] != after[:3] or before[3] <= time.time():
                return error(403)
            return result
        except (Hold, KeyError, ValueError, TypeError):
            return error(403)
        except (OSError, EOFError, DatabaseError, RuntimeError, ArithmeticError):
            # No exception detail (identity, session or transport data) at the boundary.
            return error(503)

    from utils.native_employee_pilot import NativeEmployeePilot

    return bridge
