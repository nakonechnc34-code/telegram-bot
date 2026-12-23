"""Manual single-home employee identity verifier. No attendance, mutation, or public DTO."""
import asyncio
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID, uuid4

from aiohttp import ClientError, ClientSession, ClientTimeout
from psycopg2 import Error as DatabaseError

from db import _run
from routes import schedule_iiko_network as gates
from utils import iiko_account_hold as account
from utils import iiko_roster_network as network
from utils import iiko_roster_sync_budget as budget
from utils.iiko_roster_pilot import _BASE, _TOKEN, _unique_pairs, RosterLimited

_PATH = "/api/employees/v1/employee/list"
_LIMIT = 2
_MAX_BYTES = 192 * 1024


@dataclass(frozen=True)
class Verification:
    status: str
    employee_id: str | None = field(default=None, repr=False)
    observed_at: datetime | None = None


def enabled():
    return all(os.getenv(k) == "1" for k in (
        "WOKKER_IIKO_IDENTITY_VERIFY_ENABLED",
        "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED",
        "WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED",
        "WOKKER_IIKO_ACCOUNT_HOLD_ENABLED",
    ))


def _token(point):
    cached = network._access_cache
    if (cached is None or cached.credentials != (point.app_id, point.client_secret, point.api_key)
            or cached.expires <= network.monotonic() + 12
            or not isinstance(cached.token, str) or not _TOKEN.fullmatch(cached.token)):
        return None
    return cached.token


def _body(point, code):
    return {"filters": [
        {"field": "mainOrganizationId", "op": "eq", "value": point.organization_id},
        {"field": "code", "op": "eq", "value": code},
    ], "offset": 0, "limit": _LIMIT}


def _parse(reply, point, code):
    if (type(reply) is not dict or type(reply.get("offset")) is not int
            or reply["offset"] != 0 or type(reply.get("totalCount")) is not int
            or reply["totalCount"] < 0 or type(reply.get("items")) is not list
            or len(reply["items"]) > _LIMIT
            or len(reply["items"]) != min(reply["totalCount"], _LIMIT)):
        raise ValueError("unverified page")
    # Never infer uniqueness from an incomplete result. A count of two or more
    # is not evidence that any individual candidate is an eligible match.
    if reply["totalCount"] > 1:
        return Verification("ambiguous")
    if reply["totalCount"] == 0:
        return Verification("not_found")
    row = reply["items"][0]
    if (type(row) is not dict
            or network._identifier(row.get("mainOrganizationId")) != point.organization_id
            or type(row.get("code")) is not str or row["code"] != code
            or type(row.get("isFired")) is not bool
            or ("isDeleted" in row and row["isDeleted"] is not False)):
        raise ValueError("unverified employee")
    ident = network._identifier(row.get("id"))
    if row["isFired"]:
        return Verification("inactive")
    return Verification("verified", ident)


async def _read(point, code, token, hold):
    # Shared account hold immediately before the single fixed read. No calls
    # to authentication, alternative endpoints, or a wider employee query.
    await _run(account.check, hold)
    headers = {"Accept":"application/json","Accept-Encoding":"identity","Authorization":"Bearer "+token}
    async with ClientSession(timeout=ClientTimeout(total=5,connect=3,sock_read=3),
                             trust_env=False,auto_decompress=False) as session:
        async with session.post(_BASE+_PATH,json=_body(point,code),headers=headers,allow_redirects=False) as response:
            if response.status == 429:
                values = response.headers.getall("Retry-After", [])
                exc = RosterLimited(values[0] if len(values)==1 else None)
                await _run(account.report, hold, exc.retry_after)
                raise exc
            if (response.status != 200 or response.content_type != "application/json"
                    or response.headers.getall("Content-Encoding", []) not in ([],["identity"])):
                raise ValueError("unverified response")
            raw=bytearray()
            async for chunk in response.content.iter_chunked(16*1024):
                if len(raw)+len(chunk)>_MAX_BYTES:
                    raise ValueError("oversized response")
                raw.extend(chunk)
            return _parse(json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs), point, code)


async def verify(point, personnel_number, *, recheck):
    """Server-only. Caller resolves a trusted current WOKKER card, not client code.

    recheck must verify exact actor/session/role, active home card, unique exact
    local personnel number (including duplicate detection), point/base map,
    and unchanged selection. No DB lock is held across HTTP. Persisting a
    verified remote candidate requires revalidation in the final transaction.
    Never serialize Verification or candidate ID to the browser or logs.
    """
    st = Verification
    if not enabled():
        return st("disabled")
    code = personnel_number
    if (type(point) is not network.NetworkPoint or type(code) is not str
            or not 1<=len(code)<=50 or code != code.strip()
            or any(ord(c)<32 or ord(c)==127 or 0xd800<=ord(c)<=0xdfff for c in code)):
        return st("unavailable")
    def current():
        return (enabled() and point == network.load_network_point(point.restaurant_key, datetime.now(timezone.utc))
                and _token(point) is not None
                and account.configured() == hold
                and UUID(os.getenv("WOKKER_IIKO_ROSTER_OPERATION_SCOPE","")) == group)
    try:
        group = UUID(os.getenv("WOKKER_IIKO_ROSTER_OPERATION_SCOPE",""))
        hold = account.configured()
        if hold is None or not current() or await recheck() is not True:
            return st("unavailable")
        await _run(account.check, hold)
        started, owner = network.monotonic(), uuid4()
        if not await gates._optional(budget.claim_operation,group,point.restaurant_key,owner):
            return st("waiting")
        if (await recheck() is not True or not current() or network.monotonic()-started>=10):
            return st("unavailable")
        token = _token(point)
        if token is None:
            return st("unavailable")
        try:
            result = await asyncio.wait_for(_read(point,code,token,hold),timeout=12)
        except RosterLimited as exc:
            indefinite, seconds = budget.backoff(exc.retry_after)
            await gates._optional(budget.finish,group,indefinite,seconds,owner)
            return st("waiting")
        observed = datetime.now(timezone.utc)
        if not await gates._optional(budget.finish,group,False,0,owner):
            return st("unavailable")
        if await recheck() is not True or not current():
            return st("unavailable")
        return Verification(result.status, result.employee_id, observed)
    except account.AccountPaused:
        return st("waiting")
    except (DatabaseError,ClientError,TimeoutError,ValueError,TypeError,RecursionError,OverflowError,OSError):
        # Uncertain operation retains the existing shared lease until expiration.
        return st("unavailable")
