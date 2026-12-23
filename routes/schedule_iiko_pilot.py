"""Optional mobile-web attendance overlay, scoped to one explicit matched pilot.

No independent network route, background poller, authenticated handler for other
employees, or database writes. One call (or failure) per process per five
minutes, only while the existing mobile roster dialog requests the approved day.
"""
import asyncio
from datetime import datetime, timezone
from functools import partial
import json
import os
import time

from psycopg2 import Error as DatabaseError

from db import _run
from routes import schedule_roster
from utils.iiko_roster_arrivals import ScopedEmployee, confirmed_arrivals
from utils.iiko_roster_pilot import _pilot, _unique_pairs, read_pilot_attendance

_INTERVAL = 5 * 60
_lock = asyncio.Lock()
_snapshot = None
_snapshot_key = None
_next_poll = 0


def _now():
    return datetime.now(timezone.utc)


def _target(restaurant_key, now):
    if os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED") != "1":
        return None
    raw = os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_PILOT", "")
    if not 1 <= len(raw) <= 4096:
        return None
    try:
        scope = json.loads(raw, object_pairs_hook=_unique_pairs)
        uid = scope.get("wokker_user_id") if isinstance(scope, dict) else None
    except (ValueError, RecursionError):
        return None
    cfg = _pilot(os.environ, restaurant_key, uid, now)
    return (uid, cfg) if cfg is not None else None


async def _snapshot_for(uid, cfg, now):
    global _snapshot, _snapshot_key, _next_poll
    identity = (uid, cfg.restaurant_key, cfg.organization_id, cfg.employee_id, cfg.attendance_type_id, cfg.date)
    if _snapshot_key == identity and _snapshot is not None and _snapshot.state(now) != "unavailable":
        return _snapshot
    if _lock.locked() or time.monotonic() < _next_poll:
        return None
    async with _lock:
        _snapshot = None
        _snapshot_key = identity
        _next_poll = time.monotonic() + _INTERVAL
        _snapshot = await read_pilot_attendance(restaurant_key=cfg.restaurant_key, employee_user_id=uid, clock=_now)
        return _snapshot


async def annotate_current_week(account, session_key, restaurant_key, week, *, attendance_date=None, which="current",
                                snapshot_only=False, allow_stale=False):
    network = os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED") == "1"
    if not network and os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED") != "1":
        if "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP_GZIP_B64" in os.environ:
            from routes.schedule_iiko_network import note_network_diagnostic
            note_network_diagnostic("network_disabled")
        return week
    from routes.schedule_iiko_network import note_network_diagnostic

    try:
        if not await _run(schedule_roster.private_iiko_viewer, account, session_key):
            if network:
                note_network_diagnostic("viewer_denied_before")
            return week
        # Alternate week clients can also request today. Route them through the
        # exact same one-day implementation instead of presenting a static-only
        # result where an approved same-home addition exists. No extra iiko read.
        from utils import iiko_roster_link_read as reviewed
        current_date=schedule_roster._today()
        if (network and account.get("is_super_admin") is True and reviewed.enabled()
                and which=="current" and attendance_date in (None,current_date)):
            from routes import schedule_iiko_refresh_day as compact, schedule_iiko_network as net
            if not compact.enabled():
                return await _run(schedule_roster.week,account,session_key,restaurant_key,which)
            # Read the public plan first. No additional awaits may extend the
            # effective proof beyond the canonical day implementation's final ACL.
            fresh=await _run(schedule_roster.week,account,session_key,restaurant_key,which)
            if not fresh:return fresh
            daily=(await net.cached_day_only(account,session_key,restaurant_key) if snapshot_only
                   else await compact.refresh_day(account,session_key,restaurant_key,current_date))
            if (not daily or daily.get("restaurant_key")!=restaurant_key
                    or daily.get("today")!=current_date.isoformat() or fresh.get("today")!=daily.get("today")):
                return await _run(schedule_roster.week,account,session_key,restaurant_key,which)
            d=daily.get("day") or {}
            for row in fresh.get("days",()):
                if row.get("date")==current_date.isoformat() and row.get("shifts")==d.get("shifts") and row.get("mapping_plan")==d.get("mapping_plan"):
                    for k in ("attendance","attendance_coverage","attendance_core"):
                        if k in d:row[k]=d[k]
                    if daily.get("attendance_refresh_available"):fresh["attendance_refresh_available"]=True
                    fresh["history_available"]=True
                    break
            return fresh
        # Legacy explicit historical reads must never display a base-map result
        # as complete when verified same-point additions affect the selected date.
        from routes.roster_link_history_guard import guard, history_without_measurement
        before_history = await guard(account, session_key, restaurant_key, attendance_date) if network else None
        if before_history is not None and before_history[0] != "base":
            fresh = await _run(schedule_roster.week, account, session_key, restaurant_key, which)
            if not await _run(schedule_roster.private_iiko_viewer, account, session_key):
                return fresh
            if before_history[0] == "denied":
                return fresh
            return history_without_measurement(fresh, restaurant_key, attendance_date)

        diag = note_network_diagnostic if network else None
        coverage = {} if network and account.get("is_super_admin") is True and not snapshot_only else None
        annotated = await _annotate_current_week(account, session_key, restaurant_key, week, diagnostic=diag,
                                                 attendance_date=attendance_date, which=which, coverage=coverage,
                                                 **({"snapshot_only":True} if snapshot_only else {}),
                                                 **({"allow_stale":True} if allow_stale else {}))
        if not await _run(schedule_roster.private_iiko_viewer, account, session_key):
            if network:
                note_network_diagnostic("viewer_denied_after")
            return await _run(schedule_roster.week, account, session_key, restaurant_key, which)
        after_history = await guard(account, session_key, restaurant_key, attendance_date) if network else None
        if before_history != after_history or (after_history is not None and after_history[0] != "base"):
            fresh = await _run(schedule_roster.week, account, session_key, restaurant_key, which)
            if not await _run(schedule_roster.private_iiko_viewer, account, session_key):
                return fresh
            if after_history is not None and after_history[0]=="denied":
                return fresh
            return history_without_measurement(fresh, restaurant_key, attendance_date)
        if snapshot_only and annotated is not None:
            # This hint follows a second current private-viewer check, not a cached grant.
            annotated["attendance_refresh_available"] = True
        if network and annotated is not None:
            annotated["history_available"] = True
            if coverage:
                # A non-superadmin private pilot can see its ordinary roster, not
                # coverage. Never let a diagnostic-only DB failure break that roster.
                try:
                    privileged = await _run(partial(schedule_roster.private_iiko_viewer, account, session_key,
                                                    require_superadmin=True))
                except DatabaseError:
                    privileged = False
                if privileged:
                    from utils.iiko_roster_network import load_network_point
                    from routes.schedule_iiko_network import core_counts
                    point, counts = coverage["sample"]
                    core = await core_counts()
                    # Re-check the actual role after the optional count-only DB read.
                    try:
                        privileged = await _run(partial(schedule_roster.private_iiko_viewer, account, session_key,
                                                        require_superadmin=True))
                    except DatabaseError:
                        privileged = False
                    if not privileged:
                        # Diagnostics add a new await after the original privacy gate.
                        # If authority is no longer certain, return only a fresh plan.
                        return await _run(schedule_roster.week, account, session_key, restaurant_key, which)
                    if point == load_network_point(restaurant_key, _now(), attendance_date=attendance_date):
                        for day in annotated["days"]:
                            if day["date"] == point.date.isoformat():
                                day["attendance_coverage"] = counts
                                if core is not None:
                                    day["attendance_core"] = core
                                break
        # The optional count-only awaits above must not outlive the selected
        # effective map generation either.
        final_history = await guard(account, session_key, restaurant_key, attendance_date) if network and coverage else after_history
        if final_history != after_history:
            fresh = await _run(schedule_roster.week, account, session_key, restaurant_key, which)
            if not await _run(schedule_roster.private_iiko_viewer, account, session_key):
                return fresh
            if final_history is not None and final_history[0]=="denied":
                return fresh
            return history_without_measurement(fresh, restaurant_key, attendance_date)
        return annotated
    except DatabaseError:
        if network:
            note_network_diagnostic("database_unavailable")
        return None


async def _annotate_current_week(account, session_key, restaurant_key, week, *, diagnostic=None,
                                 attendance_date=None, which="current", coverage=None,
                                 snapshot_only=False, allow_stale=False):
    from routes.schedule_iiko_network import annotate_network_week, load_network_point

    point = load_network_point(restaurant_key, _now(), diagnostic=diagnostic, attendance_date=attendance_date)
    if point is not None:
        return await annotate_network_week(account, session_key, restaurant_key, point,
                                           attendance_date=attendance_date, which=which, coverage=coverage,
                                           **({"snapshot_only":True} if snapshot_only else {}),
                                           **({"allow_stale":True} if allow_stale else {}))
    if snapshot_only or attendance_date is not None:
        return week
    target = _target(restaurant_key, _now())
    if not target:
        return week
    uid, cfg = target
    try:
        before = await _run(schedule_roster.pilot_week, account, session_key, restaurant_key, uid)
        if before is None:
            return week
        if before[1] is None:
            return before[0]
        snapshot = await _snapshot_for(uid, cfg, _now())
        # Fresh scope, publications and identity after the external operation.
        # The scoped SQL transaction is not held over the remote call.
        after = await _run(schedule_roster.pilot_week, account, session_key, restaurant_key, uid)
        if after is None:
            return await _run(schedule_roster.week, account, session_key, restaurant_key, "current")
    except DatabaseError:
        # Do not reply with an older authorization decision on database error.
        return None
    payload, indexes, employee = after
    if (indexes is None or payload["today"] != cfg.date.isoformat()
            or _target(restaurant_key, _now()) != target):
        return payload
    day = next((day for day in payload["days"] if day["date"] == payload["today"]), None)
    if day is None:
        return payload
    fact = {"version":1,"date":day["date"],"restaurant_key":restaurant_key,"state":"unavailable"}
    if snapshot is not None:
        now = _now()
        state = snapshot.state(now)
        if state in ("empty", "ready"):
            fact["as_of"] = snapshot.fetched_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            if state == "empty":
                fact.update(state="empty", pilot_only=True)
            else:
                mapped = ScopedEmployee(uid, restaurant_key, cfg.employee_id, employee["full_name"], employee["position"])
                arrivals = confirmed_arrivals(
                    now=now, roster_date=cfg.date, restaurant_key=restaurant_key,
                    iiko_organization_id=cfg.organization_id, fetched_at=snapshot.fetched_at,
                    complete=True, records=snapshot.rows, employees=(mapped,),
                    work_type_ids=(cfg.attendance_type_id,), published_shift_user_ids=(uid,) if indexes else (),
                )
                if len(arrivals) == 1:
                    fact.update(state="ready", planned=[], outside=[])
                    arrival = arrivals[0]
                    event = {"arrived_minute":60 * arrival.arrived_at.hour + arrival.arrived_at.minute}
                    if arrival.closed_at is not None:
                        event["closed_minute"] = 60 * arrival.closed_at.hour + arrival.closed_at.minute
                    if indexes:
                        fact["planned"].append({"shift_index":indexes[0],**event})
                    else:
                        fact["outside"].append({"name":arrival.name,"position":arrival.position,**event})
    day["attendance"] = fact
    return payload
