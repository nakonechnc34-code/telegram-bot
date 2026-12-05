import json
from contextlib import nullcontext

from scripts import check_iiko_sales_rating as probe


def test_probe_reads_only_metadata_never_reports_or_shares_products(monkeypatch):
    calls = []
    opener = object()
    monkeypatch.setattr(probe.access, "manual_session", lambda: nullcontext(opener))
    monkeypatch.setattr(probe.access, "report_token", lambda _: "fake-token")
    def request(session, i, data, token=None, **_):
        assert session is opener
        calls.append((i, data))
        if i == 0:
            return {}
        assert i == next(i for i, (p, _) in enumerate(probe.access.CHECKS) if p == probe._PRODUCT_PATH)
        assert data["limit"] == 1
        return {"items": [{"productId":"e5af7994-39bd-4992-8e27-44f87f8d78e4",
                           "name":"Скрытый тестовый товар", "type":"MODIFIER"}], "offset":0, "totalCount":1}
    monkeypatch.setattr(probe.access, "iiko_request", request)
    monkeypatch.setattr(probe.access, "sales_report_columns", lambda *_a, **_kw: [
        {"name": "Fixture.SafeProduct", "displayName": "Товар в тесте", "canGroup": True},
        {"name": "Fixture.Irrelevant", "displayName": "Постороннее поле"},
    ])
    result = probe.diagnostic({"clientSecret": "fake-secret"})
    assert result["catalogue"] == {"ok": True, "sample_available": True}
    assert [c["name"] for c in result["sales_columns"]["fields"]] == ["Fixture.SafeProduct"]
    assert len(calls) == 2 and "Скрытый" not in json.dumps(result, ensure_ascii=False)
    assert "fake-secret" not in json.dumps(result, ensure_ascii=False)


def test_catalogue_sample_shows_total_without_names_or_report_calls(monkeypatch):
    from unittest.mock import Mock

    transport = Mock(side_effect=[
        {},
        {"items": [{"productId": "e5af7994-39bd-4992-8e27-44f87f8d78e4",
                    "name": "Закрытое название", "type": "MODIFIER"}],
         "offset": 0, "totalCount": 89},
    ])
    monkeypatch.setattr(probe.access, "manual_session", lambda: nullcontext("opener"))
    monkeypatch.setattr(probe.access, "report_token", lambda _: "token")
    monkeypatch.setattr(probe.access, "iiko_request", transport)
    assert probe.check_catalogue({"apiKey": "fixture"}) == {"outcome": "available", "total": 89}
    assert transport.call_count == 2
    assert transport.call_args.args[2] == probe.catalogue_query(limit=1)
    assert probe.access.CHECKS[transport.call_args.args[1]][0] == probe._PRODUCT_PATH


def test_catalogue_distinguishes_permission_failure_from_empty_or_incomplete(monkeypatch):
    from unittest.mock import Mock

    monkeypatch.setattr(probe.access, "manual_session", lambda: nullcontext("opener"))
    monkeypatch.setattr(probe.access, "report_token", lambda _: "token")
    for result, expected in (
        (probe.access.ProbeHTTPError("private message", status=403), {"outcome": "catalogue_denied", "upstream_status": 403}),
        ({"items": [], "offset": 0, "totalCount": 0}, {"outcome": "empty", "total": 0}),
        ({"items": [], "offset": 0, "totalCount": 5}, {"outcome": "invalid_catalogue"}),
    ):
        monkeypatch.setattr(probe.access, "iiko_request", Mock(side_effect=[{}, result]))
        assert probe.check_catalogue({}) == expected
