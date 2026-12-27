"""DRAFT supervised synchronous read proof, no runtime wiring.

A join proves only local execution ended. The trusted transport must separately
prove a fully consumed response (and persist any existing rate pause) before
returning CompleteResponse. Exceptions, cancellation, timeout, lost settlement,
and late completion remain unknown. No callback is retried.
"""
from dataclasses import dataclass
from math import isfinite
from threading import Event, Thread
from time import monotonic


@dataclass(frozen=True)
class CompleteResponse:
    """Trusted transport marker; never create from a timeout or partial body."""
    value: object


@dataclass(frozen=True)
class ReadOutcome:
    status: str
    value: object = None


def supervise_read(*, admit, read, finish, uncertain, timeout,
                   cancelled=None, enabled=False):
    """Run one read after a committed admission, using exact-token callbacks.

    admit must return the durable guard's status only AFTER commit. finish
    accepts 'joined' or 'not_started'; uncertain preserves the exact permit.
    Each callback must use a separate bounded DB transaction. A lost commit
    acknowledgement MUST NOT be retried. The 58s limit is a local classification
    boundary, not a provider cancellation guarantee.
    """
    if enabled is not True:
        return ReadOutcome("disabled")
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not isfinite(timeout) or not 0 < timeout <= 58
            or (cancelled is not None and not isinstance(cancelled, Event))):
        return ReadOutcome("unavailable")
    stop = cancelled if cancelled is not None else Event()
    deadline = monotonic() + timeout

    def unknown():
        # If persistence itself is unavailable the committed active permit
        # expires to uncertain. Never release or re-admit on that failure.
        try:
            uncertain()
        except Exception:
            pass
        return ReadOutcome("uncertain")

    def settle(proof):
        try:
            return finish(proof) is True
        except Exception:
            return False

    if stop.is_set():
        return ReadOutcome("cancelled")
    try:
        decision = admit()
    except Exception:
        # Admission may have committed; no read was invoked.
        return unknown()
    if decision != "granted":
        return ReadOutcome(decision if decision in {
            "disabled", "unavailable", "paused", "busy", "uncertain", "consumed"
        } else "unavailable")

    if stop.is_set() or monotonic() >= deadline:
        return ReadOutcome("cancelled") if settle("not_started") else unknown()

    result = []

    def invoke():
        try:
            result.append(read())
        except BaseException:
            # No exception payload/log; only a proven complete marker may
            # permit settlement. Worker never writes guard state.
            pass

    worker = Thread(target=invoke, daemon=True)
    try:
        worker.start()
        while worker.is_alive():
            remaining = deadline - monotonic()
            if remaining <= 0 or stop.is_set():
                return unknown()
            worker.join(min(remaining, 0.05))
        # Local synchronous execution has actually joined. A late successful
        # marker still cannot auto-release an operation classified as unknown.
        if (monotonic() >= deadline or stop.is_set() or len(result) != 1
                or type(result[0]) is not CompleteResponse):
            return unknown()
        if not settle("joined"):
            return unknown()
        return ReadOutcome("complete", result[0].value)
    except BaseException:
        unknown()
        raise
