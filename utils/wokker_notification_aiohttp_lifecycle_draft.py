"""Unregistered aiohttp cleanup context for a future async/process-backed worker."""
import asyncio
import os

from aiohttp import web

_TASK=web.AppKey("wokker_work_notification_supervisor_task",asyncio.Task)
_GATES=("WOKKER_WORK_NOTIFICATION_STARTUP","WOKKER_WORK_NOTIFICATION_SUPERVISOR",
        "WOKKER_WORK_NOTIFICATION_MANUAL_BATCH","WOKKER_FCM_WORK_SENDER_ENABLED",
        "WOKKER_FCM_DIRECT_KEY_ENABLED")
_SOURCES={
    "schedule":"WOKKER_NOTIFICATION_OUTBOX_SCHEDULE",
    "orders":"WOKKER_NOTIFICATION_OUTBOX_ORDERS",
    "news":"WOKKER_NOTIFICATION_OUTBOX_NEWS",
}


def _sources(env):
    if any(env.get(key)!="1" for key in _GATES):
        return ()
    return tuple(name for name,key in _SOURCES.items() if env.get(key)=="1")


def build_cleanup_context(*,admission,cycle,env=None,wait=asyncio.sleep):
    """Dependency contracts: cancellable async callables, no credential probe in admission.

    Admission must verify exact database schema/version plus source startup
    prerequisites, returning only True on success. Cycle must use the durable
    database lease, not merely this per-replica in-process task marker.
    """
    env=os.environ if env is None else env

    async def cleanup_context(app):
        if not _sources(env) or _TASK in app:
            yield
            return
        raw=env.get("WOKKER_WORK_NOTIFICATION_INTERVAL_SECONDS","60")
        if not isinstance(raw,str) or not raw.isascii() or not raw.isdigit() or len(raw)>3:
            yield
            return
        interval=int(raw)
        if not 30<=interval<=300:
            yield
            return

        async def loop():
            while True:
                await wait(interval)
                sources=_sources(env)
                if not sources:
                    return
                try:
                    admitted=await asyncio.wait_for(admission(sources),timeout=4)
                    # Re-read gates after admission; no partial stale authorization.
                    if admitted is not True or _sources(env)!=sources:
                        continue
                    await asyncio.wait_for(cycle(sources),timeout=30)
                except Exception:
                    # No credentials, device information, provider errors or
                    # deployment diagnostics in application exception logs.
                    continue

        task=asyncio.create_task(loop(),name="wokker-notification-supervisor")
        app[_TASK]=task
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    return cleanup_context
