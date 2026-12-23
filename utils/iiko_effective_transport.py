"""Private, explicitly approved effective same-home point read.

Not a route, not a budget owner. Invoke only from the already claimed,
non-worker operation path in schedule_iiko_network._snapshot. The caller must
revalidate the same scope again inside the final locked publication/serve
transaction, even when _snapshot returns a retained exact-scope sample.
"""
import asyncio
import os
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from aiohttp import ClientError, ClientSession, ClientTimeout
from psycopg2 import Error as DatabaseError

from utils import iiko_link_base as authority, iiko_roster_network as network
from utils.iiko_roster_link_review import FLAG as REVIEW_FLAG
from utils.iiko_roster_pilot import _MOSCOW, _aware, RosterLimited

FLAG = "WOKKER_IIKO_ROSTER_LINK_READ_ENABLED"


def enabled():
    return all(os.getenv(var) == "1" for var in (
        FLAG, REVIEW_FLAG, "WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED",
        "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED",
        "WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED",
        "WOKKER_IIKO_ACCOUNT_HOLD_ENABLED",
        "WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED",
    ))


@dataclass(frozen=True, repr=False)
class EffectiveScope:
    base: authority.BaseAuthority
    point: network.NetworkPoint
    allowed_ids: tuple[int, ...]
    proof_revision: str = field(repr=False)

    # proof_revision: server-generated keyed digest of actor/session binding,
    # exact approved evidence rows + validity/code digests, current card scope
    # and final plan eligibility. Not a browser token or a public DTO.


def _valid(s, instant):
    if (type(s) is not EffectiveScope or type(s.base) is not authority.BaseAuthority
            or type(s.point) is not network.NetworkPoint or not _aware(instant)
            or s.point.date != instant.astimezone(_MOSCOW).date()
            or type(s.proof_revision) is not str
            or not re.fullmatch(r"[a-f0-9]{64}", s.proof_revision)):
        return False
    original = s.base.point
    if (type(original) is not network.NetworkPoint or
            replace(s.point, employees=original.employees) != original):
        return False
    # Scope is genuinely additive; existing links are byte-for-byte unchanged.
    links = s.point.employees
    if (type(links) is not tuple or not 1 <= len(links) <= 100
            or any(type(link) is not tuple or len(link)!=2 or type(link[0]) is not int
                   or not 1 <= link[0] < 2**63 or network._identifier(link[1]) != link[1] for link in links)
            or tuple(sorted(links)) != links
            or len({i for i,_ in links}) != len(links)
            or len({r for _,r in links}) != len(links)
            or not set(original.employees) < set(links)):
        return False
    for uid, remote in set(links)-set(original.employees):
        if s.base.collision(uid, remote):
            return False
    allowed=s.allowed_ids
    return (type(allowed) is tuple and 1<=len(allowed)<=100
            and all(type(i) is int for i in allowed)
            and tuple(sorted(set(allowed)))==allowed
            and set(allowed) <= {i for i,_ in links})


def _current(s, instant):
    return enabled() and _valid(s,instant) and authority.current(s.point.restaurant_key,instant)==s.base


async def read_effective_attendance(*, expected, resolve, clock=lambda:datetime.now(timezone.utc),
                                    _session_factory=ClientSession):
    """scope resolver is trusted server code; it MUST re-check actual superadmin,
    session, active point/card, current code/global uniqueness, approved records
    and exact plan/eligible subset under a short DB transaction. It returns an
    EffectiveScope for the same actor+session+point+date or None on uncertainty.
    Use the same bounded token acquisition, pagination, deadlines and parser as the static path; no separate operation, request per worker or persistence.
    Caller owns existing account/global/point gate and 429 handling.
    """
    try:
        if not _current(expected,clock()):
            return None
        if await resolve()!=expected or not _current(expected,clock()):
            return None
        subset=replace(expected.point,employees=tuple(
            (uid,remote) for uid,remote in expected.point.employees if uid in expected.allowed_ids))
        async with _session_factory(timeout=ClientTimeout(total=5,connect=3,sock_read=3),
                                    trust_env=False,auto_decompress=False) as session:
            if not _current(expected,clock()):
                return None
            answer=await asyncio.wait_for(network._read(
                session,subset,clock,expected.point.date,reuse=True),timeout=12)
        # Revoke/retire/change of code, proof, map, point, date or allowed plan
        # while HTTP was in progress cannot return a usable provider sample.
        if await resolve()!=expected or not _current(expected,clock()):
            return None
        return answer
    except RosterLimited:
        raise  # existing caller records hold and operation backoff
    except (DatabaseError,ClientError,TimeoutError,ValueError,TypeError,OverflowError,
            RecursionError,PermissionError,OSError):
        return None
