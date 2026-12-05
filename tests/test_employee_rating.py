from datetime import date, timedelta
from decimal import Decimal
import pytest
from utils.sales_product_rating import shared_goal_view, verified_cash_fact

a = "20637dde-1e51-4198-9240-03744be1bf90"
b = "f0921699-20ef-43be-a550-6e86b559dd31"
day = date(2026, 12, 4)
days = (day, day + timedelta(days=1))
scope = {"a": "Беляево", "b": "Цветной"}
def view(selected=(), facts=None, goal=30):
    return shared_goal_view(scope=scope, selected=selected, days=days, daily_goal=goal, daily_facts=facts or {})
def row(item=a, source="Касса", n=4):
    return {"product_id": item, "source": source, "quantity": n}
def facts(rows, complete=True, cash="Касса"):
    return verified_cash_fact(rows, complete=complete, allowed_product_ids=[a], cash_source=cash)

def test_shared_goal_no_places_and_missing_are_distinct():
    result = view(facts={("a", days[0]): 40, ("a", days[1]): 0, ("b", days[0]): 20})
    assert result == {"period_goal": 60, "rows": [
        {"key": "a", "name": "Беляево", "fact": 40}, {"key": "b", "name": "Цветной", "fact": None}]}
def test_zero_negative_and_missing_sort():
    result = view(facts={("a", days[0]): -2, ("a", days[1]): 0, ("b", days[0]): 0, ("b", days[1]): 0})
    assert [r["fact"] for r in result["rows"]] == [0, -2]
def test_scope_is_fail_closed():
    with pytest.raises(PermissionError): view(selected=["unknown"])
    with pytest.raises(PermissionError): view(selected=["a", "unknown"])
    assert [r["key"] for r in view(selected=["a"])["rows"]] == ["a"]
    assert [r["key"] for r in view(facts={("unknown", day): 9})["rows"]] == ["a", "b"]
def test_cash_only_stable_product_id_and_signed_return():
    rows = [row(n=-2), row(source="Доставка", n=80), row(source="Приложение", n=9),
            row(source="Киоск", n=9), row(item=b, n=99)]
    assert facts(rows) == -2
def test_absent_report_not_zero():
    assert facts([], complete=False) is None
    assert facts([], complete=True) == 0
@pytest.mark.parametrize("rows", [[row(), row(n=3)], [row(source=None)], [row(n=True)], [row(n=Decimal("3.5"))]])
def test_bad_upstream_rows_are_rejected(rows):
    with pytest.raises(ValueError): facts(rows)
def test_no_fallback_to_another_source():
    with pytest.raises(ValueError): facts([row(source="Зал")],cash="")
    assert facts([row(source="Зал")]) == 0
