"""Incident metadata only; no medical payloads or personal identifiers in listings."""
import asyncio
import logging
import os

from psycopg2.extras import RealDictCursor
from db import get_conn, _run
from utils.auth_helpers import _is_hr_or_super
from utils.security_monitoring import scanner_status


def _privileged(cur, actor_id):
    cur.execute("SELECT is_admin,is_super_admin,is_fired,position FROM users WHERE user_id=%s FOR SHARE",
                (actor_id,))
    actor = cur.fetchone()
    return bool(actor and not actor["is_fired"] and _is_hr_or_super(actor)
                and (actor["position"] or "").strip().casefold() != "тайный гость")


def _history(cur, incident_id, action, actor_id=None):
    cur.execute("INSERT INTO security_incident_history(incident_id,actor_id,action) VALUES (%s,%s,%s)",
                (incident_id, actor_id, action))


def _observe(cur, kind, unhealthy):
    if unhealthy is None:
        return
    cur.execute("""
        SELECT id,recovered_at FROM security_incidents
        WHERE kind=%s AND source_scan_id IS NULL AND status <> 'resolved' FOR UPDATE
    """, (kind,))
    row = cur.fetchone()
    if unhealthy:
        if not row:
            cur.execute("INSERT INTO security_incidents(kind) VALUES (%s) RETURNING id", (kind,))
            _history(cur, cur.fetchone()["id"], "created")
        else:
            cur.execute("UPDATE security_incidents SET last_seen_at=NOW(),recovered_at=NULL WHERE id=%s",
                        (row["id"],))
            if row["recovered_at"] is not None:
                _history(cur,row["id"],"recurred")
    elif row and row["recovered_at"] is None:
        cur.execute("UPDATE security_incidents SET recovered_at=NOW() WHERE id=%s", (row["id"],))
        _history(cur,row["id"],"recovered")


def reconcile_scanner():
    # One elected observation per shared database; enable on one designated
    # scanner instance only, not across unrelated scanner deployments.
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT pg_try_advisory_xact_lock(764250932) AS acquired")
            if not cur.fetchone()["acquired"]:
                return
            state = scanner_status()
            available = state.get("availability")
            freshness = state.get("freshness")
            _observe(cur,"scanner_unavailable",
                     True if available in ("unavailable","not_configured") else
                     False if available == "available" else None)
            _observe(cur,"signature_stale",
                     (freshness == "stale") if available == "available" and
                     freshness in ("fresh","stale") else None)


async def security_incident_worker(stop, interval_seconds=60):
    if os.environ.get("SECURITY_INCIDENT_MONITOR_ENABLED") != "1":
        return
    while not stop.is_set():
        try:
            await _run(reconcile_scanner)
        except Exception as exc:
            logging.getLogger(__name__).warning("Security monitor failed (%s)",type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(),timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue


def list_incidents(actor_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _privileged(cur,actor_id):
                return None
            cur.execute("SELECT status,COUNT(*) AS count FROM security_incidents GROUP BY status")
            counts = {"open":0,"acknowledged":0,"resolved":0}
            counts.update({r["status"]:r["count"] for r in cur.fetchall()})
            cur.execute("""
                SELECT id::text AS id,kind,status,created_at,last_seen_at,recovered_at,
                       severity,response_due_at,acknowledged_at,
                       CASE WHEN status='open' THEN
                           CASE WHEN NOW()>response_due_at THEN 'overdue' ELSE 'pending' END
                           WHEN acknowledged_at IS NULL THEN 'unknown'
                           WHEN acknowledged_at>response_due_at THEN 'late'
                           ELSE 'on_time' END AS response_state
                FROM security_incident_response
                ORDER BY (status='resolved'),(status<>'open'),
                         (severity<>'critical'),response_due_at,id DESC LIMIT 101
            """)
            rows=cur.fetchall()
            return {"counts":counts,"notifications":_notification_counts(cur),"incidents":[_serialize(r) for r in rows[:100]],
                    "truncated":len(rows)>100}


def _serialize(row):
    return {k:(v.isoformat() if hasattr(v,"isoformat") else v) for k,v in row.items()}


def incident_history(actor_id, incident_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _privileged(cur,actor_id):
                return None
            cur.execute("SELECT id FROM security_incidents WHERE id=%s",(incident_id,))
            if not cur.fetchone():
                return {"error":"not_found"}
            cur.execute("""
                SELECT action,actor_id::text AS actor_id,created_at
                FROM security_incident_history WHERE incident_id=%s ORDER BY id DESC LIMIT 101
            """,(incident_id,))
            rows=cur.fetchall()
            return {"history":[_serialize(r) for r in rows[:100]],"truncated":len(rows)>100}


def transition_incident(actor_id, incident_id, action):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _privileged(cur,actor_id):
                return "forbidden"
            cur.execute("SELECT kind,status,recovered_at FROM security_incidents WHERE id=%s FOR UPDATE",
                        (incident_id,))
            row=cur.fetchone()
            if not row:
                return "not_found"
            if action not in ("acknowledged","resolved"):
                return "invalid_action"
            if row["status"]==action:
                return "unchanged"
            if row["status"]=="resolved" or (action=="acknowledged" and row["status"]!="open"):
                return "conflict"
            if action=="resolved" and (row["status"]!="acknowledged" or
                    (row["kind"]!="blocked_file" and row["recovered_at"] is None)):
                return "conflict"
            cur.execute("UPDATE security_incidents SET status=%s WHERE id=%s",(action,incident_id))
            _history(cur,incident_id,action,actor_id)
            return "changed"


def _notification_counts(cur):
    cur.execute("""
        SELECT COUNT(*) AS open,
               COUNT(*) FILTER (WHERE kind='scanner_unavailable') AS critical,
               COUNT(*) FILTER (WHERE NOW() > created_at + CASE kind
                   WHEN 'scanner_unavailable' THEN INTERVAL '15 minutes'
                   WHEN 'blocked_file' THEN INTERVAL '30 minutes'
                   ELSE INTERVAL '60 minutes' END) AS overdue
        FROM security_incidents WHERE status='open'
    """)
    return dict(cur.fetchone())


def notification_counts(actor_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not _privileged(cur,actor_id):
                return None
            return _notification_counts(cur)
