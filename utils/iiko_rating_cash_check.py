"""Read-only proof of cash receipt attribution. Never returns receipt identifiers."""

import logging
import re
from decimal import Decimal
from time import monotonic
from uuid import UUID

from scripts import check_iiko_sales_access as access
from utils import iiko_rating_preview as preview, iiko_sales as sales

logger = logging.getLogger(__name__)

MAX_ROWS = 1200
KNOWN_CHANNELS = {"Зал", "Доставка", "Приложение", "Киоск"}
_FIELDS = {
    "payment": {"тип оплаты", "типы оплат", "типы оплаты", "способ оплаты", "payment type", "payment types", "payment method"},
    "receipt": {"идентификатор чека", "id чека", "uuid чека", "receipt id", "receipt uuid", "check id", "check uuid"},
    "product_id": {"идентификатор блюда", "id блюда", "идентификатор товара", "id товара", "dish id",
                   "dish uuid", "product id", "product uuid"},
}


_RECEIPT_HINT = re.compile(r"receipt|check|order|transaction|чек|заказ|транзакц|операци", re.I)
_METADATA_LIMIT = 40
# Live SALES metadata must explicitly advertise grouping for these fields.
_STATUS_FIELDS = ("Storned", "OrderDeleted")
_STATUS_VALUES = {"true": "Да", "false": "Нет", "да": "Да", "нет": "Нет"}
_ORDER_LINK = "UniqOrderId.Id"
_ORDER_LINK_LABELS = {"id заказа", "order id", "order uuid", "идентификатор заказа"}


def _receipt_candidates(columns):
    """Offer catalog metadata for diagnosis, never use it to identify or count a receipt."""
    candidates = []
    for c in columns:
        name, label = c.get("name"), c.get("displayName")
        if (type(name) is not str or not sales.FIELD_NAME.fullmatch(name)
                or type(label) is not str or not label or len(label) > 120 or not label.isprintable()
                or not _RECEIPT_HINT.search(name + " " + label)):
            continue
        candidates.append({"name": name, "label": label, "group": c.get("canGroup") is True,
                           "filter": c.get("canFilter") is True, "aggregate": c.get("canAggregate") is True})
    candidates.sort(key=lambda c: (not c["group"], c["name"].casefold()))
    return {"columns": candidates[:_METADATA_LIMIT], "truncated": len(candidates) > _METADATA_LIMIT}



def _id(value):
    try:
        if type(value) is str and (uid := UUID(value)).int:
            return str(uid)
    except ValueError:
        pass
    raise ValueError


def _fields(columns, scope):
    names = {c["name"]: c for c in columns}
    fields = {k: sales._group_by_labels(columns, labels) for k, labels in _FIELDS.items()}
    for key, identifiers in {
        "receipt": {"Receipt.Id", "ReceiptId", "Check.Id", "CheckId"},
        "product_id": {"Dish.Id", "DishId", "Product.Id", "ProductId"},
    }.items():
        if not fields[key]:
            possible = [field for field in identifiers if names.get(field, {}).get("canGroup") is True]
            if len(possible) == 1:
                fields[key] = possible[0]
    # The working SALES catalog exposes this exact field as an order ID.
    # It links lines to payments but must not be presented as a fiscal receipt ID.
    order_meta = names.get(_ORDER_LINK, {})
    order_label = order_meta.get("displayName")
    if (not fields["receipt"] and order_meta.get("canGroup") is True
            and type(order_label) is str and order_label.strip().casefold() in _ORDER_LINK_LABELS):
        fields["receipt"] = _ORDER_LINK
    quantity = preview._get_field(columns, "quantity")
    fields["quantity"] = quantity["name"] if quantity else None
    if fields["product_id"] and names.get(fields["product_id"], {}).get("canFilter") is not True:
        fields["product_id"] = None
    required = (sales.DAY_FIELD, *scope)
    if not all(names.get(f, {}).get(cap) is True for f in required for cap in ("canFilter", "canGroup")):
        return fields, ["restaurant_or_date"]
    missing = [k for k, v in fields.items() if not v]
    if not missing and len(set((*fields.values(), *required, sales.NET_FIELD))) != len(fields) + len(required) + 1:
        missing = ["identity"]
    if names.get(sales.NET_FIELD, {}).get("canAggregate") is not True:
        missing.append("payment_report")
    return fields, missing


def _rows(report, day, scope):
    rows = report["data"]
    if type(rows) is not list or len(rows) > MAX_ROWS:
        raise ValueError
    for row in rows:
        if type(row) is not dict or row[sales.DAY_FIELD] != day.isoformat():
            raise ValueError
        for field, expected in scope.items():
            value = sales._nonzero_uuid(row[field]) if field == sales.DEPARTMENT_ID else row[field]
            if value != expected:
                raise ValueError
        yield row


def _opening_hour(value):
    if type(value) is str and re.fullmatch(r"[0-9]{1,2}", value):
        value = int(value)
    return value if type(value) is int and 0 <= value <= 23 else None


def _flag(value):
    if type(value) is bool:
        return "Да" if value else "Нет"
    return _STATUS_VALUES.get(value.strip().casefold(), "") if type(value) is str else ""


def join_reports(products, payments, *, fields, mapping, selected, day, scope, breakdown=False):
    """Sum products once per confirmed receipt or order with exclusively cash-channel payments."""
    receipt, product, quantity, payment = (fields[k] for k in ("receipt", "product_id", "quantity", "payment"))
    orders, methods = {}, {}
    seen = set()
    item_rows = {} if breakdown else None
    hour_field = fields.get("opening_hour") if breakdown else None
    status_fields = fields.get("status", ()) if breakdown else ()
    try:
        for row in _rows(products, day, scope):
            identity, pid = _id(row[receipt]), _id(row[product])
            value = row[quantity]
            raw_status = tuple(row.get(field) for field in status_fields)
            if any(type(flag) not in (str, bool, int, type(None)) for flag in raw_status):
                raise ValueError
            # Grouping by statuses may legitimately split one product within an order.
            # Identical grouped rows are still rejected, as in the worker.
            unique = (identity, pid, *raw_status)
            if pid not in selected or unique in seen or type(value) not in (int, Decimal):
                raise ValueError
            value = Decimal(value)
            if not value.is_finite() or abs(value) > 10_000_000 or value != value.quantize(Decimal("0.001")):
                raise ValueError
            seen.add(unique)
            orders[identity] = orders.get(identity, Decimal(0)) + value
            if item_rows is not None:
                hour = _opening_hour(row.get(hour_field)) if hour_field else None
                item_rows.setdefault(identity, []).append((pid, hour, tuple(map(_flag, raw_status)), value))
        for row in _rows(payments, day, scope):
            identity = _id(row[receipt])
            label = row[payment]
            if label is not None and (type(label) is not str or len(label) > 150 or label and not label.isprintable()):
                raise ValueError
            amount = sales._amount(row[sales.NET_FIELD])
            labels = methods.setdefault(identity, {})
            if label in labels:
                raise ValueError
            labels[label] = amount
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return {"outcome": "invalid_rows"}
    if not orders:
        return {"outcome": "no_product_rows"}
    if orders.keys() - methods.keys():
        return {"outcome": "unmatched_receipts"}
    eligible = 0
    mixed = 0
    unknown = 0
    total = Decimal(0)
    by_item_and_payment = {} if breakdown else None
    for identity, count in orders.items():
        labels = methods[identity]
        # iiko's zero "Без оплаты" placeholder does not identify a second channel
        # when this same order has an actual payment in a configured channel.
        if any(label is not None and not sales._without_payment(label)
               and amount != 0 and mapping.get(label) in KNOWN_CHANNELS
               for label, amount in labels.items()):
            labels = {label: amount for label, amount in labels.items()
                      if label is None or amount != 0 or not sales._without_payment(label)}
        channels = {mapping.get(label) for label in labels} if None not in labels else {None}
        if not channels or not channels <= KNOWN_CHANNELS:
            unknown += 1
        elif channels == {"Зал"}:
            eligible += 1
            total += count
            if by_item_and_payment is not None:
                # A purchase with multiple cash methods remains one set of items.
                payment_types = tuple(sorted(labels))
                for pid, hour, status, value in item_rows[identity]:
                    key = (pid, hour if hour is not None else 24, payment_types, status)
                    by_item_and_payment[key] = by_item_and_payment.get(key, Decimal(0)) + value
        elif "Зал" in channels:
            mixed += 1
    def with_breakdown(result):
        if by_item_and_payment is not None:
            result["breakdown"] = [
                {"product_id": pid, "payment_types": list(payment_types), "quantity": format(value, "f"),
                 **({"opening_hour": hour if hour < 24 else None} if hour_field else {}),
                 **({"status": dict(zip(status_fields, status))} if status_fields else {})}
                for (pid, hour, payment_types, status), value in sorted(by_item_and_payment.items())
            ]
        return result

    if mixed or unknown:
        result = {"outcome": "ambiguous_payments", "mixed": mixed, "unmapped": unknown}
        if eligible and total == total.to_integral_value() and abs(total) <= 10_000_000:
            result["confirmed_quantity"] = int(total)
            return with_breakdown(result)
        return result
    if not eligible:
        return {"outcome": "no_cash_receipts"}
    if total != total.to_integral_value() or abs(total) > 10_000_000:
        return {"outcome": "invalid_quantity"}
    if receipt == _ORDER_LINK:
        return with_breakdown({"outcome": "preview", "quantity": int(total), "cash_orders": eligible})
    return with_breakdown({"outcome": "preview", "quantity": int(total), "cash_receipts": eligible})


def check(name, code, day, selected, mapping, *, breakdown=False):
    return _check(name, code, day, selected, mapping, breakdown=breakdown)


def check_categories(name, code, day, categories, mapping):
    """Reuse one pair of reports for all configured categories for a restaurant/day."""
    selected = set().union(*categories.values())
    result = _check(name, code, day, selected, mapping, categories=categories)
    return result.get("categories", {key: result for key in categories})


def _check(name, code, day, selected, mapping, *, categories=None, breakdown=False):
    if not selected or not any(v == "Зал" for v in mapping.values()):
        return {"outcome": "not_configured"}
    started = monotonic()
    with access.manual_session() as opener:
        values = access.credentials(interactive=False)
        token = access.report_token(access.iiko_request(opener, 0, values, timeout=8))
        tree = access.iiko_request(opener, 4, {}, token, timeout=10)
        try:
            uid, unique_name = sales._department_match(tree, name, code)
        except sales.SyncError:
            return {"outcome": "restaurant_unverified"}
        columns = access.cached_manual_report_columns(values)
        if columns is None:
            columns = access.sales_report_columns(opener, token, timeout=10, cache_for=values)
        scope = preview._preview_scope(columns, uid, name, code, unique_name)
        if scope is None:
            return {"outcome": "fields_missing", "missing": ["restaurant_or_date"]}
        fields, missing = _fields(columns, scope)
        if missing:
            result = {"outcome": "fields_missing", "missing": missing}
            if "receipt" in missing:
                result["receipt_candidates"] = _receipt_candidates(columns)
            return result
        start = [sales.DAY_FIELD, *scope, fields["receipt"]]
        groups = [*start, fields["product_id"]]
        if breakdown:
            hour = sales._group_by_labels(columns, {"час открытия", "opening hour", "hour of opening"})
            if hour and hour not in (*groups, fields["quantity"], fields["payment"], sales.NET_FIELD):
                fields["opening_hour"] = hour
                groups.append(hour)
            groupable = {c["name"] for c in columns if c.get("canGroup") is True}
            status = tuple(field for field in _STATUS_FIELDS if field in groupable and field not in groups)
            if status:
                fields["status"] = status
                groups.extend(status)
        product_query = sales._sales_query(day, day, scope, groups, [fields["quantity"]])
        product_query["filters"].append({"name": fields["product_id"], "filterType": "IncludeValues",
                                         "values": sorted(selected)})
        products = access.iiko_request(opener, 3, product_query, token, timeout=10)
        if isinstance(products, dict) and products.get("data") == []:
            return {"outcome": "no_product_rows"}
        payment_query = sales._sales_query(day, day, scope, [*start, fields["payment"]], [sales.NET_FIELD])
        payments = access.iiko_request(opener, 3, payment_query, token, timeout=10)
        if categories is None:
            return join_reports(products, payments, fields=fields, mapping=mapping, selected=selected,
                                day=day, scope=scope, breakdown=breakdown)
        fetched = monotonic()
        try:
            rows = list(_rows(products, day, scope))
            identity = fields["product_id"]
            classified = [(row, _id(row[identity])) for row in rows]
            if any(pid not in selected for _, pid in classified):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return {"outcome": "invalid_rows"}
        results = {
            key: join_reports({"data": [row for row, pid in classified if pid in members]}, payments,
                              fields=fields, mapping=mapping, selected=members, day=day, scope=scope)
            for key, members in categories.items()
        }
        if any(result["outcome"] in {"preview", "no_cash_receipts"} for result in results.values()):
            # A validated nonempty union report shows that this category simply had no matching sales.
            for key, result in tuple(results.items()):
                if result["outcome"] == "no_product_rows":
                    results[key] = {"outcome": "no_selected_products"}
        logger.info("Sales rating timing: iiko_ms=%.0f calculate_ms=%.0f",
                    (fetched-started)*1000, (monotonic()-fetched)*1000)
        return {"categories": results}
