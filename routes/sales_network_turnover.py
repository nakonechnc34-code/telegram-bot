"""A separate, read-only revenue projection. Never changes general Sales authority."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from aiohttp import web

import db
from routes.portal_access import role_for
from routes.sales import _sales_restaurant_scope
from utils.portal_policy import Role

_MOSCOW = ZoneInfo("Europe/Moscow")
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def network_turnover_allowed(user):
    if not user or user.get("is_fired"):
        return False
    position = user.get("position")
    if not isinstance(position, str):
        return user.get("is_super_admin") is True
    canonical = " ".join(position.casefold().split())
    if canonical == "тайный гость":
        return False
    return (canonical == "специалист по стандартам" or
            role_for(position, user.get("is_super_admin") is True) in {
                Role.OWNER, Role.TERRITORY, Role.HR, Role.PROJECT,
            })


def _json(payload, status=200):
    return web.json_response(payload, status=status, headers=_HEADERS)


async def network_turnover(request, user):
    if not network_turnover_allowed(user):
        return _json({"error": "forbidden"}, 403)
    now = datetime.now(_MOSCOW)
    try:
        if set(request.query) - {"date_from", "date_to"} or len(request.query) not in {0, 2}:
            raise ValueError()
        if request.query:
            start = date.fromisoformat(request.query["date_from"])
            end = date.fromisoformat(request.query["date_to"])
        else:
            start = end = now.date()
        if start < date(2000, 1, 1) or end > now.date() or not 0 <= (end-start).days <= 366:
            raise ValueError()
    except (ValueError, KeyError):
        return _json({"error": "Выбери период от 1 до 367 дней, не позднее сегодняшней даты."}, 400)
    async with db.get_pool(request.app).acquire() as conn:
        # Keep the existing Sales handling of Office, closed points and history.
        allowed = await _sales_restaurant_scope(request, conn, user=user, period=(start, end),
                                                network_turnover=True)
        rows = await conn.fetch("""
            SELECT r.key, r.name, COALESCE(SUM(sr.total_amount), 0) AS turnover,
                   COUNT(sr.id) > 0 AS has_data
            FROM restaurants r
            LEFT JOIN sales_records sr ON sr.restaurant_key=r.key
                 AND sr.sale_date >= $1 AND sr.sale_date < $2
            WHERE r.key = ANY($3::text[])
            GROUP BY r.key, r.name, r.sort ORDER BY r.sort NULLS FIRST, r.name, r.key
        """, start, end + timedelta(days=1), allowed)
    return _json({
        "date_from": start.isoformat(), "date_to": end.isoformat(),
        "total": float(sum(row["turnover"] for row in rows)),
        "has_data": any(row["has_data"] for row in rows),
        "restaurants": [{"key": row["key"], "name": row["name"], "turnover": float(row["turnover"]),
                         "has_data": row["has_data"]} for row in rows],
    })
