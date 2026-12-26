"""Explicit superadmin-only, two-day cache measurement; no upstream client call."""
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor
from db import _run, get_conn
from functools import partial
from routes import schedule_roster as roster
from routes.roster_coverage_eligibility import _EXCLUDED, _NON_RESTAURANT, eligible_points
from utils.iiko_roster_network import load_network_point, map_window_metadata
from utils.iiko_roster_sync_store import FRESH, RETENTION, _source_counts, scope_from_point
from routes.mobile_week import _norm
from utils.iiko_data_quality import reconcile_counts

_MSK=ZoneInfo("Europe/Moscow")
_guard=threading.Lock()
_not_before=0.0
_FLAGS=("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED","WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED",
        "WOKKER_IIKO_ACCOUNT_HOLD_ENABLED","WOKKER_IIKO_ROSTER_WARMUP_ENABLED",
        "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED")
_PREFIX="WOKKER_IIKO_ROSTER_ATTENDANCE_"
_LINK_READ_FLAG="WOKKER_IIKO_ROSTER_LINK_READ_ENABLED"
_ENV=(*_FLAGS, "WOKKER_IIKO_ROSTER_OPERATION_SCOPE", _LINK_READ_FLAG,
      *(_PREFIX+s for s in ("NETWORK_MAP","NETWORK_MAP_B64","NETWORK_MAP_GZIP_B64","APP_ID","CLIENT_SECRET","API_KEY")))

def _settings():
    return ({k:os.environ[k] for k in _ENV if k in os.environ},
            roster.publication_start(), roster.cross_assignments_enabled(), roster.enabled())


def _at():
    return datetime.now(timezone.utc)


def _classify(row, now):
    """Distinguish a missing snapshot from zero. Never mix sources across generations."""
    output = dict(state="no_snapshot", observed_at=None, upstream_rows=None,
                  upstream_distinct=None, projected=None, reconciliation="unmeasured", projection_gap=None)
    seen = row["observed_at"]
    if seen is None:
        return output
    if seen.utcoffset() is None or row["expires_at"] is None or row["expires_at"].utcoffset() is None:
        output["state"] = "unmeasured"
        return output
    age = now-seen
    if age < timedelta(0):
        output["state"] = "unmeasured"
        return output
    if (age >= RETENTION or row["expires_at"] <= now
            or seen.astimezone(_MSK).date() != now.astimezone(_MSK).date()):
        output["state"] = "expired"
        return output
    n, covered = row["fact_count"], row["covered_count"]
    if (type(covered) is not int or covered != row["allowed_count"] or not 1<=covered<=100
            or type(n) is not int or not 0<=n<=covered or row["facts_valid"] is not True
            or row["verified_empty"] is not (n == 0)):
        output["state"] = "unmeasured"
        return output
    output["observed_at"] = seen.isoformat(timespec="seconds")
    # A validated source sample belongs to this exact saved generation, even
    # when retained. It is not a new provider read or current-day zero.
    raw = row.get("source_counts")
    if (type(raw) is list and len(raw)==3 and type(raw[0]) is int
            and type(row["ticket"]) is int and raw[0]==row["ticket"]):
        sample = _source_counts(tuple(raw[1:]), covered, n)
        if sample is not None:
            output["upstream_rows"], output["upstream_distinct"] = sample
            quality = reconcile_counts(sample[1],n)
            output.update(reconciliation=quality.state, projection_gap=quality.gap)
        # Keep the exact source evidence but never call a contradictory empty
        # snapshot fresh or usable. The normal read path independently refuses it.
        if n == 0 and (sample is None or output["reconciliation"] != "reconciled"):
            output["state"] = "unmeasured"
            return output
    if age >= FRESH:
        # Store serves retained positives only, never a stale zero/absence.
        output["state"] = "stale_positive" if n else "stale_empty_unusable"
        if n:
            output["projected"] = n
        return output
    output.update(state="fresh_empty" if n==0 else "fresh_positive", projected=n)
    return output


_BATCH="""WITH wanted AS (
    SELECT * FROM jsonb_to_recordset(%s::jsonb) q(k text, rev text, ids bigint[])
)
SELECT q.k, h.observed_at, h.expires_at, h.verified_empty, h.covered_count,
       cardinality(q.ids) AS allowed_count, COUNT(f.user_id) AS fact_count, h.ticket,to_jsonb(h)->'source_counts' AS source_counts,
       COALESCE(bool_and(f.user_id=ANY(q.ids) AND f.started_at<=h.observed_at
         AND (f.started_at AT TIME ZONE 'Europe/Moscow')::date=h.work_date
         AND (f.ended_at IS NULL OR (f.started_at<f.ended_at AND f.ended_at<=h.observed_at
              AND (f.ended_at AT TIME ZONE 'Europe/Moscow')::date=h.work_date))),true) AS facts_valid
FROM wanted q
LEFT JOIN wokker_schedule_snapshot h ON (h.point_key,h.work_date,h.scope_rev)=(q.k,%s::date,q.rev)
LEFT JOIN LATERAL (
    SELECT f0.user_id,f0.started_at,f0.ended_at FROM wokker_schedule_fact f0
    WHERE (f0.point_key,f0.work_date,f0.scope_rev)=(h.point_key,h.work_date,h.scope_rev)
    LIMIT 101
) f ON true
GROUP BY q.k,q.ids,h.observed_at,h.expires_at,h.verified_empty,h.covered_count,h.point_key,h.work_date,h.scope_rev"""


def _unmapped_cards(cur, points):
    """Eligible active home-directory cards missing from this verified point's MAP.
    This is current directory coverage, not a count of non-attendance on a date.
    No name, number, login, UUID or user_id leaves PostgreSQL.
    """
    if not points:
        return {}
    mapped = {k:[uid for uid,_ in point.employees] for k,point in points.items()}
    cur.execute("""WITH wanted AS (
        SELECT * FROM jsonb_to_recordset(%s::jsonb) q(k text, ids bigint[])
    ) SELECT q.k, u.position, count(*) AS n FROM wanted q
        JOIN users u ON u.restaurant_key=q.k AND NOT (u.user_id=ANY(q.ids))
        WHERE u.full_name IS NOT NULL AND u.full_name<>'' AND NOT COALESCE(u.is_fired,false)
          AND NOT COALESCE(u.office_employee,false)
          AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
        GROUP BY q.k,u.position""",
        (json.dumps([{"k":k,"ids":ids} for k,ids in mapped.items()]),))
    counts = dict.fromkeys(points,0)
    for row in cur.fetchall():
        if _norm(row["position"]) not in _EXCLUDED:
            counts[row["k"]]+=row["n"]
    return counts


def _map_reason(reasons):
    # Return only fixed, intentionally coarse diagnostic values; never an
    # environment name, secret, identifier, or arbitrary rejection string.
    reason = reasons[-1] if reasons else ""
    if reason in ("map_missing","map_window_invalid","credentials_invalid","point_unmapped"):
        return reason
    if reason.startswith("map_conflict_"):
        return "map_conflict"
    if reason in ("map_encoding_invalid","map_schema_invalid") or reason.startswith("map_value_type_invalid_"):
        return "map_invalid"
    return "unknown"


def _day_report(cur, entries, day, now, settings, tick):
    env,start,cross,_=settings
    output={}
    points={}
    for key,name,active in entries:
        if time.monotonic()-tick>3:
            return None
        row=dict(restaurant=name,state="unmeasured",mapped=None,unmapped_active_cards=None,
                 eligible=None,upstream_rows=None,upstream_distinct=None,projected=None,observed_at=None,
                 reconciliation="unmeasured",projection_gap=None)
        output[key]=row
        if not active:
            continue
        reasons=[]
        point=load_network_point(key,now,environ=env,attendance_date=day,diagnostic=reasons.append)
        if point is None or point.valid_through is None:
            row["state"]="unmapped_restaurant" if "point_unmapped" in reasons else "mapping_unavailable"
            row["mapping_reason"]=_map_reason(reasons)
        else:
            points[key]=point
            row["mapped"]=len(point.employees)
    ids=eligible_points(cur,points,day,start,cross)
    if type(ids) is not dict or set(ids)!=set(points):
        return None
    gaps=_unmapped_cards(cur,points)
    wanted=[]
    for key,point in points.items():
        row=output[key]
        row["unmapped_active_cards"]=gaps[key]
        staff=ids[key]
        if staff is None:
            continue
        row["eligible"]=len(staff)
        if not staff:
            row["state"]="no_eligible"
            continue
        scope=scope_from_point(point,staff)
        wanted.append({"k":key,"rev":scope.revision,"ids":list(scope.allowed_ids)})
    if wanted:
        cur.execute(_BATCH,(json.dumps(wanted,separators=(",",":")),day))
        headers=cur.fetchall()
        if len(headers)!=len(wanted) or {r["k"] for r in headers}!={q["k"] for q in wanted}:
            return None
        for row in headers:
            output[row["k"]].update(_classify(row,now))
    return {"date":day.isoformat(),"points":list(output.values())}


def _mapping_basis(env):
    # This network report deliberately reads only the server-owned v1 map.
    # No per-point additional queries or implication that additions were measured.
    return {"mapping_basis":"base_only"} if env.get(_LINK_READ_FLAG)=="1" else {}


def _unavailable_with_window(env, now=None):
    window=map_window_metadata(now if now is not None else _at(),env)
    return {"state":"unavailable",**({"mapping_window":window} if window is not None else {})}


def _active_gate_entries(rows):
    # Keep the actual gate inventory measurable but never include a closed,
    # missing or otherwise inactive restaurant in today's attendance coverage.
    gates=[r for r in rows if r["point_key"] is not None]
    # Match the roster directory and eligible_points after SQL btrim.
    active = [(r["point_key"], r["name"], True) for r in gates
              if _norm(r["point_key"]) not in _NON_RESTAURANT
              and _norm(r["name"]) not in _NON_RESTAURANT]
    return active,len(gates)-len(active)


def _measure(settings):
    global _not_before
    if not _guard.acquire(blocking=False):
        return {"state":"busy"}
    env={}
    try:
        tick=time.monotonic()
        if tick<_not_before:
            return {"state":"busy"}
        _not_before=tick+30
        env,start,cross,enabled=settings
        if not enabled or start is None or any(env.get(k)!="1" for k in _FLAGS):
            return _unavailable_with_window(env)
        group=str(UUID(env["WOKKER_IIKO_ROSTER_OPERATION_SCOPE"]))
        with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute("SET LOCAL statement_timeout='500ms'")
            cur.execute("SET LOCAL lock_timeout='100ms'")
            cur.execute(f"""SELECT transaction_timestamp() AS measured_at,p.point_key,r.name
                FROM wokker_iiko_budget b LEFT JOIN wokker_iiko_point_gate p ON p.budget_scope=b.scope
                LEFT JOIN restaurants r ON r.key=p.point_key AND {roster._ACTIVE}
                WHERE b.scope=%s ORDER BY p.point_key LIMIT 16""",(group,))
            rows=cur.fetchall()
            if not rows or len(rows)>15:
                return _unavailable_with_window(env)
            now=rows[0]["measured_at"]
            today=now.astimezone(_MSK).date()
            window=map_window_metadata(now,env)
            # The existing join enforces active restaurant membership. Report
            # excluded gates as a count, not as false "unmeasured" restaurants.
            entries,excluded=_active_gate_entries(rows)
            reports=[]
            for day in (today,today-timedelta(days=1)):
                report=_day_report(cur,entries,day,now,settings,tick)
                if report is None:
                    return _unavailable_with_window(env,now)
                reports.append(report)
            if (_settings()!=settings or not roster.enabled() or _at().astimezone(_MSK).date()!=today
                    or time.monotonic()-tick>4):
                return {"state":"unavailable"}
            return {"state":"measured","as_of":now.isoformat(timespec="seconds"),
                    "gate_points":len(entries),"excluded_inactive_points":excluded,"days":reports,
                    **({"mapping_window":window} if window is not None else {}),
                    **_mapping_basis(env)}
    except (DatabaseError,KeyError,ValueError,TypeError,OverflowError):
        return _unavailable_with_window(env)
    finally:
        _guard.release()


async def report(account,session_key):
    check=partial(roster.private_iiko_viewer,account,session_key,require_superadmin=True)
    if not account or account.get("is_super_admin") is not True:return None
    try:
        if not await _run(check):return None
        settings=_settings()
        result=await _run(_measure,settings)
        if not await _run(check):return None
        if settings!=_settings():return {"state":"unavailable"}
        return result
    except DatabaseError:return None
