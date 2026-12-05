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
