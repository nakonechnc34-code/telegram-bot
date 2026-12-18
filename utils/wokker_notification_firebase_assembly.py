"""Opt-in assembly for experiments; not registered by the production app."""
from utils.wokker_fcm_work_sender import prepare_work_sender
from utils.wokker_notification_aiohttp_lifecycle_draft import build_cleanup_context, _sources
from utils.wokker_notification_async_supervisor import run_cycle


def build_firebase_cleanup_context(*, pool, expected_email, admission, env,
                                   prepare=prepare_work_sender, dispatch=run_cycle, **options):
    """Require caller-supplied DB/schema and role admission before every cycle.

    Acquire a fresh short-lived OAuth token before opening the durable send
    boundary. If credentials are unavailable, leave queued deliveries intact.
    """
    if not callable(admission):
        raise ValueError("A startup admission check is required")

    async def cycle(sources):
        sender = await prepare("wokker-62b62", expected_email, env=env)
        if callable(sender) and _sources(env) == sources:
            await dispatch(pool, sender=sender, enabled=True)

    return build_cleanup_context(admission=admission, cycle=cycle, env=env, **options)
