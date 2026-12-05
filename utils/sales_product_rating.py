"""Quantity ratings: bounded iiko catalogue parsing and plan/fact calculations.

No transport or persistence side effects. An unverified or partial upstream
report must be represented by fact=None by the caller, never as a counted zero.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from uuid import UUID

CATEGORIES = (
    ("starters", "Закуски"),
    ("extras", "Допы"),
    ("topping", "Топпинг"),
    ("lemonades", "Лимонады"),
)


def catalogue_query(*, search: str = "", group_id: str | None = None,
                    limit: int = 50, offset: int = 0) -> dict:
    if type(search) is not str:
        raise ValueError("Поиск должен быть строкой.")
    search = search.strip()
    if len(search) > 160 or (search and not search.isprintable()):
        raise ValueError("Недопустимый поисковый запрос.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Недопустимый размер страницы.")
    if type(offset) is not int or not 0 <= offset <= 100000:
        raise ValueError("Недопустимый номер страницы.")
    filters = [{"field": "isDeleted", "op": "eq", "value": False}]
    if group_id is not None:
        filters.append({"field": "parentId", "op": "eq", "value": _id(group_id)})
    if search:
        code = search.isascii() and search.isdecimal() and len(search) <= 8
        filters.append({"field": "code" if code else "name", "op": "like", "value": search})
    return {"limit": limit, "offset": offset, "filters": filters}


def _id(value) -> str:
    if type(value) is not str:
        raise ValueError("Неверный код позиции или группы iiko.")
    uid = UUID(value)
    if not uid.int:
        raise ValueError("Неверный код позиции или группы iiko.")
    return str(uid)


def compact_catalogue_page(payload, *, limit: int, offset: int) -> dict:
    """Preserve catalogue identity, only return data needed by the picker."""
    if type(payload) is not dict:
        raise ValueError("Некорректный ответ каталога iiko.")
    items, total = payload.get("items"), payload.get("totalCount")
    if (type(items) is not list or len(items) > limit or type(total) is not int
            or total < 0 or payload.get("offset") != offset
            or (items and total < offset + len(items))):
        raise ValueError("Некорректная страница каталога iiko.")
    products = []
    seen = set()
    for item in items:
        if type(item) is not dict:
            raise ValueError("Некорректная позиция каталога iiko.")
        uid = _id(item.get("productId"))
        name, code, group_id = item.get("name"), item.get("code"), item.get("parentGroupId")
        kind = item.get("type")
        if (uid in seen or type(name) is not str or not 1 <= len(name.strip()) <= 250
                or not name.isprintable() or item.get("isDeleted") is True
                or (code is not None and (type(code) is not str or len(code) > 32
                                          or bool(code) and not code.isprintable()))
                or type(kind) is not str or not 1 <= len(kind) <= 32):
            raise ValueError("Некорректная позиция каталога iiko.")
        seen.add(uid)
        products.append({"id": uid, "name": name.strip(), "code": code or "",
                         "group_id": _id(group_id) if group_id is not None else None,
                         "kind": kind})
    return {"items": products, "total": total,
            "next_offset": offset + len(items) if items and offset + len(items) < total else None}


@dataclass(frozen=True)
class RestaurantQuantity:
    key: str
    plan: int | None
    fact: int | None

    def __post_init__(self):
        if type(self.key) is not str or not self.key:
            raise ValueError("Не задан ресторан.")
        if self.plan is not None and (type(self.plan) is not int or not 0 <= self.plan <= 2**31 - 1):
            raise ValueError("План задаётся целым неотрицательным числом.")
        if self.fact is not None and (type(self.fact) is not int or abs(self.fact) >= 2**52):
            raise ValueError("Факт должен быть целым количеством единиц.")


def calculate_rating(restaurants) -> dict:
    """Weighted totals over exactly the same set of matched rows.

    Ranking uses the exact fraction and competition places. A negative actual
    can be reported when returns exceed sales; it is not clipped to zero.
    """
    restaurants = tuple(restaurants)
    if len({r.key for r in restaurants}) != len(restaurants):
        raise ValueError("Один ресторан не должен встречаться дважды.")
    def ratio(row):
        return Fraction(row.fact, row.plan) if row.fact is not None and row.plan else None
    active = [(r, ratio(r)) for r in restaurants]
    active.sort(key=lambda row: (row[1] is None, -(row[1] or 0), row[0].key))
    rank = 0
    last_ratio = None
    result = []
    for pos, (row, fraction) in enumerate(active, 1):
        if fraction is not None and fraction != last_ratio:
            rank = pos
        last_ratio = fraction
        result.append({
            "key": row.key, "plan": row.plan, "fact": row.fact,
            "place": rank if fraction is not None else None,
            "percent": round(float(100*fraction), 1) if fraction is not None else None,
            "difference": row.fact - row.plan if row.fact is not None and row.plan is not None else None,
        })
    eligible = [r for r, f in active if f is not None]
    plan = sum(r.plan for r in eligible)
    fact = sum(r.fact for r in eligible)
    return {
        "rows": result,
        "totals": {"plan": plan if eligible else None, "fact": fact if eligible else None,
                   "percent": round(float(Fraction(100*fact, plan)), 1) if plan else None,
                   "matched": len(eligible), "total": len(restaurants)},
    }
