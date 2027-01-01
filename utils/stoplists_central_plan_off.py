"""OFF owner-draft routing and central collection intent, not a scheduler.

Inputs must already come from a separately authorized owner/read-only
catalog and protected central ledger view. No credentials, IO, DB query,
calendar jobs, token, or sender. A planning result can never activate work.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

from routes.stoplists_draft import validate_plan
from utils.iiko_stoplists_adapter import Plan
from utils.stoplists_schedule_preview import _route, planned_summary_slot
from utils.iiko_stoplists_source import _aware

DESIRED_POLL_SECONDS = 300
CORE_MIN_BUCKET_SECONDS = 600
REQUIRED_BUCKETS = ("dictionary", "availability", "stoplists")
CORE_READ_METHODS = (
    ("/api/1/organizations","dictionary"),
    ("/api/1/terminal_groups","dictionary"),
    ("/api/1/terminal_groups/is_alive","availability"),
    ("/api/1/stop_lists","stoplists"),
)


@dataclass(frozen=True)
class CoreGateView:
    """Transport-free mirror; never substitute for protected GateCore locks."""
    held: bool
    stopped: bool
    account_not_before: datetime
    bucket_not_before: tuple[tuple[str, datetime], ...]
    previous_observed_at: datetime | None = None


@dataclass(frozen=True)
class Intent:
    reason: str
    planned_routes: int = 0
    monitor_routes: int = 0
    due_summary_routes: int = 0
    target_points: int = 0
    cloud_groups: int = 0
    next_stoplist_not_before: datetime | None = None
    source_plan: Plan | None = None
    activation_allowed: bool = False
    source_calls: int = 0
    sends: int = 0


def plan_central_stoplists(draft_view, points, canonical_active_keys, cloud_plan,
                           gate, now, *, claimed_summary_slots=(), enabled=False):
    """Reuse exact saved plan choices; nothing is edited or activated.

    The central read model receives Cloud scope only, never Telegram
    destinations or draft content. Owner UI keeps original plan rows. Active
    directory is canonical local keys from the independently qualified
    directory; Cloud organization and terminal IDs come from their own
    independently proven namespace. Sales Department.Id is not an input.
    """
    if enabled is not True:
        return Intent("disabled")
    try:
        now = _aware(now)
        if (type(draft_view) is not dict or set(draft_view)!={"drafts","active"}
                or draft_view["active"] is not False
                or type(draft_view["drafts"]) is not list
                or len(draft_view["drafts"])>100
                or type(points) is not list or len(points)>500
                or type(canonical_active_keys) is not tuple
                or any(type(k) is not str or not k or len(k)>128 for k in canonical_active_keys)
                or len(set(canonical_active_keys))!=len(canonical_active_keys)
                or len({p["key"] for p in points})!=len(points)
                or {p["key"] for p in points}!=set(canonical_active_keys)):
            return Intent("directory_or_owner_view_unqualified")
        covered, ids, destinations = set(), set(), set()
        monitor_count = due_count = planned_count = 0
        for row in draft_view["drafts"]:
            if (type(row) is not dict or set(row)!={"id","revision","plan","needs_recheck"}
                    or type(row["revision"]) is not int or row["revision"]<1
                    or row["needs_recheck"] is not False):
                return Intent("saved_plan_needs_recheck")
            rid = _route(row["id"])
            plan = row["plan"]
            validate_plan(plan,points)
            if rid in ids:
                return Intent("duplicate_saved_route")
            ids.add(rid)
            # Original separate modes remain independent. Do not silently
            # alter an old disabled plan; it simply has no collection demand.
            if not (plan["monitor"] or plan["report"]):
                continue
            receiver = (plan["chat"],plan["topic"])
            if receiver in destinations:
                return Intent("duplicate_saved_destination")
            destinations.add(receiver)
            covered.update(plan["restaurants"])
            planned_count+=1
            monitor_count+=int(plan["monitor"])
            due_count+=int(planned_summary_slot(rid,plan,points,now,claimed_summary_slots) is not None)
        counts = dict(planned_routes=planned_count,monitor_routes=monitor_count,
                     due_summary_routes=due_count,target_points=len(covered))
        if not covered:
            return Intent("no_planned_routes",**counts)
        if type(cloud_plan) is not Plan or not cloud_plan.valid(now):
            return Intent("cloud_mapping_unqualified",**counts)
        mapping=dict(cloud_plan.organizations)
        scopes=cloud_plan.expected_scopes
        if (set(mapping.values())!=covered or len(set(mapping.values()))!=len(mapping)
                or {s.organization_id for s in scopes}!=set(mapping)
                or len({s.terminal_group_id for s in scopes})!=len(scopes)):
            return Intent("cloud_mapping_unqualified",**counts)
        counts.update(cloud_groups=len(scopes),source_plan=cloud_plan)
        if type(gate) is not CoreGateView:
            return Intent("core_gate_unqualified",**counts)
        if type(gate.held) is not bool or type(gate.stopped) is not bool:
            return Intent("core_gate_unqualified",**counts)
        if gate.held or gate.stopped:
            return Intent("core_held",**counts)
        if type(gate.bucket_not_before) is not tuple:
            return Intent("core_gate_unqualified",**counts)
        buckets=dict(gate.bucket_not_before)
        if len(buckets)!=len(gate.bucket_not_before) or not set(REQUIRED_BUCKETS)<=set(buckets):
            return Intent("core_bucket_unqualified",**counts)
        # Advisory date only: actual durable admission must check every
        # physical request. Old 5min plan never bypasses 600s core budget.
        # Dictionary cache and availability each have their own separately
        # admitted lifetime; this is just a bound for the next stoplist read.
        earliest=max(now,_aware(gate.account_not_before),_aware(buckets["stoplists"]))
        if gate.previous_observed_at is not None:
            previous=_aware(gate.previous_observed_at)
            if previous>now:
                return Intent("core_clock_unqualified",**counts)
            earliest=max(earliest,previous+timedelta(seconds=max(DESIRED_POLL_SECONDS,CORE_MIN_BUCKET_SECONDS)))
        return Intent("planned_only" if earliest<=now else "core_cooldown",
                      next_stoplist_not_before=earliest,**counts)
    except (ValueError,TypeError,KeyError,AttributeError):
        return Intent("saved_plan_or_mapping_unqualified")
