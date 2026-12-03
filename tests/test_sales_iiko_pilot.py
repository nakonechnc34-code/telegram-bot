from datetime import date
from decimal import Decimal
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
