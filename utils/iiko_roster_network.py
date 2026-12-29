"""Read one explicitly mapped restaurant through the optional iiko roster network reader."""
import asyncio
import base64
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
import json
import os
from time import monotonic
import zlib

from aiohttp import ClientError, ClientSession, ClientTimeout

from utils.iiko_roster_arrivals import _uuid
from utils.iiko_roster_pilot import (
    RosterLimited, PilotSnapshot, _ATTENDANCE_PATH, _MOSCOW, _SECRET, _TOKEN, _TOKEN_PATH,
    _attendance_row, _aware, _json_post, _unique_pairs,
)

_MAP = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"
_MAP_B64 = _MAP + "_B64"
_MAP_GZIP_B64 = _MAP + "_GZIP_B64"
_MAX_MAP_BYTES = 512 * 1024
_MAX_MAP_GZIP_BYTES = _MAX_MAP_BYTES + 1024  # Headroom for gzip overhead on incompressible data.
_ENABLED = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED"
_PREFIX = "WOKKER_IIKO_ROSTER_ATTENDANCE_"
_PAGE = 50
_MAX_PAGES = 8
_MAX_EMPLOYEES = 100
_MAX_RESTAURANTS = 50
_MAX_TYPES = 8
_MAX_WINDOW = 90
_ACCESS_TTL = 45 * 60  # Official token duration is one hour.
_access_cache = None


@dataclass(frozen=True)
class NetworkPoint:
    restaurant_key: str
    organization_id: str
    attendance_types: tuple[str, ...]
    employees: tuple[tuple[int, str], ...] = field(repr=False)
    date: date
    app_id: str = field(repr=False)
    client_secret: str = field(repr=False)
    api_key: str = field(repr=False)
    valid_through: date | None = None


@dataclass(frozen=True)
class _ExpectedRow:
    organization_id: str
    employee_id: str
    attendance_type_id: str
    date: date


def _identifier(value):
    parsed = _uuid(value)
    if parsed is None:
        raise ValueError("Invalid mapping UUID")
    return str(parsed)


def _local_date(raw):
    value = date.fromisoformat(raw)
    if value.isoformat() != raw:
        raise ValueError("Invalid mapping date")
    return value


def _key(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 200 or value != value.strip()
            or any(ord(char) < 32 or ord(char) == 127 or 0xd800 <= ord(char) <= 0xdfff for char in value)):
        raise ValueError("Invalid restaurant key")
    return value


def _decode_b64(value, max_bytes):
    bound = 4 * ((max_bytes + 2) // 3)
    if not isinstance(value, str) or not 1 <= len(value) <= bound:
        return None
    decoded = base64.b64decode(value, validate=True)
    if not 1 <= len(decoded) <= max_bytes or base64.b64encode(decoded).decode("ascii") != value:
        return None
    return decoded


def _map_source(env):
    formats = ((_MAP, "raw"), (_MAP_B64, "b64"), (_MAP_GZIP_B64, "gzip_b64"))
    configured, blanks = [], []
    for key, label in formats:
        if key not in env:
            continue
        value = env[key]
        if isinstance(value, str) and not value.strip():
            blanks.append("map_blank_" + label)
        else:
            configured.append((key, label))
    if len(configured) > 1:
        return None, blanks, "map_conflict_" + "_".join(label for _, label in configured)
    if not configured:
        return None, blanks, "map_missing"
    source, label = configured[0]
    if not isinstance(env[source], str):
        return None, blanks, "map_value_type_invalid_" + label
    return source, blanks, None


def _encoded_map_bytes(value, source):
    if source == _MAP_B64:
        decoded = _decode_b64(value, _MAX_MAP_BYTES)
    else:
        compressed = _decode_b64(value, _MAX_MAP_GZIP_BYTES)
        if compressed is None:
            return None
        gzip_stream = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
        decoded = gzip_stream.decompress(compressed, _MAX_MAP_BYTES + 1)
        if (len(decoded) > _MAX_MAP_BYTES or not gzip_stream.eof
                or gzip_stream.unused_data or gzip_stream.unconsumed_tail):
            return None
    return decoded or None


def _map_text(env, source):
    value = env[source]
    if source == _MAP:
        if not isinstance(value, str) or not 1 <= len(value) <= _MAX_MAP_BYTES:
            return None
        return value
    decoded = _encoded_map_bytes(value, source)
    return decoded.decode("utf-8", errors="strict") if decoded else None


def load_network_point(restaurant_key, now, environ: Mapping[str, str] | None = None, *, diagnostic=None, attendance_date=None, _report_window=None):
    """No connection, no name matching; one explicit point of an approved map.

    The private metadata callback is only for the explicit cache report: no
    point can be returned with this invocation, even if credentials are valid.
    """
    def reject(code):
        if diagnostic is not None:
            diagnostic(code)
        return None

    env = os.environ if environ is None else environ
    if env.get(_ENABLED) != "1":
        return reject("network_disabled")
    if not _aware(now):
        return reject("clock_invalid")
    source, shadows, error = _map_source(env)
    if diagnostic is not None:
        for reason in shadows:
            diagnostic(reason)
    duplicate = error == "map_conflict_b64_gzip_b64"
    if error is not None and not duplicate:
        return reject(error)
    reason = error if duplicate else "map_encoding_invalid"
    try:
        if duplicate:
            # Compression may differ, but the schema input must be the same bytes.
            left = _encoded_map_bytes(env[_MAP_B64], _MAP_B64)
            right = _encoded_map_bytes(env[_MAP_GZIP_B64], _MAP_GZIP_B64)
            if left is None or left != right:
                return reject(reason)
            raw = left.decode("utf-8", errors="strict")
        else:
            raw = _map_text(env, source)
            if raw is None:
                return reject(reason)
        reason = "map_schema_invalid"
        metadata_only = _report_window is not None
        if metadata_only and restaurant_key is not None:
            return reject(reason)
        selected = None if metadata_only else _key(restaurant_key)
        scope = json.loads(raw, object_pairs_hook=_unique_pairs)
        if (type(scope) is not dict or set(scope) != {"version", "source", "valid_from", "valid_until", "restaurants"}
                or type(scope["version"]) is not int or scope["version"] != 1
                or scope["source"] != "iiko_cloud_attendance"):
            return reject(reason)
        first, last = _local_date(scope["valid_from"]), _local_date(scope["valid_until"])
        today = now.astimezone(_MOSCOW).date()
        day = today if attendance_date is None else attendance_date
        if (metadata_only and not 0 <= (last-first).days < _MAX_WINDOW
                or not metadata_only and (type(day) is not date or not 0 <= (today-day).days <= 7
                or not first <= day <= today <= last or (last - first).days >= _MAX_WINDOW)):
            return reject("map_window_invalid")
        restaurants = scope["restaurants"]
        if type(restaurants) is not list or not 1 <= len(restaurants) <= _MAX_RESTAURANTS:
            return reject(reason)
        sites, organizations, assigned, linked = set(), set(), set(), set()
        found = None
        for entry in restaurants:
            if type(entry) is not dict or set(entry) != {
                "restaurant_key", "organization_id", "attendance_type_ids", "employees"
            }:
                return reject(reason)
            site, organization = _key(entry["restaurant_key"]), _identifier(entry["organization_id"])
            if site in sites or organization in organizations:
                return reject(reason)
            sites.add(site)
            organizations.add(organization)
            types, employees = entry["attendance_type_ids"], entry["employees"]
            if (type(types) is not list or not 1 <= len(types) <= _MAX_TYPES
                    or type(employees) is not list or not 1 <= len(employees) <= _MAX_EMPLOYEES):
                return reject(reason)
            work_types = tuple(_identifier(item) for item in types)
            if len(set(work_types)) != len(work_types):
                return reject(reason)
            local_employees = []
            for worker in employees:
                if type(worker) is not dict or set(worker) != {"wokker_user_id", "iiko_employee_id"}:
                    return reject(reason)
                user_id, remote = worker["wokker_user_id"], _identifier(worker["iiko_employee_id"])
                # WOKKER IDs flow into PostgreSQL bigint, eligibility and snapshot scopes.
                if (type(user_id) is not int or not 1 <= user_id <= 2**63-1
                        or user_id in assigned or remote in linked):
                    return reject(reason)
                assigned.add(user_id)
                linked.add(remote)
                local_employees.append((user_id, remote))
            if site == selected:
                found = (site, organization, work_types, tuple(sorted(local_employees)), day)
        if metadata_only:
            # Only dates of a structurally valid map; no point, secrets, or
            # claim that the source is available. The map can already be expired.
            _report_window(first,last)
            return None
        secrets = tuple(env.get(_PREFIX + field_name) for field_name in ("APP_ID", "CLIENT_SECRET", "API_KEY"))
        if found is None:
            return reject("point_unmapped")
        if not all(isinstance(value, str) and _SECRET.fullmatch(value) for value in secrets):
            return reject("credentials_invalid")
        if duplicate and diagnostic is not None:
            diagnostic("map_duplicate_identical")
        return NetworkPoint(*found, *secrets, valid_through=last)
    except (TypeError, ValueError, RecursionError, OverflowError, zlib.error):
        return reject(reason)


def map_window_metadata(now, environ: Mapping[str, str] | None = None):
    """Report only validated inclusive dates, never provider or credential state.

    Does not relax the normal reader's current-day validity, enable a disabled
    network, construct a NetworkPoint or invoke an upstream call.
    """
    dates = []
    load_network_point(None, now, environ, _report_window=lambda first,last: dates.append((first,last)))
    if len(dates) != 1:
        return None
    first,last = dates[0]
    today = now.astimezone(_MOSCOW).date()
    state = "not_yet_valid" if today < first else "expired" if today > last else "current"
    return {"valid_from":first.isoformat(),"valid_until":last.isoformat(),"state":state}


@dataclass(frozen=True, repr=False)
class _Access:
    credentials: tuple[str, str, str]
    token: str
    expires: float


async def _access(session, point, *, reuse):
    """One server-memory token; the existing outer request gate serializes reads."""
    global _access_cache
    credentials = (point.app_id, point.client_secret, point.api_key)
    started = monotonic()
    cached = _access_cache
    if reuse and cached is not None and cached.credentials == credentials and started < cached.expires:
        if os.getenv("WOKKER_IIKO_SHARED_ADMISSION_ENABLED") != "1":
            return cached
        from utils import iiko_shared_admission as admission
        if admission.roster_token_known(cached.token):
            return cached
        # Guarded token registry has a shorter bounded lifetime; refresh on
        # the ordinary authorized read, not an independent extra loop.
    if reuse:
        _access_cache = None
    auth = await _json_post(session, _TOKEN_PATH, {"appId":credentials[0],
                            "clientSecret":credentials[1],"apiKey":credentials[2]})
    token = auth.get("token")
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise ValueError("Invalid iiko token")
    fresh = _Access(credentials, token, started + _ACCESS_TTL)
    if reuse:
        _access_cache = fresh
    return fresh


async def _read(session, point, clock, read_day, *, reuse=False):
    global _access_cache
    access = await _access(session, point, reuse=reuse)
    start = datetime.combine(point.date, time.min, tzinfo=_MOSCOW)
    end = datetime.combine(point.date, time(23, 59, 59), tzinfo=_MOSCOW)
    allow = {employee for _, employee in point.employees}
    rows, seen, expected = [], set(), None
    for _ in range(_MAX_PAGES):
        body = {"organizationId":point.organization_id,"employeeIds":sorted(allow),
                "attendanceTypeIds":list(point.attendance_types),"startAt":start.isoformat(),
                "endAt":end.isoformat(),"offset":len(rows),"limit":_PAGE}
        try:
            reply = await _json_post(session, _ATTENDANCE_PATH, body, access.token)
        except (ClientError, TimeoutError, ValueError, RecursionError, asyncio.CancelledError):
            # The transport hides status; refresh only on a later permitted read.
            if reuse and _access_cache is access:
                _access_cache = None
            raise
        observed = clock()
        if not _aware(observed) or observed.astimezone(_MOSCOW).date() != read_day:
            raise ValueError("Invalid observation day")
        count, offset, items = reply.get("totalCount"), reply.get("offset"), reply.get("items")
        if (type(count) is not int or not len(rows) <= count <= _PAGE * _MAX_PAGES
                or type(offset) is not int or offset != len(rows)
                or expected is not None and count != expected
                or type(items) is not list or len(items) > _PAGE
                or len(rows) + len(items) > count or len(rows) < count and not items):
            raise ValueError("Incomplete iiko pagination")
        expected = count
        for item in items:
            if type(item) is not dict:
                raise ValueError("Invalid iiko row")
            worker, kind = _identifier(item.get("employeeId")), _identifier(item.get("attendanceTypeId"))
            if worker not in allow or kind not in point.attendance_types:
                raise ValueError("Row outside configured scope")
            row = _attendance_row(item, _ExpectedRow(point.organization_id, worker, kind, point.date), observed)
            if row["id"] in seen:
                raise ValueError("Duplicate iiko row")
            seen.add(row["id"])
            rows.append(row)
        if len(rows) == count:
            return PilotSnapshot(point.date, point.restaurant_key, observed, tuple(rows), observation_date=read_day)
    raise ValueError("Incomplete iiko pagination")


async def read_network_attendance(
    *, restaurant_key, authorized_user_ids, environ=None, attendance_date=None, expected_point=None, propagate_limits=False,
    clock=lambda: datetime.now(timezone.utc), _session_factory=ClientSession,
):
    """Read only for the already authorized/active configured subset of this point."""
    started = clock()
    point = load_network_point(restaurant_key, started, environ, attendance_date=attendance_date)
    if (point is None or (expected_point is not None and point != expected_point)
            or not isinstance(authorized_user_ids, (list, tuple))
            or not 1 <= len(authorized_user_ids) <= _MAX_EMPLOYEES
            or any(type(uid) is not int for uid in authorized_user_ids)):
        return None
    requested = set(authorized_user_ids)
    subset = tuple(item for item in point.employees if item[0] in requested)
    if len(subset) != len(requested) or len(requested) != len(authorized_user_ids):
        return None
    bounded = replace(point, employees=subset)
    try:
        async with _session_factory(timeout=ClientTimeout(total=5, connect=3, sock_read=3),
                                    trust_env=False, auto_decompress=False) as session:
            return await asyncio.wait_for(_read(session, bounded, clock, started.astimezone(_MOSCOW).date(),
                                                reuse=_session_factory is ClientSession and environ is None), timeout=12)
    except RosterLimited:
        if propagate_limits:
            raise
        return None
    except (ClientError, TimeoutError, ValueError, RecursionError):
        return None
