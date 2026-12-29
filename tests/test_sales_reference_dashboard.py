"""Contracts for the Restalytica-inspired WOKKER dashboard."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "frontend/sales.html").read_text(encoding="utf-8")
JS = (ROOT / "frontend/sales.js").read_text(encoding="utf-8")
CSS = (ROOT / "frontend/sales.css").read_text(encoding="utf-8") + (ROOT / "frontend/sales-v47.css").read_text(encoding="utf-8")
API = (ROOT / "routes/sales.py").read_text(encoding="utf-8")


def test_dashboard_period_presets_supported_by_api():
    for period in ("1d", "7d", "30d", "90d", "365d", "custom"):
        assert f'value="{period}"' in HTML
    for period in ('"1d": 1', '"7d": 7', '"30d": 30', '"90d": 90', '"365d": 365'):
        assert period in API


def test_reference_dashboard_layout():
    for widget in ("trend", "structure", "ranking", "insights"):
        assert f'data-widget="{widget}"' in JS
    for label in ("Обзор продаж", "Структура продаж", "Товарооборот по ресторанам", "WOKKER Insights"):
        assert label in HTML + JS
    assert 'href="/sales-v47.css?v=' in HTML
    assert 'id="v47-multi-select"' in HTML
    assert 'class="v47-period-presets' in HTML
    assert 'grid-template-columns:repeat(12,minmax(0,1fr))' in CSS
    assert "const executiveCardIds=['sales',...overviewChannelKeys,'checks','average','discounts']" in JS

def test_unavailable_metrics_not_fabricated():
    # The dashboard must not manufacture receipt counts, average receipt or discounts
    # when the iiko summary does not expose reliable values.
    overview = JS.split("function renderDashboard(data)", 1)[1].split(
        "async function loadOrderTypeSettings()", 1
    )[0]
    assert "kpi('sales','₽',live?'Товарооборот сейчас':'Товарооборот'" in overview
    assert "live.turnover==null?'Нет данных':money(live.turnover)" in overview
    assert "total==null?'—':money(total)" in overview
    assert "Object.values(channelKpis).join('')+" in overview
    channel_cards = JS.split("function overviewChannelKpis(data)", 1)[1].split("function renderDashboard(data)", 1)[0]
    assert "amount==null?'—':money(amount)" in channel_cards
    assert "hasChannelActivity(item)" in channel_cards
    assert "o.has_iiko_revenue?'Нет данных':'—'" in overview
    assert "kpi('average','▤','Средний чек',o.avg_check==null?missingMetric" in overview
    assert "kpi('checks','▣','Количество чеков',o.checks==null?missingMetric" in overview
    assert "kpi('discounts','%','Скидки',o.discounts==null?missingMetric" in overview
    assert "const turnoverDelta=total==null||priorTotal==null?null:total-priorTotal" in overview
    assert "const share=amount!=null&&source.total>0?" in channel_cards
    assert "raw===''||!Number.isFinite(target)||prev==null" in JS
    assert overview.index("sales-compact-kpis") < overview.index("sales-chart-filter-layout")
    assert 'sum(row[coverage] for row in groups) == rows_count' in API
    assert 'sales / result["checks"] if result["checks"] else None' in API


def test_restaurant_scope_still_uses_authorized_dashboard_endpoint():
    assert "'/api/sales/dashboard'" in JS
    assert "allowed = await _sales_restaurant_scope(request)" in API


def test_restaurant_turnover_api_still_provides_channel_split():
    assert '"restaurant_channels": restaurant_channels' in API
    assert 'restaurant_channel_rows = await conn.fetch(' in API
    assert 'FROM sales_records sr {w}' in API
    assert 'restaurant_channels.setdefault(' in API


def test_turnover_chart_defaults_to_today_and_preserves_four_widgets():
    assert '<option value="1d" selected>Сегодня</option>' in HTML
    assert "period: '1d'" in JS
    assert '<option value="cumulative" selected>Накопительно</option>' in JS
    assert "widgets.structure+widgets.ranking+widgets.insights" in JS
    for key in ("total", "hall", "delivery", "previous"):
        assert f'data-sales-chart-series="{key}"' in JS
    assert "turnoverChart.granularity==='hour'" in JS
    assert "ctx.fillRect(" in JS

def test_turnover_chart_uses_scoped_current_and_comparison_periods():
    assert '"turnover_chart": chart_series' in API
    assert 'chart_previous_from = date_from - timedelta(days=7) if days == 1 else previous_from' in API
    assert 'chart_previous_where, _ = _where(previous_conditions, chart_previous_params)' in API
    assert 'FROM sales_records sr {w}' in API
    assert 'FROM sales_records sr {chart_previous_where}' in API
    assert '"granularity": "hour" if days == 1 else "day"' in API


def test_turnover_chart_marks_missing_dates_instead_of_plotting_zero():
    assert '"has_data": i in chart_current_points' in API
    assert '"previous_has_data": i in chart_previous_points' in API
    assert "if(!hasData(p,key)){drawing=false;return;}" in JS
    assert "visible.filter(key=>hasData(p,key))" in JS


def test_dashboard_heading_uses_selected_dates_not_only_imported_dates():
    assert "const availableDates=DOM.dateFrom.value&&DOM.dateTo.value?" in JS


def test_kpi_comparison_uses_same_scoped_window_as_chart():
    assert "_sales_period_metrics(chart_previous, prior_sales)" in API
    assert 'overview["previous_metrics"]' in API
    for field in ("total_sales", "avg_check", "checks", "discounts"):
        assert "prior." + field in JS
    assert "prior[key+'_sales']??item?.previous_sales" in JS
    assert "previous==null?'Нет данных'" in JS


def test_turnover_comparison_follows_selected_channels():
    assert "channels.forEach(key=>" in JS
    assert "const priorKey='previous_'+key" in JS
    assert "(p.previous||{})[key]" in JS
    assert "color:key==='total'?'#536f90':series[key].color" in JS
    assert "ctx.setLineDash(item.previous?[6,4]:[])" in JS


def test_sales_office_scope_preserves_existing_permissions():
    import ast
    import asyncio
    from types import SimpleNamespace
    tree = ast.parse(API)
    funcs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in ("_is_sales_office", "_sales_restaurant_scope")]
    async def allowed(user):
        return user["allowed"]
    class Request(dict):
        pass
    class Connection:
        async def fetch(self, query):
            return [{"key": "office", "name": " ОФИС "}, {"key": "a", "name": "Беляево"}, {"key": "b", "name": "Вернадка"}]
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from utils.sales_directory import scope_query, filter_scope
    ns = {"_allowed_rests": allowed, "scope_query": scope_query, "filter_scope": filter_scope,
          "datetime": datetime, "ZoneInfo": ZoneInfo}
    exec(compile(ast.Module(body=funcs, type_ignores=[]), "<scope>", "exec"), ns)
    for permissions, expected in [(None, ["a", "b"]), (["office", "a"], ["a"]), (["office"], []), ([], [])]:
        request = Request(admin={"allowed": permissions})
        assert asyncio.run(ns["_sales_restaurant_scope"](request, Connection())) == expected


def test_today_comparison_uses_same_completed_moscow_hours():
    import pytest
    from routes.sales import _sales_completed_hour_condition
    for cutoff in (0, 16, 23, 24):
        condition = _sales_completed_hour_condition(cutoff)
        assert condition.endswith(f"< {cutoff}")
        assert "CASE WHEN" in condition
        assert "opening_hour" in condition
    for invalid in (-1, 25, True, "16", 1.5):
        with pytest.raises(ValueError):
            _sales_completed_hour_condition(invalid)
    assert 'cutoff = now_moscow.hour if days == 1 and date_from == now_moscow.date() else None' in API
    assert 'conditions.append(_sales_completed_hour_condition(cutoff))' in API
    assert 'previous_conditions.append(_sales_completed_hour_condition(cutoff))' in API
    assert 'join_filter += " AND " + _sales_completed_hour_condition(cutoff)' in API
    assert 'legacy_previous_from = date_from - timedelta(days=7) if days == 1 else previous_from' in API


def test_sales_routes_have_no_duplicate_registrations():
    import ast
    tree = ast.parse(API)
    paths = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute) and isinstance(decorator.func.value, ast.Name) and decorator.func.value.id == "routes":
                    paths.append((decorator.func.attr, decorator.args[0].value))
    assert len(paths) == len(set(paths))


def test_period_kpis_reuse_groups_without_losing_null_coverage_or_real_zero():
    from decimal import Decimal
    from routes.sales import _sales_period_metrics

    first = {"row_count": 2, "checks": Decimal("4"), "check_rows": 2,
             "guests": Decimal("3"), "guest_rows": 2,
             "discounts": Decimal("0.00"), "discount_rows": 2}
    second = {"row_count": 1, "checks": Decimal("2"), "check_rows": 1,
              "guests": None, "guest_rows": 0,
              "discounts": Decimal("1.25"), "discount_rows": 1}
    expected = {"checks": 6.0, "guests": None, "discounts": 1.25,
                "avg_check": 21.0, "sales_per_guest": None}
    assert _sales_period_metrics((first, second), 126) == expected
    assert _sales_period_metrics([], 0) == dict.fromkeys(expected)
    assert _sales_period_metrics([first], 126)["discounts"] == 0
    assert _sales_period_metrics([first], 126)["sales_per_guest"] == 42
