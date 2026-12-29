"""Shared Sales directory projection and existing authorization predicates."""
from datetime import date
import json

from aiohttp import web
from utils.operations_roles import operations_admin
from utils.sales_restaurant_status import active_sql

def is_ordinary_standards_specialist(user):
    position = user.get("position") if user else None
    return (isinstance(position, str) and user.get("is_super_admin") is not True
            and " ".join(position.casefold().split()) == "специалист по стандартам")


def standards_sales_read_allowed(user):
    return bool(is_ordinary_standards_specialist(user) and user.get("login") and not user.get("is_fired"))


def _sales_allowed(user):
    """Owner and operations delegates inherit Sales; other admins need a grant."""
    if not user or user.get("is_fired") or (user.get("position") or "").strip().casefold()=="тайный гость":
        return False
    if is_ordinary_standards_specialist(user):
        return False
    if operations_admin(user):
        return True
    if not user.get("is_admin"):
        return False
    perms = user.get("permissions") or {}
    if isinstance(perms, str):
        try:
            perms = json.loads(perms)
        except (ValueError, TypeError):
            return False
    return isinstance(perms, dict) and perms.get("sales_access") is True



def is_sales_office(name, key=None):
    return (str(key or "").strip().casefold() == "office"
            or str(name or "").strip().casefold() == "офис")


def scope_query(*, active_only=False, period=None, today=None):
    clause, params = "", []
    if active_only:
        clause = " WHERE " + active_sql("r.force_status")
    elif period is not None:
        start, end = period
        clause = " WHERE " + active_sql("r.force_status")
        if end < today:
            clause += """
                OR EXISTS (SELECT 1 FROM sales_records sr WHERE sr.restaurant_key=r.key
                           AND sr.sale_date BETWEEN $1 AND $2)
            """
            params = [start, end]
    return "SELECT r.key, r.name FROM restaurants r" + clause, params


def filter_scope(rows, allowed):
    return [r["key"] for r in rows if not is_sales_office(r["name"], r["key"])
            and (allowed is None or r["key"] in allowed)]


def parse_directory(body):
    start = end = None
    if not isinstance(body, dict):
        return web.json_response({"error": "Некорректный запрос"}, status=400)
    directory_only = body.get("directory_only") is True
    if "date_from" in body or "date_to" in body:
        try:
            start, end = date.fromisoformat(body["date_from"]), date.fromisoformat(body["date_to"])
            if not 0 <= (end-start).days <= 366:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            return web.json_response({"error": "Некорректный период"}, status=400)
    return directory_only, start, end


async def directory_response(conn, allowed, directory_only):
    # Period filters need only the directory. Avoid three correlated,
    # all-history sales scans per restaurant unless requested by a legacy caller.
    directory_fields = """
        r.key, r.name, r.address,
        CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL
             ELSE r.territory_manager_id END AS territory_manager_id,
        CASE WHEN lower(btrim(COALESCE(u.position, ''))) = 'тайный гость' THEN NULL
             ELSE u.full_name END AS territory_manager_name
    """
    metrics_fields = """
        , (SELECT COUNT(*) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_records
        , (SELECT COALESCE(SUM(total_amount),0) FROM sales_records sr WHERE sr.restaurant_key = r.key) total_sales
        , (SELECT MAX(sale_date) FROM sales_records sr WHERE sr.restaurant_key = r.key) last_sale_date
    """ if not directory_only else ""
    restriction = "WHERE r.key = ANY($1::text[])" if allowed is not None else ""
    rows = await conn.fetch(f"""
        SELECT {directory_fields} {metrics_fields}
        FROM restaurants r LEFT JOIN users u ON u.user_id = r.territory_manager_id
        {restriction} ORDER BY r.sort NULLS FIRST, r.name
    """, *([allowed] if allowed is not None else []))
    data = []
    for row in rows:
        item = {
            "key": row["key"], "name": row["name"], "address": row["address"],
            "territory_manager_id": str(row["territory_manager_id"]) if row["territory_manager_id"] is not None else None,
            "territory_manager_name": row["territory_manager_name"],
        }
        if not directory_only:
            item.update(
                total_records=int(row["total_records"] or 0),
                total_sales=float(row["total_sales"] or 0),
                last_sale_date=str(row["last_sale_date"]) if row["last_sale_date"] else None,
            )
        data.append(item)
    return web.json_response({"success": True, "data": data})


