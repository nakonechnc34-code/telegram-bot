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
