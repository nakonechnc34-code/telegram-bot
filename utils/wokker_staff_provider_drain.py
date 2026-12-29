"""Opt-in local staff-provider lifecycle, independent of durable claim ownership.

This is not a distributed coordinator or proof of provider remote completion.
"""
import asyncio
import logging
import os

FLAG = "WOKKER_STAFF_PROVIDER_DRAIN"
SMTP_FLAG = "WOKKER_CONTROL_SMTP_DRAIN"


class AdmissionClosed(RuntimeError):
    pass


def mode(flag=FLAG):
    raw = os.getenv(flag, "0")
    return "off" if raw in ("", "0") else "on" if raw == "1" else "invalid"


class ProviderLedger:
    def __init__(self):
        self._active = set()
        self.closing = False
        self.uncertain = False

    @property
    def ready(self):
        return not self.closing and not self.uncertain

    @property
    def active_count(self):
        return sum(not task.done() for task in self._active)

    def mark_unknown(self):
        # Sticky: a later local return does not prove remote completion
        # or recover the caller's lost receipt.
        self.uncertain = True

    def begin_shutdown(self):
        self.closing = True

    def _finished(self, task):
        self._active.discard(task)
        # Consume exceptions even if the caller cancelled or timed out.
        if not task.cancelled():
            task.exception()
        else:
            self.mark_unknown()

    async def run(self, make_call, *, timeout, terminal):
        if not self.ready:
            raise AdmissionClosed("staff provider admission closed")
        # No await between the readiness check and registration; ordinary
        # worker callbacks execute on the same asyncio loop.
        task = asyncio.create_task(make_call())
        self._active.add(task)
        task.add_done_callback(self._finished)
        try:
            result = await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
            if not terminal(result):
                self.mark_unknown()
            return result
        except BaseException:
            self.mark_unknown()
            raise

    async def drain(self, timeout=12):
        self.begin_shutdown()
        if self._active:
            # Do not cancel pending provider tasks here. In particular,
            # asyncio cancellation is not a thread join.
            await asyncio.wait(tuple(self._active), timeout=timeout)
        # Result describes local task completion only, never provider proof.
        return self.active_count == 0


ledger = ProviderLedger()


def can_claim(staff):
    return not staff or mode() == "off" or (mode() == "on" and ledger.ready)


def readiness_ok():
    from utils import wokker_news_provider_gate as news_gate
    from utils import wokker_schedule_provider_gate as schedule_gate
    from utils import wokker_ios_provider_gate as ios_gate
    return news_gate.readiness_ok() and schedule_gate.readiness_ok() and ios_gate.readiness_ok() and all(mode(flag) == "off" or (mode(flag) == "on" and ledger.ready)
               for flag in (FLAG, SMTP_FLAG))


def uncertain_finish(staff):
    if staff and mode() == "on":
        ledger.mark_unknown()


async def provider_call(staff, make_call, *, timeout, terminal):
    if not staff or mode() == "off":
        # Preserve the existing legacy and default-OFF timeout semantics.
        return await asyncio.wait_for(make_call(), timeout=timeout)
    if mode() != "on":
        raise AdmissionClosed("staff provider configuration invalid")
    return await ledger.run(make_call, timeout=timeout, terminal=terminal)


def smtp_can_claim():
    return mode(SMTP_FLAG) == "off" or (mode(SMTP_FLAG) == "on" and ledger.ready)


async def smtp_call(make_call):
    if mode(SMTP_FLAG) == "off":
        return await make_call()
    if mode(SMTP_FLAG) != "on":
        raise AdmissionClosed("SMTP provider configuration invalid")
    # Existing SMTP code has per-socket timeouts, not a whole-send deadline.
    # Preserve that behavior; shutdown observes the shielded task separately.
    return await ledger.run(make_call, timeout=None,
                            terminal=lambda result: result[0] in ("sent", "retry", "failed"))


def smtp_uncertain_finish():
    if mode(SMTP_FLAG) == "on":
        ledger.mark_unknown()


async def begin_shutdown(app):
    if any(mode(flag) == "on" for flag in (FLAG, SMTP_FLAG)):
        ledger.begin_shutdown()


async def cleanup_context(app):
    try:
        yield
    finally:
        if any(mode(flag) == "on" for flag in (FLAG, SMTP_FLAG)):
            completed = await ledger.drain(timeout=12)
            # Counts only; no tokens, recipients, claim identity or exception text.
            logging.getLogger(__name__).info(
                "staff provider drain: local_complete=%s active=%d uncertain=%s",
                completed, ledger.active_count, ledger.uncertain,
            )
