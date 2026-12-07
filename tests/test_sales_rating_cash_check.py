from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest

from utils import iiko_rating_cash_check as rating, iiko_sales as sales

DAY = date(2026, 12, 4)
SCOPE = {"Department": "Беляево"}
A, B, C = (str(UUID(int=n)) for n in range(1, 4))
P, Q = (str(UUID(int=n)) for n in range(20, 22))
FIELDS = dict(receipt="ReceiptId", product_id="DishId", quantity="Quantity", payment="PaymentType")
MAPPING = {"Карта на кассе": "Зал", "Оплата кассы": "Зал", "Агрегатор": "Доставка", "Приложение": "Приложение"}


def row(**values):
    return {sales.DAY_FIELD: DAY.isoformat(), **SCOPE, **values}


def product(check, product_id, qty):
    return row(ReceiptId=check, DishId=product_id, Quantity=qty)


def payment(check, method):
    return row(ReceiptId=check, PaymentType=method, **{sales.NET_FIELD: Decimal("123.45")})


def calculate(products, payments, mapping=MAPPING):
    return rating.join_reports({"data": products}, {"data": payments}, fields=FIELDS,
                               mapping=mapping, selected={P, Q}, day=DAY, scope=SCOPE)


def test_same_receipt_two_cash_payments_is_counted_once_and_delivery_excluded():
    p = [product(A, P, 3), product(A, Q, 4), product(B, P, 50), product(C, P, -1)]
    methods = [payment(A, "Карта на кассе"), payment(A, "Оплата кассы"), payment(B, "Агрегатор"),
               payment(C, "Карта на кассе")]
    assert calculate(p, methods) == {"outcome": "preview", "quantity": 6, "cash_receipts": 2}


@pytest.mark.parametrize("placeholder,amount", [("Без оплаты", 0), (" бЕз   оПлаты ", Decimal("0.00"))])
def test_zero_no_payment_does_not_make_confirmed_cash_rating_partial(placeholder, amount):
    products = [product(A, P, 2), product(B, P, 3), product(C, P, 1)]
    methods = [payment(check, "Карта на кассе") for check in (A, B, C)]
    methods.append(row(ReceiptId=A, PaymentType=placeholder, **{sales.NET_FIELD: amount}))
    assert calculate(products, methods) == {"outcome": "preview", "quantity": 6, "cash_receipts": 3}


@pytest.mark.parametrize("label,amount,with_cash,cash_amount,expected", [
    ("Без оплаты", 1, True, 123, "ambiguous_payments"),
    ("Другой метод", 0, True, 123, "ambiguous_payments"),
    ("Приложение", 0, True, 123, "ambiguous_payments"),
    ("Без оплаты", 0, False, 0, "ambiguous_payments"),
    ("Без оплаты", 0, True, 0, "ambiguous_payments"),
])
def test_other_uncertain_payment_rows_are_not_ignored(label, amount, with_cash, cash_amount, expected):
    methods = [row(ReceiptId=A, PaymentType=label, **{sales.NET_FIELD: amount})]
    if with_cash:
        methods.append(row(ReceiptId=A, PaymentType="Карта на кассе", **{sales.NET_FIELD: cash_amount}))
    assert calculate([product(A, P, 2)], methods)["outcome"] == expected


def test_diagnostic_breakdown_matches_total_without_exposing_receipt_ids():
    products = [product(A, P, 2), product(A, Q, 3), product(B, P, 7), product(C, P, -1)]
    payments = [payment(A, "Карта на кассе"), payment(A, "Оплата кассы"),
                payment(B, "Агрегатор"), payment(C, "Карта на кассе")]
    result = rating.join_reports({"data": products}, {"data": payments}, fields=FIELDS,
                                 mapping=MAPPING, selected={P, Q}, day=DAY, scope=SCOPE, breakdown=True)
    assert result == {"outcome": "preview", "quantity": 4, "cash_receipts": 2, "breakdown": [
        {"product_id": P, "payment_types": ["Карта на кассе"], "quantity": "-1"},
        {"product_id": P, "payment_types": ["Карта на кассе", "Оплата кассы"], "quantity": "2"},
        {"product_id": Q, "payment_types": ["Карта на кассе", "Оплата кассы"], "quantity": "3"},
    ]}


def test_mixed_and_unknown_never_publish_guessed_quantities():
    p = [product(A, P, 8), product(B, P, 2), product(C, P, 4)]
    methods = [payment(A, "Карта на кассе"), payment(A, "Приложение"), payment(B, "Новый метод"),
               payment(C, "Карта на кассе")]
    assert calculate(p, methods) == {"outcome": "ambiguous_payments", "mixed": 1, "unmapped": 1, "confirmed_quantity": 4}


def test_only_configured_cash_without_fallback_and_no_missing_zero():
    assert calculate([product(A, P, 3)], [payment(A, "Наличные")])["outcome"] == "ambiguous_payments"
    assert calculate([product(A, P, 3)], [payment(A, "Агрегатор")])["outcome"] == "no_cash_receipts"
    assert calculate([product(A, P, 3)], [])["outcome"] == "unmatched_receipts"
    assert calculate([], []) == {"outcome": "no_product_rows"}


@pytest.mark.parametrize("products,payments", [
    ([product(A, P, 3), product(A, P, 3)], [payment(A, "Карта на кассе")]),
    ([product(A, P, 3)], [payment(A, "Карта на кассе"), payment(A, "Карта на кассе")]),
    ([dict(product(A, P, 3), Department="Цветной")], [payment(A, "Карта на кассе")]),
    ([product(A, str(UUID(int=30)), 3)], [payment(A, "Карта на кассе")]),
    ([product("1", P, 3)], [payment(A, "Карта на кассе")]),
])
def test_bad_row_invalidates_the_result(products, payments):
    assert calculate(products, payments) == {"outcome": "invalid_rows"}


def test_payment_label_must_be_verified_and_product_uuid_filterable():
    columns = [
        {"name": sales.DAY_FIELD, "canGroup": True, "canFilter": True},
        {"name": "Department", "canGroup": True, "canFilter": True},
        {"name": "ReceiptId", "displayName": "ID чека", "canGroup": True},
        {"name": "DishId", "displayName": "ID блюда", "canGroup": True},
        {"name": "Quantity", "displayName": "Количество блюд", "canAggregate": True},
        {"name": "Source", "displayName": "Источник заказа", "canGroup": True},
        {"name": sales.NET_FIELD, "canAggregate": True},
    ]
    assert set(rating._fields(columns, SCOPE)[1]) == {"payment", "product_id"}
    columns[3]["canFilter"] = True
    columns[5]["displayName"] = "Способ оплаты"
    fields, missing = rating._fields(columns, SCOPE)
    assert not missing and fields["payment"] == "Source"


def test_http_check_requires_superadmin_and_passes_exact_saved_mapping(monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager
    from datetime import datetime
    from unittest.mock import AsyncMock, Mock

    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer

    from routes import sales as routes

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 5, 10, tzinfo=tz)

    class Pool:
        @asynccontextmanager
        async def acquire(self):
            yield self

        async def fetchrow(self, _query, key):
            assert key == "fixture"
            return {"name": "Беляево", "iiko_name": "Беляево", "iiko_code": "БЛ"}

        async def fetchval(self, query, *_args):
            if "product_settings" in query:
                return [UUID(P), UUID(Q)]
            assert "order_type_settings" in query
            return '{"Карта на кассе":"Зал","Наличные":"Киоск"}'

    probe = Mock(return_value={"outcome": "preview", "quantity": 6, "cash_receipts": 2, "breakdown": [
        {"product_id": P, "payment_types": ["Карта на кассе"], "quantity": "6"},
    ]})
    pause_until = Clock.now(routes.ZoneInfo("Europe/Moscow"))
    pause = AsyncMock(side_effect=[pause_until, None])
    monkeypatch.setattr(routes.iiko_sales_resync, "active_pause_until", pause)
    monkeypatch.setattr(routes, "datetime", Clock)
    monkeypatch.setattr(routes, "_sales_user", AsyncMock(side_effect=[
        None, {"is_super_admin": False}, *([{"is_super_admin": True}] * 3),
    ]))
    monkeypatch.setattr(routes.db, "get_pool", lambda _app: Pool())
    monkeypatch.setattr(routes, "_iiko_next_check", 0.0)
    monkeypatch.setattr(routes, "_iiko_check_running", False)
    monkeypatch.setattr(rating, "check", probe)

    async def scenario():
        app = web.Application()
        app[routes.sales_rating_products._STATE] = {"data": {P: {"name": "Креветки", "code": "23"}}}
        app.add_routes(routes.routes)
        async with TestClient(TestServer(app)) as client:
            url = "/api/sales/iiko/rating-cash-check"
            payload = {"restaurant_key": "fixture", "day": DAY.isoformat(), "category": "topping"}
            assert (await client.post(url, json=payload)).status == 403
            assert (await client.post(url, json=payload)).status == 403
            probe.assert_not_called()
            pause.assert_not_awaited()
            paused = await client.post(url, json=payload)
            assert paused.status == 429 and "МСК" in (await paused.json())["error"]
            probe.assert_not_called()
            result = await client.post(url, json=payload)
            assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
            body = await result.json()
            assert body["quantity"] == 6
            assert body["breakdown"] == [{"product_id": P, "payment_types": ["Карта на кассе"],
                                         "quantity": "6", "product_label": "Креветки · 23"}]
            assert (await client.post(url, json=payload)).status == 429
            probe.assert_called_once_with("Беляево", "БЛ", DAY, {P, Q},
                                          {"Карта на кассе": "Зал", "Наличные": "Киоск"}, breakdown=True)
    asyncio.run(scenario())


def test_receipt_candidate_metadata_does_not_promote_order_to_receipt():
    order = {"name":"OrderId", "displayName":"ID заказа", "canGroup":True, "canFilter":False,
             "canAggregate":False, "literal_value":"sensitive actual identifier"}
    aggregate = {"name":"UniqOrderId", "displayName":"Количество заказов", "canAggregate":True}
    unsafe = {"name":"Order.<script>", "displayName":"Заказ", "canGroup":True}
    irrelevant = {"name":"Waiter", "displayName":"Имя сотрудника", "canGroup":True}
    minimal = [
        {"name": sales.DAY_FIELD, "canGroup": True, "canFilter": True},
        {"name": "Department", "canGroup": True, "canFilter": True},
    ]
    metadata = rating._receipt_candidates([order, aggregate, unsafe, irrelevant])
    assert metadata == {"columns": [
        {"name": "OrderId", "label": "ID заказа", "group": True, "filter": False, "aggregate": False},
        {"name": "UniqOrderId", "label": "Количество заказов", "group": False, "filter": False, "aggregate": True},
    ], "truncated":False}
    assert "receipt" in rating._fields(minimal + [order, aggregate], SCOPE)[1]


def test_missing_receipt_reads_no_report_rows(monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import Mock

    transport = Mock(side_effect=[{}, {}])
    order = {"name":"OrderId", "displayName":"ID заказа", "canGroup":True}
    columns = [
        {"name": sales.DAY_FIELD, "canGroup": True, "canFilter": True},
        {"name": sales.DEPARTMENT_ID, "canGroup": True, "canFilter": True},
        {"name": "DishId", "displayName": "ID блюда", "canGroup": True, "canFilter": True},
        {"name": "Quantity", "displayName": "Количество блюд", "canAggregate": True},
        {"name": "PaymentType", "displayName": "Способ оплаты", "canGroup": True},
        {"name": sales.NET_FIELD, "canAggregate": True},
        order,
    ]
    monkeypatch.setattr(rating.access, "manual_session", lambda: nullcontext("opener"))
    monkeypatch.setattr(rating.access, "credentials", lambda **_: {})
    monkeypatch.setattr(rating.access, "report_token", lambda _: "token")
    monkeypatch.setattr(rating.access, "iiko_request", transport)
    monkeypatch.setattr(rating.access, "cached_manual_report_columns", lambda _: columns)
    monkeypatch.setattr(sales, "_department_match", lambda *_: (A, True))
    result = rating.check("Беляево", "БЛ", DAY, {P}, MAPPING)
    assert result["outcome"] == "fields_missing" and result["missing"] == ["receipt"]
    assert result["receipt_candidates"]["columns"][0]["name"] == "OrderId"
    assert [call.args[1] for call in transport.call_args_list] == [0, 4]


def test_real_catalogue_order_key_joins_two_reports_without_claiming_fiscal_receipt(monkeypatch):
    from contextlib import nullcontext

    order_field = "UniqOrderId.Id"
    order_rows = [
        row(**{order_field: A, "DishId": P, "Quantity": 3, "OpenHour": 16}),
        row(**{order_field: B, "DishId": P, "Quantity": 50}),
    ]
    pay_rows = [
        row(**{order_field: A, "PaymentType": "Карта на кассе", sales.NET_FIELD: 1}),
        row(**{order_field: A, "PaymentType": "Оплата кассы", sales.NET_FIELD: 2}),
        row(**{order_field: B, "PaymentType": "Агрегатор", sales.NET_FIELD: 3}),
    ]
    requests = []

    def iiko_request(_opener, index, payload, _token=None, **_kw):
        if index != 3:
            return {}
        requests.append(payload)
        return {"data": order_rows if len(requests) == 1 else pay_rows}

    columns = [
        {"name": sales.DAY_FIELD, "canGroup": True, "canFilter": True},
        {"name": "Department", "displayName": "Торговое предприятие", "canGroup": True, "canFilter": True},
        {"name": order_field, "displayName": "ID заказа", "canGroup": True, "canFilter": True},
        {"name": "DishId", "displayName": "ID блюда", "canGroup": True, "canFilter": True},
        {"name": "Quantity", "displayName": "Количество блюд", "canAggregate": True},
        {"name": "PaymentType", "displayName": "Способ оплаты", "canGroup": True},
        {"name": sales.NET_FIELD, "canAggregate": True},
    ]
    monkeypatch.setattr(rating.access, "manual_session", lambda: nullcontext("opener"))
    monkeypatch.setattr(rating.access, "credentials", lambda **_: {})
    monkeypatch.setattr(rating.access, "report_token", lambda _: "token")
    monkeypatch.setattr(rating.access, "iiko_request", iiko_request)
    monkeypatch.setattr(rating.access, "cached_manual_report_columns", lambda _: columns)
    monkeypatch.setattr(sales, "_department_match", lambda *_: (None, True))
    result = rating.check("Беляево", "БЛ", DAY, {P}, MAPPING)
    assert result == {"outcome": "preview", "quantity": 3, "cash_orders": 1}
    assert [r["groupByRowFields"][-2:] for r in requests] == [
        [order_field, "DishId"], [order_field, "PaymentType"],
    ]
    assert requests[0]["filters"][-1] == {"name": "DishId", "filterType": "IncludeValues", "values": [P]}
    assert all(f["name"] != "PaymentType" for f in requests[1]["filters"])
    requests.clear()
    columns.append({"name": "OpenHour", "displayName": "Час открытия", "canGroup": True})
    diagnostic = rating.check("Беляево", "БЛ", DAY, {P}, MAPPING, breakdown=True)
    assert diagnostic["quantity"] == result["quantity"]
    assert diagnostic["breakdown"] == [
        {"product_id": P, "opening_hour": 16, "payment_types": ["Карта на кассе", "Оплата кассы"], "quantity": "3"},
    ]
    assert [r["groupByRowFields"][-2:] for r in requests] == [
        ["DishId", "OpenHour"], [order_field, "PaymentType"],
    ]
    requests.clear()
    columns.extend([{"name": "Storned", "canGroup": True},
                    {"name": "OrderDeleted", "canGroup": False}])
    order_rows[0].update(Quantity=5, Storned=False)
    order_rows.append(row(**{order_field: A, "DishId": P, "Quantity": -2, "OpenHour": 16, "Storned": True}))
    details = rating.check("Беляево", "БЛ", DAY, {P}, MAPPING, breakdown=True)
    assert details["quantity"] == 3 and details["cash_orders"] == 1
    assert [(item["quantity"], item["status"]) for item in details["breakdown"]] == [
        ("-2", {"Storned": "Да"}), ("5", {"Storned": "Нет"}),
    ]
    assert [r["groupByRowFields"][-2:] for r in requests] == [
        ["OpenHour", "Storned"], [order_field, "PaymentType"],
    ]
    requests.clear()
    order_rows.append(dict(order_rows[-1]))
    assert rating.check("Беляево", "БЛ", DAY, {P}, MAPPING, breakdown=True) == {"outcome": "invalid_rows"}
    columns[2]["canGroup"] = False
    assert "receipt" in rating._fields(columns, SCOPE)[1]


def test_order_with_clearly_mixed_payments_returns_no_partial_quantity():
    order_field = "UniqOrderId.Id"
    fields = dict(FIELDS, receipt=order_field)
    products = {"data": [row(**{order_field: A, "DishId": P, "Quantity": 3})]}
    payments = {"data": [
        row(**{order_field: A, "PaymentType": "Карта на кассе", sales.NET_FIELD: 1}),
        row(**{order_field: A, "PaymentType": "Агрегатор", sales.NET_FIELD: 1}),
    ]}
    assert rating.join_reports(products, payments, fields=fields, mapping=MAPPING, selected={P},
                               day=DAY, scope=SCOPE) == {"outcome": "ambiguous_payments", "mixed": 1, "unmapped": 0}



def test_manual_breakdown_groups_opening_hours_without_changing_quantity():
    products = [dict(product(A, P, 1), OpenHour=16), dict(product(B, P, 2), OpenHour="16"),
                dict(product(C, P, 1), OpenHour="20"), dict(product(C, Q, 2), OpenHour=None)]
    payments = [payment(check, "Карта на кассе") for check in (A, B, C)]
    result = rating.join_reports({"data": products}, {"data": payments},
                                 fields={**FIELDS, "opening_hour": "OpenHour"}, mapping=MAPPING,
                                 selected={P, Q}, day=DAY, scope=SCOPE, breakdown=True)
    assert result["quantity"] == calculate(products, payments)["quantity"] == 6
    assert [(r["product_id"], r["opening_hour"], r["quantity"]) for r in result["breakdown"]] == [
        (P, 16, "3"), (P, 20, "1"), (Q, None, "2"),
    ]
    assert all(check not in repr(result) for check in (A, B, C))
