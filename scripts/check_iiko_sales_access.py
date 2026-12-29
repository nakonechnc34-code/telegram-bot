"""Read-only iikoCloud access probe. It does not import data or run sales reports."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from email.utils import parsedate_to_datetime
import math

import getpass
import hmac
import http.client
import json
import logging
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from typing import Any
from decimal import Decimal
import warnings

ORIGIN = "https://api-ru.iiko.services"
MAX_RESPONSE = 1_048_576
MANUAL_METADATA_TIMEOUT = 15
_TRANSPORT_PROBE_PATH = "/api-docs/docs"
_TRANSPORT_PROBE_TIMEOUT = 8
_MANUAL_FIELDS_TTL = 300
_cache_hmac_key = os.urandom(32)
_manual_fields_cache: tuple[bytes, float, list[dict]] | None = None
logger = logging.getLogger(__name__)
CHECKS = (
    ("/api/v2/access_token", "Авторизация"),
    ("/api/1/organizations", "Рестораны"),
    ("/api/reporting/v1/olap/columns/get", "Поля отчёта продаж"),
    ("/api/reporting/v1/olap/get", "Отчёт продаж"),
    ("/api/inventory/v2/organizations/tree", "Структура сети iiko"),
    ("/api/reporting/v1/olap/presets/list", "Сохранённые OLAP-отчёты"),
    ("/api/nomenclature/v2/product/list", "Каталог товаров"),
)
CREDENTIALS = (
    ("appId", "IIKO_CLOUD_APP_ID"),
    ("clientSecret", "IIKO_CLOUD_CLIENT_SECRET"),
    ("apiKey", "IIKO_CLOUD_API_KEY"),
)


class ProbeError(Exception):
    """A message safe to display without disclosing API responses."""



class ProbeHTTPError(ProbeError):
    def __init__(self, message, *, status, retry_after=False, retry_after_seconds=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.retry_after_seconds = retry_after_seconds

def _retry_after_seconds(value, now=None):
    if not value:
        return None
    raw = value.strip()
    if raw.isascii() and raw.isdecimal():
        digits=raw.lstrip('0') or '0'
        return int(digits) if len(digits)<=9 else 999_999_999
    try:
        until = parsedate_to_datetime(raw)
        if until.tzinfo is None:
            return None
        return max(0, math.ceil(until.timestamp() - (time.time() if now is None else now)))
    except (OverflowError, OSError, TypeError, ValueError):
        return None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class _RequestTrace:
    def __init__(self, *, public_direct=False):
        self.public_direct = public_direct
        self.started = self.last = time.monotonic()
        self.phase = "prepare"
        self.elapsed = {}
        self.status = None

    def advance(self, phase):
        now = time.monotonic()
        self.elapsed[self.phase] = self.elapsed.get(self.phase, 0) + round((now - self.last) * 1000)
        self.phase, self.last = phase, now

    def timings(self):
        elapsed = dict(self.elapsed)
        elapsed[self.phase] = elapsed.get(self.phase, 0) + round((time.monotonic() - self.last) * 1000)
        return elapsed

    def summary(self):
        return ",".join(f"{key}:{ms}" for key, ms in self.timings().items())


_active_trace: ContextVar[_RequestTrace | None] = ContextVar("iiko_manual_request_trace", default=None)


class _MeasuredHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        trace = _active_trace.get()
        if trace is not None and trace.public_direct and self._tunnel_host is None:
            self._connect_public_direct(trace)
        else:
            if trace is not None:
                trace.advance("connect")
            super().connect()
        if trace is not None:
            trace.advance("write_request")

    def _connect_public_direct(self, trace):
        # Only for the fixed, credential-free probe; normal Sales traffic keeps
        # the standard Python connection and proxy behavior.
        deadline = time.monotonic() + self.timeout

        def remaining():
            value = deadline - time.monotonic()
            if value <= 0:
                raise TimeoutError
            return value

        trace.advance("dns_lookup")
        addresses = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        remaining()
        trace.advance("tcp_connect")
        last_error = None
        for family, kind, proto, _, address in addresses:
            conn = None
            try:
                budget = remaining()
                conn = socket.socket(family, kind, proto)
                conn.settimeout(budget)
                if self.source_address:
                    conn.bind(self.source_address)
                conn.connect(address)
            except OSError as error:
                if conn is not None:
                    conn.close()
                last_error = error
                continue
            trace.advance("tls_handshake")
            try:
                conn.settimeout(remaining())
                self.sock = self._context.wrap_socket(conn, server_hostname=self.host)
            except BaseException:
                conn.close()
                raise
            return
        raise last_error or OSError("No TCP address")

    def getresponse(self):
        trace = _active_trace.get()
        if trace is not None:
            trace.advance("wait_headers")
        response = super().getresponse()
        if trace is not None:
            trace.status = response.status
            trace.advance("headers_received")
        return response


class _MeasuredHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(_MeasuredHTTPSConnection, request, context=self._context)


def manual_opener():
    # Keep the same TLS verification, proxy discovery and redirect policy.
    opener = urllib.request.build_opener(
        NoRedirect(), _MeasuredHTTPSHandler(context=ssl.create_default_context())
    )
    opener.iiko_measure_phases = True
    return opener


class _ManualHTTPSession:
    """One direct HTTPS connection scoped to one manual iiko operation."""

    iiko_measure_phases = True

    def __init__(self, origin):
        endpoint = urlsplit(origin)
        self.origin = origin
        self.connection = _MeasuredHTTPSConnection(
            endpoint.hostname, endpoint.port or 443, context=ssl.create_default_context(),
        )

    def _connect_before_auth(self, timeout):
        """Retry only a timed-out handshake, before sending credentials."""
        connection = self.connection
        deadline = time.monotonic() + timeout
        # Do not discard a slow but healthy first connection at half the budget.
        # Reserve the final quarter for one pre-send retry only.
        connection.timeout = timeout * 0.75
        try:
            connection.connect()
        except TimeoutError:
            connection.close()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            logger.info("iiko_manual_transport event=retry_before_auth_write")
            connection.timeout = remaining
            connection.connect()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        connection.timeout = remaining
        connection.sock.settimeout(remaining)

    @contextmanager
    def open(self, request, timeout):
        path = request.selector
        public_probe = path == _TRANSPORT_PROBE_PATH and request.get_method() == "HEAD"
        if request.full_url != self.origin + path or (not public_probe and path not in {p for p, _ in CHECKS}):
            raise ProbeError("Запрос вне разрешённых методов iiko.")
        connection = self.connection
        connection.timeout = timeout
        if connection.sock is not None:
            trace = _active_trace.get()
            if trace is not None:
                trace.advance("reuse_connection")
                trace.advance("write_request")
            connection.sock.settimeout(timeout)
        headers = dict(request.header_items())
        headers["User-Agent"] = f"Python-urllib/{sys.version_info.major}.{sys.version_info.minor}"
        try:
            if connection.sock is None and (path == CHECKS[0][0] or public_probe):
                self._connect_before_auth(timeout)
            connection.request(request.get_method(), path, request.data, headers)
            with connection.getresponse() as response:
                if not 200 <= response.status < 300:
                    # No redirect and no automatic replay of any POST.
                    raise urllib.error.HTTPError(request.full_url, response.status, "", response.headers, None)
                yield response
                if response.length not in (0, None):
                    raise http.client.IncompleteRead(b"", response.length)
        except BaseException:
            connection.close()
            raise

    def close(self):
        self.connection.close()


def _requires_https_proxy():
    hostname = urlsplit(ORIGIN).netloc
    proxies = urllib.request.getproxies()
    return bool(proxies.get("https") and not urllib.request.proxy_bypass(hostname))


def _public_transport_result(opener, *, direct=False):
    request = urllib.request.Request(ORIGIN + _TRANSPORT_PROBE_PATH, method="HEAD")
    started = time.monotonic()
    trace = _RequestTrace(public_direct=direct)
    marker = _active_trace.set(trace)
    status = None
    try:
        try:
            with opener.open(request, timeout=_TRANSPORT_PROBE_TIMEOUT) as response:
                status = response.status
            result = "http"
        except urllib.error.HTTPError as error:
            status = error.code
            error.close()
            result = "http"  # A non-2xx response still proves an HTTP response, not API access.
        except (OSError, http.client.HTTPException) as error:
            cause = error.reason if isinstance(error, urllib.error.URLError) else error
            if isinstance(cause, socket.gaierror):
                result = "dns"
            elif isinstance(cause, TimeoutError):
                result = "timeout"
            elif isinstance(cause, ssl.SSLError):
                result = "tls"
            elif isinstance(cause, http.client.HTTPException):
                result = "protocol"
            else:
                result = "network"
        return {"result": result, "status": status, "phase": trace.phase,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
                "timings_ms": {name: ms for name, ms in trace.timings().items()
                               if name in {"dns_lookup", "tcp_connect", "tls_handshake"}}}
    finally:
        _active_trace.reset(marker)


def compare_transports():
    """Compare a detailed measurement with the unmodified Sales connection path."""
    proxy = _requires_https_proxy()
    standard = _public_transport_result(manual_opener(), direct=not proxy)
    # Sales uses the same opener when a proxy is required. Do not bypass it.
    if proxy:
        return {"mode": "shared_proxy", "standard": standard, "sales": None}
    with manual_session() as session:
        # Keep standard Python address selection, TLS and the Sales retry here.
        # The detailed measurement above uses a separate DNS/TCP/TLS connector.
        return {"mode": "direct", "standard": standard, "sales": _public_transport_result(session)}


@contextmanager
def manual_session():
    # Keep configured proxy/NO_PROXY behavior. Do not bypass an outbound proxy
    # to get reuse; stay on the existing transport when it is required.
    if _requires_https_proxy():
        logger.info("iiko_manual_transport mode=proxy")
        yield manual_opener()
        return
    logger.info("iiko_manual_transport mode=direct_keepalive")
    session = _ManualHTTPSession(ORIGIN)
    try:
        yield session
    finally:
        session.close()


def credentials(*, interactive: bool = True) -> dict[str, str]:
    result = {}
    for field, env_name in CREDENTIALS:
        value = os.getenv(env_name, "").strip()
        if not value and interactive and sys.stdin.isatty():
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", getpass.GetPassWarning)
                    value = getpass.getpass(f"{field} (ввод скрыт): ").strip()
            except (getpass.GetPassWarning, EOFError):
                raise ProbeError("В этом терминале нельзя безопасно ввести реквизиты.") from None
        if not value:
            raise ProbeError(f"Не задано: {env_name}.")
        result[field] = value
    return result


def iiko_request(opener, idx: int, payload: dict[str, Any], token: str | None = None, *, timeout: int = 15):
    # OFF preserves the original exact transport and every existing caller.
    if os.getenv("WOKKER_IIKO_SHARED_ADMISSION_ENABLED") != "1":
        if os.getenv("WOKKER_IIKO_SHARED_ADMISSION_COMPANY_KEY_MODE","0") not in ("0",""):
            raise ProbeError("Общий допуск iiko обязателен для общего ключа.")
        return _iiko_request_legacy(opener, idx, payload, token, timeout=timeout)
    from utils import iiko_shared_admission as admission

    def classify(error):
        if isinstance(error, ProbeHTTPError):
            if error.status == 429:
                return "limited", error.retry_after_seconds
            if error.status in (401, 403):
                return "denied", None
            return "complete", None
        return "unknown", None

    try:
        return admission.sales_boundary(
            CHECKS[idx][0], payload, token,
            lambda: _iiko_request_legacy(opener, idx, payload, token, timeout=timeout),
            classify, report_token)
    except admission.AdmissionBlocked:
        raise ProbeError("Недоступен согласованный общий допуск iiko.") from None


def _iiko_request_legacy(opener, idx: int, payload: dict[str, Any], token: str | None = None, *, timeout: int = 15):
    path, stage = CHECKS[idx]
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        ORIGIN + path, json.dumps(payload).encode("utf-8"), headers, method="POST"
    )
    started_at = time.monotonic()
    trace = _RequestTrace() if getattr(opener, "iiko_measure_phases", False) is True else None
    context_token = _active_trace.set(trace) if trace is not None else None

    def failure(reason: str, message: str, *, status: int | None = None, retry_after=False, retry_after_seconds=None) -> ProbeError:
        # Never log exception strings, URLs from the response, headers, or payloads.
        logger.warning(
            "iiko_request_failed endpoint=%s reason=%s http_status=%s elapsed_ms=%d timeout_s=%s",
            path, reason, status, round((time.monotonic() - started_at) * 1000), timeout,
        )
        if trace is not None:
            logger.warning(
                "iiko_manual_phase endpoint=%s result=%s phase=%s http_status=%s phases_ms=%s",
                path, reason, trace.phase, trace.status, trace.summary(),
            )
        text = f"{stage}: {message}"
        error = ProbeError(text) if status is None else ProbeHTTPError(text, status=status, retry_after=retry_after,
                                                                      retry_after_seconds=retry_after_seconds)
        error.reason = reason
        return error

    account_scope=None
    try:
        if os.getenv('WOKKER_IIKO_ACCOUNT_HOLD_ENABLED')=='1':
            try:from utils import iiko_account_hold as account
            except ImportError:raise failure('coordination','недоступна проверка лимита iiko.') from None
            try:
                account_scope=account.configured()
                if account_scope is not None:account.check(account_scope)
            except account.AccountPaused as pause:
                raise failure('account_pause','действует общая пауза iiko.',status=429,retry_after=True,retry_after_seconds=pause.seconds) from None
            except account.CoordinationUnavailable:
                raise failure('coordination','недоступна проверка лимита iiko.') from None
        with opener.open(request, timeout=timeout) as response:
            if response.headers.get_content_type() != "application/json":
                raise failure("content_type", "ожидался JSON.")
            if trace is not None:
                trace.advance("read_body")
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise failure("response_too_large", "ответ превышает допустимый размер.")
            try:
                if trace is not None:
                    trace.advance("decode")
                payload_value = json.loads(body, parse_float=Decimal) if idx == 3 else json.loads(body)
            except ValueError:
                raise failure("invalid_json", "iiko вернул ответ, который не удалось прочитать как JSON.") from None
            if trace is not None:
                logger.info(
                    "iiko_manual_phase endpoint=%s result=ok phase=%s http_status=%s phases_ms=%s",
                    path, trace.phase, trace.status, trace.summary(),
                )
            return payload_value
    except urllib.error.HTTPError as error:
        status = error.code
        tip = {
            401: "проверьте реквизиты приложения и ключ",
            403: "проверьте права ключа и разрешённые IP",
            429: "превышен лимит запросов; повторите позже",
            503: "метод iiko временно недоступен",
        }.get(status, "проверьте доступность iiko и настройки доступа")
        hs=error.headers
        if hs is None:values=[]
        elif hasattr(hs,'get_all'):values=hs.get_all('Retry-After') or []
        elif isinstance(hs,dict):values=[v for k,v in hs.items() if isinstance(k,str) and k.lower()=='retry-after']
        else:values=[]
        retry_after=values[0] if len(values)==1 and isinstance(values[0],str) else None
        error.close()
        if status==429 and account_scope is not None:account.report(account_scope,_retry_after_seconds(retry_after))
        raise failure("http_error", f"HTTP {status}, {tip}.", status=status, retry_after=retry_after is not None,
                      retry_after_seconds=_retry_after_seconds(retry_after)) from None
    except (OSError, http.client.HTTPException) as error:
        cause = error.reason if isinstance(error, urllib.error.URLError) else error
        if isinstance(cause, TimeoutError):
            raise failure("timeout", f"iiko не ответил вовремя (лимит ожидания {timeout:g} сек.).") from None
        if isinstance(cause, socket.gaierror):
            raise failure("dns", "сервер Sales не смог найти адрес iiko.") from None
        if isinstance(cause, ssl.SSLError):
            raise failure("tls", "сервер Sales не смог установить защищённое соединение с iiko.") from None
        if isinstance(cause, http.client.HTTPException):
            raise failure("protocol", "соединение с iiko завершилось без полного HTTP-ответа.") from None
        raise failure("network", "ошибка сетевого соединения между Sales и iiko.") from None
    finally:
        if context_token is not None:
            _active_trace.reset(context_token)


def report_token(auth):
    token = auth.get("token") if isinstance(auth, dict) else None
    if not isinstance(token, str) or not token or len(token) > 16_384 or not token.isascii() or any(
        c.isspace() or ord(c) < 33 or ord(c) == 127 for c in token
    ):
        raise ProbeError("Авторизация: iiko не вернул корректный токен.")
    return token


def _manual_fields_scope(values: dict[str, str]) -> bytes:
    payload = json.dumps(values, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.digest(_cache_hmac_key, payload, "sha256")


def cached_manual_report_columns(values: dict[str, str]) -> list[dict] | None:
    # Single entry, process-local. Do not retain tokens or the original credentials.
    entry = _manual_fields_cache
    if entry is None:
        return None
    scope, expires_at, columns = entry
    if time.monotonic() >= expires_at or not hmac.compare_digest(scope, _manual_fields_scope(values)):
        return None
    logger.info("iiko_manual_fields_cache result=hit")
    return deepcopy(columns)


def _remember_manual_report_columns(values: dict[str, str], columns: list[dict]) -> None:
    global _manual_fields_cache
    _manual_fields_cache = (
        _manual_fields_scope(values), time.monotonic() + _MANUAL_FIELDS_TTL, deepcopy(columns),
    )


def probe(opener, values: dict[str, str], *, timeout: int = 15, cache_manual_fields: bool = False) -> tuple[int, int]:
    token = report_token(iiko_request(opener, 0, values, timeout=timeout))
    catalog = iiko_request(opener, 1, {"returnAdditionalInfo": False, "includeDisabled": False}, token, timeout=timeout)
    organizations = catalog.get("organizations") if isinstance(catalog, dict) else None
    if not isinstance(organizations, list) or not organizations:
        raise ProbeError("Рестораны: iiko не вернул действующих организаций для этого ключа.")
    columns = sales_report_columns(opener, token, timeout=timeout, cache_for=values if cache_manual_fields else None)
    return len(organizations), len(columns)


def report_columns(columns):
    if not isinstance(columns, list) or not columns or not all(
        isinstance(column, dict) and isinstance(column.get("name"), str) and column["name"]
        for column in columns
    ):
        raise ProbeError("Поля отчёта продаж: iiko не вернул ожидаемый список.")
    if len({c["name"] for c in columns}) != len(columns):
        raise ProbeError("Поля отчёта продаж: iiko вернул неоднозначные поля.")
    return columns



def sales_report_columns(opener, token, *, timeout=MANUAL_METADATA_TIMEOUT,
                         cache_for: dict[str, str] | None = None):
    """Retry only an explicit 503 for the read-only SALES field catalog."""
    deadline = time.monotonic() + timeout
    try:
        columns = iiko_request(opener, 2, {"reportType": "SALES"}, token, timeout=timeout)
    except ProbeHTTPError as error:
        # Never retry auth, report execution, connection failures or provider throttling.
        # If iiko supplies Retry-After, leave the timing to the next independent attempt.
        delay = 0.4
        if error.status != 503 or error.retry_after or deadline - time.monotonic() <= delay + 1:
            raise
        time.sleep(delay)
        remaining = deadline - time.monotonic()
        if remaining <= 1:
            raise
        logger.info("iiko_sales_columns event=retry_after_503")
        columns = iiko_request(opener, 2, {"reportType": "SALES"}, token, timeout=remaining)
    validated = report_columns(columns)
    if cache_for:
        _remember_manual_report_columns(cache_for, validated)
    return validated


def check_access(values: dict[str, str], *, timeout: int = 15) -> tuple[int, int]:
    with manual_session() as opener:
        return probe(opener, values, timeout=timeout, cache_manual_fields=True)


def check_saved_olap(values: dict[str, str]) -> tuple[int, list[str]]:
    """Read template names only, without retrieving report rows."""
    with manual_session() as opener:
        token = report_token(iiko_request(opener, 0, values, timeout=MANUAL_METADATA_TIMEOUT))
        presets = iiko_request(opener, 5, {}, token, timeout=MANUAL_METADATA_TIMEOUT)
    if not isinstance(presets, list):
        raise ProbeError("Сохранённые OLAP-отчёты: iiko не вернул ожидаемый список.")
    names = []
    ids = set()
    for preset in presets:
        if not isinstance(preset, dict):
            raise ProbeError("Сохранённые OLAP-отчёты: iiko вернул некорректную запись.")
        name, identifier = preset.get("name"), preset.get("presetId")
        if not isinstance(name, str) or not name.strip() or not name.isprintable() or (
            not isinstance(identifier, str) or not identifier.strip() or not identifier.isprintable()
            or identifier != identifier.strip() or identifier in ids
        ):
            raise ProbeError("Сохранённые OLAP-отчёты: iiko вернул некорректную запись.")
        ids.add(identifier)
        names.append(name.strip())
    names.sort(key=str.casefold)
    return len(names), [name[:200] for name in names[:50]]


def main() -> int:
    try:
        values = credentials()
        organizations, columns = check_access(values)
    except (ProbeError, KeyboardInterrupt) as error:
        print(str(error) or "Проверка отменена.", file=sys.stderr)
        return 1
    print(f"Доступ есть: организаций {organizations}, полей отчёта продаж {columns}.")
    print("Суммы, заказы и данные гостей не запрашивались. Следующий шаг: сверить отчёт одной точки.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
