"""OFF transport-boundary interlock for the exact serial preview rehearsal.

Not an activation procedure. No environment provisioning or runtime route calls
this adapter. A Python-internal capability is not protection from arbitrary code
execution. Unknown external consumers are outside this repository's proof.
"""
from contextlib import contextmanager
import os
from threading import local
from time import monotonic
from uuid import UUID

_FLAG = "WOKKER_IIKO_SERIAL_ADMISSION_ENABLED"
_slot = local()
_PREVIEW_STEPS = ((0,4,3,3,3),(0,4,2,3,3,3))


class AdmissionDenied(ValueError):
    pass


def enabled():
    return os.getenv(_FLAG) == "1"


def _off():
    return os.getenv(_FLAG) in (None,"","0")


def account_matches(scope):
    if (not enabled() or os.getenv("WOKKER_IIKO_ACCOUNT_HOLD_ENABLED") != "1"
            or type(scope) is not UUID):
        return False
    try:
        return UUID(os.getenv("WOKKER_IIKO_ACCOUNT_HOLD_SCOPE","")) == scope
    except (ValueError,TypeError):
        return False


@contextmanager
def _preview_scope(scope, owner, token, deadline, stop):
    # Only the trusted adapter calls this after acknowledged durable claim;
    # thread-local state cannot be inherited by asyncio.to_thread or a child.
    if (not account_matches(scope) or type(owner) is not UUID or type(token) is not UUID
            or monotonic() >= deadline or stop.is_set() or getattr(_slot,"permit",None) is not None):
        raise AdmissionDenied("iiko serial admission unavailable")
    permit = [scope,owner,token,deadline,[],stop]
    _slot.permit = permit
    try:
        yield permit[4]
    finally:
        _slot.permit = None


def require_sync(index=None, *, consume=True):
    if _off():
        return
    permit = getattr(_slot,"permit",None)
    if (permit is None or not account_matches(permit[0])
            or monotonic() >= permit[3] or permit[5].is_set() or type(index) is not int):
        raise AdmissionDenied("iiko serial admission unavailable")
    steps = permit[4]
    if not consume:
        if not steps or steps[-1] != index:
            raise AdmissionDenied("iiko serial operation unavailable")
        return
    candidate = (*steps,index)
    if not any(path[:len(candidate)] == candidate for path in _PREVIEW_STEPS):
        raise AdmissionDenied("iiko serial operation unavailable")
    steps.append(index)


def require_native_async():
    # Until a separate proof of aiohttp complete response + real task/remote
    # completion exists, native roster must not inherit a sync permit.
    if not _off():
        raise AdmissionDenied("iiko native serial admission unavailable")


def preview_complete(steps):
    return tuple(steps) in _PREVIEW_STEPS
