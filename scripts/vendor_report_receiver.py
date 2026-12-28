"""Write-only Vendor report HTTPS transport; independent of provider capture.

No auto startup, browser, Telegram dispatch, cookie jar, redirect handling or
network retry. Credentials are injected via a private service directory.
"""
from datetime import datetime
import http.client
import json
import os
import re
import ssl
import stat
from uuid import UUID

from scripts import vendor_report_preflight as prep
from utils import yandex_collector_contract as c

FLAG = "WOKKER_VENDOR_REPORT_RECEIVER"
HOST = "wokkeruser.ru"
PATHS = {
    "vendor_digest": "/api/internal/yandex-collect/vendor_digest",
    "vendor_ratings": "/api/internal/yandex-collect/vendor_ratings",
}
MAX_REQUEST = 500_000
MAX_RESPONSE = 4096
MAX_CREDENTIAL = 128
TIMEOUT = 10
AUTH_PATTERN = re.compile(r"WokkerCollector ([0-9a-f-]{36})\.([A-Za-z0-9_-]{43})")


class Unavailable(RuntimeError):
    """Fixed failure codes only; never expose tokens or response bodies."""


def _credential(directory, scope):
    if scope not in PATHS:
        raise Unavailable("invalid_scope")
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise Unavailable("credential_directory_not_private")
        token_fd = os.open(scope + ".authorization", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                           dir_fd=fd)
        try:
            token_info = os.fstat(token_fd)
            if (not stat.S_ISREG(token_info.st_mode) or token_info.st_uid != os.geteuid()
                    or stat.S_IMODE(token_info.st_mode) not in (0o400, 0o600)
                    or token_info.st_nlink != 1 or not 1 <= token_info.st_size <= MAX_CREDENTIAL):
                raise Unavailable("credential_file_not_private")
            raw = os.read(token_fd, MAX_CREDENTIAL + 1)
            if len(raw) != token_info.st_size or len(raw) > MAX_CREDENTIAL or os.read(token_fd, 1):
                raise Unavailable("credential_invalid")
        finally:
            os.close(token_fd)
    finally:
        os.close(fd)
    # A single conventional trailing newline is allowed; no permissive strip.
    value = raw.removesuffix(b"\n").decode("ascii")
    match = AUTH_PATTERN.fullmatch(value)
    if not match or str(UUID(match[1])) != match[1]:
        raise Unavailable("credential_invalid")
    return value


def _guard(guard, env):
    if env.get(FLAG) != "1" or guard() is not True:
        raise Unavailable("authorization_required")


def _stamp(value):
    if type(value) is not str or len(value) > 48 or datetime.fromisoformat(value).tzinfo is None:
        raise ValueError("timestamp")


def _rating(value):
    if type(value) is not str or not re.fullmatch(r"(?:[1-4][.,][0-9]|5[.,]0|[1-5])",value):
        raise ValueError("rating")


def _body(scope, payload):
    """Reject wrong report wire shape before any secret or network access.

    Full upstream evidence validation belongs to vendor_report_preflight;
    the actual server still validates all data, dates, ACL and coverage.
    """
    c.exact(payload, "coverage", "snapshot")
    coverage, snapshot = payload["coverage"], payload["snapshot"]
    if type(coverage) is not list or len(coverage) != len(prep.NETWORK):
        raise ValueError("coverage")
    mapping = {}
    for point in coverage:
        c.exact(point, "restaurant_key", "source_key", "complete", "expected_count")
        key, address = point["restaurant_key"], point["source_key"]
        if (key in mapping or key not in prep.NETWORK or point["complete"] is not True
                or type(address) is not str or address != address.strip() or len(address) < 5
                or any(x in address for x in ("@", "http:", "https:", "<", ">"))):
            raise ValueError("coverage")
        mapping[key] = address
    if c.manifest_keys(mapping) != prep.NETWORK:
        raise ValueError("coverage")
    _stamp(snapshot.get("observed_at"))
    count = snapshot.get("expected_count")
    if type(count) is not int or not 0 <= count <= c.MAX_ROWS:
        raise ValueError("count")
    if scope == "vendor_digest":
        c.exact(snapshot, "service", "service_scope_version", "visible_service_filter",
                "visible_service_options", "service_filter_confirmed", "complete",
                "all_ratings", "expected_count", "observed_at", "from_date",
                "through_date", "coverage")
        if (snapshot["service"] != "vendor_all" or type(snapshot["service_scope_version"]) is not int
                or snapshot["service_scope_version"] != 2 or snapshot["visible_service_filter"] != "Все сервисы"
                or snapshot["visible_service_options"] != ["Еда", "Деливери"]
                or any(snapshot[k] is not True for k in ("service_filter_confirmed","complete","all_ratings"))):
            raise ValueError("service")
        for day in snapshot["coverage"]:
            c.exact(day, "restaurant_key", "source_date", "complete", "count_observed",
                    "expected_count", "ratings")
            c.exact(day["ratings"], "1", "2", "3", "4", "5")
            if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}",day["source_date"])
                    or day["complete"] is not True or day["count_observed"] is not True
                    or any(type(n) is not int or n < 0 for n in day["ratings"].values())
                    or sum(day["ratings"].values()) != day["expected_count"]):
                raise ValueError("day")
        if (not all(type(snapshot[d]) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}",snapshot[d])
                    for d in ("from_date","through_date"))
                or c.validate_count_coverage(coverage, mapping, snapshot["coverage"]) != count):
            raise ValueError("count")
    elif scope == "vendor_ratings":
        c.exact(snapshot, "source", "complete", "expected_count", "observed_at", "rows")
        if snapshot["source"] != "vendor" or snapshot["complete"] is not True or count != len(mapping):
            raise ValueError("scope")
        for point in snapshot["rows"]:
            fields = ("restaurant_key", "source_key", "rating")
            if point["restaurant_key"] in prep.TERRITORY:
                fields += ("current_user_rating", "next_user_rating", "number_of_five_star_reviews", "needed_confirmed")
            c.exact(point, *fields)
            if point["source_key"] != mapping[point["restaurant_key"]]:
                raise ValueError("mapping")
            _rating(point["rating"])
            if point["restaurant_key"] in prep.TERRITORY:
                _rating(point["current_user_rating"]); _rating(point["next_user_rating"])
                if (type(point["number_of_five_star_reviews"]) is not int or not 1 <= point["number_of_five_star_reviews"] <= c.MAX_ROWS*500
                        or point["needed_confirmed"] is not True):
                    raise ValueError("forecast")
        if (len(snapshot["rows"]) != len(mapping) or any(p["expected_count"] != 1 for p in coverage)
                or c.validate_coverage(coverage, mapping, snapshot["rows"]) != count):
            raise ValueError("count")
    else:
        raise ValueError("scope")
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")
    if not 1 <= len(body) <= MAX_REQUEST:
        raise ValueError("request_size")
    return body, count


def _connection():
    # Direct connection to one compiled-in HTTPS origin. System CA trust,
    # hostname verification and TLS 1.2+; no configurable URLs/proxy/trust bypass.
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.keylog_filename = None
    if context.verify_mode != ssl.CERT_REQUIRED or context.check_hostname is not True:
        raise Unavailable("tls_configuration_invalid")
    return http.client.HTTPSConnection(HOST, port=443, timeout=TIMEOUT, context=context)


def _response(response, count):
    if type(response.status) is not int or response.status != 200:
        # Never read an error body, follow a redirect or expose remote content.
        raise Unavailable("receiver_unconfirmed")
    headers = response.getheaders()
    def values(name):
        return [v for k, v in headers if k.lower() == name]
    types = values("content-type")
    lengths = values("content-length")
    encodings = values("content-encoding")
    transfers = values("transfer-encoding")
    if (len(types) != 1 or not re.fullmatch(r"application/json(?:;\s*charset=utf-8)?",types[0],re.I)
            or len(lengths) > 1 or (lengths and
            (not re.fullmatch(r"[0-9]{1,6}",lengths[0]) or int(lengths[0]) > MAX_RESPONSE))
            or encodings not in ([], ["identity"]) or transfers not in ([], ["chunked"])
            or (transfers and lengths)):
        raise Unavailable("receiver_unconfirmed")
    raw = response.read(MAX_RESPONSE + 1)
    if not 1 <= len(raw) <= MAX_RESPONSE or (lengths and int(lengths[0]) != len(raw)):
        raise Unavailable("receiver_unconfirmed")
    ack = json.loads(raw.decode("utf-8"), object_pairs_hook=prep.unique_pairs,
                     parse_constant=lambda _v: (_ for _ in ()).throw(ValueError()))
    c.exact(ack, "accepted", "count", "replayed")
    if (ack["accepted"] is not True or type(ack["count"]) is not int
            or ack["count"] != count or type(ack["replayed"]) is not bool):
        raise Unavailable("receiver_unconfirmed")
    return ack, 200


class Receiver:
    """Callable port for vendor_report_cycle; explicitly provisioned only."""
    def __init__(self, credential_directory, *, env=None):
        self.credential_directory = credential_directory
        self.env = os.environ if env is None else env

    def __call__(self, scope, payload, guard):
        conn = None
        try:
            if scope not in PATHS:
                raise Unavailable("invalid_scope")
            _guard(guard, self.env)
            body, count = _body(scope, payload)
            auth = _credential(self.credential_directory, scope)
            _guard(guard, self.env)
            conn = _connection()
            conn.connect()
            _guard(guard, self.env)
            # Exactly one POST. http.client does not follow redirects or retry.
            conn.request("POST", PATHS[scope], body=body, headers={
                "Authorization": auth, "Content-Type": "application/json",
                "Accept": "application/json", "Content-Length": str(len(body)),
                "Connection": "close",
            })
            result = _response(conn.getresponse(), count)
            _guard(guard, self.env)
            return result
        except Exception:
            # No exception content/URLs/secret/body from OS, JSON or remote peer.
            raise Unavailable("receiver_unconfirmed") from None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
