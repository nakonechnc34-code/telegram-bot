"""Common business directory never inherits operational territory or private fields."""
from utils.restaurant_directory import DIRECTORY_SQL, public_directory


def test_directory_has_no_territorial_or_operational_filter():
    assert "territory_manager_id" not in DIRECTORY_SQL
    assert "LIMIT" not in DIRECTORY_SQL
    assert all(value in DIRECTORY_SQL for value in ("'closed'", "'temporary_closed'", "'temporarily_closed'", "'office'", "'офис'"))


def test_projection_allows_only_business_fields_and_canonical_map_id():
    sample = [
        {"key":"a","name":"Точка А","address":"Тестовый адрес","hours":"10:00–22:00",
         "phone":"+70000000000","org":"/valid-name/123456/","staff":"private","territory_manager_id":1},
        {"key":"b","name":"Точка Б","org":"https://other.invalid","territory_manager_id":2},
    ]
    web = public_directory(sample)
    assert {row["key"] for row in web} == {"a","b"}
    assert set(web[0]) == {"key","name","address","hours","phone","org"}
    assert web[0]["org"] == "valid-name/123456" and web[1]["org"] is None
    native = public_directory(sample, native=True)
    assert native[0]["map_org"] == "valid-name/123456"
    assert "map_org" not in native[1] and "org" not in native[0]
