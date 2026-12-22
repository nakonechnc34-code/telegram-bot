from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from utils import iiko_sales as sales


DAY = date(2026, 12, 21)
RECEIPT = "Receipt.Id"
SOURCE = "Source.Order"
ONE = "11111111-1111-4111-8111-111111111111"
TWO = "22222222-2222-4222-8222-222222222222"
EXPECTED = {(11, label): {"total_amount": Decimal(amount), "iiko_hour_checks_contribution": count}
            for label, amount, count in (("А", 100, 2), ("Б", 30, 0))}


def row(method, amount, receipt, source):
    return {sales.DAY_FIELD: DAY.isoformat(), "hour": 11, "pay": method,
            sales.NET_FIELD: amount, RECEIPT: receipt, SOURCE: source}


def summarize(rows, receipt=RECEIPT, source=SOURCE):
    return sales._summarize_attribution_rows(
        {"data": rows}, DAY, {}, None, False, EXPECTED,
        "hour", "pay", "checks", receipt, source,
    )


def test_unique_receipt_overlap_leaves_sources_unassigned():
    result = summarize([
        row("А", 50, ONE, "Витрина"), row("Б", 30, ONE, "Витрина"),
        row("А", 50, TWO, None), row("Без оплаты", 0, TWO, None),
    ])
    assert result == {
        "hourly_receipt_total": 2, "receipt_overlap": "verified",
        "overlapping_receipts": 1, "repeated_payment_count": 1,
        "order_source": "verified_coverage", "source_unknown_receipts": 1,
    }


@pytest.mark.parametrize("data", [
    [row("А", 99, ONE, "Витрина"), row("Б", 31, TWO, "Витрина")],
    [row("А", 100, ONE, "Витрина"), row("Б", 30, ONE, "Витрина")],
])
def test_equal_revenue_does_not_override_payment_or_unique_receipt_mismatch(data):
    assert summarize(data) is None


def test_reject_duplicate_and_unverified_receipt_identity():
    repeated = row("А", 50, ONE, "Витрина")
    with pytest.raises(ValueError):
        summarize([repeated, repeated])
    with pytest.raises(ValueError):
        summarize([row("А", 100, "1234", "Витрина")])


def test_source_coverage_can_be_verified_without_receipt_ids():
    source_rows = [
        {sales.DAY_FIELD: DAY.isoformat(), "hour": 11, sales.NET_FIELD: amount,
         SOURCE: label, "checks": count}
        for amount, label, count in [(100, "Витрина", 1), (30, None, 1)]
    ]
    assert summarize(source_rows, receipt=None) == {
        "hourly_receipt_total": 2, "order_source": "verified_coverage", "source_unknown_receipts": 1,
    }


def test_grouping_order_id_is_not_grouping_receipt_id(monkeypatch):
    make_request = Mock()
    monkeypatch.setattr(sales, "access", SimpleNamespace(iiko_request=make_request))
    result = sales._preview_attribution_report(
        None, None, [], DAY, {}, None, False, [sales.DAY_FIELD, "hour", "pay"],
        [{"name": "UniqOrderId.Id", "displayName": "ID заказа", "type": "ID", "canGroup": True}],
        {"checks": "checks"}, "hour", "pay", 0,
    )
    assert result == {"receipt_overlap": "identity_unavailable", "order_source": "source_unavailable"}
    make_request.assert_not_called()


def test_source_only_queries_one_aggregate_report_without_receipt_or_payment(monkeypatch):
    def request(_opener, endpoint, query, _token, *, timeout):
        assert endpoint == 3 and timeout == 7
        assert query["groupByRowFields"] == [sales.DAY_FIELD, "hour", SOURCE]
        assert query["aggregateFields"] == [sales.NET_FIELD, "checks"]
        assert query["filters"][0]["from"] == DAY.isoformat()
        return {"data": [{sales.DAY_FIELD: DAY.isoformat(), "hour": 11,
                          sales.NET_FIELD: 130, SOURCE: "Витрина", "checks": 2}]}

    make_request = Mock(side_effect=request)
    monkeypatch.setattr(sales.access, "iiko_request", make_request)
    snapshots = [{**item, "opening_hour": hour, "payment_method": label}
                 for (hour, label), item in EXPECTED.items()]
    result = sales._preview_attribution_report(
        None, None, snapshots, DAY, {}, None, False, [sales.DAY_FIELD, "hour", "pay"],
        [{"name": SOURCE, "displayName": "Источник заказа", "canGroup": True}],
        {"checks": "checks"}, "hour", "pay", sales.time.monotonic(),
    )
    assert result == {"receipt_overlap": "identity_unavailable", "order_source": "verified_coverage",
                      "hourly_receipt_total": 2, "source_unknown_receipts": 0}
    make_request.assert_called_once()


def test_closed_day_reports_only_verified_hours_not_false_day_total():
    from copy import deepcopy
    rows = [row("А", 50, ONE, "s"), row("Б", 30, ONE, "s"),
            row("А", 50, TWO, None), {**row("А", 40, "33333333-3333-4333-8333-333333333333", None), "hour": 12}]
    expected = deepcopy(EXPECTED)
    expected[12, "А"] = {"total_amount": Decimal(40), "iiko_hour_checks_contribution": 2}
    for_old = sales._summarize_attribution_rows(
        {"data": rows}, DAY, {}, None, False, expected, "hour", "pay", "checks", RECEIPT, SOURCE)
    assert for_old is None
    outcome = sales._summarize_attribution_rows(
        {"data": rows}, DAY, {}, None, False, expected, "hour", "pay", "checks", RECEIPT, SOURCE,
        evidence_mapping={"А": "Зал", "Б": "Зал"})
    e = outcome["receipt_evidence"]
    assert e["state"] == "partial" and e["day_unique_receipts"] is None
    assert (e["covered_hours"], e["observed_hours"], e["covered_receipts"]) == (1, 2, 2)
    assert e["channels_in_covered_hours"]["Зал"] == 2 and e["overlap_in_covered_hours"] == 1
    assert e["covered_turnover"] == "130"
    assert ONE not in str(outcome) and TWO not in str(outcome)
    assert "hourly_receipt_total" not in outcome


@pytest.mark.parametrize("mapping,unknown,channel", [
    ({"А": "Зал", "Б": "Доставка"}, {"missing_mapping": 0, "multiple_channels": 1}, 1),
    ({"А": "Зал"}, {"missing_mapping": 1, "multiple_channels": 0}, 1),
    ({}, {"missing_mapping": 2, "multiple_channels": 0}, 0),
])
def test_one_receipt_not_repeated_across_channels_or_inferred_from_source(mapping, unknown, channel):
    rows = [row("А", 50, ONE, "Касса"), row("Б", 30, ONE, "Касса"), row("А", 50, TWO, None)]
    outcome = sales._summarize_attribution_rows(
        {"data": rows}, DAY, {}, None, False, EXPECTED, "hour", "pay", "checks", RECEIPT, SOURCE,
        evidence_mapping=mapping)
    e = outcome["receipt_evidence"]
    assert e["state"] == "complete" and e["day_unique_receipts"] == 2
    assert e["unknown_in_covered_hours"] == unknown
    assert e["channels_in_covered_hours"]["Зал"] == channel
    assert sum(e["channels_in_covered_hours"].values()) + sum(unknown.values()) == 2


def test_false_same_turnover_by_payment_does_not_confirm_hour_or_zero():
    outcome = sales._summarize_attribution_rows(
        {"data": [row("А", 99, ONE, None), row("Б", 31, TWO, None)]}, DAY, {}, None, False,
        EXPECTED, "hour", "pay", "checks", RECEIPT, SOURCE, evidence_mapping={"А": "Зал", "Б": "Зал"})
    e = outcome["receipt_evidence"]
    assert e["state"] == "unverified"
    assert e["day_unique_receipts"] is None and e["channels_in_covered_hours"] is None


def test_without_dedicated_receipt_identity_source_does_not_imply_channel():
    data = [{sales.DAY_FIELD: DAY.isoformat(), "hour": 11, sales.NET_FIELD: 130,
             SOURCE: "Касса", "checks": 2}]
    outcome = sales._summarize_attribution_rows(
        {"data": data}, DAY, {}, None, False, EXPECTED, "hour", "pay", "checks", None, SOURCE,
        evidence_mapping={"Касса": "Зал"})
    assert "receipt_evidence" not in outcome and outcome["order_source"] == "verified_coverage"


@pytest.mark.parametrize("scenario,status", [("ok","compared"), ("missing","fields_unavailable"),
    ("wrong_department","invalid_rows"), ("no_rows","compared")])
def test_web_defaults_single_bounded_report_with_same_scope_and_closed_day(monkeypatch, scenario, status):
    dept = "88888888-8888-4888-8888-888888888888"
    filters = ("DeletedWithWriteoff", "OrderDeleted")
    cols = [{"name": f, "canFilter": True} for f in filters]
    if scenario == "missing":
        cols.pop()
    def request(opener, idx, body, token, *, timeout):
        assert (idx, timeout) == (3, 7)
        assert body["filters"][0]["from"] == DAY.isoformat() and body["filters"][0]["to"] == "2026-12-22"
        assert body["filters"][1] == {"name": sales.DEPARTMENT_ID, "filterType": "IncludeValues", "values": [dept]}
        assert body["filters"][-2:] == [{"name": f, "filterType": "IncludeValues","values": ["NOT_DELETED"]} for f in filters]
        assert "pay" not in body["groupByRowFields"]
        return {"data": [] if scenario == "no_rows" else [{sales.DAY_FIELD: DAY.isoformat(),
                sales.DEPARTMENT_ID: ONE if scenario == "wrong_department" else dept,
                "hour": 11, sales.NET_FIELD: 100, "checks": 1}]}
    mock = Mock(side_effect=request)
    monkeypatch.setattr(sales.access, "iiko_request", mock)
    rows = [dict(opening_hour=h, payment_method=m, **v) for (h,m),v in EXPECTED.items()]
    result = sales._compare_web_filters(None,None,DAY,{sales.DEPARTMENT_ID:dept},dept,True,
                            [sales.DAY_FIELD,sales.DEPARTMENT_ID,"hour","pay"], cols,"hour","pay",{"checks":"checks"},rows)
    assert result["state"] == status
    assert mock.call_count == (0 if scenario == "missing" else 1)
    if scenario == "ok":
        assert (result["differing_hours"],result["wokker_receipts"],result["web_default_receipts"]) == (1,2,1)
    if scenario == "no_rows":
        assert result["web_default_receipts"] is None and result["web_default_turnover"] is None

def test_closed_day_metadata_explains_unrecognized_receipt_field_without_selecting_it(monkeypatch):
    make_request = Mock()
    monkeypatch.setattr(sales, "access", SimpleNamespace(iiko_request=make_request))
    result = sales._preview_attribution_report(
        None, None, [], DAY, {}, None, False, [sales.DAY_FIELD, "hour", "pay"],
        [{"name": "Tenant.FiscalRef", "displayName": "ID чека", "type": "ID", "canGroup": True},
         {"name": "UniqOrderId.Id", "displayName": "ID заказа", "type": "ID", "canGroup": True}],
        {"checks": "checks"}, "hour", "pay", 0, evidence_mapping={})
    assert result["receipt_overlap"] == "identity_unavailable"
    assert result["receipt_field"] == {"confirmed": False, "candidate_count": 1,
                                       "unrecognized_names": 1, "not_groupable": 0, "not_typed_id": 0}
    assert "Tenant.FiscalRef" not in repr(result)
    make_request.assert_not_called()
