import pytest
from utils.sales_product_rating import (
    RestaurantQuantity as R, calculate_rating, catalogue_query, compact_catalogue_page,
)

ID = "7e46f40e-04e6-4246-9a7e-5d06fce245ec"


def test_query_uses_active_items_and_verified_filter_names():
    result = catalogue_query(search=" 0042 ", group_id=ID, limit=40, offset=120)
    assert result == {"limit": 40, "offset": 120, "filters": [
        {"field": "isDeleted", "op": "eq", "value": False},
        {"field": "parentId", "op": "eq", "value": ID},
        {"field": "code", "op": "like", "value": "0042"},
    ]}
    assert catalogue_query(search="Соус")["filters"][-1]["field"] == "name"
    with pytest.raises(ValueError):
        catalogue_query(limit=101)


def test_picker_keys_on_uuid_and_ignores_unused_fields():
    product = {"productId": ID, "name": "Соус", "code": "001", "type": "MODIFIER",
               "parentGroupId": None, "defaultSalePrice": 123}
    raw = {"items": [product], "totalCount": 2, "offset": 0}
    page = compact_catalogue_page(raw, limit=1, offset=0)
    assert page == {"total": 2, "next_offset": 1, "items": [
        {"id": ID, "name": "Соус", "code": "001", "group_id": None, "kind": "MODIFIER"},
    ]}
    product.update(isDeleted=True)
    with pytest.raises(ValueError):
        compact_catalogue_page(raw, limit=1, offset=0)


def test_weighted_rating_keeps_zero_separate_from_missing_and_does_not_average_percentages():
    result = calculate_rating([R("first", 120, 142), R("second", 130, 119), R("third", 300, 0),
                               R("no_data", 200, None), R("no_plan", None, 100)])
    assert result["totals"] == {"plan": 550, "fact": 261, "percent": 47.5, "matched": 3, "total": 5}
    assert [r["place"] for r in result["rows"]] == [1, 2, 3, None, None]
    assert result["rows"][2]["fact"] == 0
    assert result["rows"][3]["fact"] is None


def test_ties_and_returns_and_unranked_zero_plan():
    result = calculate_rating([R("b", 20, 10), R("a", 10, 5), R("c", 2, -1), R("d", 0, 3)])
    assert [(r["key"], r["place"]) for r in result["rows"]] == [("a", 1), ("b", 1), ("c", 3), ("d", None)]
    assert result["rows"][2]["percent"] == -50
    assert result["rows"][3]["percent"] is None


def test_duplicate_restaurants_fail_closed():
    with pytest.raises(ValueError):
        calculate_rating([R("a", 1, 0), R("a", 2, 1)])
