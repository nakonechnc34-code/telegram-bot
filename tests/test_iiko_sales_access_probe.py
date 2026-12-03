import importlib.util
import io
import json
from email.message import Message
from pathlib import Path
import urllib.error

import pytest

SPEC = importlib.util.spec_from_file_location(
    "check_iiko_sales_access", Path(__file__).resolve().parents[1] / "scripts/check_iiko_sales_access.py"
)
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)

VALUES = {"appId": "fixture-app", "clientSecret": "fixture-private", "apiKey": "fixture-key"}


class Reply(io.BytesIO):
    def __init__(self, value):
        super().__init__(json.dumps(value).encode())
        self.headers = Message()
        self.headers["Content-Type"] = "application/json"


class Transport:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.calls = []

    def open(self, request, timeout):
        self.calls.append((request, timeout))
        result = next(self.answers)
        if isinstance(result, Exception):
            raise result
        return Reply(result)


def test_checks_only_access_and_report_metadata():
    fixture = Transport({"token": "test-token"}, {"organizations": [{"id": "test-org"}]}, [{"name": "OpenDate.Typed"}])
    assert probe.probe(fixture, VALUES) == (1, 1)
    requests = [r for r, _ in fixture.calls]
    assert [r.full_url for r in requests] == [
        "https://api-ru.iiko.services/api/v2/access_token",
        "https://api-ru.iiko.services/api/1/organizations",
        "https://api-ru.iiko.services/api/reporting/v1/olap/columns/get",
    ]
    assert all(r.get_method() == "POST" and timeout == 15 for r, timeout in fixture.calls)
    assert json.loads(requests[0].data) == VALUES
    assert requests[0].get_header("Authorization") is None
    assert all(r.get_header("Authorization") == "Bearer test-token" for r in requests[1:])
    assert json.loads(requests[-1].data) == {"reportType": "SALES"}


@pytest.mark.parametrize("response", [{}, {"token": "broken\r\nheader"}, {"token": "x"*16385}, {"token": "é"}])
def test_bad_token_fails_closed(response):
    fixture = Transport(response)
    with pytest.raises(probe.ProbeError, match="Авторизация"):
        probe.probe(fixture, VALUES)
    assert len(fixture.calls) == 1


def test_fails_without_organization_before_olap():
    fixture = Transport({"token": "test-token"}, {"organizations": []})
    with pytest.raises(probe.ProbeError, match="Рестораны"):
        probe.probe(fixture, VALUES)
    assert len(fixture.calls) == 2


def test_reports_denied_without_exposing_response():
    error = urllib.error.HTTPError("https://api-ru.iiko.services", 403, VALUES["clientSecret"], {}, io.BytesIO(b"sensitive"))
    fixture = Transport({"token": "test-token"}, {"organizations": [{"id": "test-org"}]}, error)
    with pytest.raises(probe.ProbeError, match="Поля отчёта продаж: HTTP 403") as exc:
        probe.probe(fixture, VALUES)
    assert "fixture-private" not in str(exc.value) and "sensitive" not in str(exc.value)


def test_does_not_follow_redirects():
    assert probe.NoRedirect().redirect_request(None, None, 307, "", {}, "https://example.org") is None
