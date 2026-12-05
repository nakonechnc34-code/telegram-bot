"""One-day read-only iiko product preview; not an import or a ranking."""
from decimal import Decimal
from scripts import check_iiko_sales_access as access
from utils import iiko_sales as sales

MAX_ROWS = 700
_LABELS = {
    "product": ({"блюдо", "название блюда", "dish", "dish name", "наименование товара", "product name"},),
    "source": ({"источник заказа", "order source", "источник продаж", "sales source"},
               {"тип заказа", "order type"}),
    "quantity": ({"количество блюд", "dish amount", "dish quantity", "количество товара", "product quantity",
                  "количество проданных блюд"},),
}
_FIELDS = {"product": "canGroup", "source": "canGroup", "quantity": "canAggregate"}


def _get_field(columns, what):
    for labels in _LABELS[what]:
        candidates = [
            c for c in columns
            if (isinstance(c.get("displayName"), str) and c["displayName"].strip().casefold() in labels
                and c.get(_FIELDS[what]) is True and sales.FIELD_NAME.fullmatch(c["name"]))
        ]
        if len(candidates) > 1:
            return None
        if candidates:
            return candidates[0]
    return None


def _text(x, max_len=150):
    if not isinstance(x, str) or not 1 <= len(x) <= max_len or x.strip() != x or not x.isprintable():
        raise ValueError
    return x


def query_preview(opener, token, department, day, columns):
    required = {sales.DAY_FIELD: ("canFilter", "canGroup"), sales.DEPARTMENT_ID: ("canFilter", "canGroup")}
    by_name = {c["name"]: c for c in columns}
    fields = {k: _get_field(columns, k) for k in _FIELDS}
    missing = [k for k, v in fields.items() if not v]
    if missing or not all(by_name.get(k, {}).get(p) is True for k in required for p in required[k]):
        return {"outcome": "fields_missing", "missing": missing or ["restaurant_or_date"], "rows": []}
    product, source, quantity = (fields[k]["name"] for k in ("product", "source", "quantity"))
    if len({product, source, quantity, *required}) != 5:
        return {"outcome": "fields_missing", "missing": ["identity"], "rows": []}
    plan = sales._sales_query(day, day, {sales.DEPARTMENT_ID: department},
                             [sales.DAY_FIELD, sales.DEPARTMENT_ID, product, source], [quantity])
    result = access.iiko_request(opener, 3, plan, token, timeout=16)
    try:
        raw = result["data"]
        if not isinstance(raw, list) or len(raw)>MAX_ROWS:
            raise ValueError
        seen = set()
        rows = []
        for r in raw:
            if r[sales.DAY_FIELD] != day.isoformat() or sales._nonzero_uuid(r[sales.DEPARTMENT_ID]) != department:
                raise ValueError
            item, channel = _text(r[product]), r[source]
            channel = None if channel is None or channel == "" else _text(channel)
            number = r[quantity]
            if isinstance(number, bool) or not isinstance(number, (int, Decimal)):
                raise ValueError
            n=Decimal(number)
            if not n.is_finite() or abs(n)>10000000 or n!=n.quantize(Decimal("0.001")) or (item, channel) in seen:
                raise ValueError
            seen.add((item, channel))
            rows.append({"name": item, "source": channel, "quantity": format(n.normalize(), "f")})
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return {"outcome": "invalid_rows", "rows": []}
    rows.sort(key=lambda r:(r["source"] is None, (r["source"] or "").casefold(), -Decimal(r["quantity"]), r["name"].casefold()))
    return {"outcome": "preview" if rows else "empty", "rows": rows,
            "source_label": fields["source"]["displayName"]}


def preview(name, code, day):
    with access.manual_session() as opener:
        values = access.credentials(interactive=False)
        token = access.report_token(access.iiko_request(opener, 0, values, timeout=8))
        tree = access.iiko_request(opener, 4, {}, token, timeout=access.MANUAL_METADATA_TIMEOUT)
        uid, _ = sales._department_match(tree, name, code)
        if not uid:
            return {"outcome": "restaurant_unverified", "rows": []}
        fields = access.sales_report_columns(opener, token, timeout=access.MANUAL_METADATA_TIMEOUT)
        return query_preview(opener, token, uid, day, fields)
