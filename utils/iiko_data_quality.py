"""Deterministic count reconciliation for one exact source scope/generation.

All counts must have the same unit (e.g. distinct employees or unique receipts).
Callers own scope, freshness, deduplication and proof of disjoint partitions.
A residual is unexplained, not a confirmed absent record or channel allocation.
No I/O, identifiers, rounding, implicit zero or estimates.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class CountReconciliation:
    state: str
    gap: int | None = None


def reconcile_counts(source_count, reported_count):
    """Compare independent control total to a same-unit reported count."""
    if any(type(n) is not int or n < 0 for n in (source_count, reported_count)):
        return CountReconciliation("unmeasured")
    if reported_count > source_count:
        return CountReconciliation("conflict")
    gap = source_count - reported_count
    return CountReconciliation("partial" if gap else "reconciled", gap)
