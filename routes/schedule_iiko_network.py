"""Optional network-sized display overlay for an already protected mobile roster."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone, time as daytime, timedelta
from functools import partial
import os
import logging
import math
import time

from psycopg2 import Error as DatabaseError

from db import _run, get_conn
from utils import iiko_roster_sync_store as store
from routes import schedule_roster
from utils.iiko_roster_arrivals import ScopedEmployee, confirmed_arrivals
from utils.iiko_roster_network import load_network_point, read_network_attendance
from uuid import UUID, uuid4
from utils import iiko_roster_sync_budget as opbudget
from utils.iiko_roster_pilot import RosterLimited, _MOSCOW

_POINT_SECONDS = 300
_APP_SECONDS = 30
_MAX_CACHE = 50
_cache = {}
_point_attempts = {}
_last_app_attempt = None
_inflight = None
_gate = asyncio.Lock()


# The loader's separate reason codes can be independently throttled or absent
# from a warm-up-only log query. Correlate failure at this call using a
# finite mapping; do not concatenate arbitrary callback values into logs.
_WARM_POINT_REASONS = {
    "network_disabled": "warmup_point_unavailable_network_disabled",
    "clock_invalid": "warmup_point_unavailable_clock_invalid",
    "map_missing": "warmup_point_unavailable_map_missing",
    "map_window_invalid": "warmup_point_unavailable_map_window",
    "map_conflict_raw_b64": "warmup_point_unavailable_map_conflict",
    "map_conflict_raw_gzip_b64": "warmup_point_unavailable_map_conflict",
    "map_conflict_b64_gzip_b64": "warmup_point_unavailable_map_conflict",
    "map_conflict_raw_b64_gzip_b64": "warmup_point_unavailable_map_conflict",
    "map_encoding_invalid": "warmup_point_unavailable_map_invalid",
    "map_schema_invalid": "warmup_point_unavailable_map_invalid",
    "map_value_type_invalid_raw": "warmup_point_unavailable_map_invalid",
    "map_value_type_invalid_b64": "warmup_point_unavailable_map_invalid",
    "map_value_type_invalid_gzip_b64": "warmup_point_unavailable_map_invalid",
    "point_unmapped": "warmup_point_unavailable_unmapped",
    "credentials_invalid": "warmup_point_unavailable_credentials",
}
_WARM_POINT_OTHER = frozenset({
    "warmup_point_unavailable_unknown",
    "warmup_point_unavailable_validity_missing",
    "warmup_point_unavailable_date_changed",
})

_DIAGNOSTIC_CODES = frozenset({
    "network_disabled", "clock_invalid", "map_missing",
    "map_blank_raw", "map_blank_b64", "map_blank_gzip_b64",
    "map_conflict_raw_b64", "map_conflict_raw_gzip_b64", "map_conflict_b64_gzip_b64",
    "map_conflict_raw_b64_gzip_b64", "map_duplicate_identical",
    "map_value_type_invalid_raw", "map_value_type_invalid_b64", "map_value_type_invalid_gzip_b64",
    "map_encoding_invalid", "map_schema_invalid", "map_window_invalid", "point_unmapped",
    "credentials_invalid", "viewer_denied_before", "viewer_denied_after", "schedule_scope_changed",
    "no_eligible_mapped_worker", "configuration_changed", "published_today_missing", "published_selected_day_missing",
    "database_unavailable", "fact_waiting", "fact_unavailable", "fact_empty", "fact_ready",
    "warmup_started", "warmup_point_unavailable", "warmup_no_eligible",
    "warmup_scope_changed", "warmup_cache_unavailable", "warmup_source_unavailable", "warmup_waiting",
    "warmup_projection_mismatch", "warmup_publish_failed", "warmup_published",
    "warmup_worklist_unavailable", "warmup_no_due", "warmup_tick_failed",
}) | frozenset(_WARM_POINT_REASONS.values()) | _WARM_POINT_OTHER
_last_diagnostic = {}
_last_coverage = {}
_log = logging.getLogger(__name__)


def note_network_diagnostic(reason):
    # Fixed codes only, no request, account, restaurant, secrets, or exception data.
    if reason not in _DIAGNOSTIC_CODES:
        return
    tick = time.monotonic()
    prior = _last_diagnostic.get(reason)
    if prior is not None and tick < prior + 300:
        return
    _last_diagnostic[reason] = tick
    # Routine warm-up progress is useful for diagnosing a quiet collector, but
    # should never turn ordinary cooldowns into warnings.
    write = _log.info if reason in ("warmup_started", "warmup_no_due", "warmup_published", "warmup_waiting") else _log.warning
    write("iiko_roster_diagnostic reason=%s", reason)


def _note_coverage(restaurant_key, configured, eligible, upstream, projected):
    """Bounded internal counts; the restaurant key is used only for throttling."""
    tick = time.monotonic()
    for key in tuple(_last_coverage):
        if tick >= _last_coverage[key]:
            del _last_coverage[key]
    if restaurant_key in _last_coverage or len(_last_coverage) >= _MAX_CACHE:
        return
    _last_coverage[restaurant_key] = tick + _POINT_SECONDS
    _log.info("iiko_roster_coverage configured=%d eligible=%d upstream_distinct=%d projected=%d",
              configured, eligible, upstream, projected)


@dataclass(frozen=True)
class _Waiting:
    retry_after_seconds: int


def _now():
    return datetime.now(timezone.utc)


def _active(people):
    return tuple(sorted(uid for uid, (indexes, _) in people.items() if indexes is not None))


def _shared_on():
    return os.environ.get("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED") == "1"


def _store_call(fn, *args, **kwargs):
    # Missing optional schema must not abort an authorization transaction.
    with get_conn() as db, db.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout = '300ms'")
        cur.execute("SET LOCAL lock_timeout = '100ms'")
        return fn(cur, *args, **kwargs)


async def _optional(fn, *args, **kwargs):
    try:
        return await _run(partial(_store_call, fn, *args, **kwargs))
    except DatabaseError:
        return None


async def _snapshot(point, authorized_ids, now, attendance_date=None, *, scope=None, receipt=None, worker=False, require_ticket=False, before_provider=None, effective_reader=None):
    global _last_app_attempt, _inflight
    if effective_reader is not None and (worker or not require_ticket or scope is None or receipt is None
            or os.getenv("WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED")!="1"
            or os.getenv("WOKKER_IIKO_ACCOUNT_HOLD_ENABLED")!="1"):
        return None
    observation_day = now.astimezone(_MOSCOW).date()
    ident = (point.restaurant_key, point.date, observation_day, point.organization_id, point.attendance_types,
             tuple(item for item in point.employees if item[0] in authorized_ids))
    if scope is not None:
        ident += (scope.db_key(),)
    attempt_key = (point.restaurant_key, point.date, observation_day)
    cached = _cache.get(ident)
    tick = time.monotonic()
    remaining = 0 if _last_app_attempt is None else _last_app_attempt + _APP_SECONDS - tick
    waiting = _Waiting(max(1, min(_APP_SECONDS, math.ceil(remaining))))
    if worker and not _warm_enabled():return None
    if not worker and _warm_enabled() and not (cached is not None and tick < cached[0] and cached[1] is not None):
        try:group=UUID(os.environ['WOKKER_IIKO_ROSTER_OPERATION_SCOPE'])
        except (KeyError,ValueError):return None
        if not await _optional(opbudget.foreground_interest,group):return None
    if _gate.locked() and _inflight == ident:
        return waiting
    if cached is not None and tick < cached[0]:
        snapshot = cached[1]
        if receipt is not None and snapshot is not None:
            receipt["source"] = "local_cache"
        return snapshot if snapshot is not None and snapshot.state(now) != "unavailable" else None
    if tick < _point_attempts.get(attempt_key, tick):
        return _Waiting(max(1, math.ceil(_point_attempts[attempt_key]-tick))) if effective_reader is not None else None
    if remaining > 0 or _gate.locked():
        return waiting
    async with _gate:
        for key in tuple(_point_attempts):
            if tick >= _point_attempts[key]:
                del _point_attempts[key]
        if len(_point_attempts) >= _MAX_CACHE:
            return None
        op=None
        if os.getenv("WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED")=="1":
            try:
                group=UUID(os.getenv("WOKKER_IIKO_ROSTER_OPERATION_SCOPE",""))
            except (ValueError,TypeError):
                return None
            owner=uuid4()
            claimed_at=time.monotonic()
            if not await _optional(opbudget.claim_warm if worker else opbudget.claim_operation,group,point.restaurant_key,owner):
                return _Waiting(_APP_SECONDS)
            op=(group,owner,claimed_at)
        _point_attempts[attempt_key] = tick + _POINT_SECONDS
        for key in tuple(_cache):
            if tick >= _cache[key][0]:
                del _cache[key]
        if len(_cache) >= _MAX_CACHE:
            _cache.pop(next(iter(_cache)))
        _last_app_attempt = tick
        # Set the cooldown before I/O, including errors/cancellation.
        _cache[ident] = (tick + _POINT_SECONDS, None)
        _inflight = ident
        try:
            if scope is not None and receipt is not None and _shared_on():
                receipt["ticket"] = await _optional(store.issue_ticket)
            if require_ticket and (scope is None or not receipt or not receipt.get("ticket") or not _shared_on()):
                return None
            if worker and (not op or not _warm_enabled() or not receipt or not receipt.get('ticket') or point != load_network_point(point.restaurant_key,_now()) or point.date != _now().astimezone(_MOSCOW).date()):
                return None
            if before_provider is not None and not await before_provider():return None
            if op and time.monotonic()-op[2]>=10:
                return waiting
            if effective_reader is not None:
                if not op or not _shared_on():return None
                snapshot=await effective_reader()
            else:
                snapshot = await read_network_attendance(restaurant_key=point.restaurant_key,
                                                         authorized_user_ids=authorized_ids, clock=_now,
                                                         **({"attendance_date":attendance_date} if attendance_date is not None else {}),
                                                         **({"expected_point":point} if scope is not None or op else {}),
                                                         **({"propagate_limits":True} if op else {}))
            if receipt is not None and snapshot is not None:
                receipt["source"] = "upstream"
            if op and snapshot is not None and not await _optional(opbudget.finish,op[0],False,0,op[1]):
                return None
        except RosterLimited as exc:
            if op:
                hold,sec=opbudget.backoff(exc.retry_after)
                await _optional(opbudget.finish,op[0],hold,sec,op[1])
            return None
        finally:
            _inflight = None
        _cache[ident] = (tick + _POINT_SECONDS, snapshot)
        return snapshot


def _source_counts(snap):
    # _read returns only after validating totalCount, every page and row.
    # attendanceTypeIds, employeeIds, organization and dates filter server-side.
    return len(snap.rows), len({row["employeeId"] for row in snap.rows})


def _place_fact(fact, indexes, name, position, event, no_plan):
    if no_plan:
        fact["actual_only"].append({"name": name, "position": position, **event})
    elif indexes is schedule_roster._DETACHED_ROLE:
        fact.setdefault("unlinked", []).append({"name": name, "position": position, **event})
    elif len(indexes) > 1:
        # Keep a day-level fact; do not attach it to any one planned interval.
        fact.setdefault("split_day", []).append({"shift_indexes": list(indexes), **event})
    elif indexes:
        fact["planned"].append({"shift_index": indexes[0], **event})
    else:
        fact["outside"].append({"name": name, "position": position, **event})


def _cached_fact(day,restaurant_key,people,hit,*,retry_seconds=None):
    """Project validated positive observations onto this exact current plan."""
    fact={"version":1,"date":day["date"],"restaurant_key":restaurant_key,"state":hit.state,
          "as_of":hit.observed_at.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z"),
          "mapped_only":True}
    if hit.state=="stale" and retry_seconds is not None:
        fact["retry_after_seconds"]=retry_seconds
    if hit.state in ("ready","stale"):
        no_plan=day["shifts"] is None
        if no_plan:
            fact.update(actual_only=[])
        else:
            fact.update(planned=[],outside=[])
        for row in sorted(hit.facts,key=lambda x:(x.started_at,x.user_id)):
            indexes,employee=people[row.user_id]
            local=row.started_at.astimezone(_MOSCOW)
            event={"arrived_minute":local.hour*60+local.minute}
            if row.ended_at is not None:
                end=row.ended_at.astimezone(_MOSCOW)
                event["closed_minute"]=end.hour*60+end.minute
            _place_fact(fact,indexes,employee["full_name"],employee["position"],event,no_plan)
    return fact


class CachedDayUnavailable(RuntimeError):
    """Technical unavailability, never a partial day or cached fact response."""


async def cached_day_only(account,session_key,restaurant_key,*,entry=False):
    """No provider/claim/measurement; current-day DTO with exact ACL + scope recheck."""
    def settings():
        return (os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED")=="1",
                os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED")=="1",_shared_on())
    flags=settings()
    now=_now()
    day=now.astimezone(_MOSCOW).date()
    def configured(clock):
        return load_network_point(restaurant_key,clock) if flags[0] and flags[2] else None
    point=None if entry else configured(now)
    def current(read):
        clock=_now()
        if settings()!=flags or clock.astimezone(_MOSCOW).date()!=day:
            return False
        if entry:
            if read is None or "restaurant_key" not in read[0] or not read[6]:
                return True
            key=read[0]["restaurant_key"]
            actual=load_network_point(key,clock) if flags[0] and flags[2] else None
            return read[5]==actual
        return point==configured(clock)
    async def read_pass(read_snapshot):
        return await _run(partial(schedule_roster.snapshot_day_view,account,session_key,
                                  restaurant_key,day,point,_now(),read_snapshot=read_snapshot,
                                  coverage_hint=flags[0] and flags[2],
                                  **({"entry":flags[0] and flags[2]} if entry else {})))
    def hint(payload,viewer,scope=None):
        fact_state=(payload.get('day',{}).get('attendance') or {}).get('state')
        if viewer and scope is not None and fact_state not in ('ready','empty') and os.getenv('WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED')=='1':
            from routes.schedule_iiko_refresh_day import enabled as refresh_enabled
            if refresh_enabled():payload['attendance_refresh_day_available']=True
        if viewer and (flags[0] or flags[1]):
            # Unknown effective map is a capability problem, not an instruction
            # to retry via the older static-only provider.
            if not (scope is None and fact_state=="unavailable"):
                payload["attendance_refresh_available"]=True
            if flags[0]:
                payload["history_available"]=True
        return payload
    try:
        initial=await read_pass(True)
        if not current(initial):
            raise CachedDayUnavailable()
        if initial is None:
            return None
        payload,viewer,scope,people,hit=initial[:5]
        # A miss contains only the freshly authorized day. No additional DB round
        # trip is needed to tell the client to use its existing protected refresh.
        if (scope is None or hit is None or hit.state not in ("ready","empty","stale")
                or (hit.state=="stale" and not hit.facts)):
            return hint(payload,viewer,scope)
        # Read the latest generation again inside the compact revalidation pass;
        # do not paint an older empty/positive generation if a writer superseded it.
        latest=await read_pass(True)
        if not current(latest):
            raise CachedDayUnavailable()
        if latest is None:
            return None
        next_payload,next_viewer,next_scope,next_people,hit=latest[:5]
        if (hit is None or hit.state not in ("ready","empty","stale") or
                (hit.state=="stale" and not hit.facts)):
            return hint(next_payload,next_viewer,next_scope)
        clock=_now()
        min_age=store.FRESH if hit.state=="stale" else timedelta(0)
        max_age=store.RETENTION if hit.state=="stale" else store.FRESH
        if (not next_viewer or scope!=next_scope or people!=next_people
                or payload!=next_payload
                or not min_age <= clock-hit.observed_at < max_age
                or clock.astimezone(_MOSCOW).date()!=hit.observed_at.astimezone(_MOSCOW).date()):
            return hint(next_payload,next_viewer,next_scope)
        next_payload["day"]["attendance"]=_cached_fact(next_payload["day"],next_payload["restaurant_key"],next_people,hit)
        return hint(next_payload,next_viewer,next_scope)
    except (DatabaseError,ValueError):
        raise CachedDayUnavailable() from None


async def annotate_network_week(account, session_key, restaurant_key, point, *,
                                attendance_date=None, which="current", coverage=None,
                                snapshot_only=False, allow_stale=False):
    """Private server data remains private; only claims matching the latest plan leave."""
    requested = tuple(uid for uid, _ in point.employees)
    # Private out-parameter: never splice point/identities/rows into the public week.
    def measure(source, eligible, upstream=None, projected=None, rows=None):
        if coverage is not None:
            coverage["sample"] = (point, {"source":source, "configured":len(requested),
                                          "eligible":eligible, "upstream_distinct":upstream,
                                          "projected":projected, "upstream_rows":rows})

    def config():
        return load_network_point(restaurant_key, _now(), attendance_date=attendance_date)

    async def scoped_week():
        return await _run(schedule_roster.network_week, account, session_key, restaurant_key,
                          requested, which, attendance_date, True)

    day_label = point.date.isoformat()
    try:
        before = await scoped_week()
        if before is None:
            note_network_diagnostic("schedule_scope_changed")
            return None
        original_day = next((day for day in before[0]["days"] if day["date"] == day_label), None)
        if original_day is None:
            return before[0]
        authorized = _active(before[1])
        if not authorized:
            note_network_diagnostic("no_eligible_mapped_worker")
            _note_coverage(restaurant_key, len(requested), 0, -1, 0)
            measure("not_requested", 0)
            return before[0]
        if point != config():
            return before[0]
        scope, hit, stale, receipt = None, None, None, {}
        retry_seconds = None
        async def privileged():
            try:
                return await _run(partial(schedule_roster.private_iiko_viewer, account, session_key,
                                          require_superadmin=True))
            except DatabaseError:
                return False
        if _shared_on() and point.valid_through is not None and await privileged():
            try:
                scope = store.scope_from_point(point, authorized)
            except ValueError:
                scope = None
            if scope is not None:
                candidate = await _optional(store.read, scope, _now())
                if candidate is not None and candidate.state in ("ready", "empty"):
                    hit = candidate
                elif candidate is not None and candidate.state == "stale" and candidate.facts and (snapshot_only or allow_stale):
                    stale = candidate
                    if snapshot_only:
                        hit = stale
        if hit is not None or snapshot_only:
            snap = None
        elif scope is not None:
            snap = await _snapshot(point, authorized, _now(), attendance_date, scope=scope, receipt=receipt)
        else:
            snap = await _snapshot(point, authorized, _now(), attendance_date, receipt=receipt)
        if allow_stale and stale is not None and hit is None:
            if isinstance(snap, _Waiting):
                retry_seconds = snap.retry_after_seconds
                hit = stale
            elif snap is None or snap.state(_now()) == "unavailable":
                hit = stale
        after = await scoped_week()
        if after is None:
            note_network_diagnostic("schedule_scope_changed")
            return None
    except DatabaseError:
        # Never pass back an old allowed list when authorization is uncertain.
        return None
    payload, people = after
    if point != config() or (attendance_date is None and payload["today"] != day_label):
        return payload
    day = next((day for day in payload["days"] if day["date"] == day_label), None)
    if day is None or (day["shifts"] is None) != (original_day["shifts"] is None):
        note_network_diagnostic("published_selected_day_missing" if attendance_date is not None
                                else "published_today_missing")
        return payload
    plan_unavailable = day["shifts"] is None
    fact = {"version":1,"date":day["date"],"restaurant_key":restaurant_key,"state":"unavailable"}
    if hit is not None and authorized == _active(people):
        if not await privileged():
            return payload
        now = _now()
        min_age = store.FRESH if hit.state == "stale" else timedelta(0)
        max_age = store.RETENTION if hit.state == "stale" else store.FRESH
        if (not _shared_on() or point != config()
                or not min_age <= now - hit.observed_at < max_age
                or now.astimezone(_MOSCOW).date() != hit.observed_at.astimezone(_MOSCOW).date()):
            return payload
        day["attendance"] = _cached_fact(day,restaurant_key,people,hit,retry_seconds=retry_seconds)
        # Retained positives are explicitly old; never report them as current coverage.
        if hit.state == "stale":
            return payload
        rows, upstream = hit.source_counts or (None,None)
        measure("shared_cache", len(authorized), upstream, len(hit.facts), rows)
        _note_coverage(restaurant_key, len(requested), len(authorized), -1, len(hit.facts))
        note_network_diagnostic("fact_ready" if hit.state == "ready" else "fact_empty")
        return payload
    if snapshot_only:
        return payload
    valid_input = False
    if isinstance(snap, _Waiting):
        if authorized == _active(people):
            fact.update(state="waiting", retry_after_seconds=snap.retry_after_seconds)
        snap = None
    if snap is not None and authorized == _active(people):
        now = _now()
        state = snap.state(now)
        if state in ("empty", "ready"):
            valid_input = True
            fact["as_of"] = snap.fetched_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            if state == "empty":
                fact.update(state="empty", mapped_only=True)
            else:
                remote = dict(point.employees)
                mapped = tuple(ScopedEmployee(uid, restaurant_key, remote[uid], people[uid][1]["full_name"],
                                               people[uid][1]["position"]) for uid in authorized)
                arrivals = confirmed_arrivals(
                    now=now, roster_date=point.date, restaurant_key=restaurant_key,
                    iiko_organization_id=point.organization_id, fetched_at=snap.fetched_at,
                    complete=True, records=snap.rows, employees=mapped, work_type_ids=point.attendance_types,
                    published_shift_user_ids=tuple(uid for uid in authorized if people[uid][0]),
                    historical=point.date < now.astimezone(_MOSCOW).date(),
                )
                if arrivals:
                    if plan_unavailable:
                        fact.update(state="ready", mapped_only=True, actual_only=[])
                    else:
                        fact.update(state="ready", mapped_only=True, planned=[], outside=[])
                    for arrival in arrivals:
                        indexes = people[arrival.user_id][0]
                        event = {"arrived_minute":60 * arrival.arrived_at.hour + arrival.arrived_at.minute}
                        if arrival.closed_at is not None:
                            event["closed_minute"] = 60 * arrival.closed_at.hour + arrival.closed_at.minute
                        _place_fact(fact, indexes, arrival.name, arrival.position, event, plan_unavailable)
    ticket = receipt.get("ticket")
    if scope is not None:
        # Even a live fallback in a shared request must not outlive the private gate.
        if not await privileged() or not _shared_on() or point != config():
            return payload
        if (ticket and authorized == _active(people)
                and fact["state"] in ("ready","empty")):
            empty = fact["state"] == "empty"
            facts = () if empty else tuple(store.Fact(a.user_id,a.arrived_at,a.closed_at) for a in arrivals)
            until = datetime.combine(point.valid_through + timedelta(days=1),daytime.min,tzinfo=_MOSCOW)
            published = await _optional(store.publish,scope,*ticket,snap.fetched_at,until,facts,
                                        verified_empty=empty,complete=True,source_counts=_source_counts(snap))
            if published:
                await _optional(store.prune)
            if not await privileged() or not _shared_on() or point != config():
                return payload
    day["attendance"] = fact
    rows, upstream = (None,-1) if snap is None else _source_counts(snap)
    projected = sum(len(fact.get(key, ())) for key in ("planned", "outside", "actual_only", "split_day", "unlinked"))
    if authorized == _active(people):
        source = receipt.get("source") if valid_input else None
        if source in ("upstream", "local_cache"):
            measure(source, len(authorized), upstream, projected, rows)
        else:
            measure("waiting" if fact["state"] == "waiting" else "unavailable", len(authorized))
    _note_coverage(restaurant_key, len(requested), len(authorized), upstream, projected)
    note_network_diagnostic({"unavailable":"fact_unavailable","empty":"fact_empty",
                             "ready":"fact_ready","waiting":"fact_waiting"}[fact["state"]])
    return payload


async def core_counts():
    """Private, count-only; never start a refresh, claim a budget or load attendance rows."""
    names = {"shared":"WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED",
             "gate":"WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED",
             "hold":"WOKKER_IIKO_ACCOUNT_HOLD_ENABLED",
             "warm":"WOKKER_IIKO_ROSTER_WARMUP_ENABLED"}
    def current():
        return {k:os.getenv(v) == "1" for k,v in names.items()}, os.getenv("WOKKER_IIKO_ROSTER_OPERATION_SCOPE", "")
    flags, raw = current()
    count = None
    try:
        group = UUID(raw)
    except (ValueError,TypeError):
        pass
    else:
        try:
            count = await _run(_store_call, opbudget.point_count, group)
        except DatabaseError:
            pass
    if (flags, raw) != current():
        return None
    # Snapshots are keyed by authorized per-date revisions, not by operation
    # group. Counting arbitrary fresh point keys would falsely certify the network.
    return {**flags, "allowed_points":count, "fresh_points":None}


def _warm_enabled():
    return all(os.getenv(k)=='1' for k in ('WOKKER_IIKO_ROSTER_WARMUP_ENABLED','WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED','WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED','WOKKER_IIKO_ACCOUNT_HOLD_ENABLED'))

def _warm_skip(reason):
    note_network_diagnostic(reason)
    return False


async def warm_point(key):
    if not _warm_enabled():return False
    def current():return load_network_point(key,_now())
    # Diagnose only the initial validation with existing fixed, redacted codes.
    # No extra config read, eligibility query, provider request or retry.
    reasons=[]
    def record(reason):
        if type(reason) is str and reason in _DIAGNOSTIC_CODES:
            reasons.append(reason)
            note_network_diagnostic(reason)
    point=load_network_point(key,_now(),diagnostic=record)
    if point is None or point.valid_through is None or point.date!=_now().astimezone(_MOSCOW).date():
        if point is None:
            code=_WARM_POINT_REASONS.get(reasons[-1] if reasons else "", "warmup_point_unavailable_unknown")
        elif point.valid_through is None:
            code="warmup_point_unavailable_validity_missing"
        else:
            code="warmup_point_unavailable_date_changed"
        note_network_diagnostic(code)
        return _warm_skip("warmup_point_unavailable")
    ids=await _run(schedule_roster.service_eligible_ids,point)
    if not ids:return _warm_skip("warmup_no_eligible")
    if point!=current() or not _warm_enabled():return _warm_skip("warmup_scope_changed")
    scope=store.scope_from_point(point,ids)
    old=await _optional(store.read,scope,_now())
    if old is None:return _warm_skip("warmup_cache_unavailable")
    if old.state in ('ready','empty'):return False
    receipt={}
    snap=await _snapshot(point,ids,_now(),scope=scope,receipt=receipt,worker=True)
    if isinstance(snap,_Waiting):return _warm_skip("warmup_waiting")
    if not receipt.get('ticket') or snap is None:
        return _warm_skip("warmup_source_unavailable")
    now=_now();state=snap.state(now)
    if state not in ('ready','empty'):return _warm_skip("warmup_source_unavailable")
    if current()!=point or not _warm_enabled():return _warm_skip("warmup_scope_changed")
    remote=dict(point.employees)
    mapped=tuple(ScopedEmployee(i,key,remote[i],'worker','position') for i in ids)
    arrivals=confirmed_arrivals(now=now,roster_date=point.date,restaurant_key=key,
        iiko_organization_id=point.organization_id,fetched_at=snap.fetched_at,complete=True,
        records=snap.rows,employees=mapped,work_type_ids=point.attendance_types,published_shift_user_ids=(),historical=False)
    facts=tuple(store.Fact(a.user_id,a.arrived_at,a.closed_at) for a in arrivals)
    if (state=='empty') != (not facts):return _warm_skip("warmup_projection_mismatch")
    end=datetime.combine(point.valid_through+timedelta(days=1),daytime.min,tzinfo=_MOSCOW)
    if ids!=await _run(schedule_roster.service_eligible_ids,point) or not _warm_enabled() or current()!=point:
        return _warm_skip("warmup_scope_changed")
    published=await _optional(store.publish,scope,*receipt['ticket'],snap.fetched_at,end,facts,verified_empty=state=='empty',complete=True,source_counts=_source_counts(snap)) is True
    if not published:return _warm_skip("warmup_publish_failed")
    note_network_diagnostic("warmup_published")
    return True


async def _warm_tick(last):
    if not _warm_enabled():return last
    group=UUID(os.getenv('WOKKER_IIKO_ROSTER_OPERATION_SCOPE',''))
    account=UUID(os.getenv('WOKKER_IIKO_ACCOUNT_HOLD_SCOPE',''))
    keys=await _optional(opbudget.warm_keys,group,account)
    await _optional(store.prune,50)
    if keys is None:
        note_network_diagnostic("warmup_worklist_unavailable")
        return last
    if not keys:
        note_network_diagnostic("warmup_no_due")
        return last
    key=next((k for k in keys if k>last),keys[0])
    try:await warm_point(key)
    except (DatabaseError,ValueError,TypeError):
        note_network_diagnostic("warmup_tick_failed")
    return key

async def roster_warm_context(app):
    async def loop():
        last=''
        while True:
            await asyncio.sleep(35)
            try:last=await _warm_tick(last)
            except (DatabaseError,ValueError,TypeError):
                note_network_diagnostic("warmup_tick_failed")
                continue
    task=asyncio.create_task(loop()) if _warm_enabled() else None
    if task is not None:
        note_network_diagnostic("warmup_started")
    try:yield
    finally:
        if task is not None:
            task.cancel();await asyncio.gather(task,return_exceptions=True)
