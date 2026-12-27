"""One explicitly mapped restaurant and business day per iikoCloud request."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import re
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Mapping
from uuid import UUID

from scripts import check_iiko_sales_access as access

INTERVAL_SECONDS = 600
DAY_FIELD = "OpenDate.Typed"
FIELD_NAME = re.compile(r"[A-Za-z][A-Za-z0-9._]{0,80}\Z")
DEPARTMENT_ID = "Department.Id"
PRESET_ENV = "IIKO_SALES_PILOT"
MAPPINGS_ENV = "IIKO_SALES_MAPPINGS"
CARD_SYNC_ENV = "IIKO_SALES_ENABLE_CARD_SYNC"
CARD_IMPORT_ENV = "IIKO_SALES_ENABLE_CARD_IMPORT"
CARD_METRICS_ENV = "IIKO_SALES_ENABLE_CARD_METRICS"
CARD_CHANNEL_CHECKS_ENV = "IIKO_SALES_ENABLE_CHANNEL_CHECKS"
COMBINED_CHECKS_CARD_ENV = "IIKO_SALES_COMBINED_CHECKS_RESTAURANT_KEY"
NET_FIELD = "DishDiscountSumInt"
logger = logging.getLogger(__name__)
_SCOPE_NAME_FIELDS = {"Department", "Organization"}
_SCOPE_NAME_LABELS = {"торговое предприятие", "department"}
_SCOPE_CODE_FIELDS = {"Department.Code", "DepartmentCode", "Organization.Code"}
_SCOPE_CODE_LABELS = {"код подразделения", "код торгового предприятия", "department code"}


class SyncError(access.ProbeError):
    """Sanitized failure; do not log the response or report contents."""


@dataclass(frozen=True)
class RestaurantCard:
    restaurant_key: str
    name: str
    code: str

    @property
    def identity(self):
        return self.name, self.code


@dataclass(frozen=True)
class Pilot:
    restaurant_key: str
    department_field: str
    department_value: str
    hour_field: str
    payment_field: str
    net_field: str
    checks_field: str
    discount_field: str
    organization_name: str | None = None
    card_bound: bool = False

    def to_mapping(self):
        return {k: v for k, v in asdict(self).items()
                if v is not None and (k != "card_bound" or v)}

    @property
    def digest(self):
        return hashlib.sha256(json.dumps(self.to_mapping(), sort_keys=True).encode()).hexdigest()

    @property
    def groups(self):
        return [DAY_FIELD, *self.identity, self.hour_field, self.payment_field]

    @property
    def identity(self):
        if self.organization_name is not None:
            return {"Organization": self.organization_name, self.department_field: self.department_value}
        return {self.department_field: self.department_value}

    @property
    def aggregates(self):
        return [self.net_field, self.checks_field, self.discount_field]


def _parse_mapping(mapping) -> Pilot:
    pilot = Pilot(**mapping)
    if type(pilot.card_bound) is not bool or (pilot.card_bound and pilot.organization_name is None):
        raise ValueError
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", pilot.restaurant_key):
        raise ValueError
    if pilot.organization_name is None:
        if pilot.department_field != DEPARTMENT_ID or not isinstance(pilot.department_value, str) or _nonzero_uuid(pilot.department_value) != pilot.department_value:
            raise ValueError
    else:
        if pilot.department_field != "Organization.Code" or not all(
            isinstance(value, str) and 0 < len(value) <= limit and value.strip() == value and value.isprintable()
            for value, limit in ((pilot.organization_name, 150), (pilot.department_value, 40))
        ):
            raise ValueError
    fields = pilot.groups + pilot.aggregates
    if len(set(fields)) != len(fields) or not all(FIELD_NAME.fullmatch(f) for f in fields):
        raise ValueError
    return pilot


def pilot_config(environ: Mapping[str, str]) -> Pilot | None:
    raw = environ.get(PRESET_ENV, "").strip()
    if not raw:
        return None
    try:
        if len(raw) > 2048:
            raise ValueError
        result = _parse_mapping(json.loads(raw))
        if result.card_bound:
            raise ValueError
        return result
    except (ValueError, TypeError, AttributeError):
        raise SyncError("Некорректное сопоставление ресторана и полей iiko.") from None


def sales_mappings(environ: Mapping[str, str]) -> tuple[Pilot, ...]:
    raw = environ.get(MAPPINGS_ENV, "").strip()
    if not raw:
        legacy = pilot_config(environ)
        return (legacy,) if legacy else ()
    try:
        if environ.get(PRESET_ENV, "").strip() or len(raw) > 100_000:
            raise ValueError
        parsed = json.loads(raw)
        if not isinstance(parsed, list) or not 1 <= len(parsed) <= 150:
            raise ValueError
        mappings = tuple(_parse_mapping(item) for item in parsed)
        if (any(item.card_bound for item in mappings)
                or len({item.restaurant_key for item in mappings}) != len(mappings)
                or len({item.department_value for item in mappings}) != len(mappings)
                or len({item.department_field for item in mappings}) != 1):
            raise ValueError
        return mappings
    except (ValueError, TypeError, AttributeError):
        raise SyncError("Настройка iiko должна однозначно сопоставлять каждый ресторан с одной точкой iiko.") from None


def read_verified_card_mapping(raw, key, name, code, digest):
    try:
        pilot = _parse_mapping(json.loads(raw))
        if (not pilot.card_bound or pilot.restaurant_key != key or pilot.organization_name != name
                or pilot.department_value != code or pilot.digest != digest):
            raise ValueError
        return pilot
    except (ValueError, TypeError, AttributeError):
        return None


def fetch_card_reference(key, name, code, day, *, opener=None):
    """Derive fields from the actual account; write nothing before reconciliation."""
    if opener is None:
        with access.manual_session() as session:
            return fetch_card_reference(key, name, code, day, opener=session)
    values = access.credentials(interactive=False)
    token = access.report_token(access.iiko_request(opener, 0, values, timeout=8))
    _match_department(access.iiko_request(opener, 4, {}, token, timeout=12), name, code)
    columns = access.sales_report_columns(opener, token, timeout=12, cache_for=values)
    hour = _field_by_labels(columns, {"час открытия", "opening hour", "hour of opening"}, "canGroup")
    payment = _field_by_labels(
        columns, {"тип оплаты", "типы оплат", "типы оплаты", "способ оплаты",
                  "payment type", "payment types", "payment method"}, "canGroup")
    checks = _field_by_labels(
        columns, {"чеков", "количество чеков", "кол-во чеков", "число чеков",
                  "number of receipts", "check count", "receipt count"}, "canAggregate")
    discount = _field_by_labels(
        columns, {"сумма скидки", "сумма скидки, р.", "сумма скидок", "discount amount",
                  "discount sum"}, "canAggregate")
    if not all((hour, payment, checks, discount)):
        raise SyncError("В iiko не удалось однозначно определить час открытия, оплату, количество чеков и сумму скидок.")
    try:
        pilot = _parse_mapping({
            "restaurant_key": key, "department_field": "Organization.Code",
            "department_value": code, "organization_name": name,
            "hour_field": hour, "payment_field": payment, "net_field": NET_FIELD,
            "checks_field": checks, "discount_field": discount, "card_bound": True,
        })
    except (ValueError, TypeError, AttributeError):
        raise SyncError("Данные карточки или поля отчёта iiko не подходят для автоматического импорта.") from None
    report = access.iiko_request(opener, 3, report_payload(pilot, day, columns), token, timeout=16)
    return pilot, parse_report(pilot, day, report)


def report_payload(pilot: Pilot, day: date, columns: list[dict]) -> dict:
    by_name = {c["name"]: c for c in columns}
    allowed = [(f, "canGroup") for f in pilot.groups] + [(f, "canAggregate") for f in pilot.aggregates]
    allowed += [(field, "canFilter") for field in (DAY_FIELD, *pilot.identity)]
    if not all(by_name.get(f, {}).get(action) is True for f, action in allowed):
        raise SyncError("iiko не подтвердил поля или обязательные фильтры отчёта.")
    return _sales_query(day, day, pilot.identity, pilot.groups, pilot.aggregates)


def _sales_query(first_day, last_day, scope, groups, aggregates):
    return {
        "reportType": "SALES",
        "buildSummary": False,
        "groupByRowFields": groups,
        "aggregateFields": aggregates,
        "filters": [
            {
                "name": DAY_FIELD, "filterType": "DateRange", "periodType": "CUSTOM",
                "from": first_day.isoformat(), "to": (last_day + timedelta(days=1)).isoformat(),
                "includeLow": True, "includeHigh": False,
            },
            *({"name": field, "filterType": "IncludeValues", "values": [value]}
              for field, value in scope.items()),
        ],
    }


def _amount(value):
    if type(value) not in (int, float, Decimal):
        raise ValueError
    v = Decimal(str(value))
    if not v.is_finite() or abs(v) >= Decimal("10000000000") or v != v.quantize(Decimal("0.01")):
        raise ValueError
    return v


def parse_report(pilot: Pilot, day: date, report: object) -> list[dict]:
    """Accept aggregate rows only. A scope mismatch rejects the entire snapshot."""
    try:
        data = report["data"]
        if not isinstance(data, list) or len(data) > 2000:
            raise ValueError
        seen = set()
        result = []
        for row in data:
            # Do not silently drop unexpected rows (different restaurant or date),
            # because that would make incomplete data look authoritative.
            if row[DAY_FIELD] != day.isoformat():
                raise ValueError
            if pilot.organization_name is None:
                if _nonzero_uuid(row[pilot.department_field]) != pilot.department_value:
                    raise ValueError
            elif any(row[field] != expected for field, expected in pilot.identity.items()):
                raise ValueError
            hour, payment, checks = (row[f] for f in (pilot.hour_field, pilot.payment_field, pilot.checks_field))
            if isinstance(hour, str) and re.fullmatch(r"[0-9]{1,2}", hour):
                hour = int(hour)
            if type(hour) is not int or not 0 <= hour <= 23 or type(checks) is not int or not 0 <= checks <= 2147483647:
                raise ValueError
            if (not isinstance(payment, str) or not 0 < len(payment) <= 150 or payment.strip() != payment
                    or not all(c.isprintable() for c in payment) or (hour, payment) in seen):
                raise ValueError
            seen.add((hour, payment))
            result.append({
                "sale_date": day,
                "payment_method": payment,
                "opening_hour": hour,
                "quantity": checks,
                "check_count": checks,
                "total_amount": _amount(row[pilot.net_field]),
                "reported_discount": float(_amount(row[pilot.discount_field])),
            })
        return sorted(result, key=lambda row: (row["opening_hour"], row["payment_method"]))
    except (KeyError, ValueError, TypeError, ArithmeticError, AttributeError):
        raise SyncError("iiko вернул неожиданные строки или данные за пределами выбранной точки и дня.") from None


def fetch_snapshot(pilot: Pilot, day: date, *, opener=None) -> list[dict]:
    if opener is None:
        with access.manual_session() as session:
            return fetch_snapshot(pilot, day, opener=session)
    auth = access.iiko_request(opener, 0, access.credentials(interactive=False), timeout=8)
    token = access.report_token(auth)
    if pilot.organization_name is not None:
        tree = access.iiko_request(opener, 4, {}, token, timeout=12)
        _match_department(tree, pilot.organization_name, pilot.department_value)
    columns = access.sales_report_columns(opener, token, timeout=12)
    payload = report_payload(pilot, day, columns)
    report = access.iiko_request(opener, 3, payload, token, timeout=16)
    return parse_report(pilot, day, report)


def reference_rows(records) -> list[dict]:
    """Reject references without complete hour/payment/count/discount measures."""
    try:
        out = []
        for record in records:
            extra = record["extra_data"]
            if isinstance(extra, str):
                extra = json.loads(extra, parse_float=Decimal)
            payment = record["payment_method"]
            checks, hour = extra["check_count"], extra["opening_hour"]
            if (not isinstance(payment, str) or not payment or type(checks) is not int or checks < 0
                    or type(hour) is not int or not 0 <= hour <= 23):
                raise ValueError
            out.append({
                "payment_method": payment, "opening_hour": hour, "check_count": checks,
                "total_amount": _amount(record["total_amount"]),
                "reported_discount": _amount(extra["reported_discount"]),
            })
        return out
    except (KeyError, ValueError, TypeError, ArithmeticError, AttributeError):
        raise SyncError("В Excel-отчёте не хватает часа, оплаты, выручки, скидок или количества чеков.") from None


def _without_payment(label):
    return " ".join(label.casefold().split()) == "без оплаты"


def compare_rows(reference, candidate):
    """Match exact hour/payment buckets, not only a coincidentally equal day total."""
    def grouped(rows):
        result = {}
        for row in rows:
            k = (row["opening_hour"], row["payment_method"])
            amount, checks, discount = result.get(k, (Decimal(0), 0, Decimal(0)))
            result[k] = (amount + _amount(row["total_amount"]), checks + row["check_count"],
                         discount + _amount(row["reported_discount"]))
        return result

    def totals(groups):
        return {"revenue": str(sum((g[0] for g in groups.values()), Decimal(0))),
                "checks": sum(g[1] for g in groups.values()),
                "discount": str(sum((g[2] for g in groups.values()), Decimal(0)))}

    reference, candidate = list(reference), list(candidate)
    expected, actual = grouped(reference), grouped(candidate)
    all_zero = {}
    for row in candidate:
        key = (row["opening_hour"], row["payment_method"])
        pure_zero = (_amount(row["total_amount"]) == 0 and row["check_count"] == 0
                     and _amount(row["reported_discount"]) == 0)
        all_zero[key] = all_zero.get(key, True) and pure_zero
    for key in actual.keys() - expected.keys():
        if _without_payment(key[1]) and all_zero[key]:
            del actual[key]
    return totals(expected), totals(actual), expected == actual



def compare_preview_revenue(reference, preview_rows):
    """Compare only net revenue; never record proof for checks or discounts."""
    if not reference:
        return {"status": "no_reference"}
    if len(reference) > 2000:
        return {"status": "unavailable"}
    try:
        excel = {}
        for record in reference:
            extra = record["extra_data"]
            if isinstance(extra, str):
                extra = json.loads(extra, parse_float=Decimal)
            hour, payment = extra["opening_hour"], record["payment_method"]
            if (type(hour) is not int or not 0 <= hour <= 23
                    or not isinstance(payment, str) or not payment.strip()):
                raise ValueError
            key = (hour, payment)
            excel[key] = excel.get(key, Decimal(0)) + _amount(record["total_amount"])
        received = {(row["hour"], row["payment_method"]): _amount(Decimal(row["revenue"]))
                    for row in preview_rows}
        if len(received) != len(preview_rows):
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
        return {"status": "unavailable"}
    ignored = {key for key in received.keys() - excel.keys() if _without_payment(key[1]) and received[key] == 0}
    compared = {key: value for key, value in received.items() if key not in ignored}
    result = {
        "status": "matched" if excel == compared else "different",
        "excel_revenue": str(sum(excel.values(), Decimal(0))),
        "different_groups": sum(excel.get(k) != compared.get(k) for k in excel.keys() | compared.keys()),
    }
    if ignored:
        result["ignored_zero_rows"] = len(ignored)
    return result

def _match_department(tree, name: str, code: str) -> str | None:
    """Return only the RMS identifier, never the distinct UOC organization ID."""
    return _department_match(tree, name, code)[0]


def _department_match(tree, name: str, code: str) -> tuple[str | None, bool]:
    """Resolve the card and check whether an exact-name report filter is safe."""
    error = SyncError("iiko не вернул однозначное подразделение с таким названием и кодом.")
    if not isinstance(tree, list) or not all(isinstance(root, dict) for root in tree):
        raise error
    todo = []
    for root in tree:
        children = root.get("children") or []
        if not isinstance(children, list):
            raise error
        todo.extend(children)
    departments = []
    visited = 0
    while todo:
        node = todo.pop()
        visited += 1
        if not isinstance(node, dict) or visited > 10000:
            raise error
        children = node.get("children") or []
        if not isinstance(children, list):
            raise error
        todo.extend(children)
        if node.get("type") == "DEPARTMENT":
            departments.append(node)
    same_name = [node for node in departments if isinstance(node.get("name"), str)
                 and node["name"].strip().casefold() == name.casefold()]
    matches = [node for node in same_name if node["name"] == name and node.get("code") == code]
    if len(matches) != 1:
        raise error
    uid = _nonzero_uuid(matches[0].get("iikoUid"))
    if uid and sum(_nonzero_uuid(node.get("iikoUid")) == uid for node in departments) != 1:
        raise error
    return uid, len(same_name) == 1



def verify_restaurant_identity(name: str, code: str) -> None:
    """Confirm one exact name+code in iiko without querying or importing sales."""
    values = access.credentials(interactive=False)
    with access.manual_session() as session:
        token = access.report_token(access.iiko_request(session, 0, values, timeout=8))
        tree = access.iiko_request(session, 4, {}, token, timeout=access.MANUAL_METADATA_TIMEOUT)
    _match_department(tree, name, code)

def _nonzero_uuid(value) -> str | None:
    try:
        uid = UUID(value)
        return str(uid) if uid.int else None
    except (ValueError, AttributeError, TypeError):
        return None


def _scope_field(columns, names, labels):
    choices = []
    for c in columns:
        label = c.get("displayName")
        if (FIELD_NAME.fullmatch(c["name"]) and c.get("canGroup") is True and c.get("canFilter") is True
                and (c["name"] in names or (isinstance(label, str) and label.strip().casefold() in labels))):
            choices.append(c["name"])
    return choices[0] if len(choices) == 1 else None


def _log_scope_mismatch(columns, *, rms_available: bool, id_meta, name_found: bool, code_found: bool):
    """Emit bounded schema evidence, not organization values or response bodies."""
    selected = []
    for column in columns:
        field = column["name"]
        if not FIELD_NAME.fullmatch(field):
            continue
        label = column.get("displayName")
        label = label.strip().casefold() if isinstance(label, str) else ""
        if (
            field == DEPARTMENT_ID or field in _SCOPE_NAME_FIELDS or field in _SCOPE_CODE_FIELDS
            or label in _SCOPE_NAME_LABELS or label in _SCOPE_CODE_LABELS
            or any(part in field.casefold() for part in ("department", "restaurant", "organization", "division"))
            or any(part in label for part in ("подразделен", "предприят", "ресторан"))
        ):
            selected.append((field, column.get("canFilter") is True, column.get("canGroup") is True))
    selected.sort(key=lambda col: (col[0] != DEPARTMENT_ID, col[0].casefold(), col[0]))
    fields = ",".join(
        f"{field}:f{int(can_filter)}g{int(can_group)}"
        for field, can_filter, can_group in selected[:12]
    )
    logger.warning(
        "iiko_manual_scope result=not_resolved rms_available=%s id_filter=%s id_group=%s "
        "name_field_confirmed=%s code_field_confirmed=%s candidates_total=%d fields=%s",
        int(rms_available), int(id_meta.get("canFilter") is True), int(id_meta.get("canGroup") is True),
        int(name_found), int(code_found), len(selected), fields or "-",
    )


_PREVIEW_AUTH_TIMEOUT = 8
_PREVIEW_REPORT_TIMEOUT = 16
MANUAL_PREVIEW_TIMEOUT = _PREVIEW_AUTH_TIMEOUT + 2 * access.MANUAL_METADATA_TIMEOUT + _PREVIEW_REPORT_TIMEOUT + 4


@dataclass(frozen=True)
class RevenuePreview:
    department_id: str | None
    revenue: str
    rows: list[dict]


def preview_daily_revenue(name: str, code: str, day: date, *, opener=None) -> tuple[str | None, str]:
    """Read one bounded daily aggregate; never approves a mapping or imports records."""
    value = _manual_revenue(name, code, day, opener=opener, breakdown=False)
    return value.department_id, value.revenue


def preview_payment_revenue(name: str, code: str, day: date, *, opener=None) -> RevenuePreview:
    """Read opening-hour and payment groupings on a single closed day, without writes."""
    return _manual_revenue(name, code, day, opener=opener, breakdown=True)


def _manual_revenue(name, code, day, *, opener, breakdown):
    if opener is not None:
        return _preview_daily_revenue(opener, name, code, day, breakdown=breakdown)
    with access.manual_session() as session:
        return _preview_daily_revenue(session, name, code, day, breakdown=breakdown)


def _field_by_labels(columns, labels, capability):
    fields = [c["name"] for c in columns
              if c.get(capability) is True and FIELD_NAME.fullmatch(c["name"])
              and isinstance(c.get("displayName"), str) and c["displayName"].strip().casefold() in labels]
    return fields[0] if len(fields) == 1 else None


def _group_by_labels(columns, labels):
    return _field_by_labels(columns, labels, "canGroup")


def _preview_daily_revenue(opener, name: str, code: str, day: date, *, breakdown: bool) -> RevenuePreview:
    uid, snapshots = _fetch_revenue(opener, name, code, day, day, breakdown=breakdown)
    rows = snapshots[day]
    if not rows:
        raise SyncError("iiko не вернул выручку по выбранному подразделению и дню.")
    try:
        total = str(_amount(sum((row["total_amount"] for row in rows), Decimal(0))))
    except (ValueError, ArithmeticError):
        raise SyncError("iiko вернул некорректный итог выручки.") from None
    return RevenuePreview(uid, total, [
        {"hour": row["opening_hour"], "payment_method": row["payment_method"], "revenue": str(row["total_amount"])}
        for row in rows
    ] if breakdown else [])


def fetch_card_sales(card: RestaurantCard, day: date, *, opener=None, stop_on_throttle=False) -> dict[date, list[dict]]:
    """Fetch today and the previous business day to pick up late iikoChain replication."""
    options = {"stop_on_throttle": True} if stop_on_throttle else {}
    with_metrics = os.getenv(CARD_METRICS_ENV, "").lower() == "true"
    if with_metrics and os.getenv(CARD_CHANNEL_CHECKS_ENV, "").lower() == "true":
        options["with_channel_checks"] = True
        # Explicit one-point pilot. No history, resync or manual preview uses it.
        selected = os.getenv(COMBINED_CHECKS_CARD_ENV, "")
        if selected and selected == card.restaurant_key:
            options["combined_channel_report"] = True
    return fetch_card_sales_range(card, day - timedelta(days=1), day, opener=opener,
                                  with_metrics=with_metrics, **options)


def fetch_card_sales_range(card: RestaurantCard, first_day: date, last_day: date, *, opener=None, with_metrics=False, with_channel_checks=False,
                           stop_on_throttle=False, combined_channel_report=False) -> dict[date, list[dict]]:
    """Use the verified card report over a small, contiguous set of business days."""
    if not 0 <= (last_day - first_day).days <= 6:
        raise SyncError("Запрос истории ограничен семью днями за один раз.")
    if opener is None:
        with access.manual_session() as session:
            pilot = {"combined_channel_report": True} if combined_channel_report else {}
            return fetch_card_sales_range(card, first_day, last_day, opener=session, with_metrics=with_metrics,
                                          with_channel_checks=with_channel_checks, stop_on_throttle=stop_on_throttle, **pilot)
    options = {"with_metrics": True} if with_metrics else {}
    if with_metrics and with_channel_checks:
        options["with_channel_checks"] = True
        if combined_channel_report:
            options["combined_channel_report"] = True
    if stop_on_throttle:
        options["stop_on_throttle"] = True
    _, snapshots = _fetch_revenue(opener, *card.identity, first_day, last_day, breakdown=True, **options)
    for sale_day, rows in snapshots.items():
        snapshots[sale_day] = [
            {**row, "total_amount": row["total_amount"].quantize(Decimal("0.01"))}
            for row in rows if row["total_amount"] != 0 or not _without_payment(row["payment_method"])
        ]
    return snapshots


def preview_receipt_metrics(name: str, code: str, day: date, *, opener=None) -> dict:
    """Check day totals in iiko without payment grouping or any Sales writes."""
    if opener is None:
        with access.manual_session() as session:
            return preview_receipt_metrics(name, code, day, opener=session)
    _, snapshots = _fetch_revenue(opener, name, code, day, day, breakdown=False, receipt_metrics=True)
    if not snapshots[day]:
        raise SyncError("На выбранную дату iiko не вернул данные для сверки чеков и скидок.")
    row = snapshots[day][0]
    return {"revenue": str(row["total_amount"]), "checks": row["checks"],
            "discount": str(row["discount"]) if row["discount"] is not None else None,
            "fields": row["metric_fields"]}


def excel_receipt_reference(records) -> dict | None:
    """Display the Excel baseline, not a proof of unique receipts across payment groups."""
    if not records or len(records) > 2000:
        return None
    try:
        rows = reference_rows(records)
        return {"revenue": str(sum((row["total_amount"] for row in rows), Decimal(0))),
                "checks": sum(row["check_count"] for row in rows),
                "discount": str(sum((row["reported_discount"] for row in rows), Decimal(0)))}
    except SyncError:
        return None


def _fetch_revenue(opener, name, code, first_day, last_day, *, breakdown, receipt_metrics=False, with_metrics=False,
                   with_channel_checks=False, diagnostics=None, stop_on_throttle=False,
                   receipt_attribution=False, evidence_mapping=None, order_evidence_mapping=None, stored_groups=None, combined_channel_report=False):
    # The explicitly selected pilot must preserve provider cooldown even in
    # the ordinary interval mode, including the canonical fallback's hourly
    # report and when the preflight budget skips the combined request.
    stop_on_throttle = stop_on_throttle or combined_channel_report
    started = time.monotonic()
    values = access.credentials(interactive=False)
    auth = access.iiko_request(opener, 0, values, timeout=_PREVIEW_AUTH_TIMEOUT)
    token = access.report_token(auth)
    tree = access.iiko_request(opener, 4, {}, token, timeout=access.MANUAL_METADATA_TIMEOUT)
    uid, unique_name = _department_match(tree, name, code)
    cols = access.cached_manual_report_columns(values)
    if cols is None:
        cols = access.sales_report_columns(opener, token, timeout=access.MANUAL_METADATA_TIMEOUT, cache_for=values)
    by_name = {c["name"]: c for c in cols}
    if not all(by_name.get(f, {}).get(action) is True for f, action in (
        (DAY_FIELD, "canFilter"), (DAY_FIELD, "canGroup"), (NET_FIELD, "canAggregate"),
    )):
        raise SyncError("Точка найдена, но iiko не даёт нужные поля даты и выручки.")
    id_meta = by_name.get(DEPARTMENT_ID, {})
    use_rms_id = uid is not None and id_meta.get("canFilter") is True and id_meta.get("canGroup") is True
    if use_rms_id:
        scope = {DEPARTMENT_ID: uid}
    else:
        name_field = _scope_field(cols, _SCOPE_NAME_FIELDS, _SCOPE_NAME_LABELS)
        code_field = _scope_field(cols, _SCOPE_CODE_FIELDS, _SCOPE_CODE_LABELS)
        reserved = {DAY_FIELD, DEPARTMENT_ID, NET_FIELD}
        if (not name_field or name_field in reserved
                or code_field in reserved or name_field == code_field or not (code_field or unique_name)):
            _log_scope_mismatch(cols, rms_available=uid is not None, id_meta=id_meta,
                                name_found=name_field is not None, code_found=code_field is not None)
            raise SyncError("Точка найдена, но Sales не подтвердил фильтр по этому ресторану. Запрос выручки не отправлен.")
        scope = {name_field: name}
        if code_field:
            scope[code_field] = code
    include_echoed_id = not use_rms_id and id_meta.get("canGroup") is True
    groups = [DAY_FIELD, *scope] + ([DEPARTMENT_ID] if include_echoed_id else [])
    hour_field = payment_field = None
    if breakdown:
        # Match the existing Excel basis: hour of opening. Do not silently substitute hour of closing.
        hour_field = _group_by_labels(cols, {"час открытия", "opening hour", "hour of opening"})
        payment_field = _group_by_labels(
            cols, {"тип оплаты", "типы оплат", "типы оплаты", "способ оплаты", "payment type", "payment types", "payment method"},
        )
        if (not hour_field or not payment_field or hour_field == payment_field
                or {hour_field, payment_field} & {*groups, DEPARTMENT_ID, NET_FIELD}):
            raise SyncError("iiko не подтвердил однозначные поля «Час открытия» и «Способ оплаты».")
        groups.extend((hour_field, payment_field))
    aggregates = [NET_FIELD]
    metric_fields = {}
    if receipt_metrics:
        if breakdown or first_day != last_day:
            raise ValueError("Receipt diagnostics require exactly one day without payment grouping")
        metric_fields = _receipt_fields(cols, {*groups, NET_FIELD})
        aggregates.extend(metric_fields.values())
    def parse_revenue(report):
        try:
            requested_dates = [first_day + timedelta(days=offset)
                               for offset in range((last_day - first_day).days + 1)]
            days = {day.isoformat(): day for day in requested_dates}
            snapshots = {day: [] for day in days.values()}
            data = report["data"]
            if not isinstance(data, list) or len(data) > len(days) * (500 if breakdown else 1):
                raise ValueError
            checked_uids = set()
            seen = set()
            for row in data:
                day = days[row[DAY_FIELD]]
                if not use_rms_id and any(row[field] != expected for field, expected in scope.items()):
                    raise ValueError
                checked_uids.add(_nonzero_uuid(row.get(DEPARTMENT_ID)) if use_rms_id or include_echoed_id else None)
                record = {"sale_date": day, "total_amount": _amount(row[NET_FIELD])}
                if receipt_metrics:
                    checks = row.get(metric_fields.get("checks"))
                    discount = row.get(metric_fields.get("discount"))
                    if checks is not None and (type(checks) is not int or not 0 <= checks <= 2147483647):
                        raise ValueError
                    record.update(checks=checks, discount=_amount(discount) if discount is not None else None,
                                  metric_fields=metric_fields)
                if breakdown:
                    hour, payment = row[hour_field], row[payment_field]
                    if isinstance(hour, str) and re.fullmatch(r"[0-9]{1,2}", hour):
                        hour = int(hour)
                    if (type(hour) is not int or not 0 <= hour <= 23 or not isinstance(payment, str)
                            or not 1 <= len(payment) <= 150 or payment.strip() != payment or not payment.isprintable()
                            or (day, hour, payment) in seen):
                        raise ValueError
                    seen.add((day, hour, payment))
                    record.update(opening_hour=hour, payment_method=payment)
                snapshots[day].append(record)
            if len(checked_uids) > 1:
                raise ValueError
            checked_uid = next(iter(checked_uids), None)
            if data and use_rms_id and checked_uid != uid:
                raise ValueError
            if breakdown:
                for rows in snapshots.values():
                    rows.sort(key=lambda row: (row["opening_hour"], row["payment_method"]))
        except (TypeError, ValueError, KeyError, AttributeError, ArithmeticError):
            raise SyncError("iiko не вернул однозначную выручку по выбранным подразделению и дню.") from None
        return checked_uid, snapshots, data
    # Use exactly the old grouped channel query as the revenue source in one
    # explicitly approved point. The independent ungrouped hourly report must
    # still match exactly. Reserve enough time for a plain revenue fallback.
    pilot_attempted = False
    pilot_hourly_attempted = False
    pilot_hourly_report = None
    if (combined_channel_report and breakdown and with_metrics and with_channel_checks
            and not receipt_metrics and diagnostics is None and not receipt_attribution
            and time.monotonic() - started < 27):
        pilot_fields = _receipt_fields(cols, {*groups, NET_FIELD})
        if len(pilot_fields) == 2:
            pilot_attempted = True
            try:
                combined = access.iiko_request(opener, 3, _sales_query(
                    first_day, last_day, scope, groups, [NET_FIELD, pilot_fields["checks"]],
                ), token, timeout=7)
                combined_uid, combined_snapshots, combined_data = parse_revenue(combined)
                # Empty days/invalid optional counters must use canonical
                # NET-only revenue instead of interpreting them as zero.
                if (not all(combined_snapshots.values()) or not combined_data
                        or any(type(row.get(pilot_fields["checks"])) is not int
                               or not 0 <= row[pilot_fields["checks"]] <= 2147483647
                               for row in combined_data)):
                    raise ValueError
                if time.monotonic() - started >= 34:
                    raise TimeoutError
                pilot_hourly_attempted = True
                pilot_hourly_report = access.iiko_request(opener, 3, _sales_query(
                    first_day, last_day, scope, [field for field in groups if field != payment_field],
                    [NET_FIELD, *pilot_fields.values()],
                ), token, timeout=7)
                _attach_hour_metrics(combined_snapshots, pilot_hourly_report, scope, combined_uid,
                                     use_rms_id or include_echoed_id, hour_field, pilot_fields)
                paid_by_day = [[row for row in rows
                                if row["total_amount"] or not _without_payment(row["payment_method"])]
                               for rows in combined_snapshots.values()]
                if any(not paid or any("iiko_hour_checks_contribution" not in row for row in paid)
                       for paid in paid_by_day):
                    raise ValueError
                # Exact buckets + independent hourly total: this is the same
                # conservative proof as before, but without a moving third report.
                _attach_channel_checks(combined_snapshots, combined, scope, combined_uid,
                                       use_rms_id or include_echoed_id, hour_field, payment_field,
                                       pilot_fields["checks"])
            except (access.ProbeError, TimeoutError, TypeError, ValueError, KeyError, AttributeError, ArithmeticError) as error:
                if isinstance(error, access.ProbeHTTPError) and (error.status == 429 or error.retry_after):
                    raise
                logger.info("Sales iiko: combined report fallback")
                if time.monotonic() - started >= 41:
                    raise SyncError("Не хватило времени на безопасную сверку выручки; снимок сохранён.") from None
            else:
                logger.info("Sales iiko: combined report accepted")
                return combined_uid, combined_snapshots
    # Canonical NET-only path remains the default and is the only fallback.
    # A pilot attempt consumes the optional payment query slot.
    report = access.iiko_request(opener, 3, _sales_query(
        first_day, last_day, scope, groups, aggregates,
    ), token, timeout=_PREVIEW_REPORT_TIMEOUT)
    checked_uid, snapshots, data = parse_revenue(report)
    if with_metrics and breakdown:
        fields = _receipt_fields(cols, {*groups, NET_FIELD})
        state = "no_revenue" if not data else "fields_missing" if len(fields) != 2 else "time_budget"
        if data and len(fields) == 2 and (pilot_hourly_report is not None or
                (not pilot_hourly_attempted and time.monotonic() - started < 44)):
            try:
                # After two pilot report attempts, never send a fourth report.
                # Reuse the independent reply only if it matches canonical NET-only.
                hourly_report = pilot_hourly_report
                if hourly_report is None:
                    hourly_report = access.iiko_request(opener, 3, _sales_query(
                        first_day, last_day, scope, [field for field in groups if field != payment_field],
                        [NET_FIELD, *fields.values()],
                    ), token, timeout=7)
            except (access.ProbeError, TimeoutError) as error:
                if stop_on_throttle and isinstance(error, access.ProbeHTTPError) and (
                        error.status == 429 or error.retry_after):
                    raise
                state = "provider_error"
            else:
                try:
                    _attach_hour_metrics(snapshots, hourly_report, scope, checked_uid, use_rms_id or include_echoed_id,
                                         hour_field, fields, diagnostics=diagnostics)
                except (TypeError, ValueError, KeyError, AttributeError, ArithmeticError):
                    state = "invalid_rows"
                else:
                    paid = [row for rows in snapshots.values() for row in rows
                            if row["total_amount"] or not _without_payment(row["payment_method"])]
                    state = "matched" if paid and all("iiko_hour_checks_contribution" in row for row in paid) else "different"
        logger.info("Sales iiko: optional receipt metrics result=%s", state)
        if diagnostics is not None:
            diagnostics["result"] = state
            diagnostics["field_count"] = len(fields)
        channel_days = None
        if diagnostics is not None:
            channel_days = {}
            for day, rows in snapshots.items():
                paid = [row for row in rows
                        if row["total_amount"] or not _without_payment(row["payment_method"])]
                channel_days[day.isoformat()] = (
                    "disabled" if not with_channel_checks else "no_revenue" if not paid else
                    "no_verified_hourly_total" if not all("iiko_hour_checks_contribution" in row for row in paid)
                    else "time_budget"
                )
            diagnostics["channel_checks_by_day"] = channel_days
        if with_channel_checks and not pilot_attempted and any(
                paid and all("iiko_hour_checks_contribution" in row for row in paid)
                for paid in ([row for row in rows
                              if row["total_amount"] or not _without_payment(row["payment_method"])]
                             for rows in snapshots.values())):
            channel_state = "time_budget"
            if time.monotonic() - started < 48:
                try:
                    channel_report = access.iiko_request(opener, 3, _sales_query(
                        first_day, last_day, scope, groups, [NET_FIELD, fields["checks"]],
                    ), token, timeout=7)
                except (access.ProbeError, TimeoutError) as error:
                    if stop_on_throttle and isinstance(error, access.ProbeHTTPError) and (
                            error.status == 429 or error.retry_after):
                        raise
                    channel_state = "provider_error"
                else:
                    try:
                        matched_days = _attach_channel_checks(
                            snapshots, channel_report, scope, checked_uid, use_rms_id or include_echoed_id,
                            hour_field, payment_field, fields["checks"], day_diagnostics=channel_days,
                            hour_diagnostics=diagnostics.setdefault("channel_hours_by_day", {}) if diagnostics is not None else None,
                        )
                    except (TypeError, ValueError, KeyError, AttributeError, ArithmeticError):
                        channel_state = "invalid_rows"
                    else:
                        channel_state = "matched" if matched_days else "partial" if any(
                            "iiko_verified_payment_checks" in row
                            for day_rows in snapshots.values() for row in day_rows
                        ) else "different"
                        if diagnostics is not None:
                            diagnostics["channel_checks_matched_days"] = matched_days
            if diagnostics is not None:
                diagnostics["channel_checks"] = channel_state
                if channel_state in {"provider_error", "invalid_rows"}:
                    for date_key, status in channel_days.items():
                        if status == "time_budget":
                            channel_days[date_key] = channel_state
        if order_evidence_mapping is not None:
            from utils import iiko_sales_order_evidence
            diagnostics["order_evidence"] = iiko_sales_order_evidence.preview_reports(
                opener, token, snapshots[first_day], first_day, scope, checked_uid,
                use_rms_id or include_echoed_id, groups, cols, fields, hour_field, payment_field, started,
                order_evidence_mapping, stored_groups,
            )
        if receipt_attribution:
            diagnostics["attribution"] = _preview_attribution_report(
                opener, token, snapshots[first_day], first_day, scope, checked_uid,
                use_rms_id or include_echoed_id, groups, cols, fields, hour_field, payment_field, started,
                evidence_mapping=evidence_mapping,
            )
            if evidence_mapping is not None:
                result = diagnostics["attribution"]
                result.setdefault("receipt_evidence", {"state": "not_verified"})
                # One extra bounded read on a closed day, only if the previous reads succeeded.
                if (state == "matched" and not any(v == "provider_error" for v in result.values() if isinstance(v, str))
                        and time.monotonic() - started < 44):
                    result["web_filter_check"] = _compare_web_filters(
                        opener, token, first_day, scope, checked_uid, use_rms_id or include_echoed_id,
                        groups, cols, hour_field, payment_field, fields, snapshots[first_day],
                    )
                else:
                    result["web_filter_check"] = {"state": "not_checked"}
    return checked_uid, snapshots


def _receipt_fields(cols, reserved):
    fields = {}
    labels = {
        "checks": {"чеков", "количество чеков", "кол-во чеков", "число чеков",
                   "number of receipts", "check count", "receipt count"},
        "discount": {"сумма скидки", "сумма скидки, р.", "сумма скидок",
                     "discount amount", "discount sum"},
    }
    for metric, candidates in labels.items():
        field = _field_by_labels(cols, candidates, "canAggregate")
        if field and field not in reserved:
            fields[metric] = field
            reserved.add(field)
    return fields


def _attach_hour_metrics(snapshots, report, scope, department, check_department, hour_field, fields, *, diagnostics=None):
    """Attach additive, total-only contributions after an exact turnover match per hour."""
    data = report["data"]
    if not isinstance(data, list) or len(data) > 24 * len(snapshots):
        raise ValueError
    dates = {day.isoformat(): day for day in snapshots}
    actual = {day: {} for day in snapshots}
    for row in data:
        if any(field != DEPARTMENT_ID and row.get(field) != value for field, value in scope.items()):
            raise ValueError
        if check_department and _nonzero_uuid(row.get(DEPARTMENT_ID)) != department:
            raise ValueError
        day = dates[row[DAY_FIELD]]
        hour, checks = row[hour_field], row[fields["checks"]]
        if isinstance(hour, str) and re.fullmatch(r"[0-9]{1,2}", hour):
            hour = int(hour)
        if (type(hour) is not int or not 0 <= hour <= 23 or hour in actual[day]
                or type(checks) is not int or not 0 <= checks <= 2147483647):
            raise ValueError
        actual[day][hour] = _amount(row[NET_FIELD]), checks, _amount(row[fields["discount"]])
    for day, rows in snapshots.items():
        by_hour = {}
        for row in rows:
            if row["total_amount"] != 0 or not _without_payment(row["payment_method"]):
                by_hour.setdefault(row["opening_hour"], []).append(row)
        values = {hour: data for hour, data in actual[day].items()
                  if hour in by_hour or data != (0, 0, 0)}
        common = by_hour.keys() & values.keys()
        mismatch = sum(sum((r["total_amount"] for r in by_hour[hour]), Decimal(0)) != values[hour][0]
                       for hour in common)
        missing = len(by_hour.keys() - values.keys())
        extra = len(values.keys() - by_hour.keys())
        if diagnostics is not None:
            diagnostics.setdefault("days", {})[day.isoformat()] = {
                "revenue_hours": len(by_hour), "metrics_hours": len(values),
                "missing_hours": missing, "extra_hours": extra, "different_turnover_hours": mismatch,
            }
        if missing or extra or mismatch:
            continue
        for hour, hour_rows in by_hour.items():
            _, checks, discount = values[hour]
            for idx, row in enumerate(hour_rows):
                row["iiko_hour_checks_contribution"] = checks if idx == 0 else 0
                row["iiko_hour_discount_contribution"] = str(discount if idx == 0 else Decimal(0))


def _attach_channel_checks(snapshots, report, scope, department, check_department,
                           hour_field, payment_field, checks_field, *, day_diagnostics=None, hour_diagnostics=None):
    """Preserve only whole hours with exact payment buckets and independent check totals."""
    data = report["data"]
    if not isinstance(data, list) or len(data) > 500 * len(snapshots):
        raise ValueError
    dates = {day.isoformat(): day for day in snapshots}
    actual = {day: {} for day in snapshots}
    for row in data:
        if any(field != DEPARTMENT_ID and row.get(field) != value for field, value in scope.items()):
            raise ValueError
        if check_department and _nonzero_uuid(row.get(DEPARTMENT_ID)) != department:
            raise ValueError
        day = dates[row[DAY_FIELD]]
        hour, payment, checks = row[hour_field], row[payment_field], row[checks_field]
        if isinstance(hour, str) and re.fullmatch(r"[0-9]{1,2}", hour):
            hour = int(hour)
        if (type(hour) is not int or not 0 <= hour <= 23 or not isinstance(payment, str)
                or not 1 <= len(payment) <= 150 or payment.strip() != payment or not payment.isprintable()
                or type(checks) is not int or not 0 <= checks <= 2147483647
                or (hour, payment) in actual[day]):
            raise ValueError
        actual[day][hour, payment] = _amount(row[NET_FIELD]), checks
    matched = 0
    for day, rows in snapshots.items():
        expected = {(row["opening_hour"], row["payment_method"]): row for row in rows
                    if row["total_amount"] or not _without_payment(row["payment_method"])}
        if not expected or any("iiko_hour_checks_contribution" not in row for row in expected.values()):
            continue
        observed = {key: value for key, value in actual[day].items()
                    if key in expected or value != (0, 0) or not _without_payment(key[1])}
        expected_hours = {hour for hour, _ in expected}
        # A new payment bucket missing from the revenue/total baseline might
        # be a channel absent from the saved day. Fail closed rather than let
        # that channel look complete merely because no null row represents it.
        extra_buckets = observed.keys() - expected.keys()
        extra_hours = {hour for hour, _ in observed} - expected_hours
        verified_hours = 0
        payment_mismatch = check_mismatch = 0
        for hour in expected_hours:
            want = {key: row for key, row in expected.items() if key[0] == hour}
            got = {key: value for key, value in observed.items() if key[0] == hour}
            if extra_buckets or got.keys() != want.keys() or any(
                    got[key][0] != row["total_amount"] for key, row in want.items()):
                payment_mismatch += 1
            elif sum(row["iiko_hour_checks_contribution"] for row in want.values()) != sum(
                    value[1] for value in got.values()):
                check_mismatch += 1
            else:
                verified_hours += 1
                for key, row in want.items():
                    row["iiko_verified_payment_checks"] = got[key][1]
                continue
            for row in want.values():
                row["iiko_payment_checks_rejected"] = True
        if hour_diagnostics is not None:
            hour_diagnostics[day.isoformat()] = {
                "verified_hours": verified_hours, "observed_hours": len(expected_hours),
                "payment_turnover_mismatch_hours": payment_mismatch,
                "hourly_check_mismatch_hours": check_mismatch, "extra_hours": len(extra_hours),
                "extra_payment_buckets": len(extra_buckets),
            }
        if verified_hours == len(expected_hours):
            matched += 1
            reason = "matched"
        elif verified_hours:
            reason = "partial"
        elif payment_mismatch:
            reason = "payment_turnover_mismatch"
        else:
            reason = "hourly_check_mismatch"
        if day_diagnostics is not None:
            day_diagnostics[day.isoformat()] = reason
    return matched


def preview_channel_checks(name: str, code: str, day: date, *, opener=None) -> dict:
    """Read one closed day without requiring the import feature flag or writing a snapshot."""
    if opener is None:
        with access.manual_session() as session:
            return preview_channel_checks(name, code, day, opener=session)
    diagnostics = {}
    _, snapshots = _fetch_revenue(
        opener, name, code, day, day, breakdown=True, with_metrics=True,
        with_channel_checks=True, diagnostics=diagnostics, stop_on_throttle=True,
    )
    rows = snapshots[day]
    verified = [row for row in rows if "iiko_verified_payment_checks" in row]
    diagnostics["channel_checks"] = diagnostics.get("channel_checks", "no_verified_hourly_total")
    diagnostics["verified_payment_rows"] = len(verified)
    diagnostics["verified_checks"] = sum(row["iiko_verified_payment_checks"] for row in verified) if verified else None
    return diagnostics


# A verified grouping must be a receipt ID, not an order ID, printed number,
# or POS display name. An order-source label is tenant-managed, not a WOKKER channel.
_RECEIPT_ID_FIELDS = {"Receipt.Id", "ReceiptId", "Check.Id", "CheckId"}
_RECEIPT_ID_LABELS = {"идентификатор чека", "id чека", "uuid чека", "receipt id", "receipt uuid", "check id", "check uuid"}
_ORDER_SOURCE_LABELS = {"источник заказа", "order source"}
_ATTRIBUTION_ROW_LIMIT = 1200


def _preview_attribution_report(opener, token, rows, day, scope, department,
                                check_department, groups, columns, fields, hour, payment, started, *,
                                evidence_mapping=None):
    id_columns = [c for c in columns
                  if c.get("name") in _RECEIPT_ID_FIELDS and c.get("type") == "ID"]
    receipt = _group_by_labels(id_columns, _RECEIPT_ID_LABELS)
    source = _group_by_labels(columns, _ORDER_SOURCE_LABELS)
    reserved = {*groups, NET_FIELD, *fields.values()}
    receipt = None if receipt in reserved else receipt
    source = None if source in reserved or source == receipt else source
    result = {
        "receipt_overlap": "not_checked" if receipt else "identity_unavailable",
        "order_source": "not_checked" if source else "source_unavailable",
    }
    if evidence_mapping is not None:
        # Metadata only: identify why a receipt field was NOT admitted, without
        # ever treating an order/payment ID or a new advertised name as a receipt.
        candidates = [c for c in columns
                      if isinstance(c.get("name"), str) and FIELD_NAME.fullmatch(c["name"]) and
                      (c["name"] in _RECEIPT_ID_FIELDS or isinstance(c.get("displayName"), str) and
                       c["displayName"].strip().casefold() in _RECEIPT_ID_LABELS)]
        result["receipt_field"] = {"confirmed": bool(receipt), "candidate_count": len(candidates),
                                   "unrecognized_names": sum(c["name"] not in _RECEIPT_ID_FIELDS for c in candidates),
                                   "not_groupable": sum(c.get("canGroup") is not True for c in candidates),
                                   "not_typed_id": sum(c.get("type") != "ID" for c in candidates)}
    if not receipt and not source:
        return result

    def incomplete(reason):
        return {key: reason if value == "not_checked" else value for key, value in result.items()}

    expected = {(row["opening_hour"], row["payment_method"]): row for row in rows
                if row["total_amount"] or not _without_payment(row["payment_method"])}
    if not expected or any("iiko_hour_checks_contribution" not in row for row in expected.values()):
        return incomplete("no_verified_hourly_total")
    if time.monotonic() - started >= 48:
        return incomplete("time_budget")
    dimensions = ([*groups, receipt] if receipt else [f for f in groups if f != payment])
    if source:
        dimensions.append(source)
    values = [NET_FIELD] if receipt else [NET_FIELD, fields["checks"]]
    try:
        report = access.iiko_request(opener, 3, _sales_query(day, day, scope, dimensions, values), token, timeout=7)
    except (access.ProbeError, TimeoutError):
        return incomplete("provider_error")
    try:
        summary = _summarize_attribution_rows(
            report, day, scope, department, check_department, expected, hour, payment,
            fields["checks"], receipt, source, evidence_mapping=evidence_mapping,
        )
    except (TypeError, ValueError, KeyError, AttributeError, ArithmeticError):
        return incomplete("invalid_rows")
    if summary is None:
        return incomplete("baseline_mismatch")
    result.update(summary)
    return result


def _summarize_attribution_rows(report, day, scope, department, check_department, expected,
                                hour_field, payment_field, checks_field, receipt, source, *, evidence_mapping=None):
    """Confirm exact hourly baseline and report only aggregate counts, never labels or identifiers."""
    data = report["data"]
    if not isinstance(data, list) or len(data) > _ATTRIBUTION_ROW_LIMIT:
        raise ValueError
    baseline = {}
    for (hour, _), row in expected.items():
        amount, count = baseline.get(hour, (Decimal(0), 0))
        baseline[hour] = (amount + row["total_amount"], count + row["iiko_hour_checks_contribution"])

    totals, buckets, identities, seen = {}, {}, {}, set()
    unknown_source = 0
    for row in data:
        if row[DAY_FIELD] != day.isoformat() or any(
                field != DEPARTMENT_ID and row.get(field) != value for field, value in scope.items()):
            raise ValueError
        if check_department and _nonzero_uuid(row[DEPARTMENT_ID]) != department:
            raise ValueError
        hour = row[hour_field]
        if isinstance(hour, str) and re.fullmatch(r"[0-9]{1,2}", hour):
            hour = int(hour)
        if type(hour) is not int or not 0 <= hour <= 23:
            raise ValueError
        amount = _amount(row[NET_FIELD])
        label = row[source] if source else None
        if label is not None and (type(label) is not str or len(label) > 150 or label and not label.isprintable()):
            raise ValueError
        label = label.strip() or None if label is not None else None
        if receipt:
            method = row[payment_field]
            if type(method) is not str or not 1 <= len(method) <= 150 or method.strip() != method or not method.isprintable():
                raise ValueError
            # Ignore a zero auxiliary "Без оплаты" placeholder, exactly as the regular import does.
            if not amount and _without_payment(method):
                continue
            uid = _nonzero_uuid(row[receipt])
            if not uid or (uid, hour, method, label) in seen:
                raise ValueError
            seen.add((uid, hour, method, label))
            buckets[hour, method] = buckets.get((hour, method), Decimal(0)) + amount
            existing_hour, methods, sources = identities.setdefault(uid, (hour, set(), set()))
            if existing_hour != hour:
                raise ValueError
            methods.add(method)
            sources.add(label)
            count = 0
        else:
            count = row[checks_field]
            if type(count) is not int or not 0 <= count <= 2147483647 or (hour, label) in seen:
                raise ValueError
            seen.add((hour, label))
            if amount == 0 and count == 0 and label is None and hour not in baseline:
                continue
            if label is None:
                unknown_source += count
        prior_amount, prior_count = totals.get(hour, (Decimal(0), 0))
        totals[hour] = (prior_amount + amount, prior_count + count)
    evidence = {}
    if evidence_mapping is not None and receipt:
        evidence["receipt_evidence"] = _verified_receipt_hours(baseline, expected, buckets, identities, evidence_mapping)
    if receipt:
        if buckets != {key: row["total_amount"] for key, row in expected.items()}:
            if evidence:
                return dict(receipt_overlap="baseline_mismatch", order_source="baseline_mismatch" if source else "source_unavailable", **evidence)
            return None
        for hour, _, _ in identities.values():
            amount, count = totals[hour]
            totals[hour] = (amount, count + 1)
    if totals != baseline:
        if evidence:
            return dict(receipt_overlap="baseline_mismatch", order_source="baseline_mismatch" if source else "source_unavailable", **evidence)
        return None
    summary = {"hourly_receipt_total": sum(count for _, count in totals.values()), **evidence}
    if receipt:
        summary.update(receipt_overlap="verified",
                       overlapping_receipts=sum(len(methods) > 1 for _, methods, _ in identities.values()),
                       repeated_payment_count=sum(len(methods) - 1 for _, methods, _ in identities.values()))
        if source:
            unknown_source = sum(None in sources or len(sources) != 1 for _, _, sources in identities.values())
    if source:
        summary.update(order_source="verified_coverage", source_unknown_receipts=unknown_source)
    return summary


def _verified_receipt_hours(baseline, expected, buckets, identities, mapping):
    """Read-only diagnostic: only reconcile whole hours, including every payment bucket."""
    counts = {}
    for hour, _, _ in identities.values():
        counts[hour] = counts.get(hour, 0) + 1
    hours = set(baseline) | {h for h, _ in buckets} | set(counts)
    confirmed = set()
    for hour in hours:
        want = {method: row["total_amount"] for (h, method), row in expected.items() if h == hour}
        got = {method: amount for (h, method), amount in buckets.items() if h == hour}
        if (hour in baseline and want == got and sum(got.values(), Decimal(0)) == baseline[hour][0]
                and counts.get(hour, 0) == baseline[hour][1]):
            confirmed.add(hour)
    channels = {key: 0 for key in ("Зал", "Доставка", "Приложение", "Киоск")}
    unknown = {"missing_mapping": 0, "multiple_channels": 0}
    overlaps = 0
    for hour, methods, _ in identities.values():
        if hour not in confirmed:
            continue
        overlaps += len(methods) > 1
        names = {mapping.get(method) for method in methods}
        if not names.issubset(channels):
            unknown["missing_mapping"] += 1
        elif len(names) != 1:
            unknown["multiple_channels"] += 1
        else:
            channels[next(iter(names))] += 1
    count = sum(counts.get(hour, 0) for hour in confirmed)
    complete = bool(hours) and confirmed == hours
    return {"state": "complete" if complete else "partial" if confirmed else "unverified",
            "covered_hours": len(confirmed), "observed_hours": len(hours),
            "day_unique_receipts": count if complete else None, "covered_receipts": count if confirmed else None,
            "covered_turnover": str(sum((baseline[h][0] for h in confirmed), Decimal(0))) if confirmed else None,
            "overlap_in_covered_hours": overlaps if confirmed else None,
            "channels_in_covered_hours": channels if confirmed else None,
            "unknown_in_covered_hours": unknown if confirmed else None}


def _compare_web_filters(opener, token, day, scope, department, check_department, groups, columns,
                         hour, payment, fields, rows):
    """Compare the same baseline with iikoWeb's two standard non-deleted filters. No write."""
    filters = ("DeletedWithWriteoff", "OrderDeleted")
    if not all(sum(c.get("name") == key and c.get("canFilter") is True for c in columns) == 1 for key in filters):
        return {"state": "fields_unavailable"}
    if set(filters) & (set(groups) | set(fields.values()) | {NET_FIELD}):
        return {"state": "fields_unavailable"}
    query = _sales_query(day, day, scope, [g for g in groups if g != payment], [NET_FIELD, fields["checks"]])
    query["filters"].extend({"name": f, "filterType": "IncludeValues", "values": ["NOT_DELETED"]} for f in filters)
    try:
        report = access.iiko_request(opener, 3, query, token, timeout=7)
        data = report["data"]
        if not isinstance(data, list) or len(data) > 24:
            raise ValueError
        compared = {}
        for row in data:
            if (row[DAY_FIELD] != day.isoformat() or
                    any(row.get(k) != v for k, v in scope.items() if k != DEPARTMENT_ID) or
                    check_department and _nonzero_uuid(row[DEPARTMENT_ID]) != department):
                raise ValueError
            h, checks = row[hour], row[fields["checks"]]
            if isinstance(h, str) and re.fullmatch(r"[0-9]{1,2}", h):
                h = int(h)
            if (type(h) is not int or not 0 <= h < 24 or h in compared or type(checks) is not int
                    or not 0 <= checks <= 2147483647):
                raise ValueError
            compared[h] = _amount(row[NET_FIELD]), checks
        raw = {}
        for row in rows:
            if row["total_amount"] or not _without_payment(row["payment_method"]):
                h = row["opening_hour"]
                a, c = raw.get(h, (Decimal(0), 0))
                raw[h] = a + row["total_amount"], c + row["iiko_hour_checks_contribution"]
        if not raw:
            return {"state": "no_baseline"}
        # Missing rows are never silently counted as zero.
        return {"state": "compared", "differing_hours": sum(raw.get(h) != compared.get(h) for h in raw.keys() | compared.keys()),
                "wokker_receipts": sum(c for _, c in raw.values()),
                "web_default_receipts": sum(c for _, c in compared.values()) if compared else None,
                "wokker_turnover": str(sum((a for a, _ in raw.values()), Decimal(0))),
                "web_default_turnover": str(sum((a for a, _ in compared.values()), Decimal(0))) if compared else None}
    except (access.ProbeError, TimeoutError):
        return {"state": "provider_error"}
    except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
        return {"state": "invalid_rows"}


def preview_receipt_attribution(name: str, code: str, day: date, *, opener=None, evidence_mapping=None) -> dict:
    """One-point, one-day read-only diagnostic; no iiko identifiers reach the caller."""
    if opener is None:
        with access.manual_session() as session:
            return preview_receipt_attribution(name, code, day, opener=session, evidence_mapping=evidence_mapping)
    diagnostics = {}
    _fetch_revenue(opener, name, code, day, day, breakdown=True, with_metrics=True,
                   diagnostics=diagnostics, receipt_attribution=True, stop_on_throttle=True, evidence_mapping=evidence_mapping)
    return diagnostics["attribution"]


def preview_receipt_import(name: str, code: str, day: date, *, opener=None) -> dict:
    """Read-only check of the same two reports and acceptance gates as the card importer."""
    if opener is None:
        with access.manual_session() as session:
            return preview_receipt_import(name, code, day, opener=session)
    diagnostics = {"enabled": os.getenv(CARD_METRICS_ENV, "").lower() == "true"}
    _fetch_revenue(opener, name, code, day - timedelta(days=1), day, breakdown=True,
                   with_metrics=True, diagnostics=diagnostics,
                   with_channel_checks=os.getenv(CARD_CHANNEL_CHECKS_ENV, "").lower() == "true")
    return diagnostics
