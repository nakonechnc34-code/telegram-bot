"""Opt-in aiohttp lifecycle for the prepared notification supervisor.

No environment switch, provider construction, schema changes or app registration.
"""
import asyncio
import logging
import math

from utils.wokker_notification_async_supervisor import run_cycle


def register_notification_lifecycle(app, *, enabled=False, pool=None, sender=None, interval=1):
    """Attach the loop only when the caller provides a prepared pool and sender."""
    if enabled is not True:
        return
    if not callable(getattr(pool, "acquire", None)) or not callable(sender):
        raise ValueError("A prepared pool and sender are required")
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("Polling interval must be finite and positive")

    async def lifecycle(_app):
        stop = asyncio.Event()

        async def supervise():
            while not stop.is_set():
                try:
                    await run_cycle(pool, sender=sender, enabled=True)
                except Exception:
                    # Do not log provider, device, database, or payload details.
                    logging.getLogger(__name__).warning("Work notification cycle failed")
                try:
                    await asyncio.wait_for(stop.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass

        task = asyncio.create_task(supervise(), name="work-notification-supervisor")
        try:
            yield
        finally:
            # Finish the bounded cycle to preserve the delivery reconciliation.
            stop.set()
            await task

    app.cleanup_ctx.append(lifecycle)
