"""UTC scan-day selection for a future operator-owned Medbooks worker.

This pure helper does not schedule, access a database, or select recipients.
Do not advance the completed day until every bounded page has committed.
"""
from datetime import date,datetime,timezone
import os

_FLAG="WOKKER_MEDBOOK_CLOCK_CANDIDATE"


def scan_day(now, completed_day, *, env=None):
    env=os.environ if env is None else env
    if env.get(_FLAG)!="1" or env.get("WOKKER_NOTIFICATION_OUTBOX_MEDBOOKS")!="1":
        return None
    if (not isinstance(now,datetime) or now.tzinfo is None or now.utcoffset() is None
            or (completed_day is not None and type(completed_day) is not date)):
        raise ValueError("Invalid clock candidate state")
    today=now.astimezone(timezone.utc).date()
    # No historical backfill and no replay after clock rollback.
    return today if completed_day is None or today>completed_day else None
