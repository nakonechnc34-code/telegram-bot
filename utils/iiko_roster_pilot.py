"""Optional one-restaurant/one-employee iiko attendance pilot. No caller or schedule.

This module never reads Sales credentials. A caller must first verify the live
WOKKER session, employee and restaurant scope, then pass the trusted IDs. A
failed, stale or mismatched read is not an authoritative empty snapshot.
"""
import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
import json
import os
import re
from zoneinfo import ZoneInfo

from aiohttp import ClientError, ClientSession, ClientTimeout

from utils.iiko_roster_arrivals import _time, _uuid

_BASE = "https://api-ru.iiko.services"
_TOKEN_PATH = "/api/v2/access_token"
_ATTENDANCE_PATH = "/api/employees/v1/attendance/list"
_MOSCOW = ZoneInfo("Europe/Moscow")
_MAX_BYTES = 192 * 1024
_PAGE_SIZE = 25
_MAX_PAGES = 4
_MAX_AGE = timedelta(minutes=5)
_TOKEN = re.compile(r"[A-Za-z0-9._~-]{1,4096}")
_SECRET = re.compile(r"[!-~]{1,512}")
_PILOT_FIELDS = {"source", "restaurant_key", "organization_id", "employee_id",
                 "attendance_type_id", "wokker_user_id", "date"}


@dataclass(frozen=True)
class _Pilot:
    restaurant_key: str
    organization_id: str
    employee_id: str
    attendance_type_id: str
    date: date
    app_id: str = field(repr=False)
    client_secret: str = field(repr=False)
    api_key: str = field(repr=False)


@dataclass(frozen=True)
class PilotSnapshot:
    date: date
    restaurant_key: str
    fetched_at: datetime
    rows: tuple[dict, ...] = field(repr=False)
    observation_date: date | None = None

    def state(self, now):
        """For the verified employee only; never use EMPTY for a missing snapshot."""
        if (not _aware(now) or now.astimezone(_MOSCOW).date() != (self.observation_date or self.date)
                or not timedelta(0) <= now - self.fetched_at < _MAX_AGE):
            return "unavailable"
        return "ready" if self.rows else "empty"


def _aware(value):
    return isinstance(value, datetime) and value.utcoffset() is not None


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value
    return result


def _pilot(env, restaurant_key, employee_user_id, now):
    if (env.get("WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED") != "1" or not _aware(now)
            or not isinstance(restaurant_key, str) or not 1 <= len(restaurant_key) <= 200
            or any(ord(char) < 32 or ord(char) == 127 or 0xd800 <= ord(char) <= 0xdfff for char in restaurant_key)
            or type(employee_user_id) is not int or employee_user_id < 1):
        return None
    raw = env.get("WOKKER_IIKO_ROSTER_ATTENDANCE_PILOT", "")
    if not isinstance(raw, str) or not 1 <= len(raw) <= 4096:
        return None
    try:
        scope = json.loads(raw, object_pairs_hook=_unique_pairs)
        if not isinstance(scope, dict) or set(scope) != _PILOT_FIELDS:
            return None
        day = date.fromisoformat(scope["date"])
    except (TypeError, ValueError, RecursionError):
        return None
    if (scope["source"] != "iiko_cloud_attendance" or scope["restaurant_key"] != restaurant_key
            or type(scope["wokker_user_id"]) is not int or scope["wokker_user_id"] != employee_user_id
            or scope["date"] != day.isoformat() or day != now.astimezone(_MOSCOW).date()):
        return None
    ids = tuple(_uuid(scope[name]) for name in ("organization_id", "employee_id", "attendance_type_id"))
    if None in ids:
        return None
    secrets = tuple(env.get("WOKKER_IIKO_ROSTER_ATTENDANCE_" + field_name)
                    for field_name in ("APP_ID", "CLIENT_SECRET", "API_KEY"))
    if not all(isinstance(value, str) and _SECRET.fullmatch(value) for value in secrets):
        return None
    return _Pilot(restaurant_key, *(str(identifier) for identifier in ids), day, *secrets)


class RosterLimited(ValueError):
    def __init__(self,value,now=None):
        from email.utils import parsedate_to_datetime
        from datetime import datetime,timezone
        from math import ceil
        super().__init__("iiko operation limited")
        self.retry_after=None
        if not isinstance(value,str):
            return
        value=value.strip()
        if value.isascii() and value.isdigit():
            v=value.lstrip("0") or "0"
            self.retry_after=86401 if len(v)>5 else int(v)
        elif len(value)<=100:
            try:
                until=parsedate_to_datetime(value)
                if until.utcoffset() is not None:
                    self.retry_after=max(0,ceil((until-(now or datetime.now(timezone.utc))).total_seconds()))
            except (TypeError,ValueError,OverflowError):
                pass


async def _json_post(session, path, body, token=None):
    if os.getenv("WOKKER_IIKO_SHARED_ADMISSION_ENABLED") != "1":
        if os.getenv("WOKKER_IIKO_SHARED_ADMISSION_COMPANY_KEY_MODE","0") not in ("0",""):
            raise ValueError("iiko shared admission required for company key")
        return await _json_post_legacy(session,path,body,token)
    from utils import iiko_shared_admission as admission

    def classify(error):
        if isinstance(error,RosterLimited):
            return "limited",error.retry_after
        # The existing transport deliberately hides non-429 status and
        # protocol failures. Do not claim quiescence from such an error.
        return "unknown",None

    def extract_token(auth):
        value=auth.get("token") if type(auth) is dict else None
        if not isinstance(value,str) or not _TOKEN.fullmatch(value):
            raise ValueError("Invalid iiko token")
        return value

    try:
        return await admission.roster_boundary(path,body,token,
                    lambda: _json_post_legacy(session,path,body,token),classify,extract_token)
    except admission.AdmissionBlocked:
        raise ValueError("iiko shared admission unavailable") from None


async def _json_post_legacy(session, path, body, token=None):
    if path not in (_TOKEN_PATH, _ATTENDANCE_PATH):
        raise ValueError("Unapproved iiko operation")
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    scope=None
    if os.getenv('WOKKER_IIKO_ACCOUNT_HOLD_ENABLED')=='1':
        from utils import iiko_account_hold as account
        scope=account.configured()
        if scope is not None:
            try:await asyncio.to_thread(account.check,scope)
            except account.AccountPaused as exc:raise RosterLimited(str(exc.seconds)) from None
    async with session.post(_BASE + path, json=body, headers=headers, allow_redirects=False) as response:
        if response.status==429:
            values=response.headers.getall("Retry-After", [])
            limited=RosterLimited(values[0] if len(values)==1 else None)
            if scope is not None:await asyncio.to_thread(account.report,scope,limited.retry_after)
            raise limited
        if (response.status != 200 or response.content_type != "application/json"
                or response.headers.getall("Content-Encoding", []) not in ([], ["identity"])):
            raise ValueError("iiko response unavailable")
        raw = bytearray()
        async for part in response.content.iter_chunked(16 * 1024):
            if len(raw) + len(part) > _MAX_BYTES:
                raise ValueError("iiko response exceeds cap")
            raw.extend(part)
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
        if not isinstance(result, dict):
            raise ValueError("Invalid iiko response")
        return result


def _attendance_row(item, cfg, fetched_at):
    if not isinstance(item, dict):
        raise ValueError("Invalid attendance record")
    expected = {"organizationId": cfg.organization_id, "employeeId": cfg.employee_id,
                "attendanceTypeId": cfg.attendance_type_id}
    if _uuid(item.get("id")) is None or any(str(_uuid(item.get(k))) != value for k, value in expected.items()):
        raise ValueError("Attendance record outside pilot")
    start = _time(item.get("startAt"))
    end = _time(item.get("endAt"))
    closed = item.get("isClosed")
    if (start is None or start > fetched_at or start.astimezone(_MOSCOW).date() != cfg.date
            or type(closed) is not bool or "endAt" not in item or item.get("isDeleted") is True
            or closed and (end is None or end <= start or end > fetched_at)
            or not closed and item["endAt"] is not None):
        raise ValueError("Invalid attendance interval")
    # Keep only fields used by the projection; no name, note, or payroll data.
    return {"id": str(_uuid(item["id"])), **expected, "startAt": start.isoformat(),
            "endAt": end.isoformat() if end is not None else None, "isClosed": closed}


async def _read(session, cfg, clock):
    auth = await _json_post(session, _TOKEN_PATH, {"appId": cfg.app_id,
                            "clientSecret": cfg.client_secret, "apiKey": cfg.api_key})
    access = auth.get("token")
    if not isinstance(access, str) or not _TOKEN.fullmatch(access):
        raise ValueError("Invalid iiko token")
    start = datetime.combine(cfg.date, time.min, tzinfo=_MOSCOW)
    end = datetime.combine(cfg.date, time(23, 59, 59), tzinfo=_MOSCOW)
    rows, seen, expected = [], set(), None
    for _ in range(_MAX_PAGES):
        body = {"organizationId": cfg.organization_id, "employeeIds": [cfg.employee_id],
                "attendanceTypeIds": [cfg.attendance_type_id], "startAt": start.isoformat(),
                "endAt": end.isoformat(), "offset": len(rows), "limit": _PAGE_SIZE}
        # Omitting isClosed returns both open and closed records. Never request payment details.
        reply = await _json_post(session, _ATTENDANCE_PATH, body, access)
        observed = clock()
        if not _aware(observed) or observed.astimezone(_MOSCOW).date() != cfg.date:
            raise ValueError("Invalid observation day")
        count, offset, items = reply.get("totalCount"), reply.get("offset"), reply.get("items")
        if (type(count) is not int or not len(rows) <= count <= _PAGE_SIZE * _MAX_PAGES
                or type(offset) is not int or offset != len(rows)
                or expected is not None and count != expected
                or not isinstance(items, list) or len(items) > _PAGE_SIZE
                or len(rows) + len(items) > count or len(rows) < count and not items):
            raise ValueError("Incomplete iiko pagination")
        expected = count
        for item in items:
            row = _attendance_row(item, cfg, observed)
            if row["id"] in seen:
                raise ValueError("Duplicate attendance record")
            seen.add(row["id"])
            rows.append(row)
        if len(rows) == count:
            return PilotSnapshot(cfg.date, cfg.restaurant_key, observed, tuple(rows))
    raise ValueError("Incomplete iiko pagination")


async def read_pilot_attendance(
    *, restaurant_key: str, employee_user_id: int, environ: Mapping[str, str] | None = None,
    clock=lambda: datetime.now(timezone.utc), _session_factory=ClientSession,
) -> PilotSnapshot | None:
    """One explicit, bounded read. None = OFF/unavailable, never employee absence."""
    cfg = _pilot(os.environ if environ is None else environ, restaurant_key, employee_user_id, clock())
    if cfg is None:
        return None
    try:
        async with _session_factory(timeout=ClientTimeout(total=5, connect=3, sock_read=3),
                                    trust_env=False, auto_decompress=False) as session:
            return await asyncio.wait_for(_read(session, cfg, clock), timeout=12)
    except (ClientError, TimeoutError, ValueError, RecursionError):
        # No request bodies, IDs, transport errors or response contents in logs.
        return None
