"""Dashboard V3 visual contracts — no fabricated metrics or changed authorization."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = (ROOT / "frontend/sales.js").read_text(encoding="utf-8")
CSS = (ROOT / "frontend/sales.css").read_text(encoding="utf-8")
HTML = (ROOT / "frontend/sales.html").read_text(encoding="utf-8")


def test_dashboard_retains_visual_hierarchy():
    for token in ("sales-kpi-comparison", "sales-compact-kpis",
                  "sales-leading-chart"):
        assert token in JS
        assert token in CSS


def test_dashboard_uses_one_restaurant_picker():
    assert HTML.count('id="sales-restaurant-field"') == 1
    assert HTML.count('id="v47-multi-select"') == 1
    assert HTML.count('<summary id="restaurant-select"') == 1
    assert 'id="rest-all"' in HTML
    assert 'id="exec-rest-apply"' in HTML
    assert "rest-restaurant-check" in JS and "rest-restaurant-check" in CSS
    assert "Выбор нескольких ресторанов" not in HTML + JS


def test_dashboard_retains_authorized_data_and_filters():
    for token in ("'/api/sales/dashboard'", "singleRestaurantKey()", "effectiveRestaurantKeys()",
                  "restaurant_key:restaurantKey", "restaurant_keys:effectiveRestaurantKeys()",
                  "DOM.periodSelect.value"):
        assert token in JS
    assert "kpi('₽','Средний чек'" not in JS


def test_executive_restaurant_metrics_aggregate_and_preserve_missing_values():
    from routes.sales import _executive_restaurant_metrics
    def row(key, method, sales, checks, discounts, coverage=1):
        return dict(restaurant_key=key, payment_method=method, row_count=1,
                    sales=sales, checks=checks, discounts=discounts,
                    check_rows=coverage, discount_rows=coverage)
    result = _executive_restaurant_metrics([
        row("a", "Cash", 800, 8, 200),
        row("a", "App", 200, 2, 0),
        row("a", "Unknown", 100, 1, 0),
        row("b", "Cash", 100, 1, 0),
        row("b", "App", 50, None, None, 0),
        row("c", "Cash", 0, 0, 0),
    ], {"Cash": "Зал", "App": "Доставка"})
    a = result["a"]
    assert a["sales"] == 1100
    assert (a["hall"], a["delivery"], a["other"]) == (800, 200, 100)
    assert a["checks"] == 11 and a["avg_check"] == 100
    assert (a["hall_checks"], a["delivery_checks"], a["other_checks"]) == (8, 2, 1)
    assert a["hall_avg_check"] == a["delivery_avg_check"] == 100
    assert a["discounts"] == 200
    assert abs(a["discount_share"] - 200 / 1300 * 100) < 1e-8
    b = result["b"]
    assert b["sales"] == 150
    assert b["checks"] is None and b["avg_check"] is None
    assert b["hall_checks"] == 1 and b["hall_avg_check"] == 100
    assert b["delivery_checks"] is None and b["delivery_avg_check"] is None
    assert b["discounts"] is None and b["discount_share"] is None
    assert result["c"]["sales"] == 0 and result["c"]["discounts"] == 0
    assert result["c"]["avg_check"] is None
    assert "missing" not in result


def test_executive_metrics_share_dashboard_scope_and_comparison_dates():
    api = (ROOT / "routes/sales.py").read_text(encoding="utf-8")
    assert "executive_current, executive_incomplete = await executive_metrics(conditions, params)" in api
    assert "executive_previous, previous_incomplete = await executive_metrics(previous_conditions, chart_previous_params)" in api
    assert "full_conditions = [condition for condition in group_conditions if condition != channel_condition]" in api
    assert "executive_compact_sql(where" in api
    assert "selected, incomplete = executive_compact_rows(rows)" in api
    assert '"executive_restaurants": executive_restaurants' in api
    assert "executive_current.get(r[\"key\"])" in api
    assert "executive_previous.get(r[\"key\"])" in api


def test_sales_plan_amount_is_strict():
    import pytest
    from decimal import Decimal
    from routes.sales import _parse_sales_plan_amount
    assert _parse_sales_plan_amount("12345.67") == Decimal("12345.67")
    assert _parse_sales_plan_amount("0") == Decimal("0")
    for value in (None, True, -1, "-0.01", "NaN", "Infinity", "0e999999",
                  "1.001", "1000000000000", "", {}, "1,23"):
        with pytest.raises(ValueError):
            _parse_sales_plan_amount(value)


def test_sales_plan_authorization_and_scope_before_database(monkeypatch):
    import asyncio
    import json
    from routes import sales
    class Request(dict):
        async def json(self):
            return self["body"]
    async def scope(request, *, active_only=False, period=None):
        assert tuple(day.isoformat() for day in period) == ("2026-11-28", "2026-11-28")
        assert active_only is (request["body"].get("action") != "get")
        return ["a"]
    monkeypatch.setattr(sales, "_sales_restaurant_scope", scope)
    base = {"date_from": "2026-11-28", "date_to": "2026-11-28"}
    handler = sales.sales_plans.__wrapped__
    cases = [
        ({"action":"save", "restaurant_key":"a", "amount":"10"}, {}, 403),
        ({"action":"get", "restaurant_key":"b"}, {}, 403),
        ({"action":"get", "restaurant_keys":["a","b"]}, {}, 403),
        ({"action":"save", "restaurant_key":"b", "amount":"10"}, {"is_super_admin":True}, 403),
        ({"action":"save", "date_to":"2026-11-29"}, {"is_super_admin":True}, 400),
        ({"action":"get", "date_to":"2025-11-28"}, {}, 400),
    ]
    for body, admin, status in cases:
        response = asyncio.run(handler(Request(body={**base, **body}, admin=admin)))
        assert response.status == status
        assert "error" in json.loads(response.text)


def test_plan_migration_is_registered_and_independent():
    sql = (ROOT / "database/023_sales_daily_plans.sql").read_text(encoding="utf-8")
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS sales_daily_plans" in sql
    assert "PRIMARY KEY (restaurant_key, plan_date)" in sql
    assert "CHECK (amount >= 0)" in sql
    assert "023_sales_daily_plans.sql" in app
    assert "DELETE FROM sales_records" not in sql


def test_iiko_distinguishes_turnover_discount_and_missing_receipts():
    from datetime import date
    from openpyxl import Workbook
    from routes.sales import _parse_iiko_daily
    wb = Workbook()
    ws = wb.active
    ws.append(["Учетный день", "Торговое предприятие", "Час открытия",
               "Тип оплаты", "Сумма скидки", "Сумма со скидкой", "Чеков"])
    ws.append([date(2026, 11, 27), "A", 15, "Cash", 20, "1 000,50", 5])
    ws.append([None, None, None, "App", 0, 100, "bad"])
    ws.append([None, None, None, "Cash", None, 0, 0])
    ws.append([date(2026, 11, 28), None, None, "Cash", 10, 100, None])
    ws.append([None, None, "15.5", "Cash", "NaN", 50, 1.5])
    ws.append([None, None, 16, "Cash", 0, "Infinity", 1])
    rows = _parse_iiko_daily(ws)
    assert len(rows) == 5
    assert rows[0]["total_amount"] == 1000.5
    assert rows[0]["reported_discount"] == 20
    assert rows[0]["check_count"] == 5
    assert rows[1]["check_count"] is None
    assert rows[2]["check_count"] == 0
    assert rows[3]["opening_hour"] is None
    assert rows[3]["check_count"] is None
    assert rows[4]["opening_hour"] is None
    assert rows[4]["reported_discount"] is None
    assert rows[4]["check_count"] is None
    wb.close()


def test_iiko_net_turnover_is_not_used_as_discount():
    from datetime import date
    from openpyxl import Workbook
    from routes.sales import _parse_iiko_daily
    wb = Workbook()
    ws = wb.active
    ws.append(["Учетный день", "Торговое предприятие", "Тип оплаты", "Сумма со скидкой", "Чеков"])
    ws.append([date(2026, 11, 28), "A", "Cash", 500, 5])
    row = _parse_iiko_daily(ws)[0]
    assert row["total_amount"] == 500
    assert row["reported_discount"] is None
    wb.close()
