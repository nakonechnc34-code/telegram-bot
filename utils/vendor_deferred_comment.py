"""Immutable hold of an unclaimed order; no delivery claim.

Origin receipt identifies the queue creation. An authenticated newer proof
can independently re-certify an expired lease before a fresh intake; its
actual checked_at and digest refer to the newer proof, never the older one.
"""
from utils import vendor_observation_transport as obs
from utils import vendor_partial_order_proof as partial

TABLE="wokker_vendor_reviews.order_observation_deferred_comment"
SEEN="wokker_vendor_reviews.order_observation_seen"
RECEIPTS="wokker_vendor_reviews.order_observation_auto_receipt"
ROUTES="wokker_vendor_reviews.order_observation_route"
CLAIMS="wokker_vendor_reviews.order_observation_alert_claim"
RECOVERY_CLAIMS="wokker_vendor_reviews.order_observation_cutover_claim"

def enabled():return partial.enabled()

def records(cur,cfg,uid,*,pending=True,ident=None):
    """Only proven original own receipts, immutable route and still exact queue."""
    if not enabled():return {}
    cur.execute("SELECT to_regclass(%s) AS relation",(TABLE,))
    if not cur.fetchone()["relation"]:raise obs.Reject
    query="""SELECT d.* FROM """+TABLE+""" d
      JOIN """+RECEIPTS+""" a ON a.snapshot_sha256=d.origin_snapshot_sha256
      JOIN """+SEEN+""" s ON s.observation_hash=d.observation_hash
      JOIN """+ROUTES+""" r ON r.observation_hash=d.observation_hash
      WHERE a.owner_id=%s AND a.generation=%s AND a.binding_revision=%s AND a.mapping_revision=%s
      AND a.kind='current' AND a.queued>0 AND a.observed_at=s.first_seen
      AND a.display_day=s.display_day AND a.route_sha256=d.route_sha256
      AND r.binding_revision=d.binding_revision
      AND d.source_first_seen<=a.observed_at AND d.deferred_at>=a.prepared_at"""
    if pending:
        query+=""" AND s.state='pending' AND s.order_number IS NOT NULL AND s.receipt IS NULL
           AND NOT EXISTS(SELECT 1 FROM """+CLAIMS+""" c WHERE c.observation_hash=s.observation_hash)
           AND NOT EXISTS(SELECT 1 FROM """+RECOVERY_CLAIMS+""" c WHERE c.observation_hash=s.observation_hash)"""
    params=(uid,*cfg[:3])
    if ident is not None:query+=" AND d.observation_hash=%s";params+=(ident,)
    if not pending and ident is None:raise obs.Reject
    cur.execute(query+" ORDER BY d.observation_hash LIMIT 200000",params)
    rows=cur.fetchall()
    if len(rows)>=200000:raise obs.Reject
    return {x["observation_hash"]:x for x in rows}

def hashes(cur,cfg,uid):
    return list(records(cur,cfg,uid))

def any_pending(cur):
    """Safety fence is independent of the opt-in flag; never suppress or
    manually replay an already durable explicit unverified observation."""
    cur.execute("SELECT to_regclass(%s) AS relation",(TABLE,))
    if not cur.fetchone()["relation"]:return False
    cur.execute("SELECT 1 FROM "+TABLE+" d JOIN "+SEEN+" s USING(observation_hash) WHERE s.state='pending' LIMIT 1")
    return cur.fetchone() is not None


def missing_witnesses(cur,b,allowed,plan,saved,records,ids,routes,epoch):
    """Private exact witnesses for absent deferred rows; never a send proof.

    records() already joins the original receipt, immutable pin and pending
    queue with no receipt or claims. Recheck the live route and exact epoch;
    callers HMAC the result under the existing feed/ACL locks.
    """
    from utils import vendor_observation_territories as territorial
    if ids and plan is None:raise obs.Reject
    result=[]
    for ident in sorted(ids):
        row=saved.get(ident);record=records.get(ident)
        if (row is None or record is None or row["state"]!="pending" or row["receipt"] is not None
                or not obs.v.valid_order_number(row["order_number"])
                or record["route_sha256"]!=routes or str(record["proof_epoch"])!=epoch):
            raise obs.Reject
        route=territorial.pinned(cur,plan,b,allowed,row)
        if route is None or str(record["binding_revision"])!=territorial.destination(route)["binding_revision"]:
            raise obs.Reject
        result.append([ident,record["origin_snapshot_sha256"],str(record["proof_epoch"]),
                       record["source_first_seen"].isoformat(),record["route_sha256"],
                       str(record["binding_revision"]),record["proof_sha256"],record["proof_state"],
                       record["reason"],record["checked_at"].isoformat(),record["deferred_at"].isoformat(),
                       territorial.destination(route)])
    return result
