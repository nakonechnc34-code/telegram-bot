"""Read-only iikoCloud access probe. It does not import data or run sales reports."""

from __future__ import annotations

import getpass
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from typing import Any
from decimal import Decimal
import warnings

ORIGIN = "https://api-ru.iiko.services"
MAX_RESPONSE = 1_048_576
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
    try:
        with opener.open(request, timeout=timeout) as response:
            if response.headers.get_content_type() != "application/json":
                raise ProbeError(f"{stage}: ожидался JSON.")
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise ProbeError(f"{stage}: ответ превышает допустимый размер.")
            return json.loads(body, parse_float=Decimal) if idx == 3 else json.loads(body)
    except urllib.error.HTTPError as error:
        tip = {
            401: "проверьте реквизиты приложения и ключ",
            403: "проверьте права ключа и разрешённые IP",
            429: "превышен лимит запросов; повторите позже",
        }.get(error.code, "проверьте доступность iiko и настройки доступа")
        error.close()
        raise ProbeError(f"{stage}: HTTP {error.code}, {tip}.") from None
    except (OSError, ValueError):
        raise ProbeError(f"{stage}: нет связи с iiko или неверный формат ответа.") from None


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
