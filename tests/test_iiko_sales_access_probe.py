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


@pytest.mark.parametrize(("error", "reason", "message"), [
    (TimeoutError("fixture-body"), "timeout", "iiko не ответил вовремя"),
    (urllib.error.URLError(TimeoutError("fixture-body")), "timeout", "лимит ожидания 15 сек."),
    (urllib.error.URLError(probe.socket.gaierror(-2, "fixture-body")), "dns", "не смог найти адрес"),
    (urllib.error.URLError(probe.ssl.SSLError("fixture-body")), "tls", "защищённое соединение"),
    (probe.http.client.RemoteDisconnected("fixture-body"), "protocol", "без полного HTTP-ответа"),
    (ConnectionResetError("fixture-body"), "network", "ошибка сетевого соединения"),
])
def test_transport_diagnostics_are_specific_and_do_not_leak(error, reason, message, caplog):
    with pytest.raises(probe.ProbeError, match=message) as exc:
        probe.iiko_request(Transport(error), 1, VALUES, "fixture-token")
    assert str(exc.value).startswith("Рестораны:")
    assert "endpoint=/api/1/organizations" in caplog.text
    assert f"reason={reason}" in caplog.text and "timeout_s=15" in caplog.text
    for secret in (*VALUES.values(), "fixture-body", "fixture-token"):
        assert secret not in caplog.text and secret not in str(exc.value)


def test_invalid_json_diagnostic_does_not_log_body(caplog):
    response = Reply({})
    response.write(b"fixture-body")
    response.seek(0)

    class InvalidTransport:
        def open(self, request, timeout):
            return response

    with pytest.raises(probe.ProbeError, match="не удалось прочитать как JSON"):
        probe.iiko_request(InvalidTransport(), 2, {"reportType": "SALES"}, "fixture-token")
    assert "reason=invalid_json" in caplog.text and "fixture-body" not in caplog.text


def test_manual_https_trace_distinguishes_headers_and_body(tmp_path, monkeypatch, caplog):
    import logging
    import shutil
    import subprocess
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    if not shutil.which("openssl"):
        pytest.skip("OpenSSL required for the local HTTPS fixture")

    key = tmp_path / "key.pem"
    cert = tmp_path / "cert.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-keyout", str(key), "-out", str(cert), "-subj", "/CN=localhost",
         "-addext", "subjectAltName=DNS:localhost"],
        check=True, capture_output=True,
    )
    client_context = probe.ssl.create_default_context(cafile=str(cert))
    server_context = probe.ssl.SSLContext(probe.ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(cert, key)
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            if self.server.mode == "headers":
                release.wait(5)
                return
            body = b'{"value":"sample-sensitive-body"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.server.mode == "body":
                self.wfile.write(body[:1])
                self.wfile.flush()
                release.wait(5)
                return
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.socket = server_context.wrap_socket(server.socket, server_side=True)
        monkeypatch.setattr(probe, "ORIGIN", f"https://localhost:{server.server_port}")
        monkeypatch.setenv("no_proxy", "localhost,127.0.0.1")
        monkeypatch.setattr(probe.ssl, "create_default_context", lambda: client_context)
        caplog.set_level(logging.INFO)
        opener = probe.manual_opener()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            server.mode = "ok"
            assert probe.iiko_request(opener, 2, VALUES, "sample-bearer", timeout=2) == {
                "value": "sample-sensitive-body",
            }
            assert "result=ok phase=decode http_status=200" in caplog.text
            assert all(f"{phase}:" in caplog.text for phase in ("connect", "write_request", "wait_headers", "read_body"))

            server.mode = "headers"
            with pytest.raises(probe.ProbeError, match="не ответил вовремя"):
                probe.iiko_request(opener, 2, VALUES, "sample-bearer", timeout=0.5)
            assert "result=timeout phase=wait_headers http_status=None" in caplog.text

            server.mode = "body"
            with pytest.raises(probe.ProbeError, match="не ответил вовремя"):
                probe.iiko_request(opener, 2, VALUES, "sample-bearer", timeout=0.5)
            assert "result=timeout phase=read_body http_status=200" in caplog.text
            assert probe._active_trace.get() is None
            for secret in (*VALUES.values(), "sample-bearer", "sample-sensitive-body"):
                assert secret not in caplog.text
        finally:
            release.set()
            server.shutdown()


def test_manual_https_trace_identifies_connection_timeout(monkeypatch, caplog):
    def timeout(_):
        raise TimeoutError("connection detail not for logs")

    monkeypatch.setattr(probe.http.client.HTTPSConnection, "connect", timeout)
    with pytest.raises(probe.ProbeError, match="не ответил вовремя"):
        probe.iiko_request(probe.manual_opener(), 1, VALUES, "test-token")
    assert "result=timeout phase=connect http_status=None" in caplog.text
    assert "connection detail not for logs" not in caplog.text
    assert probe._active_trace.get() is None


def test_manual_session_preserves_configured_proxy(monkeypatch, caplog):
    expected = object()
    monkeypatch.setattr(probe.urllib.request, "getproxies", lambda: {"https": "http://proxy.example"})
    monkeypatch.setattr(probe.urllib.request, "proxy_bypass", lambda host: False)
    monkeypatch.setattr(probe, "manual_opener", lambda: expected)

    def no_direct(*args):
        raise AssertionError("configured proxy must not be bypassed")

    monkeypatch.setattr(probe, "_ManualHTTPSession", no_direct)
    with probe.manual_session() as session:
        assert session is expected


def test_manual_preview_and_access_use_one_verified_https_connection(tmp_path, monkeypatch, caplog):
    from datetime import date
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import logging
    import shutil
    import socket
    import subprocess
    import threading

    from utils import iiko_sales

    if not shutil.which("openssl"):
        pytest.skip("OpenSSL required for the local HTTPS fixture")

    key = tmp_path / "key.pem"
    cert = tmp_path / "cert.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-keyout", str(key), "-out", str(cert), "-subj", "/CN=localhost",
         "-addext", "subjectAltName=DNS:localhost"],
        check=True, capture_output=True,
    )
    client_context = probe.ssl.create_default_context(cafile=str(cert))
    server_context = probe.ssl.SSLContext(probe.ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(cert, key)
    rms = "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1"
    day = date(2026, 12, 2)
    responses = {
        0: {"token": "sample-token"},
        1: {"organizations": [{"id": "sample-org"}]},
        2: [{"name": n, "canFilter": True, "canGroup": True, "canAggregate": True}
            for n in ("OpenDate.Typed", "Department.Id", "Department", "Department.Code", "DishDiscountSumInt")],
        3: {"data": [{"OpenDate.Typed": day.isoformat(), "Department.Id": rms,
                      "Department": "Беляево", "Department.Code": "БЛ", "DishDiscountSumInt": 81941}]},
        4: [{"children": [{"type": "DEPARTMENT", "name": "Беляево", "code": "БЛ", "iikoUid": None}]}],
    }
    receipt = []
    observed_connections = []

    class Server(ThreadingHTTPServer):
        def get_request(self):
            received = super().get_request()
            observed_connections.append(received[1])
            return received

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_HEAD(self):
            receipt.append(("HEAD", self.path, self.headers.get("Authorization")))
            assert self.headers.get("Content-Length") is None
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            method = [path for path, _ in probe.CHECKS].index(self.path)
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            receipt.append((method, request, self.headers.get("Authorization")))
            if (self.server.mode, method) in {("disconnect", 1), ("disconnect_auth", 0)}:
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            body = json.dumps(responses[method]).encode()
            status = 307 if self.server.mode == "redirect" and method == 1 else 200
            self.send_response(status)
            if status == 307:
                self.send_header("Location", "https://example.invalid/")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if self.server.mode == "close":
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with Server(("127.0.0.1", 0), Handler) as server:
        server.socket = server_context.wrap_socket(server.socket, server_side=True)
        monkeypatch.setattr(probe, "ORIGIN", f"https://localhost:{server.server_port}")
        monkeypatch.setenv("no_proxy", "localhost,127.0.0.1")
        monkeypatch.setattr(probe.ssl, "create_default_context", lambda: client_context)
        monkeypatch.setattr(probe, "_manual_fields_cache", None)
        monkeypatch.setattr(probe, "credentials", lambda **kwargs: VALUES)
        monkeypatch.setattr(iiko_sales, "access", probe)
        caplog.set_level(logging.INFO)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            server.mode = "normal"
            transports = probe.compare_transports()
            assert transports["mode"] == "direct"
            assert transports["standard"]["status"] == transports["sales"]["status"] == 405
            timings = transports["standard"]["timings_ms"]
            assert set(timings) == {"dns_lookup", "tcp_connect", "tls_handshake"}
            assert all(isinstance(ms, int) and ms >= 0 for ms in timings.values())
            assert transports["sales"]["timings_ms"] == {}
            assert receipt == [("HEAD", "/api-docs/docs", None)] * 2
            assert len(observed_connections) == 2
            receipt.clear()
            observed_connections.clear()
            assert iiko_sales.preview_daily_revenue("Беляево", "БЛ", day) == (rms, "81941")
            assert len(observed_connections) == 1
            assert [i for i, _, _ in receipt] == [0, 4, 2, 3]
            assert receipt[0] == (0, VALUES, None)
            assert all(bearer == "Bearer sample-token" for _, _, bearer in receipt[1:])
            assert [f["values"] for f in receipt[-1][1]["filters"][1:]] == [["Беляево"], ["БЛ"]]
            assert "reuse_connection:" in caplog.text
            assert not any(v in caplog.text for v in (*VALUES.values(), "sample-token", "81941"))

            receipt.clear()
            assert probe.check_access(VALUES) == (1, 5)
            assert len(observed_connections) == 2  # no sharing between operations
            assert [i for i, _, _ in receipt] == [0, 1, 2]

            connect = probe.http.client.HTTPSConnection.connect
            attempts = []

            def first_handshake_times_out(connection):
                attempts.append(connection.timeout)
                if len(attempts) == 1:
                    raise TimeoutError("test handshake")
                return connect(connection)

            receipt.clear()
            observed_connections.clear()
            with monkeypatch.context() as patch:
                patch.setattr(probe.http.client.HTTPSConnection, "connect", first_handshake_times_out)
                patch.setattr(probe, "_manual_fields_cache", None)
                assert iiko_sales.preview_daily_revenue("Беляево", "БЛ", day) == (rms, "81941")
            assert len(attempts) == 2
            assert len(observed_connections) == 1
            assert [i for i, _, _ in receipt] == [0, 4, 2, 3]
            assert "event=retry_before_auth_write" in caplog.text

            for failure, expected, message in (
                (TimeoutError, 2, "не ответил вовремя"),
                (probe.ssl.SSLCertVerificationError, 1, "защищённое соединение"),
            ):
                attempts.clear()
                receipt.clear()

                def failed_handshake(connection):
                    attempts.append(connection.timeout)
                    raise failure("fixture detail")

                with monkeypatch.context() as patch:
                    patch.setattr(probe.http.client.HTTPSConnection, "connect", failed_handshake)
                    with pytest.raises(probe.ProbeError, match=message):
                        probe.check_access(VALUES)
                assert len(attempts) == expected
                assert not receipt

            receipt.clear()
            observed_connections.clear()
            assert probe.probe(probe.manual_opener(), VALUES) == (1, 5)
            assert len(observed_connections) == 3
            assert [i for i, _, _ in receipt] == [0, 1, 2]

            for mode in ("close", "redirect", "disconnect", "disconnect_auth"):
                receipt.clear()
                observed_connections.clear()
                server.mode = mode
                if mode == "close":
                    assert probe.check_access(VALUES) == (1, 5)
                    assert len(observed_connections) == 3
                    assert [i for i, _, _ in receipt] == [0, 1, 2]
                else:
                    message = "HTTP 307" if mode == "redirect" else "без полного HTTP-ответа"
                    with pytest.raises(probe.ProbeError, match=message):
                        probe.check_access(VALUES)
                    assert len(observed_connections) == 1
                    assert [i for i, _, _ in receipt] == (
                        [0] if mode == "disconnect_auth" else [0, 1]
                    )  # no replay or redirect
        finally:
            server.shutdown()


def test_saved_olap_only_lists_names_without_requesting_report(monkeypatch):
    from contextlib import nullcontext

    fixture = Transport({"token": "test-token"}, [
        {"name": "Почасовая выручка", "presetId": "fixture-preset-2"},
        {"name": "Беляево", "presetId": "fixture-preset-1", "data": ["ignored"]},
    ])
    monkeypatch.setattr(probe, "manual_session", lambda: nullcontext(fixture))
    assert probe.check_saved_olap(VALUES) == (2, ["Беляево", "Почасовая выручка"])
    requests = [r for r, _ in fixture.calls]
    assert [r.selector for r in requests] == ["/api/v2/access_token", "/api/reporting/v1/olap/presets/list"]
    assert all(r.get_method() == "POST" for r in requests)
    assert json.loads(requests[1].data) == {}
    assert requests[1].get_header("Authorization") == "Bearer test-token"


@pytest.mark.parametrize("reply,valid", [
    ([], True),
    ([{"name": f"Report {i:03d}", "presetId": str(i)} for i in range(51)], True),
    ({"presets": []}, False),
    ([{"name": "A", "presetId": ""}], False),
    ([{"name": "A", "presetId": "id"}, {"name": "B", "presetId": "id"}], False),
])
def test_saved_olap_validates_shape_and_bounds_the_list(monkeypatch, reply, valid):
    from contextlib import nullcontext

    fixture = Transport({"token": "test-token"}, reply)
    monkeypatch.setattr(probe, "manual_session", lambda: nullcontext(fixture))
    if valid:
        count, names = probe.check_saved_olap(VALUES)
        assert count == len(reply)
        assert len(names) == min(count, 50)
    else:
        with pytest.raises(probe.ProbeError, match="Сохранённые OLAP-отчёты"):
            probe.check_saved_olap(VALUES)


@pytest.mark.parametrize("first_status,retry_after,second_status,expected_calls", [
    (503, None, None, 2),
    (503, None, 503, 2),
    (503, "60", None, 1),
    (429, None, None, 1),
    (401, None, None, 1),
    (403, None, None, 1),
])
def test_sales_metadata_retries_only_explicit_503_without_retry_after(
    monkeypatch, first_status, retry_after, second_status, expected_calls,
):
    def reply(status, retry=None):
        headers = Message()
        if retry is not None:
            headers["Retry-After"] = retry
        return urllib.error.HTTPError(probe.ORIGIN, status, "not reflected to user", headers, None)

    cols = [{"name": "OpenDate.Typed"}]
    fixture = Transport(reply(first_status, retry_after), reply(second_status) if second_status else cols)
    delays = []
    monkeypatch.setattr(probe.time, "sleep", delays.append)
    succeeds = first_status == 503 and retry_after is None and second_status is None
    if succeeds:
        assert probe.sales_report_columns(fixture, "fixture-token") == cols
    else:
        with pytest.raises(probe.ProbeHTTPError):
            probe.sales_report_columns(fixture, "fixture-token")
    assert len(fixture.calls) == expected_calls
    assert delays == ([0.4] if expected_calls == 2 else [])
    assert all(item.selector == probe.CHECKS[2][0] and json.loads(item.data) == {"reportType": "SALES"}
               for item, _ in fixture.calls)


def test_sales_metadata_never_retries_timeout(monkeypatch):
    fixture = Transport(TimeoutError("fixture"), [{"name": "OpenDate.Typed"}])
    monkeypatch.setattr(probe.time, "sleep", lambda _: pytest.fail("A timeout must not trigger retry"))
    with pytest.raises(probe.ProbeError, match="не ответил вовремя"):
        probe.sales_report_columns(fixture, "fixture-token")
    assert len(fixture.calls) == 1


def test_access_check_retries_metadata_and_caches_only_valid_response(monkeypatch):
    metadata = [{"name": "OpenDate.Typed"}]
    temporary = urllib.error.HTTPError(probe.ORIGIN, 503, "not reflected", Message(), None)
    fixture = Transport({"token": "fixture-token"}, {"organizations": [{}]}, temporary, metadata)
    ticks = [1.0]
    monkeypatch.setattr(probe, "_manual_fields_cache", None)
    monkeypatch.setattr(probe.time, "monotonic", lambda: ticks[0])
    monkeypatch.setattr(probe.time, "sleep", lambda delay: ticks.__setitem__(0, ticks[0] + delay))

    assert probe.probe(fixture, VALUES, timeout=5, cache_manual_fields=True) == (1, 1)
    assert [request.selector for request, _ in fixture.calls] == [
        probe.CHECKS[0][0], probe.CHECKS[1][0], probe.CHECKS[2][0], probe.CHECKS[2][0],
    ]
    assert fixture.calls[-1][1] == pytest.approx(4.6)
    assert probe.cached_manual_report_columns(VALUES) == metadata
    assert probe.cached_manual_report_columns({**VALUES, "apiKey": "different"}) is None
    ticks[0] += 300
    assert probe.cached_manual_report_columns(VALUES) is None


def test_sales_metadata_leaves_no_cache_on_bad_response(monkeypatch):
    fixture = Transport([{"name": "field"}, {"name": "field"}])
    monkeypatch.setattr(probe, "_manual_fields_cache", None)

    with pytest.raises(probe.ProbeError, match="неоднозначные поля"):
        probe.sales_report_columns(fixture, "fixture-token", cache_for=VALUES)
    assert probe.cached_manual_report_columns(VALUES) is None


def test_sales_metadata_does_not_retry_when_budget_is_spent(monkeypatch):
    temporary = urllib.error.HTTPError(probe.ORIGIN, 503, "not reflected", Message(), None)
    fixture = Transport(temporary, [{"name": "field"}])
    ticks = iter((1.0, 1.0, 4.8, 4.8))
    monkeypatch.setattr(probe.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(probe.time, "sleep", lambda delay: pytest.fail("No retry budget"))

    with pytest.raises(probe.ProbeHTTPError, match="HTTP 503"):
        probe.sales_report_columns(fixture, "fixture-token", timeout=5)
    assert len(fixture.calls) == 1


@pytest.mark.parametrize("slow_seconds", [5.0, 5.75])
def test_direct_auth_does_not_restart_a_slow_working_connection(monkeypatch, slow_seconds):
    """A connect that needs most of the first budget must not be discarded."""
    from types import SimpleNamespace
    from unittest.mock import Mock

    clock = [0.0]
    timeouts = []
    sock = Mock()

    def connect():
        timeouts.append(conn.timeout)
        clock[0] += min(conn.timeout, slow_seconds)
        if conn.timeout < slow_seconds:
            raise TimeoutError
        conn.sock = sock

    conn = SimpleNamespace(timeout=0.0, sock=None, connect=connect, close=Mock())
    monkeypatch.setattr(probe.time, "monotonic", lambda: clock[0])
    session = probe._ManualHTTPSession(probe.ORIGIN)
    session.connection = conn
    session._connect_before_auth(8)
    assert len(timeouts) == 1
    conn.close.assert_not_called()
    sock.settimeout.assert_called_once_with(8 - slow_seconds)


def test_connect_trace_counts_both_handshake_attempts(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(probe.time, "monotonic", lambda: clock[0])
    trace = probe._RequestTrace()
    trace.advance("connect")
    clock[0] = 4.0
    trace.advance("connect")
    clock[0] = 7.0
    assert "connect:7000" in trace.summary()


def test_transport_probe_uses_fixed_public_request_without_secrets(monkeypatch):
    from contextlib import contextmanager, nullcontext
    from types import SimpleNamespace
    requests = []

    class Head:
        @contextmanager
        def open(self, request, timeout):
            requests.append((request, timeout, probe._active_trace.get().public_direct))
            yield SimpleNamespace(status=200)

    monkeypatch.setattr(probe, "credentials", lambda *a, **k: pytest.fail("No credentials"))
    monkeypatch.setattr(probe, "manual_opener", Head)
    monkeypatch.setattr(probe, "manual_session", lambda: nullcontext(Head()))
    monkeypatch.setattr(probe, "_requires_https_proxy", lambda: False)
    result = probe.compare_transports()
    assert result["standard"]["status"] == result["sales"]["status"] == 200
    assert len(requests) == 2
    assert [detailed for _, _, detailed in requests] == [True, False]
    for request, timeout, _ in requests:
        assert request.full_url == "https://api-ru.iiko.services/api-docs/docs"
        assert request.get_method() == "HEAD"
        assert request.data is None and not request.header_items()
        assert timeout == 8

    monkeypatch.setattr(probe, "_requires_https_proxy", lambda: True)
    monkeypatch.setattr(probe, "manual_session", lambda: pytest.fail("No direct path when proxy applies"))
    result = probe.compare_transports()
    assert result["mode"] == "shared_proxy" and result["sales"] is None
    assert len(requests) == 3 and requests[-1][2] is False


def test_transport_probe_normalizes_timeout_without_leaking_exception():
    from types import SimpleNamespace
    def timeout(*args, **kwargs):
        trace = probe._active_trace.get()
        trace.advance("connect")
        raise TimeoutError("do not expose network details")
    result = probe._public_transport_result(SimpleNamespace(open=timeout))
    assert result["phase"] == "connect"
    assert result["result"] == "timeout" and result["status"] is None
    assert "do not expose" not in repr(result)
    assert probe._active_trace.get() is None


@pytest.mark.parametrize("failure,expected", [
    ("dns_lookup", "dns"),
    ("tcp_connect", "timeout"),
    ("tls_handshake", "timeout"),
])
def test_direct_transport_reports_failing_stage_without_network_details(monkeypatch, failure, expected):
    import socket
    from types import SimpleNamespace
    from contextlib import contextmanager

    sentinel = "internal-address-not-for-ui"
    closed = []

    def resolve(*args, **kwargs):
        if failure == "dns_lookup":
            raise socket.gaierror(sentinel)
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 443))]

    def connect(_):
        if failure == "tcp_connect":
            raise TimeoutError(sentinel)

    def wrap(*args, **kwargs):
        assert kwargs["server_hostname"] == "api-ru.iiko.services"
        raise TimeoutError(sentinel)

    context = probe.ssl.create_default_context()
    monkeypatch.setattr(context, "wrap_socket", wrap)
    connection = probe._MeasuredHTTPSConnection("api-ru.iiko.services", timeout=1, context=context)
    monkeypatch.setattr(probe.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(probe.socket, "socket", lambda *args: SimpleNamespace(
        connect=connect, settimeout=lambda duration: None, close=lambda: closed.append(True),
    ))

    @contextmanager
    def open_probe(*args, **kwargs):
        connection.connect()
        pytest.fail("The synthetic connection must fail before HTTP")
        yield

    result = probe._public_transport_result(SimpleNamespace(open=open_probe), direct=True)
    assert (result["phase"], result["result"], result["status"]) == (failure, expected, None)
    order = ["dns_lookup", "tcp_connect", "tls_handshake"]
    assert list(result["timings_ms"]) == order[:order.index(failure)+1]
    assert closed == ([] if failure == "dns_lookup" else [True])
    assert sentinel not in repr(result)
    assert probe._active_trace.get() is None
