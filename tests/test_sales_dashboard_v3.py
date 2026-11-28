"""Dashboard V3 visual contracts — no fabricated metrics or changed authorization."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = (ROOT / "frontend/sales.js").read_text(encoding="utf-8")
CSS = (ROOT / "frontend/sales.css").read_text(encoding="utf-8")


def test_dashboard_retains_visual_hierarchy():
    for token in ("sales-kpi-comparison", "sales-compact-kpis",
                  "sales-leading-chart", "sales-v2-restaurant-panel"):
        assert token in JS
        assert token in CSS


def test_dashboard_retains_authorized_data_and_filters():
    for token in ("'/api/sales/dashboard'", "DOM.restaurantSelect.value",
                  "DOM.periodSelect.value", "rest-restaurant-check"):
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
    assert a["discounts"] == 200
    assert abs(a["discount_share"] - 200 / 1300 * 100) < 1e-8
    b = result["b"]
    assert b["sales"] == 150
    assert b["checks"] is None and b["avg_check"] is None
    assert b["discounts"] is None and b["discount_share"] is None
    assert result["c"]["sales"] == 0 and result["c"]["discounts"] == 0
    assert result["c"]["avg_check"] is None
    assert "missing" not in result


def test_executive_metrics_share_dashboard_scope_and_comparison_dates():
    api = (ROOT / "routes/sales.py").read_text(encoding="utf-8")
    assert "executive_current = await executive_metrics(w, params)" in api
    assert "executive_previous = await executive_metrics(chart_previous_where, chart_previous_params)" in api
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
    async def scope(request):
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
