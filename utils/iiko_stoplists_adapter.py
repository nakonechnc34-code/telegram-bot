"""Read-only stop-list acquisition rehearsal, never wired to a runtime entry point.

The trusted host must supply a separately approved credential-owning transport and
transactional shared account/method gates. This module has no network or secrets.
One advance performs at most one bounded mock/provider operation; no internal retry.
"""
import asyncio
import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from uuid import UUID

from utils.iiko_roster_sync_budget import Limited, budget_read
from utils.iiko_stoplists_source import (
    Scope, SourceError, _array, _aware, _entries, _field, _response_groups, _uuid,
)


class Method(Enum):
    ORGANIZATIONS = "/api/1/organizations"
    GROUPS = "/api/1/terminal_groups"
    ALIVE = "/api/1/terminal_groups/is_alive"
    STOP_LISTS = "/api/1/stop_lists"


_METHOD_BUCKET = {
    Method.ORGANIZATIONS: "dictionaries",
    Method.GROUPS: "dictionaries",
    Method.ALIVE: "pos_availability",
    Method.STOP_LISTS: "stoplists",
}
MAX_ORGS = 50
MAX_GROUPS = 500
MAX_BYTES = 4 * 1024 * 1024
MAX_RUN_AGE = timedelta(minutes=10)
MAX_PROOF_AGE = timedelta(minutes=2)


@dataclass(frozen=True)
class Plan:
    # Only independently approved *whole* organizations. If several WOKKER
    # restaurants share one organization, first qualify an explicit group mapping;
    # the caller must not guess based on a display name or pass an ambiguous org.
    organizations: tuple[tuple[str, str], ...]  # provider organization UUID, WOKKER restaurant key
    expected_scopes: tuple[Scope, ...]  # previously approved groups; absent remains unknown
    authority_revision: str  # opaque server-side revision, not a token
    valid_until: datetime

    def valid(self, now):
        try:
            if (type(self.organizations) is not tuple or not self.organizations
                    or len(self.organizations) > MAX_ORGS
                    or type(self.expected_scopes) is not tuple or len(self.expected_scopes) > MAX_GROUPS
                    or self.valid_until < now
                    or type(self.authority_revision) is not str or not self.authority_revision
                    or len(self.authority_revision) > 128):
                return False
            orgs = {}
            for pair in self.organizations:
                if type(pair) is not tuple or len(pair) != 2:
                    return False
                org, key = pair
                if (org != _uuid(org) or org in orgs or type(key) is not str
                        or not key.strip() or len(key) > 128):
                    return False
                orgs[org] = key
            return (len(set(self.expected_scopes)) == len(self.expected_scopes)
                    and all(type(scope) is Scope and scope.organization_id in orgs
                            for scope in self.expected_scopes))
        except (ValueError, TypeError, AttributeError):
            return False


@dataclass(frozen=True)
class BrokerProof:
    # Opaque account and budget group identifiers, never authentication values.
    account: UUID
    dictionaries: UUID
    pos_availability: UUID
    stoplists: UUID
    authorized_plan: Plan
    shared_coordination_verified: bool = False
    credential_owner_verified: bool = False

    def valid(self, plan):
        ids = (self.account, self.dictionaries, self.pos_availability, self.stoplists)
        return (all(type(x) is UUID and bool(x.int) for x in ids)
                and len(set(ids)) == 4 and self.authorized_plan == plan
                and self.shared_coordination_verified is True
                and self.credential_owner_verified is True)


@dataclass(frozen=True)
class Reply:
    status: int
    payload: object
    byte_count: int
    retry_after_seconds: int | float | None = None


@dataclass(frozen=True)
class Snapshot:
    authority_plan: Plan
    correlation_id: str
    observed_at: datetime
    requested: tuple[tuple[Scope, str], ...]
    terminal_candidates: tuple[Scope, ...]  # available, explicit valid group response; not proof of freshness
    # Sanitized immutable data; None means malformed group, not empty.
    groups: tuple[tuple[Scope, tuple | None], ...]
    organization_exceptions: tuple[str, ...]


@dataclass(frozen=True)
class FreshnessProof:
    # Only from a separately approved trusted source verifier; never from an HTTP
    # success, a StopListUpdate signal, isAlive, caller input, or this parser.
    scope: Scope
    correlation_id: str
    observed_at: datetime
    confirmed_at: datetime
    valid_until: datetime
    source_verified: bool = False
    complete: bool = False


@dataclass(frozen=True)
class State:
    plan: Plan
    proof: BrokerProof
    started_at: datetime
    method: Method | None
    discovered_orgs: tuple[str, ...] = ()
    groups: tuple[Scope, ...] = ()
    sleeping: tuple[Scope, ...] = ()
    alive: tuple[Scope, ...] = ()
    snapshot: Snapshot | None = None
    halted: bool = False


@dataclass(frozen=True)
class Step:
    status: str
    state: State | None


def start(plan, proof, *, enabled=False, clock=lambda: datetime.now(timezone.utc)):
    if enabled is not True:
        return Step("disabled", None)
    now = _aware(clock())
    if (type(plan) is not Plan or not plan.valid(now)
            or type(proof) is not BrokerProof or not proof.valid(plan)):
        return Step("unqualified", None)
    return Step("ready", State(plan, proof, now, Method.ORGANIZATIONS))


def _correlation(payload):
    return _uuid(_field(payload, "correlationId"))


def _orgs(payload, expected):
    _correlation(payload)
    seen = set()
    for row in _array(_field(payload, "organizations"), MAX_ORGS):
        org = _uuid(_field(row, "id"))
        if org not in expected or org in seen:
            raise SourceError("unexpected_organization")
        seen.add(org)
    return tuple(sorted(seen))


def _groups(payload, expected):
    _correlation(payload)
    all_scopes = set()
    collected = []
    for field in ("terminalGroups", "terminalGroupsInSleep"):
        scopes, orgs = set(), set()
        for wrapper in _array(_field(payload, field), MAX_ORGS):
            org = _uuid(_field(wrapper, "organizationId"))
            if org not in expected or org in orgs:
                raise SourceError("unexpected_organization")
            orgs.add(org)
            for raw in _array(_field(wrapper, "items"), MAX_GROUPS):
                scope = Scope(org, _field(raw, "id"))
                if _uuid(_field(raw, "organizationId")) != org or scope in all_scopes:
                    raise SourceError("unexpected_group")
                scopes.add(scope)
                all_scopes.add(scope)
                if len(all_scopes) > MAX_GROUPS:
                    raise SourceError("group_limit")
        collected.append(tuple(sorted(scopes, key=_scope_key)))
    # Terminal IDs are documented UUIDs. Reject collisions, as request carries
    # two independent lists of organizations and terminal group IDs.
    if len({s.terminal_group_id for s in all_scopes}) != len(all_scopes):
        raise SourceError("ambiguous_group_id")
    return collected


def _scope_key(scope):
    return (scope.organization_id, scope.terminal_group_id)


def _alive(payload, scopes):
    _correlation(payload)
    seen, alive = set(), set()
    for raw in _array(_field(payload, "isAliveStatus"), MAX_GROUPS):
        scope = Scope(_field(raw, "organizationId"), _field(raw, "terminalGroupId"))
        status = _field(raw, "isAlive")
        if scope not in scopes or scope in seen or type(status) is not bool:
            raise SourceError("invalid_availability")
        seen.add(scope)
        if status:
            alive.add(scope)
    return tuple(sorted(alive, key=_scope_key))


def _valid_state(state):
    if (state.method is not None and type(state.method) is not Method
            or state.method is not None and state.snapshot is not None
            or any(type(x) is not tuple for x in
                   (state.discovered_orgs, state.groups, state.sleeping, state.alive))):
        return False
    allowed = {org for org, _ in state.plan.organizations}
    orgs = set(state.discovered_orgs)
    groups, sleeping, alive = set(state.groups), set(state.sleeping), set(state.alive)
    all_scopes = groups | sleeping
    return (len(orgs) == len(state.discovered_orgs) and orgs <= allowed
            and len(groups) == len(state.groups) and len(sleeping) == len(state.sleeping)
            and len(alive) == len(state.alive) and not groups & sleeping and alive <= groups
            and len(all_scopes | set(state.plan.expected_scopes)) <= MAX_GROUPS
            and all(type(s) is Scope and s.organization_id in orgs for s in all_scopes)
            and len({s.terminal_group_id for s in all_scopes}) == len(all_scopes)
            and (state.method is not Method.GROUPS or bool(orgs))
            and (state.method not in (Method.ALIVE, Method.STOP_LISTS) or bool(groups))
            and (state.method is not Method.STOP_LISTS or bool(alive)))


def _query(state):
    if state.method is Method.ORGANIZATIONS:
        return {"organizationIds": [org for org, _ in state.plan.organizations],
                "returnAdditionalInfo": False, "includeDisabled": False}
    if state.method is Method.GROUPS:
        return {"organizationIds": list(state.discovered_orgs), "includeDisabled": False}
    scopes = state.groups if state.method is Method.ALIVE else state.alive
    if not scopes:
        raise SourceError("empty_scope")
    body = {"organizationIds": sorted({x.organization_id for x in scopes})}
    if state.method is Method.ALIVE:
        body["terminalGroupIds"] = [s.terminal_group_id for s in scopes]
    elif state.method is Method.STOP_LISTS:
        body["terminalGroupsIds"] = [s.terminal_group_id for s in scopes]
        body["returnSize"] = True
    else:
        raise SourceError("invalid_operation")
    return body


def _snapshot(state, payload, now):
    requested_scopes = set(state.plan.expected_scopes) | set(state.groups) | set(state.sleeping)
    if len(requested_scopes) > MAX_GROUPS:
        raise SourceError("group_limit")
    mapping = dict(state.plan.organizations)
    # Zero available terminals deliberately means no read and no snapshot.
    # An empty *returned* stop-list group is distinct from a missing response.
    raw_groups = _response_groups(payload, frozenset(state.alive))
    qualified_candidates, sanitized = [], []
    for scope, raw in raw_groups.items():
        try:
            entries = tuple(_entries(raw).values())
        except SourceError:
            entries = None
        if entries is not None:
            qualified_candidates.append(scope)
        sanitized.append((scope, entries))
    discovered_orgs_with_groups = {s.organization_id for s in state.groups}
    exceptions = tuple(sorted(set(mapping) - discovered_orgs_with_groups))
    return Snapshot(state.plan, _correlation(payload), now,
                    tuple((scope, mapping[scope.organization_id])
                          for scope in sorted(requested_scopes, key=_scope_key)),
                    tuple(sorted(qualified_candidates, key=_scope_key)),
                    tuple(sorted(sanitized, key=lambda x: _scope_key(x[0]))), exceptions)


def _apply_reply(state, reply, now):
    if state.method is Method.ORGANIZATIONS:
        orgs = _orgs(reply, {x[0] for x in state.plan.organizations})
        return replace(state, method=Method.GROUPS if orgs else None,
                       discovered_orgs=orgs)
    if state.method is Method.GROUPS:
        groups, sleeping = _groups(reply, set(state.discovered_orgs))
        # Also bound retained scope count before creating any next request.
        if len(set(groups) | set(sleeping) | set(state.plan.expected_scopes)) > MAX_GROUPS:
            raise SourceError("group_limit")
        return replace(state, method=Method.ALIVE if groups else None,
                       groups=groups, sleeping=sleeping)
    if state.method is Method.ALIVE:
        alive = _alive(reply, set(state.groups))
        return replace(state, method=Method.STOP_LISTS if alive else None, alive=alive)
    if state.method is Method.STOP_LISTS:
        return replace(state, method=None, snapshot=_snapshot(state, reply, now))
    raise SourceError("invalid_operation")


async def advance(state, *, enabled=False, resolve_proof, check_account, record_account_hold,
                  claim, finish, transport, clock=lambda: datetime.now(timezone.utc)):
    """Trusted callbacks only, all mockable; do not register or instantiate a client.

    resolve_proof reauthorizes the exact current plan and credential/budget owner.
    check_account returns exactly True iff the shared pre-provisioned account gate
    is healthy and not paused. record_account_hold persists the shared 429 feedback.
    claim/finish must be the same committed gate protocol as existing budget_read.
    transport receives exactly one enumerated, bounded read method and JSON body;
    the approved credential owner (not this module) supplies a reused token, bounds
    raw bytes/decompression and handles timeouts/redirects. No auth call here.
    """
    if enabled is not True:
        return Step("disabled", state)
    if type(state) is not State or state.halted:
        return Step("halted", state)

    async def current():
        now = _aware(clock())
        age = now - state.started_at
        if (age < timedelta() or age > MAX_RUN_AGE or not state.plan.valid(now)
                or not state.proof.valid(state.plan) or not _valid_state(state)):
            return False
        resolved = await asyncio.wait_for(resolve_proof(), timeout=3)
        return (type(resolved) is BrokerProof and resolved == state.proof
                and await asyncio.wait_for(check_account(state.proof.account), timeout=3) is True)

    try:
        if not await current():
            return Step("unqualified", replace(state, halted=True))
        if state.method is None:
            return Step("snapshot_ready" if state.snapshot is not None else "no_confirmed_groups", state)
        body = _query(state)
        scope = getattr(state.proof, _METHOD_BUCKET[state.method])
        coordination_failed = False
        revoked = False
        http_status = 0

        async def provider():
            nonlocal coordination_failed, revoked, http_status
            if not await current():
                revoked = True
                raise OSError("permission_changed")
            reply = await transport(state.method, body)
            if type(reply) is not Reply or type(reply.status) is not int:
                raise OSError("invalid_transport")
            http_status = reply.status
            if http_status == 429:
                retry = reply.retry_after_seconds
                if (type(retry) not in (int, float) or retry < 0
                        or (type(retry) is float and not math.isfinite(retry))):
                    retry = None
                try:
                    coordination_failed = not (
                        await asyncio.wait_for(record_account_hold(state.proof.account, retry),
                                               timeout=3) is True)
                except Exception:
                    # DB/transport coordination failures must not leak external
                    # exception details or bypass the method hold. CancelledError
                    # still propagates (BaseException); the lease remains held.
                    coordination_failed = True
                raise Limited(retry)
            if (http_status != 200 or type(reply.byte_count) is not int
                    or not 1 <= reply.byte_count <= MAX_BYTES):
                raise OSError("response_unavailable")
            return reply.payload

        async def admitted(*args):
            return await asyncio.wait_for(claim(*args), timeout=3) is True

        async def finished(*args):
            return await asyncio.wait_for(finish(*args), timeout=3) is True

        outcome, data = await budget_read(scope, enabled=True, claim=admitted,
                                          finish=finished, provider=provider)
        if coordination_failed:
            return Step("account_hold_unconfirmed", replace(state, halted=True))
        if outcome != "ready":
            if revoked:
                return Step("unqualified", replace(state, halted=True))
            if outcome == "waiting":
                return Step("waiting", state)  # caller may resume only after normal gate delay
            if outcome == "limited":
                return Step("rate_limited", replace(state, halted=True))  # require requalification
            return Step("permission_denied" if http_status in (401, 403) else "unavailable",
                        replace(state, halted=True))
        if not await current():
            return Step("unqualified", replace(state, halted=True))
        updated = _apply_reply(state, data, _aware(clock()))
        if updated.method is None:
            return Step("snapshot_ready" if updated.snapshot is not None else "no_confirmed_groups", updated)
        return Step("ready", updated)
    except Exception:
        # Trusted adapter implementations can raise DB/driver-specific exceptions.
        # Fail closed with a fixed reason; never expose tokens or payload in errors.
        # Task cancellation is not swallowed.
        return Step("unavailable", replace(state, halted=True))


def reconcile_inputs(snapshot, proofs=(), *, current_plan, now):
    """Output kwargs for pure reconcile; without exact independent proofs ALL are held.

    The caller must revalidate current plan/authority and pass only proofs from
    the trusted verifier within the same publication transaction. This helper
    checks binding, not authenticity. Supplied proofs do not escape the allowed
    groups. No proofs are synthesized from isAlive or from the response metadata.
    """
    now = _aware(now)
    if type(snapshot) is not Snapshot:
        raise SourceError("snapshot_unavailable")
    if type(current_plan) is not Plan or not current_plan.valid(now) or current_plan != snapshot.authority_plan:
        raise SourceError("authority_changed")
    observed = _aware(snapshot.observed_at)
    if observed > now or now-observed > MAX_PROOF_AGE:
        raise SourceError("snapshot_stale")
    requested = dict(snapshot.requested)
    seen, proven = set(), set()
    if type(proofs) not in (list, tuple) or len(proofs) > MAX_GROUPS:
        raise SourceError("proof_mismatch")
    for proof in proofs:
        if (type(proof) is not FreshnessProof or proof.scope in seen
                or proof.scope not in snapshot.terminal_candidates
                or proof.correlation_id != snapshot.correlation_id
                or _aware(proof.observed_at) != observed):
            raise SourceError("proof_mismatch")
        seen.add(proof.scope)
        confirmed, expires = _aware(proof.confirmed_at), _aware(proof.valid_until)
        if (proof.source_verified is True and proof.complete is True
                and observed <= confirmed <= now <= expires
                and expires <= observed + MAX_PROOF_AGE):
            proven.add(proof.scope)

    organizations = {}
    for scope, entries in snapshot.groups:
        items = None if entries is None else [
            {"productId": e.key.product_id, "sizeId": e.key.size_id,
             "balance": e.balance,
             "dateAdd": None if e.date_add is None else e.date_add.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]}
            for e in entries
        ]
        organizations.setdefault(scope.organization_id, []).append(
            {"terminalGroupId": scope.terminal_group_id, "items": items})
    payload = {"correlationId": snapshot.correlation_id,
               "terminalGroupStopLists": [
                   {"organizationId": key, "items": groups}
                   for key, groups in organizations.items()]}
    return {"payload": payload, "requested": requested,
            "proven_live_complete": frozenset(proven), "observed_at": observed,
            "return_size": True}
