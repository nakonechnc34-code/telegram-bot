"""The provider's independent check counter, not unique order IDs, is the unit."""
from copy import deepcopy
from datetime import date
from decimal import Decimal
import json

import pytest

from utils import iiko_sales_order_evidence as evidence
from utils import iiko_sales as sales

DAY = date(2026, 12, 22)
RMS = "44a0f1d2-d544-4afe-bde0-4636c38790ed"
ONE = "1b20a111-0ddc-4e16-9f88-4420dcc36c8f"
TWO = "2b20a111-0ddc-4e16-9f88-4420dcc36c8f"
BASE = {sales.DAY_FIELD: DAY.isoformat(), sales.DEPARTMENT_ID:RMS,
        "Hour":10, "Storned":False, "OrderDeleted":"NOT_DELETED"}
MAPPING = {"Cash": "Зал", "Card": "Зал", "Delivery": "Доставка"}
EXPECTED = {(10, "Cash"): {"total_amount": Decimal(40), "iiko_hour_checks_contribution": 3},
            (10, "Card"): {"total_amount": Decimal(60), "iiko_hour_checks_contribution": 0},
            (10, "Delivery"): {"total_amount":Decimal(20), "iiko_hour_checks_contribution":0}}


def order(uid, amount, count):
    return {**BASE, evidence.ORDER_ID:uid, sales.NET_FIELD:amount, "Checks":count}


def payment(uid, label, amount, count):
    return {**order(uid, amount, count), "Payment":label}


def fixture():
    return ({"data":[order(ONE, 100, 2), order(TWO, 20, 1)]},
            {"data":[payment(ONE,"Cash",40,2), payment(ONE,"Card",60,2), payment(TWO,"Delivery",20,1)]})


def run(orders=None, payments=None, mapping=MAPPING, stored=None):
    if orders is None:
        orders, payments = fixture()
    return evidence.summarize(orders, payments, day=DAY, scope={sales.DEPARTMENT_ID:RMS}, department=RMS,
        check_department=True, expected=EXPECTED, hour_field="Hour", payment_field="Payment",
        checks_field="Checks", mapping=mapping, stored=stored)


def test_same_channel_multiple_payments_use_provider_count_not_number_of_order_ids():
    result = run()
    assert result["state"] == "reconciled"
    assert result["order_groups"] == 2 and result["independent_checks"] == 3
    assert result["confirmed_channels"] == {"Зал":2,"Доставка":1,"Приложение":0,"Киоск":0}
    assert result["same_channel_multiple_payment_checks"] == 2
    assert result["order_payment_group_checks"] == 5
    assert sum(result["unresolved"].values()) == 0
    assert ONE not in json.dumps(result) and TWO not in json.dumps(result)


def test_mixed_channels_and_unmapped_are_not_guessed():
    mixed = run(mapping=MAPPING | {"Card":"Приложение"})
    assert mixed["confirmed_channels"]["Зал"] == 0
    assert mixed["unresolved"]["multiple_channels"] == 2
    missing = run(mapping={"Cash":"Зал","Delivery":"Доставка"})
    assert missing["unresolved"]["missing_mapping"] == 2


def test_return_or_deleted_is_not_attributed_even_if_revenues_match():
    orders, payments = fixture()
    orders["data"][0]["Storned"] = True
    for row in payments["data"][:2]:
        row["Storned"] = True
    result = run(orders, payments)
    assert result["unresolved"]["returns_or_deleted"] == 2
    assert result["confirmed_channels"]["Зал"] == 0


@pytest.mark.parametrize(("change", "state"), [
    ("order_count","order_totals_mismatch"),
    ("duplicate_order","order_identity_conflict"),
    ("new_hour","order_payment_identity_conflict"),
    ("changed_status","order_payment_identity_conflict"),
    ("duplicate_payment","duplicate_order_payment"),
    ("changed_bucket","payment_buckets_mismatch"),
    ("payment_count","order_payment_count_mismatch"),
])
def test_bad_proof_never_outputs_channel_counts(change,state):
    orders,payments = fixture()
    if change == "order_count": orders["data"][0]["Checks"] = 1
    if change == "duplicate_order": orders["data"].append(order(ONE,0,0))
    if change == "new_hour": payments["data"][0]["Hour"] = 11
    if change == "changed_status": payments["data"][0]["Storned"] = True
    if change == "duplicate_payment": payments["data"].append(payments["data"][0].copy())
    if change == "changed_bucket": payments["data"][0][sales.NET_FIELD] += 1
    if change == "payment_count": payments["data"][0]["Checks"] = 3
    result = run(orders,payments)
    assert result["state"] == state and "confirmed_channels" not in result
    assert ONE not in json.dumps(result) and TWO not in json.dumps(result)
    if change == "order_count":
        assert result["details"] == dict(independent_checks=3, order_group_checks=2, check_mismatch_hours=1,
            turnover_mismatch_hours=0, missing_hours=0, extra_hours=0)


def test_per_order_revenue_is_independently_checked_despite_same_payment_totals():
    orders,payments = fixture()
    orders["data"][0][sales.NET_FIELD] = 90
    orders["data"][1][sales.NET_FIELD] = 30
    result = run(orders,payments)
    assert result["state"] == "order_payment_amount_mismatch"
    assert result["details"] == {"mismatching_order_groups":2}
    assert "confirmed_channels" not in result


def test_cross_scope_and_invalid_ids_are_rejected():
    orders,payments = fixture()
    payments["data"][0][sales.DEPARTMENT_ID] = TWO
    with pytest.raises(ValueError):
        run(orders,payments)
    orders,payments = fixture()
    payments["data"][0][evidence.ORDER_ID] = "not-a-uuid"
    with pytest.raises(ValueError):
        run(orders,payments)


def test_saved_comparison_requires_same_payment_groups_and_total():
    stored = [dict(hour=hour,payment_method=label,sales=rec["total_amount"],row_count=1,
                   total_check_rows=1,total_checks=rec["iiko_hour_checks_contribution"],
                   payment_check_rows=0,payment_checks=None) for (hour,label),rec in EXPECTED.items()]
    result = run(stored=stored)
    assert result["stored_comparison"] == dict(state="compared",covered_hours=0,observed_hours=1,confirmed_checks=0)
    # A missing independent contribution or two saved rows with the same
    # aggregate can never certify a canonical baseline.
    stored[0]["total_check_rows"] = 0
    assert run(stored=stored)["stored_comparison"] == {"state":"saved_baseline_mismatch"}
    stored[0]["total_check_rows"] = stored[0]["row_count"] = 2
    assert run(stored=stored)["stored_comparison"] == {"state":"saved_baseline_mismatch"}
    stored[0]["total_check_rows"] = stored[0]["row_count"] = 1
    stored[0]["sales"] += 1
    assert run(stored=stored)["stored_comparison"] == {"state":"saved_baseline_mismatch"}


def test_manual_proof_uses_two_bounded_reads_and_exact_dimensions(monkeypatch):
    orders,payments = fixture()
    fields = [{"name": name, "displayName": label, "canGroup": True} for name,label in [
        (evidence.ORDER_ID,"ID заказа"),("Storned","Возврат чека"),("OrderDeleted","Заказ удален")]]
    records=[dict(opening_hour=h,payment_method=p,**row) for (h,p),row in EXPECTED.items()]
    calls = []
    def request(opener,index,payload,token,**kwargs):
        calls.append((payload,kwargs))
        return orders if len(calls)==1 else payments
    monkeypatch.setattr(evidence.access,"iiko_request",request)
    monkeypatch.setattr(evidence.time,"monotonic",lambda:1)
    def preview():
        return evidence.preview_reports(object(),"test",records,DAY,{sales.DEPARTMENT_ID:RMS},RMS,True,
            [sales.DAY_FIELD,sales.DEPARTMENT_ID,"Hour","Payment"],fields,{"checks":"Checks"},
            "Hour","Payment",0,MAPPING,None)
    assert preview()["state"] == "reconciled"
    assert len(calls)==2
    first, second = calls[0][0],calls[1][0]
    assert first["groupByRowFields"] == [sales.DAY_FIELD,sales.DEPARTMENT_ID,"Hour",evidence.ORDER_ID,"Storned","OrderDeleted"]
    assert second["groupByRowFields"] == first["groupByRowFields"]+["Payment"]
    assert first["filters"]==second["filters"]
    assert first["aggregateFields"]==second["aggregateFields"]==[sales.NET_FIELD,"Checks"]
    assert all(kw["timeout"]==7 for _,kw in calls)
    fields.pop()
    calls.clear()
    assert preview()["state"] == "order_or_status_fields_unavailable"
    assert not calls
