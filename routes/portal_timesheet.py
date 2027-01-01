"""Timesheet entry using the portal session and existing attendance rules."""
from calendar import monthrange
from datetime import date
from functools import partial
import re

from aiohttp import web
from psycopg2.errors import CheckViolation

from db import _run
from routes.portal_session import get_portal_session_user, is_portal_host
from routes.timesheet import (
    _shift_time, _sync_approval_status, _sync_approval_transition, _sync_save_cell,
    _sync_timesheet_matrix, _sync_timesheet_restaurants, _timesheet_matrix_workbook,
    portal_timesheet_allowed,
)

PREFIX = "/portal-pilot/timesheet"
API = "/api/portal/timesheet"
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_FIELDS = {
    "matrix": set(), "export": set(), "approval": set(),
    "transition": {"action", "revision", "comment"},
    "edit": {"employee", "day", "minutes", "status", "start", "end", "reason", "expected"},
}


def _response(body, status=200):
    return web.json_response(body, status=status, headers=_HEADERS)


def _month_range(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
        raise ValueError()
    first = date.fromisoformat(value + "-01")
    return first.isoformat(), first.replace(day=monthrange(first.year, first.month)[1]).isoformat()


def _rows(employees, key):
    """Match the working tab's iiko precedence without exporting rates."""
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
            if not cell.get("imported"):
                cells[day].update(expected=cell["portal_revision"], start=cell["st"], end=cell["et"],
                                  input_minutes=cell.get("raw_minutes", minutes))
        if home == key or cells:
            result.append({"employee": str(employee["user_id"]), "home": home == key,
                           "name": employee["full_name"], "position": employee["position"], "days": cells})
    return result


async def edit(user, body, first, last, key):
    employee, day, minutes, status = (body[name] for name in ("employee", "day", "minutes", "status"))
    reason, expected = body["reason"], body["expected"]
    if (not isinstance(employee, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", employee)
            or int(employee) >= 2**63 or type(minutes) is not int or not 0 <= minutes <= 1440
            or status not in ("work", "vacation", "sick", "absent")
            or not isinstance(reason, str) or "\x00" in reason or not 1 <= len(reason.strip()) <= 1000
            or (expected is not None and (not isinstance(expected, str) or not 1 <= len(expected) <= 64))):
        raise ValueError()
    if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day or not first <= day <= last:
        raise ValueError()
    start, end = _shift_time(body["start"]), _shift_time(body["end"])
    if status != "work" and (minutes or start or end):
        raise ValueError()
    try:
        saved = await _run(partial(_sync_save_cell, user["user_id"], int(employee), day, minutes / 60,
                                   status, key, start, end, reason.strip(),
                                   portal=True, expected_cell=expected))
    except CheckViolation as error:
        if error.diag.message_primary != "Timesheet is locked for approval":
            raise
        return _response({"error": "Табель закрыт на согласование или уже утверждён."}, 409)
    if saved == "forbidden":
        return _response({"error": "Изменение недоступно."}, 403)
    if saved == "cell_conflict":
        return _response({"error": "Часы уже изменились. Обнови табель."}, 409)
    if saved is False:
        return _response({"error": "Данные iiko нельзя редактировать здесь."}, 409)
    return _response({"saved": True})


async def transition(user, body, month, key):
    action, revision, comment = (body[name] for name in ("action", "revision", "comment"))
    if (action not in ("tu_confirm","submit","approve","return","reopen")
            or type(revision) is not int or not 0 <= revision < 2147483647
            or not isinstance(comment, str) or "\x00" in comment or len(comment) > 2000
            or (action in ("return", "reopen") and not comment.strip())):
        raise ValueError()
    status, data = await _run(partial(_sync_approval_transition, user, key, date.fromisoformat(month),
                                      action, comment.strip(), revision, portal=True))
    if status == 403:
        return _response({"error":"Действие недоступно."}, 403)
    if status == 409:
        message = {"approval_conflict":"Статус изменился. Обнови табель.",
                   "missing_hourly_rates":"Не всем сотрудникам назначены ставки в Табеле."}.get(data["error"], data["error"])
        return _response({"error":message}, 409)
    return _response(data, status)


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
        op = request.match_info["operation"]
        if op == "restaurants":
            from utils.closed_read_gateway_off import dispatch_if_bound
            proxied = await dispatch_if_bound(request, user)
            if proxied is not None:
                return proxied
            rows = await _run(_sync_timesheet_restaurants, user)
            return _response({"restaurants": [{"key": row["key"], "name": row["name"]} for row in rows]})
        if request.content_length is None or request.content_length > 8192:
            return _response({"error": "Некорректный запрос."}, 400)
        try:
            body = await request.json()
            if not isinstance(body, dict) or set(body) != {"month", "restaurant"} | _FIELDS[op]:
                raise ValueError()
            first, last = _month_range(body["month"])
            key = body["restaurant"]
            if not isinstance(key, str) or not 1 <= len(key) <= 200 or "\x00" in key:
                raise ValueError()
            if op == "edit":
                return await edit(user, body, first, last, key)
            if op == "transition":
                return await transition(user, body, first, key)
        except (ValueError, TypeError):
            return _response({"error": "Проверь данные табеля и повтори."}, 400)

        if op != "export":
            approval = await _run(partial(_sync_approval_status, user, key, date.fromisoformat(first), portal=True))
            if approval is None:
                return _response({"error":"Ресторан недоступен."}, 403)
            if op == "approval":
                return _response(approval)
        try:
            employees = await _run(partial(_sync_timesheet_matrix, user["user_id"], first, last, True,
                                           portal_restaurant=key))
        except PermissionError:
            return _response({"error": "Ресторан недоступен."}, 403)
        if op == "export":
            content = await _run(_timesheet_matrix_workbook, employees, first, last, key, "", {key})
            return web.Response(body=content, headers={**_HEADERS,
                "Content-Type":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "Content-Disposition":'attachment; filename="timesheet.xlsx"'})
        return _response({"first": first, "last": last, "approval": approval, "employees": _rows(employees, key)})

    app.router.add_get(PREFIX, page)
    app.router.add_post(API + "/{operation:restaurants|matrix|export|edit|approval|transition}", action)
