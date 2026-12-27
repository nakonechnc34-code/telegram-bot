"""Owner-confirmed permanent no-retry disposition of exact expired cutover attempts."""
import os
import hashlib
import hmac
import json
from psycopg2.extras import RealDictCursor
from utils import vendor_observation_transport as obs

FLAG="WOKKER_VENDOR_CUTOVER_QUARANTINE"
TABLE="wokker_vendor_reviews.order_observation_cutover_quarantine"
SEEN="wokker_vendor_reviews.order_observation_seen"
CLAIMS="wokker_vendor_reviews.order_observation_cutover_claim"
RECEIPTS="wokker_vendor_reviews.order_observation_cutover_recovery"

def enabled():
    return os.getenv(FLAG)=="1"

def cutover_hashes(cur,cfg,uid):
    # OFF leaves all pre-existing guards exactly unchanged. Missing schema
    # fails closed, not a bypass. Pins and immutable claim must agree.
    if not enabled():return []
    cur.execute("SELECT to_regclass(%s) AS relation",(TABLE,))
    if not cur.fetchone()["relation"]:raise obs.Reject
    cur.execute("""SELECT q.observation_hash FROM """+TABLE+""" q
        JOIN """+CLAIMS+""" c USING(observation_hash)
        JOIN """+RECEIPTS+""" r ON r.receipt_id=c.receipt_id
        JOIN """+SEEN+""" s USING(observation_hash)
        WHERE q.owner_id=%s AND r.owner_id=%s AND r.generation=%s
          AND r.binding_revision=%s AND r.mapping_revision=%s
          AND q.receipt_id=c.receipt_id AND q.proof_sha256=c.proof_sha256
          AND q.original_state=s.state AND s.state IN('attempted','unconfirmed')
          AND s.receipt IS NULL AND s.order_number IS NULL
          AND r.send_started_at IS NOT NULL AND r.until<=q.approved_at
          AND c.claimed_at>=r.send_started_at AND c.claimed_at<r.until
        ORDER BY q.observation_hash LIMIT 200""",(uid,uid,*cfg[:3]))
    rows=cur.fetchall()
    if len(rows)>=200:raise obs.Reject
    return [x["observation_hash"] for x in rows]

def hashes(cur,cfg,uid):
    # Separate independent ordinary disposition; never write a cutover row.
    from utils import vendor_ordinary_quarantine as ordinary
    return sorted(set(cutover_hashes(cur,cfg,uid))|set(ordinary.hashes(cur,cfg,uid)))


def stopped():
    return (enabled() and os.getenv("WOKKER_VENDOR_OBSERVATION_SEND")=="0"
            and os.getenv("WOKKER_VENDOR_CUTOVER_RECOVERY_SEND")!="1"
            and os.getenv("WOKKER_VENDOR_PERIODIC_AUTO_PREPARE")!="1"
            and os.getenv("WOKKER_VENDOR_PERIODIC_ORDER_ALERTS")!="1"
            and os.getenv("WOKKER_VENDOR_PERIODIC_AUTO_DISPATCH")!="1")

def action(key,uid,operation,expected=None,clock=None):
    from utils import vendor_reverse_snapshot_review as review
    from utils import vendor_periodic_intake as auto
    obs.v.verify_identity(key,uid)
    if not stopped():raise obs.v.Conflict
    clock=clock or review._now
    try:
        with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
            cfg=obs.config()
            owner,b,mapping,names,allowed=obs.locked_context(cur,cfg)
            obs.v.actor(cur,key,uid)
            if owner!=uid or not stopped():raise obs.Reject
            stamp=clock()
            feed=obs._feed(cur);obs.check_feed(feed,uid,cfg,obs.expected_scope(mapping,cfg[4]))
            routes=auto.route_digest(cur,cfg,b,names,allowed)
            excluded=hashes(cur,cfg,uid)
            cur.execute("""SELECT s.observation_hash,s.state,s.receipt,s.order_number,
                    c.receipt_id,c.proof_sha256,c.claimed_at,r.owner_id,r.generation,
                    r.binding_revision,r.mapping_revision,r.route_sha256,r.send_started_at,r.until
                FROM """+SEEN+""" s LEFT JOIN """+CLAIMS+""" c USING(observation_hash)
                LEFT JOIN """+RECEIPTS+""" r ON r.receipt_id=c.receipt_id
                WHERE s.state IN('attempted','unconfirmed')
                  AND NOT(s.observation_hash=ANY(%s::text[]))
                ORDER BY s.observation_hash LIMIT 200 FOR UPDATE OF s""",(excluded,))
            rows=cur.fetchall()
            if not rows or len(rows)>=200:raise obs.Reject
            legacy=obs._legacy_counts(cur,uid)
            if legacy["pending"] or legacy["uncertain"]:raise obs.Reject
            evidence=[]
            for row in rows:
                if (row["owner_id"]!=uid or tuple(str(row[x]) for x in ("generation","binding_revision","mapping_revision"))!=cfg[:3]
                        or row["route_sha256"]!=routes or row["receipt"] is not None or row["order_number"] is not None
                        or not row["send_started_at"] or not row["claimed_at"]
                        or not row["send_started_at"]<=row["claimed_at"]<row["until"]<=stamp):raise obs.Reject
                evidence.append([row["observation_hash"],row["state"],str(row["receipt_id"]),row["proof_sha256"],row["claimed_at"].isoformat(),row["until"].isoformat()])
            digest=hmac.new(cfg[4],b"vendor-cutover-no-retry-v1\x00"+json.dumps([uid,list(cfg[:3]),routes,evidence],separators=(",",":"),ensure_ascii=True).encode(),hashlib.sha256).hexdigest()
            if operation=="quarantine_preview":return {"ready":True,"uncertain":len(rows),"decision_digest":digest}
            if operation!="quarantine_commit":raise obs.Reject
            review._digest(expected,digest)
            if not stopped():raise obs.Reject
            for row in rows:
                cur.execute("INSERT INTO "+TABLE+" (observation_hash,receipt_id,proof_sha256,original_state,owner_id,approved_at,decision_digest) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                            (row["observation_hash"],row["receipt_id"],row["proof_sha256"],row["state"],uid,stamp,digest))
            if not stopped() or obs.config()!=cfg:raise obs.Reject
            return {"state":"quarantined_no_retry","uncertain":len(rows)}
    except obs.Reject:raise obs.v.Conflict from None
