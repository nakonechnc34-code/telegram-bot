"""Unwired manual-superadmin effective roster reader. No write or provider call."""
from dataclasses import dataclass, field, replace
from datetime import datetime, date, timezone
import hmac
import os

from routes import schedule_roster as roster
from routes.mobile_week import _norm
from utils.iiko_roster_network import NetworkPoint
from utils.iiko_roster_link_review import (
    Base, FLAG, MSK, TABLE, ReviewRejected, canonical_uuid, code_fingerprint,
    digest, need,
)

READ_FLAG = "WOKKER_IIKO_ROSTER_LINK_READ_ENABLED"
MAX = 100


@dataclass(frozen=True, repr=False)
class EffectivePoint:
    point: NetworkPoint = field(repr=False)
    status: str
    revision: str | None = field(default=None,repr=False)


def enabled():
    return all(os.getenv(name)=="1" for name in (READ_FLAG,FLAG,
        "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED","WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED",
        "WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED","WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED",
        "WOKKER_IIKO_ACCOUNT_HOLD_ENABLED"))


def apply_rows(point, base, secret, now, rows):
    """Pure resolver. Reject malformed or conflicting data; ignore expired or
    currently ineligible approved rows. Normal authoritative links untouched."""
    need(isinstance(point,NetworkPoint) and isinstance(base,Base))
    base_rev=base.fingerprint(secret)
    today=now.astimezone(MSK).date()
    need(type(point.date) is date and 0<=(today-point.date).days<=7
         and base.valid_from<=point.date<=today<=base.valid_until)
    matched=[p for p in base.points if p[0]==point.restaurant_key]
    need(len(matched)==1)
    key,org,types,employees=matched[0]
    need(point.organization_id==org and tuple(sorted(point.attendance_types))==tuple(sorted(types))
         and tuple(sorted(point.employees))==tuple(sorted(employees)))
    need(type(rows) in (list,tuple) and len(rows)+len(employees)<=MAX)
    ids={u for _,_,_,people in base.points for u,_ in people}
    remote_ids={r for _,_,_,people in base.points for _,r in people}
    additions=[]
    stamps=[]
    for row in rows:
        staff,remote=row["staff_id"],canonical_uuid(row["remote_id"])
        need(row["base_digest"]==base_rev and row["point_key"]==key and row["organization_id"]==org)
        need(type(staff) is int and 0<staff<2**63 and staff not in ids and remote not in remote_ids)
        ids.add(staff); remote_ids.add(remote)
        since,until=row["effective_from"],row["expires_on"]
        need(type(since) is date and type(until) is date and base.valid_from<=since<=until<=base.valid_until)
        checked=row["source_checked_at"]; approved=row["approved_at"]
        need(isinstance(checked,datetime) and checked.utcoffset() is not None
             and isinstance(approved,datetime) and approved.utcoffset() is not None
             and checked<=approved<=now and checked.astimezone(MSK).date()==since
             and approved.astimezone(MSK).date()==since)
        proof=row["code_digest"]
        need(type(proof) is str and len(proof)==64 and all(c in "0123456789abcdef" for c in proof))
        if not since<=point.date<=today<=until:
            continue
        if not (row["home"]==key and row["has_name"] is True and row["active"] is True
                and row["not_office"] is True and row["not_guest"] is True and
                isinstance(row["position"],str) and
                _norm(row["position"]) not in ("","тайный гость","специалист по стандартам")
                and row["unique_code"] is True):
            continue
        code=row["code"]
        if not isinstance(code,str) or not code or len(code)>50 or code!=code.strip():
            continue
        if not hmac.compare_digest(code_fingerprint(secret,code),proof):
            continue
        additions.append((staff,remote))
        stamps.append([staff,remote,since.isoformat(),until.isoformat(),proof,canonical_uuid(row["approval_id"])])
    rev=digest(secret,"effective",[base_rev,key,point.date.isoformat(),today.isoformat(),sorted(stamps)])
    result=replace(point,employees=tuple(sorted((*point.employees,*additions)))) if additions else point
    return EffectivePoint(result,"extended" if additions else "base",rev)


_ROWS=f"""WITH scoped AS MATERIALIZED (
  SELECT a.approval_id::text,a.base_digest,a.point_key,a.organization_id::text,
         a.staff_id,a.remote_id::text,a.code_digest,a.source_checked_at,a.approved_at,
         a.effective_from,a.expires_on,u.restaurant_key AS home,
         (u.full_name IS NOT NULL AND u.full_name<>'') AS has_name,
         (u.user_id IS NOT NULL AND NOT coalesce(u.is_fired,false)) AS active,
         (u.user_id IS NOT NULL AND NOT coalesce(u.office_employee,false)) AS not_office,
         NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=a.staff_id) AS not_guest,
         u.position,btrim(u.personnel_number) AS code
    FROM {TABLE} a LEFT JOIN users u ON u.user_id=a.staff_id
   WHERE a.base_digest=%s AND a.point_key=%s
   ORDER BY a.staff_id LIMIT 101
), codes AS MATERIALIZED (
  SELECT DISTINCT code FROM scoped WHERE code IS NOT NULL AND code<>''
), unique_counts AS MATERIALIZED (
  SELECT btrim(u.personnel_number) AS code,count(*) AS n
    FROM users u JOIN codes c ON btrim(u.personnel_number)=c.code
   WHERE NOT coalesce(u.is_fired,false)
   GROUP BY btrim(u.personnel_number)
)
SELECT s.*, (c.n=1) AS unique_code
FROM scoped s LEFT JOIN unique_counts c ON s.code=c.code
ORDER BY s.staff_id
"""


def effective_point(cur, *, actor_uid, session_key, point, current_base, secret, now=None):
    """Private manual caller owns short REPEATABLE READ / SERIALIZABLE txn, RealDictCursor.
    Auth helpers lock session/user/restaurant; this read does not write or
    contact the provider. No SQL if OFF. Database error propagates; rollback and
    return unavailable(point) at transaction boundary, never verified empty.
    PermissionError is forbidden, never serve unauthorized base.
    """
    if not enabled():
        return EffectivePoint(point,"off")
    now=now or datetime.now(timezone.utc)
    cur.execute("SHOW transaction_isolation")
    need(cur.fetchone()["transaction_isolation"] in ("repeatable read","serializable"))
    actor=roster._actor(cur,actor_uid,session_key)
    if not roster._private_actor(cur,actor,require_superadmin=True) or roster._read_restaurant(cur,point.restaurant_key,True,actor_uid) is None:
        raise PermissionError("forbidden")
    try:
        base=current_base()
        rev=base.fingerprint(secret)
        cur.execute(_ROWS,(rev,point.restaurant_key))
        result=apply_rows(point,base,secret,now,cur.fetchall())
        need(enabled() and current_base().fingerprint(secret)==rev)
        return result
    except (ReviewRejected,TypeError,KeyError,AttributeError,ValueError,OverflowError):
        return unavailable(point)


def unavailable(point):
    return EffectivePoint(point,"unavailable")


def resolve_selected(cur, *, account, actor, session_key, point, now):
    """For already authorized *and locked* selected restaurant/actor.

    Caller must have used existing _actor, _private_actor and _read_restaurant
    (or identical established protected path) under repeatable-read or serializable
    transaction; this wrapper deliberately performs no extra auth/point queries.
    Ordinary roles receive OFF; they must never load the private table.
    """
    if not enabled():
        return EffectivePoint(point,"off")
    if (not account or not actor or not session_key or
        account.get("is_super_admin") is not True or actor.get("is_super_admin") is not True
        or account.get("user_id")!=actor.get("user_id") or not roster.candidate(actor)
        or actor.get("is_fired")):
        return EffectivePoint(point,"off")
    from routes.portal_session import _portal_secret
    from psycopg2 import Error as DatabaseError
    from utils import iiko_link_base as authority
    secret=_portal_secret()
    if not isinstance(secret,bytes) or len(secret)<32:
        return unavailable(point)
    if not isinstance(point,NetworkPoint) or not isinstance(now,datetime) or now.utcoffset() is None:
        return unavailable(point)
    def current():
        current=authority.current(point.restaurant_key,now)
        # Compare whole selected server point incl credentials and map date
        # validity, not merely key/org/employee IDs. No untrusted input.
        need(current is not None and replace(current.point,date=point.date)==point)
        return current.base
    try:
        # The contract requires an already-bound transaction. Check cheaply once
        # only for this feature; no overhead at OFF or ordinary-role path.
        cur.execute("SHOW transaction_isolation")
        need(cur.fetchone()["transaction_isolation"] in ("repeatable read","serializable"))
        base=current()
        rev=base.fingerprint(secret)
        # Keep plan-first available if the optional, separately provisioned table
        # is missing/unreadable. Never substitute a base snapshot for unknown.
        cur.execute("SAVEPOINT wokker_reviewed_point")
        try:
            cur.execute(_ROWS,(rev,point.restaurant_key))
            rows=cur.fetchall()
        except DatabaseError:
            cur.execute("ROLLBACK TO SAVEPOINT wokker_reviewed_point")
            cur.execute("RELEASE SAVEPOINT wokker_reviewed_point")
            return unavailable(point)
        cur.execute("RELEASE SAVEPOINT wokker_reviewed_point")
        result=apply_rows(point,base,secret,now,rows)
        need(enabled() and current().fingerprint(secret)==rev)
        return result
    except (ReviewRejected,TypeError,KeyError,AttributeError,ValueError,OverflowError):
        return unavailable(point)
