"""Explicit aggregate comparison for one mapped point/day; no attendance writes.

Uses the normal account and global/restaurant cooldowns. A cold auth token or
an incomplete single page is not evidence of zero people. No paging or retry.
"""
import asyncio
import os
from dataclasses import replace
from datetime import datetime, time
from uuid import UUID, uuid4

from aiohttp import ClientError, ClientSession, ClientTimeout
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor

from db import _run, get_conn
from routes import schedule_iiko_network as gates, schedule_roster as roster
from routes.roster_coverage_eligibility import eligible_points
from utils import iiko_account_hold as account_hold
from utils import iiko_roster_network as net, iiko_roster_sync_budget as budget
from utils.iiko_roster_pilot import _ATTENDANCE_PATH, _MOSCOW, _attendance_row, _json_post, RosterLimited

_MAX_PEOPLE = 20
_MAX_ROWS = 50


def enabled():
    return (os.getenv("WOKKER_IIKO_ROSTER_SOURCE_CHECK") == "1"
            and os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED") == "1"
            and os.getenv("WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED") == "1"
            and os.getenv("WOKKER_IIKO_ACCOUNT_HOLD_ENABLED") == "1")


def _scope(user, session_key, key, day):
    if (not user or user.get("is_super_admin") is not True or not session_key
            or not roster.candidate(user)):
        raise PermissionError
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("SET LOCAL statement_timeout = '500ms'")
        cur.execute("SET LOCAL lock_timeout = '100ms'")
        actor = roster._actor(cur, user["user_id"], session_key)
        if (not roster._private_actor(cur, actor, require_superadmin=True)
                or not roster._read_restaurant(cur, key, True, actor["user_id"])):
            raise PermissionError
        now = roster._service_now()
        group = UUID(os.getenv("WOKKER_IIKO_ROSTER_OPERATION_SCOPE", ""))
        hold = account_hold.configured()
        if not enabled() or hold is None:
            raise ValueError
        point = net.load_network_point(key, now, attendance_date=day)
        if point is None:
            raise ValueError
        groups = eligible_points(cur, {key:point}, day, roster.publication_start(),
                                 roster.cross_assignments_enabled())
        allowed = groups.get(key) if groups is not None else None
        if allowed is None or len(allowed) > _MAX_PEOPLE:
            raise ValueError
        subset = tuple(item for item in point.employees if item[0] in allowed)
        if len(subset) != len(allowed):
            raise ValueError
        return replace(point, employees=subset), group, hold, now.astimezone(_MOSCOW).date()


def _token(point):
    cached = net._access_cache
    if (cached is None or cached.credentials != (point.app_id, point.client_secret, point.api_key)
            or cached.expires <= net.monotonic()+12):
        return None
    return cached.token


def _counts(point, reply, at):
    people = {worker for _, worker in point.employees}
    items = reply.get("items") if isinstance(reply, dict) else None
    if (not 1 <= len(people) <= _MAX_PEOPLE or type(items) is not list
            or type(reply.get("offset")) is not int or reply["offset"] != 0
            or type(reply.get("totalCount")) is not int
            or reply["totalCount"] != len(items) or len(items) > _MAX_ROWS):
        raise ValueError
    seen, included, other = set(), set(), set()
    for item in items:
        if type(item) is not dict:
            raise ValueError
        emp, kind = net._identifier(item.get("employeeId")), net._identifier(item.get("attendanceTypeId"))
        if emp not in people or ("isDeleted" in item and item["isDeleted"] is not False):
            raise ValueError
        expected = net._ExpectedRow(point.organization_id, emp, kind, point.date)
        row = _attendance_row(item, expected, at)
        if row["id"] in seen:
            raise ValueError
        seen.add(row["id"])
        (included if kind in point.attendance_types else other).add(emp)
    return dict(with_allowed=len(included), other_only=len(other-included),
                no_row=len(people-included-other))


async def _read(point, token):
    start = datetime.combine(point.date, time.min, tzinfo=_MOSCOW)
    end = datetime.combine(point.date, time(23,59,59), tzinfo=_MOSCOW)
    query = dict(organizationId=point.organization_id, employeeIds=sorted(e for _,e in point.employees),
                 startAt=start.isoformat(), endAt=end.isoformat(), offset=0, limit=_MAX_ROWS)
    # The standard transport checks/reports the shared account hold around this call.
    async with ClientSession(timeout=ClientTimeout(total=5,connect=3,sock_read=3),
                             trust_env=False,auto_decompress=False) as session:
        raw = await _json_post(session, _ATTENDANCE_PATH, query, token)
    at = roster._service_now()
    return _counts(point, raw, at), at


async def compare(user, session_key, key, day):
    def result(status, **extra):
        return 200, dict(status=status, work_date=day.isoformat(), **extra)
    try:
        scope = await _run(_scope, user, session_key, key, day)
        point, group, hold, read_day = scope
        if not point.employees:
            return result("no_eligible")
        if _token(point) is None:
            return result("unavailable")
        await _run(account_hold.check, hold)
        owner, started = uuid4(), net.monotonic()
        if not await gates._optional(budget.claim_operation, group, key, owner):
            return result("waiting")
        # No DB connection is held across HTTP. A changed scope cannot emit counters.
        if await _run(_scope, user, session_key, key, day) != scope:
            return result("unavailable")
        token = _token(point)
        if token is None or net.monotonic()-started >= 10:
            return result("unavailable")
        try:
            counts, at = await asyncio.wait_for(_read(point, token), timeout=12)
        except RosterLimited as exc:
            indefinite, seconds = budget.backoff(exc.retry_after)
            await gates._optional(budget.finish, group, indefinite, seconds, owner)
            return result("waiting")
        if not await gates._optional(budget.finish, group, False, 0, owner):
            return result("unavailable")
        if (at.astimezone(_MOSCOW).date() != read_day
                or await _run(_scope, user, session_key, key, day) != scope):
            return result("unavailable")
        return result("measured", observed_msk=at.astimezone(_MOSCOW).isoformat(timespec="seconds"), **counts)
    except PermissionError:
        return 403, {"error":"forbidden"}
    except account_hold.AccountPaused:
        return result("waiting")
    except (DatabaseError, ClientError, TimeoutError, ValueError, RecursionError, OverflowError, OSError):
        # Uncertain transport: retain the existing bounded lease; never treat it as zero.
        return result("unavailable")
