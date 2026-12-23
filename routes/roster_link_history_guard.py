"""Fail closed only for historical legacy reads when the current union differs.

No source/cache calls or writes. A genuine superadmin's explicit historical point/date
can continue the legacy read only when effective mapping is proved equal to base.
NAK85 is still strictly base-scoped and gains no membership/coverage information.
"""
import os
from datetime import date
from functools import partial

from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor
from db import _run, get_conn
from routes import schedule_roster as roster
from utils.iiko_roster_network import load_network_point
from utils.iiko_roster_pilot import _MOSCOW

FLAG="WOKKER_IIKO_ROSTER_LINK_READ_ENABLED"


def _measure(account, session_key, key, day):
    from utils.iiko_roster_link_read import resolve_selected

    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("SET LOCAL statement_timeout='500ms'")
        cur.execute("SET LOCAL lock_timeout='100ms'")
        actor=roster._actor(cur, account["user_id"], session_key)
        if (not roster._private_actor(cur, actor, require_superadmin=True)
                or not roster._read_restaurant(cur,key,True,actor["user_id"])):
            return ("denied",None)
        now=roster._service_now()
        point=load_network_point(key,now,attendance_date=day)
        if point is None or not 1<=(now.astimezone(_MOSCOW).date()-day).days<=7:
            return ("unavailable",None)
        try:
            effective=resolve_selected(cur,account=account,actor=actor,session_key=session_key,point=point,now=now)
        except PermissionError:
            return ("denied",None)
        # Compare actual selected memberships, not merely a feature flag.
        if effective.status=="base" and effective.point==point and effective.revision is not None:
            return ("base",effective.revision)
        return ("unavailable",None)


async def guard(account, session_key, key, day):
    from utils import iiko_roster_link_read as reviewed
    if (os.getenv(FLAG)!="1" or not reviewed.enabled() or not account or account.get("is_super_admin") is not True
            or type(day) is not date or day>=roster._today()):
        return None
    try:
        return await _run(partial(_measure,account,session_key,key,day))
    except (DatabaseError,ValueError,TypeError):
        return ("unavailable",None)


def history_without_measurement(fresh, key, day):
    if fresh is None:
        return None
    selected=day.isoformat()
    for item in fresh.get("days",()):
        if item.get("date")==selected:
            # Fresh plan is from the authorized normal route. Never carry old
            # attendance, counters or data from another date into this response.
            item["attendance"]={"version":1,"date":selected,"restaurant_key":key,"state":"history_unmeasured"}
            item.pop("attendance_coverage",None)
            item.pop("attendance_core",None)
            break
    fresh["history_available"]=True
    return fresh
