from datetime import date
from decimal import Decimal
from types import SimpleNamespace
import pytest
from utils import iiko_rating_preview as subject

DAY=date(2026,12,2)
UID="e5af7994-39bd-4992-8e27-44f87f8d78e4"
COLS=[
    {"name":"OpenDate.Typed","canGroup":True,"canFilter":True},
    {"name":"Department.Id","canGroup":True,"canFilter":True},
    {"name":"Product.Label","displayName":"Название блюда","canGroup":True},
    {"name":"Source.Label","displayName":"Источник заказа","canGroup":True},
    {"name":"Product.Quantity","displayName":"Количество блюд","canAggregate":True},
]
BASE={"OpenDate.Typed":str(DAY),"Department.Id":UID,"Product.Label":"Демо топпинг",
      "Source.Label":"Тестовый источник","Product.Quantity":Decimal("3.500")}


def test_reads_product_source_and_quantity_for_one_day_no_payment_grouping(monkeypatch):
    def req(_o, index, payload, _token, **_kw):
        assert index==3
        assert payload["groupByRowFields"]==["OpenDate.Typed","Department.Id","Product.Label","Source.Label"]
        assert payload["aggregateFields"]==["Product.Quantity"]
        assert payload["filters"][0]["to"]=="2026-12-03"
        assert payload["filters"][1]["values"]==[UID]
        return {"data":[BASE]}
    monkeypatch.setattr(subject.access,"iiko_request",req)
    assert subject.query_preview(None,"fake",UID,DAY,COLS)=={
        "outcome":"preview","source_label":"Источник заказа",
        "rows":[{"name":"Демо топпинг","source":"Тестовый источник","quantity":"3.5"}],
    }


def test_skips_sales_when_source_is_only_payment_or_is_ambiguous(monkeypatch):
    monkeypatch.setattr(subject.access,"iiko_request",lambda *a,**k: pytest.fail("unexpected request"))
    columns=[*COLS[:3],{"name":"PayType","displayName":"Тип оплаты","canGroup":True},COLS[-1]]
    assert subject.query_preview(None,"fake",UID,DAY,columns)["outcome"]=="fields_missing"
    columns=[*COLS,{"name":"Second.Source","displayName":"Источник заказа","canGroup":True}]
    assert subject.query_preview(None,"fake",UID,DAY,columns)["outcome"]=="fields_missing"


@pytest.mark.parametrize("data",[
    [{**BASE,"Department.Id":"32082e6a-c3fb-4390-933b-7ede1a190cdb"}],
    [{**BASE,"OpenDate.Typed":"2026-12-03"}],
    [{**BASE,"Product.Quantity":None}],
    [BASE,BASE],
    [BASE]*701,
])
def test_bad_row_aborts_entire_preview(monkeypatch,data):
    monkeypatch.setattr(subject.access,"iiko_request",lambda *a,**k: {"data":data})
    assert subject.query_preview(None,"fake",UID,DAY,COLS)=={"outcome":"invalid_rows","rows":[]}

SCOPE_COLUMNS = [
    COLS[0],
    {"name": "Department", "canGroup": True, "canFilter": True},
    {"name": "Department.Code", "canGroup": True, "canFilter": True},
    *COLS[2:],
]


@pytest.mark.parametrize("with_code, unique_name, expected", [
    (True, True, {"Department": "Беляево", "Department.Code": "БЛ"}),
    (True, False, {"Department": "Беляево", "Department.Code": "БЛ"}),
    (False, True, {"Department": "Беляево"}),
    (False, False, None),
])
def test_uidless_preview_scope_requires_exact_unique_name_or_code(with_code, unique_name, expected):
    columns = SCOPE_COLUMNS if with_code else [x for x in SCOPE_COLUMNS if x["name"] != "Department.Code"]
    assert subject._preview_scope(columns, None, "Беляево", "БЛ", unique_name) == expected


def test_prefer_real_rms_id_when_available():
    assert subject._preview_scope([*SCOPE_COLUMNS, COLS[1]], UID, "Беляево", "БЛ", True) == {"Department.Id": UID}


@pytest.mark.parametrize("fields, outcome", [
    ({"Department": "Беляево", "Department.Code": "БЛ"}, "preview"),
    ({"Department": "Цветной", "Department.Code": "БЛ"}, "invalid_rows"),
    ({"Department": "Беляево", "Department.Code": "ЦВ"}, "invalid_rows"),
    ({"Department": "Беляево"}, "invalid_rows"),
])
def test_preview_echo_must_match_each_scope_dimension(monkeypatch, fields, outcome):
    scope = {"Department": "Беляево", "Department.Code": "БЛ"}
    def req(_o, index, payload, _token, **_kw):
        assert index == 3
        assert payload["groupByRowFields"] == ["OpenDate.Typed", *scope, "Product.Label", "Source.Label"]
        assert {f.get("name"):f.get("values") for f in payload["filters"] if f.get("values")} == {
            k:[v] for k,v in scope.items()
        }
        row = dict(BASE, **fields)
        row.pop("Department.Id")
        return {"data": [row]}
    monkeypatch.setattr(subject.access, "iiko_request", req)
    assert subject.query_preview(None, "fake", None, DAY, SCOPE_COLUMNS, scope=scope)["outcome"] == outcome


def test_preview_for_card_without_rms_uid(monkeypatch):
    from contextlib import nullcontext
    tree = [{"children": [{"type": "DEPARTMENT", "name": "Беляево", "code": "БЛ", "iikoUid": None}]}]
    replies = iter([(0, {"token": "fake"}), (4, tree), (3, {"data": [dict(BASE, **{
        "Department": "Беляево", "Department.Code": "БЛ"
    })]})])
    def req(_o, index, payload, *_args, **_kw):
        called, value = next(replies)
        assert called == index
        if index == 3:
            assert "Department" in payload["groupByRowFields"] and "Department.Id" not in payload["groupByRowFields"]
        return value
    monkeypatch.setattr(subject.access, "manual_session", lambda: nullcontext(None))
    monkeypatch.setattr(subject.access, "credentials", lambda **_kw: {})
    monkeypatch.setattr(subject.access, "report_token", lambda value: value["token"])
    monkeypatch.setattr(subject.access, "sales_report_columns", lambda *_args, **_kw: SCOPE_COLUMNS)
    monkeypatch.setattr(subject.access, "iiko_request", req)
    assert subject.preview("Беляево", "БЛ", DAY)["outcome"] == "preview"
    with pytest.raises(StopIteration):
        next(replies)
