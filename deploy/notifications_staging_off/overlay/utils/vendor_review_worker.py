"""Automatic delivery for proven, fresh collector review snapshots.
OFF by default. Durable claim, at-most-once attempts; never provider retry.
"""
import asyncio
from datetime import datetime,timedelta,timezone
import logging
import os
from psycopg2.extras import RealDictCursor
from db import _run
from utils.yandex_db import get_conn
from utils import review_alert_runtime as runtime
from routes import vendor_reviews as v,yandex_collector as a,yandex_ratings as r

LOG=logging.getLogger(__name__)


def worker_enabled():
    return os.getenv("WOKKER_VENDOR_REVIEW_WORKER")=="1" and a.enabled() and v.allow_sends()


def base_binding(cur):
    if not worker_enabled():return None
    uid=a.owner()
    if not uid:return None
    r.owner_current(cur,uid)
    b=v.lock_binding(cur,uid)
    if (not b or b["enabled_at"] is None or b["test_state"]!="sent" or not b["test_receipt"] or not b["tested_at"]):
        return None
    v.target_ok(cur,b["chat_id"],b["topic_id"])
    return b


def check_proof(cur,b,source,now):
    if source not in v.SOURCES or not b[source+"_enabled"]:return None
    rev=str(b["revision"])
    ss=v.source_lock(cur,source,rev)
    if (not v.source_armed(source,ss) or not ss["baseline_at"] or not ss["last_checked"]
        or ss["last_checked"]<now-timedelta(minutes=10) or ss["last_checked"]>now+timedelta(seconds=30)):
        return None
    scope=source+"_reviews"
    try:
        active,mapping,mapping_revision,current=a.scope_context(cur,b["owner_id"],scope)
    except (a.Reject,PermissionError,v.Conflict,r.Conflict):
        return None
    if not current or str(current["revision"])!=rev:return None
    cur.execute("""SELECT p.*,c.owner_id,c.scope,c.coverage,c.mapping_revision,c.binding_revision AS credential_revision,
        c.issued_at,c.expires_at,c.revoked_at,c.last_accepted_at,c.source_proof_generation
        FROM wokker_yandex_collector.alert_proof p JOIN wokker_yandex_collector.credential c
        ON c.credential_id=p.credential_id WHERE p.source=%s FOR SHARE OF p,c""",(source,))
    proof=cur.fetchone()
    if (not proof or proof["owner_id"]!=b["owner_id"] or proof["scope"]!=scope
        or proof["revoked_at"] is not None or not proof["issued_at"]<=now<proof["expires_at"]
        or proof["coverage"]!=sorted(mapping) or str(proof["mapping_revision"])!=mapping_revision
        or str(proof["credential_revision"])!=rev or str(proof["binding_revision"])!=rev
        or str(proof["source_proof_generation"])!=str(ss.get("proof_generation"))
        or str(proof["source_epoch"])!=str(ss["epoch"]) or proof["observed_at"]!=ss["last_checked"]
        or not proof["last_accepted_at"] or proof["last_accepted_at"]<proof["observed_at"]-timedelta(seconds=30)):
        return None
    return ss,proof


def valid_row(row,b,ss,now):
    return (v.eligible(b,row["rating"]) and row["source_date"]>=ss["enabled_at"].astimezone(v.MOSCOW).date()
        and row["first_seen"]>=ss["enabled_at"] and row["first_seen"]>=ss["baseline_at"]
        and row["first_seen"]>now-timedelta(hours=24)
        and row["first_seen"]<=now+timedelta(seconds=30))


def claim(now):
    if not worker_enabled():return None
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        runtime.fence(cur)
        a.limits(cur)
        if v.observe_gates_locked(cur):
            # Persist proof revocations; another cycle may process unaffected source.
            db.commit()
            return None
        b=base_binding(cur)
        if not b:return None
        rev=str(b["revision"])
        cur.execute("""SELECT count(*) AS n FROM wokker_vendor_reviews.seen
            WHERE attempted_at>clock_timestamp()-INTERVAL '1 hour'""")
        if cur.fetchone()["n"]>=10:return None
        candidates=[]
        for source in v.SOURCES:
            evidence=check_proof(cur,b,source,now)
            if not evidence:continue
            ss,proof=evidence
            epoch=str(ss["epoch"])
            # Suppress stale/historical values and clear any transient order number.
            cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
                WHERE source=%s AND revision=%s AND source_epoch=%s AND state='pending'
                  AND (source_date<%s OR first_seen<%s OR first_seen<%s OR first_seen<=%s)""",
                (source,rev,epoch,ss["enabled_at"].astimezone(v.MOSCOW).date(),ss["enabled_at"],ss["baseline_at"],now-timedelta(hours=24)))
            cur.execute("""SELECT s.*,r.name FROM wokker_vendor_reviews.seen s JOIN wokker_yandex_acl.active_points(NULL,NULL) r ON r.key=s.restaurant_key
                WHERE s.source=%s AND s.revision=%s AND s.source_epoch=%s AND s.state='pending'
                ORDER BY s.first_seen,s.source_hash LIMIT 1 FOR UPDATE OF s""",(source,rev,epoch))
            row=cur.fetchone()
            if row and valid_row(row,b,ss,now):
                candidates.append((row["first_seen"],source,row["source_hash"],epoch,ss["last_checked"],str(proof["credential_id"])))
            elif row:
                cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
                    WHERE source=%s AND source_hash=%s AND state='pending'""",(source,row["source_hash"]))
        if not candidates:return None
        _,source,h,epoch,stamp,credential=min(candidates)
        cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='attempted',attempted_at=clock_timestamp()
            WHERE source=%s AND source_hash=%s AND revision=%s AND source_epoch=%s AND state='pending'""",(source,h,rev,epoch))
        if cur.rowcount!=1:return None
        # Context-manager commits before caller can reach provider.
        return (source,h,rev,epoch,stamp,credential)


def suppress(cur,claimed):
    source,h,rev,epoch,_,_=claimed
    cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
        WHERE source=%s AND source_hash=%s AND revision=%s AND source_epoch=%s AND state='attempted'""",(source,h,rev,epoch))
    return "suppressed" if cur.rowcount else "not_current"


def finish(claimed,now):
    """No retry entry point: only the in-memory claim created immediately by tick.
    If process exits after claim/send, attempted remains; it is never reselected.
    """
    if not claimed:return "none"
    source,h,rev,epoch,stamp,credential=claimed
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        runtime.fence(cur)
        a.limits(cur)
        changed=v.observe_gates_locked(cur)
        if changed:
            if source in changed:
                outcome=suppress(cur,claimed)
                db.commit()
                return outcome
            db.commit()
            runtime.fence(cur)
            a.limits(cur)
        try:
            b=base_binding(cur)
            if not b or str(b["revision"])!=rev:return suppress(cur,claimed)
            evidence=check_proof(cur,b,source,now)
            if not evidence:return suppress(cur,claimed)
            ss,proof=evidence
            if (str(ss["epoch"])!=epoch or ss["last_checked"]!=stamp or str(proof["credential_id"])!=credential):
                return suppress(cur,claimed)
            cur.execute("""SELECT s.*,r.name FROM wokker_vendor_reviews.seen s JOIN wokker_yandex_acl.active_points(NULL,NULL) r ON r.key=s.restaurant_key
                WHERE s.source=%s AND s.source_hash=%s AND s.revision=%s AND s.source_epoch=%s AND s.state='attempted'
                FOR UPDATE OF s""",(source,h,rev,epoch))
            row=cur.fetchone()
            if not row or not valid_row(row,b,ss,now):return suppress(cur,claimed)
        except (a.Reject,PermissionError,v.Conflict,r.Conflict):
            return suppress(cur,claimed)
        # Revalidate current private forum and exact target while locks held.
        # Existing provider transport has bounded timeout; no new API calls
        # on ordinary requests, no source scraping, no Sales worker changes.
        receipt=None
        try:
            runtime.fence(cur)
            client=v.api()
            group=v.verify_group(client,b["chat_id"])
            if group.get("username") or group.get("active_usernames"):return suppress(cur,claimed)
            runtime.fence(cur)
            receipt=v.send(client,b["chat_id"],b["topic_id"],v.render(row))
            outcome="sent" if type(receipt) is int and receipt>0 else "unconfirmed"
        except runtime.Denied:
            raise
        except Exception:
            outcome="unconfirmed"
        cur.execute("""UPDATE wokker_vendor_reviews.seen SET state=%s,receipt=%s,visible_order_number=NULL
            WHERE source=%s AND source_hash=%s AND revision=%s AND source_epoch=%s AND state='attempted'""",
            (outcome,receipt if outcome=="sent" else None,source,h,rev,epoch))
        return outcome


def tick(now=None, execution="inline"):
    if not worker_enabled() or runtime.mode()!=execution:return "off"
    now=now or datetime.now(timezone.utc)
    try:
        with runtime.admission(execution,get_conn,a.owner()) as db:
            try:claimed=claim(now)
            except (a.Reject,PermissionError,v.Conflict,r.Conflict):
                result="not_ready"
            else:
                result=finish(claimed,datetime.now(timezone.utc)) if claimed else "none"
            runtime.record(db,result)
            return result
    except runtime.Denied:
        return "not_ready"


async def worker(execution="inline"):
    while worker_enabled() and runtime.mode()==execution:
        delay=5
        try:
            await _run(tick,None,execution)
        except Exception:
            # No exception text, identifiers, payload, tokens or order numbers.
            LOG.warning("Yandex reviews worker step unavailable")
            delay=30
        await asyncio.sleep(delay)
