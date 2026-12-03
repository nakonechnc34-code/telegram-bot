"""Read-only iikoCloud access probe. It does not import data or run sales reports."""

from __future__ import annotations

import getpass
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
from typing import Any
from decimal import Decimal
import warnings

ORIGIN = "https://api-ru.iiko.services"
MAX_RESPONSE = 1_048_576
MANUAL_METADATA_TIMEOUT = 15
logger = logging.getLogger(__name__)
CHECKS = (
    ("/api/v2/access_token", "Авторизация"),
    ("/api/1/organizations", "Рестораны"),
    ("/api/reporting/v1/olap/columns/get", "Поля отчёта продаж"),
    ("/api/reporting/v1/olap/get", "Отчёт продаж"),
    ("/api/inventory/v2/organizations/tree", "Структура сети iiko"),
)
CREDENTIALS = (
    ("appId", "IIKO_CLOUD_APP_ID"),
    ("clientSecret", "IIKO_CLOUD_CLIENT_SECRET"),
    ("apiKey", "IIKO_CLOUD_API_KEY"),
)


class ProbeError(Exception):
    """A message safe to display without disclosing API responses."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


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
    path, stage = CHECKS[idx]
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        ORIGIN + path, json.dumps(payload).encode("utf-8"), headers, method="POST"
    )
    started_at = time.monotonic()

    def failure(reason: str, message: str, *, status: int | None = None) -> ProbeError:
        # Never log exception strings, URLs from the response, headers, or payloads.
        logger.warning(
            "iiko_request_failed endpoint=%s reason=%s http_status=%s elapsed_ms=%d timeout_s=%s",
            path, reason, status, round((time.monotonic() - started_at) * 1000), timeout,
        )
        return ProbeError(f"{stage}: {message}")

    try:
        with opener.open(request, timeout=timeout) as response:
            if response.headers.get_content_type() != "application/json":
                raise failure("content_type", "ожидался JSON.")
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise failure("response_too_large", "ответ превышает допустимый размер.")
            try:
                return json.loads(body, parse_float=Decimal) if idx == 3 else json.loads(body)
            except ValueError:
                raise failure("invalid_json", "iiko вернул ответ, который не удалось прочитать как JSON.") from None
    except urllib.error.HTTPError as error:
        status = error.code
        tip = {
            401: "проверьте реквизиты приложения и ключ",
            403: "проверьте права ключа и разрешённые IP",
            429: "превышен лимит запросов; повторите позже",
            503: "метод iiko временно недоступен",
        }.get(status, "проверьте доступность iiko и настройки доступа")
        error.close()
        raise failure("http_error", f"HTTP {status}, {tip}.", status=status) from None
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


def report_token(auth):
    token = auth.get("token") if isinstance(auth, dict) else None
    if not isinstance(token, str) or not token or len(token) > 16_384 or not token.isascii() or any(
        c.isspace() or ord(c) < 33 or ord(c) == 127 for c in token
    ):
        raise ProbeError("Авторизация: iiko не вернул корректный токен.")
    return token


def probe(opener, values: dict[str, str], *, timeout: int = 15) -> tuple[int, int]:
    token = report_token(iiko_request(opener, 0, values, timeout=timeout))
    catalog = iiko_request(opener, 1, {"returnAdditionalInfo": False, "includeDisabled": False}, token, timeout=timeout)
    organizations = catalog.get("organizations") if isinstance(catalog, dict) else None
    if not isinstance(organizations, list) or not organizations:
        raise ProbeError("Рестораны: iiko не вернул действующих организаций для этого ключа.")
    columns = iiko_request(opener, 2, {"reportType": "SALES"}, token, timeout=timeout)
    return len(organizations), len(report_columns(columns))


def report_columns(columns):
    if not isinstance(columns, list) or not columns or not all(
        isinstance(column, dict) and isinstance(column.get("name"), str) and column["name"]
        for column in columns
    ):
        raise ProbeError("Поля отчёта продаж: iiko не вернул ожидаемый список.")
    if len({c["name"] for c in columns}) != len(columns):
        raise ProbeError("Поля отчёта продаж: iiko вернул неоднозначные поля.")
    return columns


def check_access(values: dict[str, str], *, timeout: int = 15) -> tuple[int, int]:
    opener = urllib.request.build_opener(
        NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context())
    )
    return probe(opener, values, timeout=timeout)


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
