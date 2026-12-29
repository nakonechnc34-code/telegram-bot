"""Owner-approved isolation of exactly one unresolved ordinary attempted claim.

This is not a cancellation, a receipt, or proof that an older runtime stopped.
The original in-memory invocation, if already authorized by an old version,
may finish once. The new sender never reclaims or delivers the held identity.
Only the automatic receiver may exclude this hold from batch blockers.
"""
import os
import hashlib
import hmac
import json
from datetime import timedelta
from psycopg2.extras import RealDictCursor
from utils import vendor_observation_transport as obs

FLAG="WOKKER_VENDOR_ORDER_ATTEMPT_HOLD"
TABLE="wokker_vendor_reviews.order_observation_attempt_hold"
SEEN="wokker_vendor_reviews.order_observation_seen"
CLAIMS="wokker_vendor_reviews.order_observation_alert_claim"
RECEIPTS="wokker_vendor_reviews.order_observation_auto_receipt"
ROUTES="wokker_vendor_reviews.order_observation_route"
CUTOVER="wokker_vendor_reviews.order_observation_cutover_claim"
TTL=timedelta(minutes=5)


def enabled():
    return os.getenv(FLAG)=="1"


def stopped():
    return (enabled() and os.getenv("WOKKER_VENDOR_OBSERVATION_SEND")=="0"
            and os.getenv("WOKKER_VENDOR_CUTOVER_RECOVERY_SEND")!="1"
            and os.getenv("WOKKER_VENDOR_PERIODIC_AUTO_PREPARE")!="1"
            and os.getenv("WOKKER_VENDOR_PERIODIC_ORDER_ALERTS")!="1"
            and os.getenv("WOKKER_VENDOR_PERIODIC_AUTO_DISPATCH")!="1")


def hashes(cur,cfg,uid):
    if not enabled():return []
    cur.execute("SELECT to_regclass(%s) AS relation",(TABLE,))
    if not cur.fetchone()["relation"]:raise obs.Reject
    cur.execute("""SELECT q.observation_hash FROM """+TABLE+""" q
        JOIN """+CLAIMS+""" c USING(observation_hash)
        JOIN """+RECEIPTS+""" a ON a.snapshot_sha256=c.snapshot_sha256
        JOIN """+SEEN+""" s USING(observation_hash)
        JOIN """+ROUTES+""" r USING(observation_hash)
        WHERE q.owner_id=%s AND a.owner_id=%s AND a.generation=%s
          AND a.binding_revision=%s AND a.mapping_revision=%s AND a.kind='current'
          AND q.snapshot_sha256=c.snapshot_sha256 AND q.proof_epoch=c.proof_epoch
          AND q.proof_sha256=c.proof_sha256 AND q.route_sha256=c.route_sha256
          AND q.binding_revision=c.binding_revision AND q.claimed_at=c.claimed_at
          AND c.route_sha256=a.route_sha256 AND c.binding_revision=r.binding_revision
          AND c.source_observed_at<=a.observed_at AND a.prepared_at<=c.claimed_at
          AND q.approved_at>=c.claimed_at AND s.state IN('attempted','unconfirmed')
          AND s.receipt IS NULL AND s.order_number IS NULL
          AND NOT EXISTS(SELECT 1 FROM """+CUTOVER+""" x WHERE x.observation_hash=s.observation_hash)
          AND NOT EXISTS(SELECT 1 FROM wokker_vendor_reviews.order_observation_alert_quarantine x WHERE x.observation_hash=s.observation_hash)
        ORDER BY q.observation_hash LIMIT 200""",(uid,uid,*cfg[:3]))
    rows=cur.fetchall()
    if len(rows)>=200:raise obs.Reject
    return [x["observation_hash"] for x in rows]


def automatic_hashes(cur,cfg,uid):
    from utils import vendor_cutover_quarantine as quarantine
    from utils import vendor_terminal_unknown as terminal
    return sorted(set(quarantine.hashes(cur,cfg,uid))|set(hashes(cur,cfg,uid))|set(terminal.hashes(cur,cfg,uid)))


def guard(cur,ident):
    # A new-runtime in-memory token may not deliver a held identity, even
    # after the feature flag is turned off. This is not a claim about old code.
    cur.execute("SELECT to_regclass(%s) AS relation",(TABLE,))
    if cur.fetchone()["relation"]:
        cur.execute("SELECT 1 FROM "+TABLE+" WHERE observation_hash=%s",(ident,))
        if cur.fetchone():raise obs.Reject


def action(key,uid,operation,expected=None,checked_at=None,clock=None):
    from utils import vendor_reverse_snapshot_review as review
    from utils import vendor_periodic_intake as auto
    from utils import vendor_observation_territories as territorial
    from utils import vendor_cutover_quarantine as quarantine
    from utils import vendor_periodic_stage as stage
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
            if operation=="preview":checked=stamp
            elif operation=="commit":
                try:checked=stage.timestamp(checked_at)
                except stage.Stop:raise obs.Reject from None
                if checked>stamp or stamp-checked>TTL:raise obs.Reject
            else:raise obs.Reject
            feed=obs._feed(cur);obs.check_feed(feed,uid,cfg,obs.expected_scope(mapping,cfg[4]))
            routes=auto.route_digest(cur,cfg,b,names,allowed)
            excluded=automatic_hashes(cur,cfg,uid)
            cur.execute("""SELECT s.*,c.snapshot_sha256,c.proof_epoch,c.proof_sha256,c.proof_state,
                    c.source_observed_at,c.route_sha256,c.binding_revision AS claim_binding,c.claimed_at,
                    a.owner_id AS receipt_owner,a.generation,a.binding_revision AS receipt_binding,
                    a.mapping_revision,a.route_sha256 AS receipt_route,a.kind,a.state AS receipt_state,
                    a.observed_at,a.prepared_at,a.display_day AS receipt_day,
                    r.binding_revision AS route_binding
                FROM """+SEEN+""" s LEFT JOIN """+CLAIMS+""" c USING(observation_hash)
                LEFT JOIN """+RECEIPTS+""" a ON a.snapshot_sha256=c.snapshot_sha256
                LEFT JOIN """+ROUTES+""" r USING(observation_hash)
                WHERE s.state IN('attempted','unconfirmed')
                  AND NOT(s.observation_hash=ANY(%s::text[]))
                ORDER BY s.observation_hash LIMIT 2 FOR UPDATE OF s""",(excluded,))
            rows=cur.fetchall()
            if len(rows)!=1:raise obs.Reject
            row=rows[0];legacy=obs._legacy_counts(cur,uid)
            if legacy["pending"] or legacy["uncertain"]:raise obs.Reject
            if (row["state"]!="attempted" or row["receipt"] is not None or row["order_number"] is not None
                    or row["receipt_owner"]!=uid or tuple(str(row[x]) for x in ("generation","receipt_binding","mapping_revision"))!=cfg[:3]
                    or row["kind"]!="current" or row["receipt_state"] not in ("prepared","acknowledged","superseded_unconfirmed")
                    or row["route_sha256"]!=routes or row["receipt_route"]!=routes
                    or row["claim_binding"]!=row["route_binding"] or row["claim_binding"] is None
                    or row["proof_state"] not in ("visible","absent") or row["proof_epoch"] is None
                    or row["receipt_day"]!=row["display_day"] or not row["claimed_at"]
                    or not row["source_observed_at"] or not row["observed_at"] or not row["prepared_at"]
                    or not row["source_observed_at"]<=row["observed_at"]<=row["prepared_at"]<=row["claimed_at"]<=checked):
                raise obs.Reject
            cur.execute("SELECT 1 FROM "+CUTOVER+" WHERE observation_hash=%s",(row["observation_hash"],))
            if cur.fetchone():raise obs.Reject
            plan=territorial.routing(cur,b,allowed)
            route=territorial.pinned(cur,plan,b,allowed,row) if plan is not None else None
            if not route or territorial.destination(route)["binding_revision"]!=str(row["claim_binding"]):raise obs.Reject
            ev=[uid,list(cfg[:3]),routes,feed["observed_at"].isoformat(),checked.isoformat(),
                row["observation_hash"],row["snapshot_sha256"],str(row["proof_epoch"]),row["proof_sha256"],
                str(row["claim_binding"]),row["claimed_at"].isoformat(),row["proof_state"],
                row["restaurant_key"],row["rating"],row["state"]]
            digest=hmac.new(cfg[4],b"vendor-attempt-hold-v1\x00"+json.dumps(ev,separators=(",",":"),ensure_ascii=True).encode(),hashlib.sha256).hexdigest()
            if operation=="preview":
                return {"ready":True,"uncertain":1,"decision_digest":digest,"checked_at":checked.isoformat(),
                        "restaurant":names[row["restaurant_key"]],"rating":row["rating"],
                        "claimed_at":row["claimed_at"].isoformat(),"proof_state":row["proof_state"],"original_state":"attempted"}
            review._digest(expected,digest)
            if not stopped():raise obs.Reject
            cur.execute("INSERT INTO "+TABLE+""" (observation_hash,snapshot_sha256,proof_epoch,proof_sha256,route_sha256,
                        binding_revision,claimed_at,owner_id,approved_at,decision_digest)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (row["observation_hash"],row["snapshot_sha256"],row["proof_epoch"],row["proof_sha256"],
                         row["route_sha256"],row["claim_binding"],row["claimed_at"],uid,stamp,digest))
            obs.v.actor(cur,key,uid)
            if not stopped() or obs.config()!=cfg:raise obs.Reject
            return {"state":"attempt_isolated_unknown","uncertain":1}
    except obs.Reject:raise obs.v.Conflict from None
