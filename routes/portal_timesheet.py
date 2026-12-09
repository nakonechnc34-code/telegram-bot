"""Read-only Timesheet pilot; never accepts legacy or payroll credentials."""
from calendar import monthrange
from datetime import date
from functools import partial
import re

from aiohttp import web

from db import _run
from routes.portal_session import get_portal_session_user, is_portal_host
from routes.timesheet import _sync_timesheet_matrix, _sync_timesheet_restaurants, portal_timesheet_allowed

PREFIX = "/portal-pilot/timesheet"
API = "/api/portal/timesheet"
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def _response(body, status=200):
    return web.json_response(body, status=status, headers=_HEADERS)


def _month_range(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
        raise ValueError()
    first = date.fromisoformat(value + "-01")
    return first.isoformat(), first.replace(day=monthrange(first.year, first.month)[1]).isoformat()


def _rows(employees, key):
    """Match the working tab's iiko precedence without exporting rates or IDs."""
    result = []
    for employee in employees:
        home = employee["main_restaurant_key"]
        entered = employee["data_by_date"]
        imported = employee["imported_by_date"]
        cells = {}
        for day in sorted(entered.keys() | imported.keys()):
            imports = imported.get(day, {})
            cell = imports.get(key) if imports else entered.get(day)
            if cell is None or (cell.get("rk") or home) != key:
                continue
            minutes = cell["minutes"] if cell.get("imported") else round(cell["h"] * 60)
            cells[day] = {"minutes": minutes, "status": cell["s"], "imported": bool(cell.get("imported"))}
        if home == key or cells:
            result.append({"name": employee["full_name"], "position": employee["position"], "days": cells})
    return result


def register_timesheet(app, frontend):
    async def page(request):
        if not is_portal_host(request):
            return web.Response(status=404, headers=_HEADERS)
        user = await get_portal_session_user(request)
        if not portal_timesheet_allowed(user):
            return web.Response(status=303, headers={**_HEADERS, "Location": "/portal-pilot"})
        return web.Response(body=(frontend / "portal-timesheet.html").read_bytes(),
                            content_type="text/html", charset="utf-8", headers=_HEADERS)

    async def action(request):
        user = await get_portal_session_user(request)
        if not user:
            return _response({"error": "Войди через рабочий портал."}, 401)
        if not portal_timesheet_allowed(user):
            return _response({"error": "Доступ запрещён."}, 403)
        if request.match_info["operation"] == "restaurants":
            rows = await _run(_sync_timesheet_restaurants, user)
            return _response({"restaurants": [{"key": row["key"], "name": row["name"]} for row in rows]})
        if request.content_length is None or request.content_length > 4096:
            return _response({"error": "Некорректный запрос."}, 400)
        try:
            body = await request.json()
            if not isinstance(body, dict) or set(body) != {"month", "restaurant"}:
                raise ValueError()
            first, last = _month_range(body["month"])
            key = body["restaurant"]
            if not isinstance(key, str) or not 1 <= len(key) <= 200 or "\x00" in key:
                raise ValueError()
        except (ValueError, TypeError):
            return _response({"error": "Проверь месяц и ресторан."}, 400)
        try:
            employees = await _run(partial(_sync_timesheet_matrix, user["user_id"], first, last, True,
                                           portal_restaurant=key))
        except PermissionError:
            return _response({"error": "Ресторан недоступен."}, 403)
        return _response({"first": first, "last": last, "employees": _rows(employees, key)})

    app.router.add_get(PREFIX, page)
    app.router.add_post(API + "/{operation:restaurants|matrix}", action)
