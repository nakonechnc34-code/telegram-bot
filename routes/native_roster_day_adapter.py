"""Native bearer-only, read-only attendance pilot. Disabled unless explicitly configured."""
from datetime import datetime, timedelta
from functools import partial
import os

from psycopg2 import Error as DatabaseError

from db import _run
from routes import schedule_iiko_network as network
from routes import schedule_roster, wokker_native as native
from utils.native_roster_day import selected_day
from utils import iiko_roster_sync_store as store


def enabled(request):
    return (os.getenv("WOKKER_NATIVE_ANDROID_IIKO_FACTS_ENABLED") == "1"
            and os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED") == "1"
            and network._shared_on() and native._secret(request) is not None
            and schedule_roster.native_enabled())


async def advertised(request, actor, key):
    # Even capability discovery must never advertise to aliases, generic admin, TU or HR.
    if not enabled(request) or not actor or actor.get("is_super_admin") is not True:
        return False
    try:
        return (native._staff_account(actor) and native._pilot_login_allowed(actor.get("login"))
                and await _run(partial(schedule_roster.private_iiko_viewer,actor,key,require_superadmin=True)))
    except DatabaseError:
        return False


async def read_native_selected_day(request, body):
    if not enabled(request):
        return 404,None
    secret=native._secret(request)
    if secret is None:
        return 404,None
    key=native._request_key(request,secret)
    if not key:
        return 401,None
    bound={}
    async def owner_now():
        # Existing Android bearer record; no portal cookies or session heartbeat.
        actor=await _run(schedule_roster.native_session_account,key)
        if (not actor or not native._staff_account(actor) or actor.get("is_super_admin") is not True
                or not native._pilot_login_allowed(actor.get("login"))
                or not await _run(partial(schedule_roster.private_iiko_viewer,actor,key,require_superadmin=True))):
            return None
        identity=(actor["user_id"],actor["login"])
        if bound.get("identity",identity)!=identity:
            return None
        bound.update(identity=identity,actor=actor)
        return actor["user_id"]

    async def read_scoped(uid,restaurant,which,day):
        actor=bound["actor"]
        if actor["user_id"]!=uid:
            return None
        # The normal roster path revalidates visibility and restaurant DB scope.
        plan=await _run(schedule_roster.week,actor,key,restaurant,which)
        if plan is None:
            return None
        point=network.load_network_point(restaurant,network._now(),attendance_date=day)
        if point is None or point.valid_through is None:
            return plan
        projected=await network.annotate_network_week(actor,key,restaurant,point,
                    attendance_date=day,which=which,snapshot_only=True)
        latest=await _run(schedule_roster.week,actor,key,restaurant,which)
        if projected is None or latest is None or point!=network.load_network_point(restaurant,network._now(),attendance_date=day):
            return None
        label=day.isoformat()
        def find(value):
            rows=[row for row in value.get("days",[]) if row.get("date")==label]
            return rows[0] if len(rows)==1 and "shifts" in rows[0] else None
        result_day, latest_day=find(projected),find(latest)
        if (result_day is None or latest_day is None or result_day["shifts"]!=latest_day["shifts"]
                or projected.get("restaurant")!=latest.get("restaurant")):
            return None
        fact=result_day.get("attendance") or {}
        if fact.get("state") in ("ready","empty"):
            try:
                observed=datetime.fromisoformat(fact["as_of"].replace("Z","+00:00"))
                now=network._now()
                if not timedelta(0)<=now-observed<store.FRESH or now.astimezone(network._MOSCOW).date()!=observed.astimezone(network._MOSCOW).date():
                    return latest
            except (KeyError,AttributeError,ValueError,TypeError):
                return latest
        return projected

    try:
        return await selected_day(body,enabled=lambda:enabled(request),owner_now=owner_now,
                                  checked_date=schedule_roster.parse_attendance_date,read_scoped=read_scoped)
    except DatabaseError:
        return 503,None
