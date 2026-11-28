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
