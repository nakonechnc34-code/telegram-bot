"""Read-only native attendance for an explicitly selected date."""
from datetime import timedelta
from functools import partial
import os

from psycopg2 import Error as DatabaseError

from db import _run
from routes import schedule_iiko_network as network
from routes import schedule_roster, wokker_native as native
from utils import iiko_roster_sync_store as store
from utils.native_roster_day import selected_day


def enabled(request):
    return (os.getenv("WOKKER_NATIVE_ANDROID_IIKO_FACTS_ENABLED") == "1"
            and os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED") == "1"
            and network._shared_on() and native._secret(request) is not None
            and schedule_roster.native_enabled())


def _owner_eligible(actor):
    return (native._staff_account(actor) and actor.get("is_super_admin") is True
            and native._pilot_login_allowed(actor.get("login")))


async def _verified_owner(actor, key):
    return _owner_eligible(actor) and await _run(
        partial(schedule_roster.private_iiko_viewer, require_superadmin=True), actor, key
    )


async def advertised(request, actor, key):
    if not enabled(request):
        return False
    try:
        return await _verified_owner(actor, key)
    except DatabaseError:
        return False


async def _read_scoped(request, actor, key, restaurant, which, day):
    now = network._now()
    point = network.load_network_point(restaurant, now, attendance_date=day)

    async def read_pass():
        return await _run(partial(schedule_roster.snapshot_day_view, read_snapshot=True, native_week=which),
                          actor, key, restaurant, day, point, network._now())

    initial = await read_pass()
    if initial is None:
        return None
    payload, viewer, scope, people, hit = initial
    if not viewer:
        return None
    if hit is None or hit.state not in ("ready", "empty"):
        return {"days": [payload["day"]]}

    # Read the latest generation with the locked plan and mapped employees again.
    latest = await read_pass()
    if latest is None:
        return None
    current, still_viewer, current_scope, current_people, hit = latest
    if not still_viewer:
        return None
    clock = network._now()
    if (enabled(request) and scope == current_scope and people == current_people
            and payload == current and hit is not None and hit.state in ("ready", "empty")
            and timedelta(0) <= clock - hit.observed_at < store.FRESH
            and clock.astimezone(network._MOSCOW).date().isoformat() == current["today"]
            and clock.astimezone(network._MOSCOW).date() == hit.observed_at.astimezone(network._MOSCOW).date()
            and point == network.load_network_point(restaurant, clock, attendance_date=day)):
        current["day"]["attendance"] = network._cached_fact(current["day"], restaurant, current_people, hit)
    return {"days": [current["day"]]}


async def read_native_selected_day(request, body):
    if not enabled(request):
        return 404, None
    secret = native._secret(request)
    if secret is None:
        return 404, None
    key = native._request_key(request, secret)
    if not key:
        return 401, None
    bound = None

    async def owner_now():
        nonlocal bound
        # The existing Android bearer record is read without a session heartbeat.
        actor = await _run(schedule_roster.native_session_account, key)
        if not await _verified_owner(actor, key):
            return None
        if bound is not None and (bound["user_id"], bound["login"]) != (actor["user_id"], actor["login"]):
            return None
        bound = actor
        return actor["user_id"]

    async def read_scoped(uid, restaurant, which, day):
        return await _read_scoped(request, bound, key, restaurant, which, day)

    try:
        return await selected_day(body, enabled=lambda: enabled(request), owner_now=owner_now,
                                  checked_date=schedule_roster.parse_attendance_date, read_scoped=read_scoped)
    except (DatabaseError, ValueError):
        return 503, None
