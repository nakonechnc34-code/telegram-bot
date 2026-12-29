"""Read-only proof of the existing iiko check metric grouped by order and payments.

Order ID is never treated as a fiscal receipt ID or counted as one check.
Nothing in the automatic importer consumes this diagnostic.
"""
from decimal import Decimal
import re
import time

from scripts import check_iiko_sales_access as access
from utils import iiko_sales as sales

ORDER_ID = "UniqOrderId.Id"
ORDER_LABELS = {"id заказа", "order id", "order uuid", "идентификатор заказа"}
STATUS_LABELS = {
    "Storned": {"возврат чека", "storned", "receipt return", "order returned"},
    "OrderDeleted": {"заказ удален", "заказ удалён", "order deleted"},
}
CHANNELS = ("Зал", "Доставка", "Приложение", "Киоск")
ROW_LIMIT = 1200


def _flag(field, value):
    if type(value) is bool:
        return value
    if type(value) is str:
        value = value.strip().casefold()
        if value in ("true", "да") or (field == "OrderDeleted" and value == "deleted") or (field == "Storned" and value == "storned"):
            return True
        if value in ("false", "нет") or (field == "OrderDeleted" and value == "not_deleted") or (field == "Storned" and value == "not_storned"):
            return False
    raise ValueError


def _count(value):
    if type(value) is not int or not 0 <= value <= 2147483647:
        raise ValueError
    return value


def _stored_comparison(stored, expected, baseline):
    """Only compare saved counts when both snapshots share the exact same baseline."""
    if not stored:
        return {"state": "no_saved_snapshot"}
    try:
        by_bucket = {}
        for row in stored:
            key = row["hour"], row["payment_method"]
            if key in by_bucket or key not in expected or sales._amount(row["sales"]) != expected[key]["total_amount"]:
                return {"state": "saved_baseline_mismatch"}
            # The iiko-owned saved snapshot has exactly one canonical row per
            # hour/payment bucket. Aggregation must not hide duplicate rows.
            if row["row_count"] != 1 or row["total_check_rows"] != 1:
                return {"state": "saved_baseline_mismatch"}
            total = row["total_checks"]
            if total is None or total < 0 or int(total) != total:
                return {"state": "saved_baseline_mismatch"}
            checks = row["payment_checks"]
            valid = (row["row_count"] == row["payment_check_rows"] and checks is not None
                     and checks >= 0 and int(checks) == checks)
            by_bucket[key] = int(total), int(checks) if valid else None
        if by_bucket.keys() != expected.keys():
            return {"state": "saved_baseline_mismatch"}
        covered = total_confirmed = 0
        for hour, (_, total) in baseline.items():
            items = [v for (h, _), v in by_bucket.items() if h == hour]
            if sum(v[0] for v in items) != total:
                return {"state": "saved_baseline_mismatch"}
            if all(v[1] is not None for v in items) and sum(v[1] for v in items) == total:
                covered += 1
                total_confirmed += total
        return {"state": "compared", "covered_hours": covered,
                "observed_hours": len(baseline), "confirmed_checks": total_confirmed}
    except (TypeError, ValueError, KeyError, ArithmeticError):
        return {"state": "saved_baseline_mismatch"}


def summarize(order_report, payment_report, *, day, scope, department, check_department,
              expected, hour_field, payment_field, checks_field, mapping, stored=None):
    """Use actual independent iiko counts, not a count of the distinct order IDs."""
    baseline = {}
    for (hour, _), row in expected.items():
        amount, count = baseline.get(hour, (Decimal(0), 0))
        baseline[hour] = (amount + row["total_amount"], count + _count(row["iiko_hour_checks_contribution"]))

    def failure(state, **details):
        return {"state": state, "details": details,
                "stored_comparison": _stored_comparison(stored, expected, baseline)}

    def checked_rows(report):
        data = report["data"]
        if not isinstance(data, list) or not data or len(data) > ROW_LIMIT:
            raise ValueError
        for row in data:
            if type(row) is not dict or row[sales.DAY_FIELD] != day.isoformat() or any(
                    field != sales.DEPARTMENT_ID and row.get(field) != value for field, value in scope.items()):
                raise ValueError
            if check_department and sales._nonzero_uuid(row[sales.DEPARTMENT_ID]) != department:
                raise ValueError
            hour = row[hour_field]
            if isinstance(hour, str) and re.fullmatch(r"[0-9]{1,2}", hour):
                hour = int(hour)
            identity = sales._nonzero_uuid(row[ORDER_ID])
            if not identity or type(hour) is not int or not 0 <= hour <= 23:
                raise ValueError
            flags = tuple(_flag(field, row[field]) for field in STATUS_LABELS)
            amount = sales._amount(row[sales.NET_FIELD])
            count = _count(row[checks_field])
            yield identity, hour, flags, amount, count, row

    orders, hourly = {}, {}
    for uid, hour, flags, amount, count, _ in checked_rows(order_report):
        # A repeated ID (even if hour/status differs) cannot be an independent
        # grouping at this scope. Do not mix returns with sales or across hours.
        if uid in orders:
            return failure("order_identity_conflict")
        orders[uid] = (hour, flags, amount, count)
        old_amount, old_count = hourly.get(hour, (Decimal(0), 0))
        hourly[hour] = old_amount + amount, old_count + count
    if hourly != baseline:
        common = hourly.keys() & baseline.keys()
        return failure("order_totals_mismatch",
                       independent_checks=sum(v[1] for v in baseline.values()),
                       order_group_checks=sum(v[1] for v in hourly.values()),
                       check_mismatch_hours=sum(hourly[h][1] != baseline[h][1] for h in common),
                       turnover_mismatch_hours=sum(hourly[h][0] != baseline[h][0] for h in common),
                       missing_hours=len(baseline.keys() - hourly.keys()),
                       extra_hours=len(hourly.keys() - baseline.keys()))

    payments, buckets = {}, {}
    grouped_payment_checks = 0
    for uid, hour, flags, amount, count, row in checked_rows(payment_report):
        if uid not in orders or orders[uid][:2] != (hour, flags):
            return failure("order_payment_identity_conflict")
        method = row[payment_field]
        if (type(method) is not str or not 1 <= len(method) <= 150 or method.strip() != method
                or not method.isprintable()):
            raise ValueError
        methods = payments.setdefault(uid, {})
        if method in methods:
            return failure("duplicate_order_payment")
        methods[method] = amount, count
        grouped_payment_checks += count
        if amount or not sales._without_payment(method):
            key = hour, method
            buckets[key] = buckets.get(key, Decimal(0)) + amount
    if (payments.keys() != orders.keys() or
            buckets != {key: row["total_amount"] for key, row in expected.items()}):
        return failure("payment_buckets_mismatch",
                       missing_order_groups=len(orders.keys() - payments.keys()),
                       missing_buckets=len(expected.keys() - buckets.keys()),
                       extra_buckets=len(buckets.keys() - expected.keys()),
                       turnover_mismatch_buckets=sum(buckets[k] != expected[k]["total_amount"]
                                                     for k in buckets.keys() & expected.keys()))
    amount_mismatches = sum(sum((v[0] for v in payments[uid].values()), Decimal(0)) != order[2]
                            for uid, order in orders.items())
    if amount_mismatches:
        return failure("order_payment_amount_mismatch", mismatching_order_groups=amount_mismatches)
    # A payment-group count can overlap another group but must not exceed the
    # order's independent total or collectively cover fewer units.
    count_mismatches = 0
    for uid, order in orders.items():
        counts = [v[1] for v in payments[uid].values()]
        count_mismatches += bool(any(value > order[3] for value in counts) or sum(counts) < order[3])
    if count_mismatches:
        return failure("order_payment_count_mismatch", mismatching_order_groups=count_mismatches)

    channels = dict.fromkeys(CHANNELS, 0)
    unresolved = dict.fromkeys(("returns_or_deleted", "negative_amount", "missing_mapping", "multiple_channels"), 0)
    same_channel_multi = 0
    for uid, (_, flags, amount, count) in orders.items():
        methods = payments[uid]
        if any(v[0] != 0 and not sales._without_payment(k) for k, v in methods.items()):
            # Ignore a zero unpaid placeholder only alongside an actual payment.
            methods = {k: v for k, v in methods.items() if v[0] != 0 or not sales._without_payment(k)}
        names = {mapping.get(method) for method in methods}
        if any(flags):
            unresolved["returns_or_deleted"] += count
        elif amount < 0 or any(v[0] < 0 for v in methods.values()):
            unresolved["negative_amount"] += count
        elif not names or not names.issubset(channels):
            unresolved["missing_mapping"] += count
        elif len(names) != 1:
            unresolved["multiple_channels"] += count
        else:
            channels[next(iter(names))] += count
            if len(methods) > 1:
                same_channel_multi += count
    independent_checks = sum(count for _, count in baseline.values())
    if sum(channels.values()) + sum(unresolved.values()) != independent_checks:
        raise ValueError
    return {"state": "reconciled", "covered_hours": len(baseline),
            "independent_checks": independent_checks, "order_groups": len(orders),
            "confirmed_channels": channels, "unresolved": unresolved,
            "same_channel_multiple_payment_checks": same_channel_multi,
            "order_payment_group_checks": grouped_payment_checks,
            "stored_comparison": _stored_comparison(stored, expected, baseline)}


def preview_reports(opener, token, rows, day, scope, department, check_department,
                    groups, columns, fields, hour, payment, started, mapping, stored):
    by_name = {c["name"]: c for c in columns}
    needed = {ORDER_ID: ORDER_LABELS, **STATUS_LABELS}
    if not all(by_name.get(key, {}).get("canGroup") is True
               and isinstance(by_name[key].get("displayName"), str)
               and by_name[key]["displayName"].strip().casefold() in labels
               for key, labels in needed.items()):
        return {"state": "order_or_status_fields_unavailable"}
    if set(needed) & {*groups, sales.NET_FIELD, *fields.values()} or not fields.get("checks"):
        return {"state": "order_or_status_fields_unavailable"}
    expected = {(row["opening_hour"], row["payment_method"]): row for row in rows
                if row["total_amount"] or not sales._without_payment(row["payment_method"])}
    if not expected or any("iiko_hour_checks_contribution" not in row for row in expected.values()):
        return {"state": "no_verified_hourly_total"}
    # Explicit manual mode; no more report calls than the existing closed-day
    # evidence mode, no additional automatic requests.
    if time.monotonic() - started >= 41:
        return {"state": "time_budget"}
    dimensions = [f for f in groups if f != payment] + list(needed)
    aggregates = [sales.NET_FIELD, fields["checks"]]
    try:
        orders = access.iiko_request(opener, 3, sales._sales_query(
            day, day, scope, dimensions, aggregates), token, timeout=7)
        data = orders.get("data") if isinstance(orders, dict) else None
        if not isinstance(data, list) or not data or len(data) > ROW_LIMIT:
            return {"state": "order_rows_unavailable"}
        if time.monotonic() - started >= 48:
            return {"state": "time_budget"}
        payments = access.iiko_request(opener, 3, sales._sales_query(
            day, day, scope, [*dimensions, payment], aggregates), token, timeout=7)
        return summarize(orders, payments, day=day, scope=scope, department=department,
            check_department=check_department, expected=expected, hour_field=hour, payment_field=payment,
            checks_field=fields["checks"], mapping=mapping, stored=stored)
    except access.ProbeHTTPError as error:
        if error.status == 429 or error.retry_after:
            return {"state": "provider_throttled"}
        return {"state": "provider_error"}
    except (access.ProbeError, TimeoutError):
        return {"state": "provider_error"}
    except (TypeError, ValueError, KeyError, AttributeError, ArithmeticError):
        return {"state": "invalid_rows"}


def preview(name, code, day, mapping, stored_groups, *, opener=None):
    """One-point, one closed business day; no imports or writes."""
    if opener is None:
        with access.manual_session() as session:
            return preview(name, code, day, mapping, stored_groups, opener=session)
    diagnostics = {}
    sales._fetch_revenue(opener, name, code, day, day, breakdown=True, with_metrics=True,
                         diagnostics=diagnostics, stop_on_throttle=True,
                         order_evidence_mapping=mapping, stored_groups=stored_groups)
    return diagnostics["order_evidence"]
