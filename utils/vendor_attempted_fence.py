"""Durable operator-established generation fence for provider I/O.

The DB generation is evidence recorded by a trusted operator after independent
old-runtime termination verification; an environment flag alone is NOT proof.
All callers hold the existing observation advisory locks through provider I/O.
"""
import os
from datetime import datetime,timezone
from uuid import UUID
from utils import vendor_observation_transport as obs

TABLE="wokker_vendor_reviews.order_observation_send_generation"
QUARANTINE="wokker_vendor_reviews.order_observation_alert_quarantine"
GEN="WOKKER_VENDOR_SEND_FENCE_GENERATION"
RELEASE="WOKKER_VENDOR_SEND_FENCE_RELEASE"


def now():return datetime.now(timezone.utc)


def installed(cur):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS installed",(TABLE,))
    return cur.fetchone()["installed"]


def runtime(cur,cfg,uid,*,required=False,stamp=None):
    if not installed(cur):
        if required or os.getenv(GEN) or os.getenv(RELEASE):raise obs.Reject
        return None
    # Most recent operator-established generation only. Runtime has SELECT
    # access exclusively; a stale generation cannot authorize another send.
    cur.execute("SELECT * FROM "+TABLE+" ORDER BY activated_at DESC LIMIT 1")
    row=cur.fetchone()
    stamp=stamp or now()
    try:
        generation=os.environ[GEN];release=os.environ[RELEASE]
        if (str(UUID(generation))!=generation or not obs.HASH_RE.fullmatch(release)
                or not row or str(row["fence_generation"])!=generation or row["release_sha256"]!=release
                or row["owner_id"]!=uid or tuple(str(row[x]) for x in ("observation_generation","binding_revision","mapping_revision"))!=cfg[:3]
                or not row["old_runtime_stopped_at"]<=row["activated_at"]<=stamp):raise ValueError
    except (ValueError,TypeError,KeyError):raise obs.Reject from None
    return row


def guard_provider(cur,ident):
    # This applies to every caller of deliver_claimed, even if ordinary
    # quarantine is toggled off. A committed disposition is never replayed.
    row=runtime(cur,obs.config(),obs.v.owner()) if installed(cur) else None
    if row is None:
        if os.getenv(GEN) or os.getenv(RELEASE):raise obs.Reject
        return
    cur.execute("SELECT 1 FROM "+QUARANTINE+" WHERE observation_hash=%s",(ident,))
    if cur.fetchone():raise obs.Reject
