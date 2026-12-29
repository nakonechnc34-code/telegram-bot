"""OFF: durable no-repeat for terminal ordinary provider uncertainty.

No owner disposition, historical conversion, receipt inference or resend.
Only the live ordinary delivery transaction may insert after an observed
attempted -> unconfirmed transition. Missing or invalid evidence never counts.
"""
import os
import hashlib
import hmac
import json

from utils import vendor_observation_transport as obs

FLAG="WOKKER_VENDOR_ORDER_TERMINAL_UNKNOWN"
TABLE="wokker_vendor_reviews.order_observation_terminal_unknown"
SEEN="wokker_vendor_reviews.order_observation_seen"
CLAIMS="wokker_vendor_reviews.order_observation_alert_claim"
RECEIPTS="wokker_vendor_reviews.order_observation_auto_receipt"
ROUTES="wokker_vendor_reviews.order_observation_route"
CUTOVER="wokker_vendor_reviews.order_observation_cutover_claim"
HOLD="wokker_vendor_reviews.order_observation_attempt_hold"
ORDINARY="wokker_vendor_reviews.order_observation_alert_quarantine"


def enabled():
    return os.getenv(FLAG)=="1"


def _available(cur):
    cur.execute("SELECT to_regclass(%s) AS relation",(TABLE,))
    if not cur.fetchone()["relation"]:raise obs.Reject


def _evidence(row):
    return [row["observation_hash"],row["snapshot_sha256"],str(row["proof_epoch"]),
            row["proof_sha256"],row["proof_state"],row["route_sha256"],str(row["binding_revision"]),
            row["source_observed_at"].isoformat(),row["claimed_at"].isoformat(),
            row["observed_at"].isoformat(),row["prepared_at"].isoformat(),
            row["display_day"].isoformat(),row["restaurant_key"],row["rating"],
            row["territory_id"],row["chat_id"],row["topic_id"]]


def _digest(cfg,uid,row,stamp):
    raw=json.dumps([uid,list(cfg[:3]),_evidence(row),stamp.isoformat()],
                   separators=(",",":"),ensure_ascii=True).encode()
    return hmac.new(cfg[4],b"vendor-terminal-unknown-v1\x00"+raw,hashlib.sha256).hexdigest()


# One common immutable join for record and every subsequent fence check.
# The separate owner disposition records never overlap an auto disposition.
_SELECT="""SELECT c.observation_hash,c.snapshot_sha256,c.proof_epoch,c.proof_sha256,
 c.proof_state,c.route_sha256,c.binding_revision,c.source_observed_at,c.claimed_at,
 a.observed_at,a.prepared_at,s.display_day,s.restaurant_key,s.rating,r.territory_id,r.chat_id,r.topic_id"""
_JOIN=""" FROM """+CLAIMS+""" c JOIN """+RECEIPTS+""" a ON a.snapshot_sha256=c.snapshot_sha256
 JOIN """+SEEN+""" s USING(observation_hash) JOIN """+ROUTES+""" r USING(observation_hash)"""
_WHERE=""" WHERE a.owner_id=%s AND a.generation=%s AND a.binding_revision=%s
 AND a.mapping_revision=%s AND a.kind='current'
 AND a.state IN('prepared','acknowledged','superseded_unconfirmed')
 AND c.route_sha256=a.route_sha256 AND c.binding_revision=r.binding_revision
 AND c.proof_state IN('visible','absent') AND a.display_day=s.display_day
 AND c.source_observed_at<=a.observed_at AND a.observed_at<=a.prepared_at
 AND a.prepared_at<=c.claimed_at
 AND s.state='unconfirmed' AND s.receipt IS NULL AND s.order_number IS NULL
 AND NOT EXISTS(SELECT 1 FROM """+CUTOVER+""" x WHERE x.observation_hash=s.observation_hash)
 AND NOT EXISTS(SELECT 1 FROM """+HOLD+""" x WHERE x.observation_hash=s.observation_hash)
 AND NOT EXISTS(SELECT 1 FROM """+ORDINARY+""" x WHERE x.observation_hash=s.observation_hash)"""


def hashes(cur,cfg,uid):
    if not enabled():return []
    _available(cur)
    cur.execute(_SELECT+",q.authorized_at,q.decision_digest"+_JOIN+
        " JOIN "+TABLE+" q ON q.observation_hash=c.observation_hash"+_WHERE+"""
        AND q.owner_id=a.owner_id AND q.snapshot_sha256=c.snapshot_sha256
        AND q.proof_epoch=c.proof_epoch AND q.proof_sha256=c.proof_sha256
        AND q.route_sha256=c.route_sha256 AND q.binding_revision=c.binding_revision
        AND q.claimed_at=c.claimed_at AND q.authorized_at>=c.claimed_at
        ORDER BY c.observation_hash LIMIT 200""",(uid,*cfg[:3]))
    rows=cur.fetchall()
    if len(rows)>=200:raise obs.Reject
    return [r["observation_hash"] for r in rows if hmac.compare_digest(
        r["decision_digest"],_digest(cfg,uid,r,r["authorized_at"]))]


def record(cur,cfg,uid,snapshot,claimed,stamp):
    """Called only inside live deliver() after the provider's terminal outcome.

    stamp is the invocation's authorized time, not a provider receipt time.
    Any failure rolls the transaction back to the original attempted claim.
    """
    if not enabled():raise obs.Reject
    _available(cur)
    original,target,digest,routes=claimed
    cur.execute(_SELECT+_JOIN+_WHERE+""" AND c.observation_hash=%s
      AND c.snapshot_sha256=%s AND c.proof_sha256=%s AND c.route_sha256=%s
      AND c.binding_revision=%s AND c.claimed_at<=%s AND a.state='prepared'
      FOR UPDATE OF s""",(uid,*cfg[:3],original["observation_hash"],snapshot.digest,
                           digest,routes,target["binding_revision"],stamp))
    row=cur.fetchone()
    if (not row or row["display_day"]!=original["display_day"]
            or row["restaurant_key"]!=original["restaurant_key"] or row["rating"]!=original["rating"]
            or any(row[k]!=target[k] for k in ("territory_id","chat_id","topic_id"))):
        raise obs.Reject
    cur.execute("INSERT INTO "+TABLE+""" (observation_hash,snapshot_sha256,proof_epoch,proof_sha256,
        route_sha256,binding_revision,claimed_at,owner_id,authorized_at,decision_digest)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(row["observation_hash"],row["snapshot_sha256"],
        row["proof_epoch"],row["proof_sha256"],row["route_sha256"],row["binding_revision"],
        row["claimed_at"],uid,stamp,_digest(cfg,uid,row,stamp)))
