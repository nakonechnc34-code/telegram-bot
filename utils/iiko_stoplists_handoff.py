"""Transport-free candidate handoff from the future common iiko core (OFF).

This validates only normalized shapes and approved Cloud scope, not the
authenticity of producer data. The core-owned role/ledger and independent
freshness proof must be checked by the host inside the publication transaction.
There is no credential, provider, database, startup or notification here.
"""
from dataclasses import dataclass

from utils.iiko_stoplists_adapter import Plan, Snapshot, reconcile_inputs
from utils.iiko_stoplists_source import Scope, SourceError, _aware, _uuid


@dataclass(frozen=True)
class Batch:
    status: str
    expected: int = 0
    candidates: int = 0
    freshness_proven: int = 0
    snapshot: Snapshot | None = None


def central_candidate(snapshot, *, approved_plan, now, enabled=False):
    """Adapt an already-normalized Cloud candidate, never fetch or mint proof.

    The approved Plan is a separately qualified typed Cloud namespace, not
    Sales Department.Id and not inferred from a restaurant display name.
    Missing/failed groups may be present as unknown; no false removal.
    """
    if enabled is not True:
        return Batch("disabled")
    try:
        now = _aware(now)
        if (type(approved_plan) is not Plan or not approved_plan.valid(now)
                or not approved_plan.expected_scopes):
            raise SourceError("scope_unqualified")
        orgs = dict(approved_plan.organizations)
        expected = set(approved_plan.expected_scopes)
        if (len(set(orgs.values())) != len(orgs)
                or {s.organization_id for s in expected} != set(orgs)
                or len({s.terminal_group_id for s in expected}) != len(expected)):
            raise SourceError("scope_unqualified")
        if type(snapshot) is not Snapshot:
            raise SourceError("snapshot_unavailable")
        if (type(snapshot.requested) is not tuple
                or type(snapshot.groups) is not tuple
                or type(snapshot.terminal_candidates) is not tuple
                or type(snapshot.organization_exceptions) is not tuple):
            raise SourceError("scope_changed")
        if _uuid(snapshot.correlation_id) != snapshot.correlation_id:
            raise SourceError("snapshot_unavailable")
        requested = dict(snapshot.requested)
        candidates = set(snapshot.terminal_candidates)
        groups = dict(snapshot.groups)
        exceptions = set(snapshot.organization_exceptions)
        if (len(requested) != len(snapshot.requested)
                or requested != {s: orgs[s.organization_id] for s in expected}
                or len(groups) != len(snapshot.groups)
                or len(candidates) != len(snapshot.terminal_candidates)
                or not set(groups) <= expected
                or not candidates <= {s for s, rows in groups.items() if rows is not None}
                or any(type(s) is not Scope for s in (*groups, *candidates))
                or len(exceptions) != len(snapshot.organization_exceptions)
                or not exceptions <= set(orgs)):
            raise SourceError("scope_changed")
        reconcile_inputs(snapshot, (), current_plan=approved_plan, now=now)
        # Candidate only. Do not copy freshness, authorize publication, claim
        # source scope, make a proof from a successful HTTP response, or send.
        return Batch("freshness_unverified",len(expected),len(candidates),0,snapshot)
    except SourceError as e:
        return Batch(str(e))
    except (ValueError,TypeError,AttributeError,KeyError):
        return Batch("snapshot_unavailable")
