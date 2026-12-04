from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from unittest.mock import Mock
import json

import pytest

from utils import iiko_sales as iiko


DAY = date(2026, 12, 1)
PILOT = iiko.Pilot("a", "Department.Id", "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1", "HourOpen", "PayTypes",
                  "DishDiscountSumInt", "UniqOrderId", "DiscountSum")
COLUMNS = [
    {"name": f, "canGroup": f in PILOT.groups, "canAggregate": f in PILOT.aggregates,
     "canFilter": f in {iiko.DAY_FIELD, PILOT.department_field}}
    for f in PILOT.groups + PILOT.aggregates
]


def report_row(**extra):
    return {iiko.DAY_FIELD: DAY.isoformat(), PILOT.department_field: "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1",
            PILOT.hour_field: 14, PILOT.payment_field: "Карта", PILOT.net_field: Decimal("645.10"),
            PILOT.checks_field: 2, PILOT.discount_field: 16, **extra}


def test_request_requires_one_exact_restaurant_and_business_day():
    request = iiko.report_payload(PILOT, DAY, COLUMNS)
    assert request["buildSummary"] is False
    assert request["filters"] == [
        {"name": "OpenDate.Typed", "filterType": "DateRange", "periodType": "CUSTOM",
         "from": "2026-12-01", "to": "2026-12-02", "includeLow": True, "includeHigh": False},
        {"name": "Department.Id", "filterType": "IncludeValues", "values": ["3daf2d20-59e7-48f4-a27a-8bbbfb55dca1"]},
    ]
    with pytest.raises(iiko.SyncError, match="фильтры"):
        iiko.report_payload(PILOT, DAY, [{**x, "canFilter": False} for x in COLUMNS])


@pytest.mark.parametrize("extra", [
    {"Department.Id": "3daf2d20-59e7-48f4-a27a-8bbbfb55dcb2"}, {"OpenDate.Typed": "2026-12-02"}, {"HourOpen": 24},
    {"HourOpen": True}, {"UniqOrderId": -1}, {"PayTypes": ""}, {"DiscountSum": "15"},
    {"DishDiscountSumInt": Decimal("NaN")}, {"DishDiscountSumInt": Decimal("3.876")},
])
def test_bad_row_refuses_entire_report(extra):
    with pytest.raises(iiko.SyncError):
        iiko.parse_report(PILOT, DAY, {"data": [report_row(), report_row(**extra)]})


def test_valid_report_preserves_cents_and_negative_adjustments():
    rows = iiko.parse_report(PILOT, DAY, {"data": [
        report_row(), report_row(PayTypes="Наличные", DishDiscountSumInt=Decimal("-13.02")),
    ]})
    assert rows[0]["total_amount"] == Decimal("645.10")
    assert rows[1]["total_amount"] == Decimal("-13.02")
    assert iiko.parse_report(PILOT, DAY, {"data": []}) == []
    with pytest.raises(iiko.SyncError):
        iiko.parse_report(PILOT, DAY, {"data": [report_row(), report_row()]})


def test_comparison_checks_hour_and_payment_not_only_total():
    ref = iiko.reference_rows([{"payment_method": "Карта", "total_amount": Decimal("645.10"),
                               "extra_data": '{"opening_hour":14,"check_count":2,"reported_discount":16.0}'}])
    rows = iiko.parse_report(PILOT, DAY, {"data": [report_row()]})
    assert iiko.compare_rows(ref, rows)[2]
    assert not iiko.compare_rows(ref, [{**rows[0], "opening_hour": 15}])[2]
    assert not iiko.compare_rows(ref, [{**rows[0], "payment_method": "Доставка"}])[2]
    assert not iiko.compare_rows(ref, [{**rows[0], "reported_discount": 0}])[2]


def test_setting_empty_disabled_and_unsafe_scope_rejected():
    assert iiko.pilot_config({}) is None
    assert iiko.pilot_config({iiko.PRESET_ENV: json.dumps(PILOT.__dict__)}).digest == PILOT.digest
    for changes in ({"department_field": "StaffName"}, {"department_value": ""},
                    {"net_field": "HourOpen"}, {"restaurant_key": "a\nb"}):
        with pytest.raises(iiko.SyncError):
            iiko.pilot_config({iiko.PRESET_ENV: json.dumps(PILOT.__dict__ | changes)})


def test_source_preview_reads_only_one_department_day(monkeypatch):
    calls = []
    rms = "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1"
    uoc = "1939679e-f768-4f4d-be4c-44f33fd5cc0d"
    node = {"type": "DEPARTMENT", "name": "Беляево", "code": "БЛ",
            "organizationId": uoc, "iikoUid": rms, "children": []}
    cols = [
        {"name": name, "canFilter": True, "canGroup": True, "canAggregate": True}
        for name in (iiko.DAY_FIELD, iiko.DEPARTMENT_ID, "DishDiscountSumInt")
    ]

    def request(opener, idx, body, token=None, **options):
        calls.append((idx, body, options["timeout"]))
        if idx == 0:
            return {"token": "test-token"}
        if idx == 4:
            return [{"children": [node]}]
        if idx == 2:
            return cols
        return {"data": [{iiko.DAY_FIELD: DAY.isoformat(), iiko.DEPARTMENT_ID: rms,
                          "DishDiscountSumInt": Decimal("81941.00")}]}

    monkeypatch.setattr(iiko.access, "credentials", lambda **kwargs: {})
    monkeypatch.setattr(iiko.access, "iiko_request", request)
    assert iiko.preview_daily_revenue("Беляево", "БЛ", DAY, opener=object()) == (rms, "81941.00")
    assert [request[0] for request in calls] == [0, 4, 2, 3]
    assert [call[2] for call in calls] == [8, 15, 15, 16]
    assert sum(call[2] for call in calls) < iiko.MANUAL_PREVIEW_TIMEOUT < 60
    assert calls[-1][1]["filters"][1] == {
        "name": iiko.DEPARTMENT_ID, "filterType": "IncludeValues", "values": [rms],
    }
    assert calls[-1][1]["aggregateFields"] == ["DishDiscountSumInt"]
    assert uoc not in str(calls[-1])
    calls.clear()
    with pytest.raises(iiko.SyncError, match="однозначное подразделение"):
        iiko.preview_daily_revenue("Беляево", "BL", DAY, opener=object())
    assert [request[0] for request in calls] == [0, 4]
    with pytest.raises(iiko.SyncError, match="однозначное подразделение"):
        iiko._match_department([{"children": [node, node | {"iikoUid": uoc}]}], "Беляево", "БЛ")
    assert iiko._match_department([{"children": [node | {"iikoUid": None}]}], "Беляево", "БЛ") is None


def test_source_preview_without_rms_requires_exact_two_filters_and_echo(monkeypatch):
    calls = []
    uoc = "1939679e-f768-4f4d-be4c-44f33fd5cc0d"
    cols = [
        {"name": name, "canFilter": True, "canGroup": True, "canAggregate": True}
        for name in (iiko.DAY_FIELD, "Department", "DishDiscountSumInt")
    ] + [{"name": "ProviderVenueCode", "displayName": "Код подразделения", "canFilter": True, "canGroup": True}]
    rows = [{iiko.DAY_FIELD: DAY.isoformat(), "Department": "Беляево",
             "ProviderVenueCode": "БЛ", "DishDiscountSumInt": Decimal("81941.00")}]

    def request(opener, idx, body, token=None, **options):
        calls.append((idx, body))
        if idx == 0:
            return {"token": "test-token"}
        if idx == 4:
            return [{"children": [
                {"type": "DEPARTMENT", "name": "Беляево", "code": "БЛ", "organizationId": uoc},
                {"type": "DEPARTMENT", "name": "Беляево", "code": "ДР"},
            ]}]
        if idx == 2:
            return cols
        return {"data": rows}

    monkeypatch.setattr(iiko.access, "credentials", lambda **kwargs: {})
    monkeypatch.setattr(iiko.access, "iiko_request", request)
    assert iiko.preview_daily_revenue("Беляево", "БЛ", DAY, opener=object()) == (None, "81941.00")
    report = calls[-1][1]
    assert report["groupByRowFields"] == [iiko.DAY_FIELD, "Department", "ProviderVenueCode"]
    assert report["filters"][1:] == [
        {"name": "Department", "filterType": "IncludeValues", "values": ["Беляево"]},
        {"name": "ProviderVenueCode", "filterType": "IncludeValues", "values": ["БЛ"]},
    ]
    assert uoc not in str(report)
    for wrong in ({"ProviderVenueCode": "СР"}, {"Department": "Другая точка"}, {iiko.DAY_FIELD: "2026-12-03"}):
        original = rows[0]
        rows[0] = original | wrong
        with pytest.raises(iiko.SyncError, match="однозначную выручку"):
            iiko.preview_daily_revenue("Беляево", "БЛ", DAY, opener=object())
        rows[0] = original
    cols[-1]["canFilter"] = False
    calls.clear()
    with pytest.raises(iiko.SyncError, match="Запрос выручки не отправлен"):
        iiko.preview_daily_revenue("Беляево", "БЛ", DAY, opener=object())
    assert [idx for idx, _ in calls] == [0, 4, 2]


@pytest.mark.parametrize("cache_mode", ["fresh", "expired", "different_key", "failed_check", "denied"])
def test_manual_preview_reuses_only_recent_validated_fields(monkeypatch, cache_mode):
    access = iiko.access
    calls = []
    check_key = {"appId": "fixture-app", "clientSecret": "fixture-secret", "apiKey": "fixture-key"}
    live_key = dict(check_key)
    expected_columns = [
        {"name": name, "canFilter": True, "canGroup": True, "canAggregate": True}
        for name in (iiko.DAY_FIELD, iiko.DEPARTMENT_ID, "DishDiscountSumInt")
    ]
    rms = "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1"
    auth_denied = False
    invalid_check = cache_mode == "failed_check"
    clock = [1000]

    def request(opener, idx, body, token=None, **options):
        calls.append(idx)
        if idx == 0:
            return {} if auth_denied else {"token": "fixture-token"}
        if idx == 1:
            return {"organizations": [{"id": "fixture-org"}]}
        if idx == 2:
            return [{"name": "duplicate"}, {"name": "duplicate"}] if invalid_check else expected_columns
        if idx == 4:
            return [{"children": [{"type": "DEPARTMENT", "name": "Беляево", "code": "БЛ",
                                   "iikoUid": rms, "children": []}]}]
        return {"data": [{iiko.DAY_FIELD: DAY.isoformat(), iiko.DEPARTMENT_ID: rms,
                          "DishDiscountSumInt": Decimal("80000.50")}]}

    monkeypatch.setattr(access, "time", type("FixtureClock", (), {"monotonic": staticmethod(lambda: clock[0])}))
    monkeypatch.setattr(access, "_manual_fields_cache", None)
    monkeypatch.setattr(access, "manual_session", lambda: nullcontext(object()))
    monkeypatch.setattr(access, "credentials", lambda **kwargs: live_key)
    monkeypatch.setattr(access, "iiko_request", request)

    if invalid_check:
        with pytest.raises(access.ProbeError, match="неоднозначные поля"):
            access.check_access(check_key)
        invalid_check = False
    else:
        assert access.check_access(check_key) == (1, 3)
    assert calls == [0, 1, 2]
    calls.clear()

    if cache_mode == "expired":
        clock[0] += 300
    elif cache_mode == "different_key":
        live_key["apiKey"] = "fixture-other-key"
    elif cache_mode == "denied":
        auth_denied = True
        with pytest.raises(access.ProbeError, match="Авторизация"):
            iiko.preview_daily_revenue("Беляево", "БЛ", DAY)
        assert calls == [0]
        return
    elif cache_mode == "fresh":
        clock[0] += 240
        # Neither the source response nor the returned copy can mutate the stored schema.
        cached = access.cached_manual_report_columns(check_key)
        cached[0].clear()

    assert iiko.preview_daily_revenue("Беляево", "БЛ", DAY) == (rms, "80000.50")
    assert calls == ([0, 4, 3] if cache_mode == "fresh" else [0, 4, 2, 3])


@pytest.mark.parametrize("org_field, code_field, id_field", [
    ("Department", "DeptCode", "Department.Id"),
    ("Organization", "Organization.Code", "Organization.Id"),
])
@pytest.mark.parametrize("bad_row", [None, "restaurant", "name", "missing_code", "day", "duplicate", "hour", "payment", "missing_field"])
def test_direct_payment_preview_is_scoped_to_one_day_and_preserves_groups(monkeypatch, bad_row, org_field, code_field, id_field):
    from scripts import check_iiko_sales_access as access

    rms = "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1"
    output = [
        {"OpenDate.Typed": DAY.isoformat(), org_field: "Беляево", code_field: "БЛ",
         id_field: rms, "OpeningHour": "09", "ReceiptPayTypes": "Карта", "DishDiscountSumInt": Decimal("80000")},
        {"OpenDate.Typed": DAY.isoformat(), org_field: "Беляево", code_field: "БЛ",
         id_field: rms, "OpeningHour": 9, "ReceiptPayTypes": "Наличные", "DishDiscountSumInt": Decimal("1941")},
    ]
    if bad_row == "restaurant":
        output[-1][code_field] = "ДР"
    if bad_row == "name":
        output[-1][org_field] = "Другой ресторан"
    if bad_row == "missing_code":
        del output[-1][code_field]
    if bad_row == "day":
        output[-1]["OpenDate.Typed"] = "2026-12-02"
    if bad_row == "duplicate":
        output[-1]["ReceiptPayTypes"] = "Карта"
    if bad_row == "hour":
        output[-1]["OpeningHour"] = 24
    if bad_row == "payment":
        output[-1]["ReceiptPayTypes"] = {"name": "Карта"}
    cols = [
        {"name": name, "displayName": label, "canGroup": True, "canFilter": True, "canAggregate": True}
        for name, label in [
            ("OpenDate.Typed", "Учётный день"), (org_field, "Торговое предприятие"),
            (code_field, "Код подразделения" if code_field == "DeptCode" else "Код организации"),
            (id_field, "ID подразделения"),
            ("OpeningHour", "Час открытия"), ("ReceiptPayTypes", "Тип оплаты"), ("DishDiscountSumInt", "Выручка"),
        ] if bad_row != "missing_field" or name != "ReceiptPayTypes"
    ]
    calls = []

    def iiko_request(opener, idx, payload, token=None, **options):
        calls.append(idx)
        if idx == 0:
            return {"token": "test-token"}
        if idx == 4:
            return [{"children": [{"type": "DEPARTMENT", "name": "Беляево", "code": "БЛ", "iikoUid": None}]}]
        if idx == 2:
            return cols
        assert idx == 3
        assert payload["groupByRowFields"] == [
            "OpenDate.Typed", org_field, code_field,
            *(["Department.Id"] if id_field == "Department.Id" else []),
            "OpeningHour", "ReceiptPayTypes",
        ]
        assert [(f["name"], f["filterType"], f["values"]) for f in payload["filters"][1:]] == [
            (org_field, "IncludeValues", ["Беляево"]), (code_field, "IncludeValues", ["БЛ"]),
        ]
        assert payload["filters"][0]["includeHigh"] is False
        return {"data": output}

    monkeypatch.setattr(access, "credentials", lambda **kwargs: {})
    monkeypatch.setattr(access, "cached_manual_report_columns", lambda values: None)
    monkeypatch.setattr(access, "iiko_request", iiko_request)
    if bad_row:
        with pytest.raises(iiko.SyncError):
            iiko.preview_payment_revenue("Беляево", "БЛ", DAY, opener=object())
    else:
        value = iiko.preview_payment_revenue("Беляево", "БЛ", DAY, opener=object())
        assert value.revenue == "81941"
        assert value.department_id == (rms if id_field == "Department.Id" else None)
        assert value.rows == [{"hour": 9, "payment_method": "Карта", "revenue": "80000"},
                              {"hour": 9, "payment_method": "Наличные", "revenue": "1941"}]
    assert calls == ([0, 4, 2] if bad_row == "missing_field" else [0, 4, 2, 3])


def test_scope_diagnostic_keeps_filter_gate_and_logs_only_bounded_schema(monkeypatch, caplog):
    from scripts import check_iiko_sales_access as access

    real_name, real_code = "test-restaurant-private", "test-code-private"
    calls = []

    def req(opener, idx, body, token=None, **options):
        calls.append(idx)
        if idx == 0:
            return {"token": "test-auth-sensitive"}
        if idx == 4:
            return [{"children": [
                {"type": "DEPARTMENT", "name": real_name, "code": real_code, "iikoUid": None},
                {"type": "DEPARTMENT", "name": real_name, "code": "other-code", "iikoUid": None},
            ]}]
        if idx != 2:
            pytest.fail("No sales request should follow an unresolved restaurant filter")
        return [
            {"name": "OpenDate.Typed", "canFilter": True, "canGroup": True},
            {"name": "DishDiscountSumInt", "canAggregate": True},
            {"name": "Department", "canFilter": True, "canGroup": True},
            {"name": "Department.Code", "canFilter": True, "canGroup": False},
            {"name": "Department.Id", "canFilter": True, "canGroup": True},
            {"name": "Order.Property", "canFilter": True, "canGroup": True, "displayName": "test-label-sensitive"},
            {"name": "Department.Bad\nfield", "canFilter": True, "canGroup": True},
            *({"name": f"Restaurant.Z{i:02d}", "canFilter": False, "canGroup": True}
              for i in range(25)),
        ]

    monkeypatch.setattr(access, "credentials", lambda **kwargs: {"apiKey": "test-key-sensitive"})
    monkeypatch.setattr(access, "cached_manual_report_columns", lambda values: None)
    monkeypatch.setattr(access, "iiko_request", req)
    with pytest.raises(iiko.SyncError, match="Запрос выручки не отправлен"):
        iiko.preview_payment_revenue(real_name, real_code, DAY, opener=object())
    assert calls == [0, 4, 2]
    messages = [m for m in caplog.messages if m.startswith("iiko_manual_scope ")]
    assert len(messages) == 1
    msg = messages[0]
    assert "rms_available=0 id_filter=1 id_group=1" in msg
    assert "name_field_confirmed=1 code_field_confirmed=0 candidates_total=28" in msg
    assert "Department.Id:f1g1" in msg and "Department.Code:f1g0" in msg
    assert len(msg.split(" fields=")[1].split(",")) == 12
    assert not any(v in msg for v in (real_name, real_code, "test-auth-sensitive", "test-key-sensitive",
                                      "test-label-sensitive", "Department.Bad", "Order.Property"))


def test_network_mappings_are_unique_and_legacy_digest_is_unchanged():
    from hashlib import sha256

    legacy = {key: value for key, value in PILOT.__dict__.items() if value is not None and key != "card_bound"}
    assert iiko.pilot_config({iiko.PRESET_ENV: json.dumps(legacy)}).digest == sha256(
        json.dumps(legacy, sort_keys=True).encode()
    ).hexdigest()
    a = {**legacy, "department_field": "Organization.Code", "department_value": "БЛ",
         "organization_name": "Беляево"}
    b = {**a, "restaurant_key": "b", "department_value": "ВР", "organization_name": "Вернадка"}
    assert tuple(p.restaurant_key for p in iiko.sales_mappings({iiko.MAPPINGS_ENV: json.dumps([a, b])})) == ("a", "b")
    for bad in ([a, a], [a, {**b, "department_value": "БЛ"}],
                [a, {**legacy, "restaurant_key": "b"}],
                [{**a, "department_value": ""}], [{**a, "organization_name": " Беляево"}],
                [{**legacy, "department_value": None}]):
        with pytest.raises(iiko.SyncError):
            iiko.sales_mappings({iiko.MAPPINGS_ENV: json.dumps(bad)})
    with pytest.raises(iiko.SyncError):
        iiko.sales_mappings({iiko.MAPPINGS_ENV: json.dumps([a]), iiko.PRESET_ENV: json.dumps(legacy)})


def test_network_fetch_reconfirms_identity_and_rejects_cross_point_rows(monkeypatch):
    from dataclasses import replace
    mapping = replace(PILOT, department_field="Organization.Code", department_value="БЛ",
                      organization_name="Беляево")
    columns = [
        {"name": name, "canFilter": True, "canGroup": name in mapping.groups,
         "canAggregate": name in mapping.aggregates}
        for name in mapping.groups + mapping.aggregates
    ]
    calls = []
    node = {"type": "DEPARTMENT", "name": "Беляево", "code": "БЛ",
            "organizationId": "1939679e-f768-4f4d-be4c-44f33fd5cc0d"}
    row = report_row(Organization="Беляево", **{"Organization.Code": "БЛ", "HourOpen": "14"})
    nodes = [node]

    def request(opener, idx, payload, token=None, **options):
        calls.append(idx)
        if idx == 0:
            return {"token": "test-token"}
        if idx == 4:
            return [{"children": nodes}]
        if idx == 2:
            return columns
        assert payload["groupByRowFields"] == mapping.groups
        assert [(f["name"], f["values"]) for f in payload["filters"][1:]] == [
            ("Organization", ["Беляево"]), ("Organization.Code", ["БЛ"]),
        ]
        return {"data": [row]}

    monkeypatch.setattr(iiko.access, "credentials", lambda **kwargs: {})
    monkeypatch.setattr(iiko.access, "iiko_request", request)
    assert iiko.fetch_snapshot(mapping, DAY, opener=object())[0]["opening_hour"] == 14
    assert calls == [0, 4, 2, 3]
    for field, foreign in (("Organization", "Вернадка"), ("Organization.Code", "ВР")):
        original = row[field]
        row[field] = foreign
        with pytest.raises(iiko.SyncError):
            iiko.fetch_snapshot(mapping, DAY, opener=object())
        row[field] = original
    calls.clear()
    nodes.append(dict(node))
    with pytest.raises(iiko.SyncError):
        iiko.fetch_snapshot(mapping, DAY, opener=object())
    assert calls == [0, 4]


def test_verify_restaurant_identity_reads_only_tree(monkeypatch):
    request = Mock(side_effect=[
        {"token": "fixture-token"},
        [{"children": [{"type": "DEPARTMENT", "name": "Беляево", "code": "БЛ"}]}],
    ])
    opener = object()
    monkeypatch.setattr(iiko.access, "manual_session", lambda: nullcontext(opener))
    monkeypatch.setattr(iiko.access, "credentials", lambda **_: {"appId": "fixture"})
    monkeypatch.setattr(iiko.access, "iiko_request", request)
    assert iiko.verify_restaurant_identity("Беляево", "БЛ") is None
    assert [call.args[1] for call in request.call_args_list] == [0, 4]


def test_manual_card_comparison_requires_exact_hour_payment_buckets_not_only_total():
    reference = [{"payment_method": "Карта", "total_amount": Decimal("81.41"), "extra_data": {"opening_hour": 10}}]
    rows = [{"hour": 10, "payment_method": "Карта", "revenue": "81.41"}]
    assert iiko.compare_preview_revenue(reference, rows)["status"] == "matched"
    assert iiko.compare_preview_revenue(reference, [{**rows[0], "hour": 11}]) == {
        "status": "different", "excel_revenue": "81.41", "different_groups": 2,
    }
    assert iiko.compare_preview_revenue(reference, [{**rows[0], "payment_method": "Наличные"}])["status"] == "different"
    assert iiko.compare_preview_revenue([], rows) == {"status": "no_reference"}
    assert iiko.compare_preview_revenue([{**reference[0], "extra_data": None}], rows) == {"status": "unavailable"}


@pytest.mark.parametrize("hour", [0, 13, 23])
def test_additional_zero_without_payment_is_not_a_revenue_difference(hour):
    excel = [{"payment_method": "Карта", "total_amount": Decimal("81.41"), "extra_data": {"opening_hour": 13}}]
    rows = [{"hour": 13, "payment_method": "Карта", "revenue": "81.41"}]
    extra = {"hour": hour, "payment_method": "Без оплаты", "revenue": "0.00"}
    assert iiko.compare_preview_revenue(excel, [*rows, extra]) == {
        "status": "matched", "excel_revenue": "81.41", "different_groups": 0, "ignored_zero_rows": 1,
    }
    assert iiko.compare_preview_revenue(excel, [*rows, {**extra, "revenue": "0.01"}])["status"] == "different"
    assert iiko.compare_preview_revenue(excel, [*rows, {**extra, "revenue": "-0.01"}])["status"] == "different"
    ref = [*excel, {"payment_method": "Без оплаты", "total_amount": Decimal("2.50"),
                     "extra_data": {"opening_hour": hour}}]
    assert iiko.compare_preview_revenue(ref, [*rows, extra])["status"] == "different"


def test_full_import_comparison_keeps_checks_discounts_and_offsetting_values():
    reference = [{"payment_method": "Карта", "opening_hour": 13, "total_amount": Decimal("84.10"),
                  "check_count": 1, "reported_discount": Decimal("10")}]
    zero = {"payment_method": "Без оплаты", "opening_hour": 13, "total_amount": Decimal("0"),
            "check_count": 0, "reported_discount": Decimal("0")}
    assert iiko.compare_rows(reference, [*reference, zero])[2]
    for changes in ({"check_count": 1}, {"reported_discount": Decimal("1.11")}, {"total_amount": Decimal("0.01")},
                    {"total_amount": Decimal("-0.01")}):
        assert not iiko.compare_rows(reference, [*reference, {**zero, **changes}])[2]
    assert not iiko.compare_rows(reference, [*reference, {**zero, "total_amount": Decimal("1")},
                                                 {**zero, "total_amount": Decimal("-1")}])[2]


@pytest.mark.parametrize("with_fields", [True, False])
def test_receipt_metrics_are_requested_without_payment_grouping(monkeypatch, with_fields):
    from scripts import check_iiko_sales_access as access

    rms = "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1"
    labels = [(iiko.DAY_FIELD, "Учётный день"), (iiko.DEPARTMENT_ID, "Подразделение"),
              (iiko.NET_FIELD, "Выручка"), ("Test.Payment", "Способ оплаты")]
    if with_fields:
        labels += [("Test.Receipts", "Количество чеков"), ("Test.Discounts", "Сумма скидок")]
    cols = [{"name": field, "displayName": label, "canGroup": True, "canFilter": True,
             "canAggregate": True} for field, label in labels]

    def request(opener, idx, payload, token=None, **options):
        if idx == 0:
            return {"token": "test-token"}
        if idx == 4:
            return [{"children": [{"type": "DEPARTMENT", "name": "Беляево", "code": "БЛ", "iikoUid": rms}]}]
        if idx == 2:
            return cols
        assert idx == 3
        assert payload["groupByRowFields"] == [iiko.DAY_FIELD, iiko.DEPARTMENT_ID]
        assert payload["aggregateFields"] == ([iiko.NET_FIELD, "Test.Receipts", "Test.Discounts"]
                                               if with_fields else [iiko.NET_FIELD])
        assert payload["filters"][-1]["values"] == [rms]
        return {"data": [{iiko.DAY_FIELD: DAY.isoformat(), iiko.DEPARTMENT_ID: rms,
                          iiko.NET_FIELD: Decimal("81941.20"), "Test.Receipts": 64,
                          "Test.Discounts": Decimal("520.13")}]}

    monkeypatch.setattr(access, "credentials", lambda **kwargs: {})
    monkeypatch.setattr(access, "cached_manual_report_columns", lambda values: None)
    monkeypatch.setattr(access, "iiko_request", request)
    result = iiko.preview_receipt_metrics("Беляево", "БЛ", DAY, opener=object())
    assert result == {"revenue": "81941.20", "checks": 64 if with_fields else None,
                      "discount": "520.13" if with_fields else None,
                      "fields": {"checks": "Test.Receipts", "discount": "Test.Discounts"} if with_fields else {}}


@pytest.mark.parametrize("hour_turnover,expected", [("41.40", [1, 0]), ("42", [None, None])])
def test_iiko_receipt_contributions_fail_closed_on_hourly_mismatch(hour_turnover, expected):
    card_rows = [{"opening_hour": 10, "payment_method": "Карта", "total_amount": Decimal("20.40")},
                 {"opening_hour": 10, "payment_method": "Наличные", "total_amount": Decimal("21.00")}]
    scope = {"Department": "Беляево"}
    report = {"data": [{iiko.DAY_FIELD: DAY.isoformat(), **scope, "OpeningHour": "10",
                        iiko.NET_FIELD: Decimal(hour_turnover), "CheckCount": 1, "Discount": Decimal("3.50")}]}
    iiko._attach_hour_metrics({DAY: card_rows}, report, scope, None, False, "OpeningHour",
                              {"checks": "CheckCount", "discount": "Discount"})
    assert [row.get("iiko_hour_checks_contribution") for row in card_rows] == expected
    assert [row["total_amount"] for row in card_rows] == [Decimal("20.40"), Decimal("21.00")]


@pytest.mark.parametrize("fails", [True, False])
def test_card_import_requests_two_scoped_reports_and_preserves_revenue_on_optional_failure(monkeypatch, fails):
    from scripts import check_iiko_sales_access as access

    rms = "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1"
    labels = [(iiko.DAY_FIELD, "Учётный день"), (iiko.DEPARTMENT_ID, "Подразделение"),
              (iiko.NET_FIELD, "Выручка"), ("OpenHour", "Час открытия"),
              ("Payment", "Способ оплаты"), ("Test.Receipts", "Количество чеков"),
              ("Test.Discounts", "Сумма скидок")]
    cols = [{"name": field, "displayName": label, "canGroup": True, "canFilter": True,
             "canAggregate": True} for field, label in labels]
    base = {iiko.DAY_FIELD: DAY.isoformat(), iiko.DEPARTMENT_ID: rms, "OpenHour": 10}
    calls = []

    def req(opener, idx, payload, token=None, **options):
        if idx == 0:
            return {"token": "test-token"}
        if idx == 4:
            return [{"children": [{"type": "DEPARTMENT", "name": "Беляево", "code": "БЛ", "iikoUid": rms}]}]
        if idx == 2:
            return cols
        assert idx == 3 and payload["filters"][-1]["values"] == [rms]
        calls.append(payload["groupByRowFields"])
        if "Payment" in calls[-1]:
            return {"data": [{**base, "Payment": "Карта", iiko.NET_FIELD: Decimal("12.35")},
                             {**base, "Payment": "Наличные", iiko.NET_FIELD: Decimal("8.05")}]}
        assert payload["aggregateFields"] == [iiko.NET_FIELD, "Test.Receipts", "Test.Discounts"]
        if fails:
            raise access.ProbeError("test connection failed")
        return {"data": [{**base, iiko.NET_FIELD: Decimal("20.40"), "Test.Receipts": 1,
                          "Test.Discounts": Decimal("3.50")}]}

    monkeypatch.setattr(access, "credentials", lambda **kwargs: {})
    monkeypatch.setattr(access, "cached_manual_report_columns", lambda values: None)
    monkeypatch.setattr(access, "iiko_request", req)
    monkeypatch.setenv(iiko.CARD_METRICS_ENV, "true")
    rows = iiko.fetch_card_sales(iiko.RestaurantCard("a", "Беляево", "БЛ"), DAY, opener=object())[DAY]
    assert calls == [[iiko.DAY_FIELD, iiko.DEPARTMENT_ID, "OpenHour", "Payment"],
                     [iiko.DAY_FIELD, iiko.DEPARTMENT_ID, "OpenHour"]]
    assert sum(row["total_amount"] for row in rows) == Decimal("20.40")
    assert [row.get("iiko_hour_checks_contribution") for row in rows] == ([None, None] if fails else [1, 0])
    calls.clear()
    diagnostics = iiko.preview_receipt_import("Беляево", "БЛ", DAY, opener=object())
    assert diagnostics["enabled"] is True
    assert diagnostics["result"] == ("provider_error" if fails else "matched")
    if not fails:
        assert diagnostics["days"][DAY.isoformat()] == {"revenue_hours":1,"metrics_hours":1,
            "missing_hours":0,"extra_hours":0,"different_turnover_hours":0}
