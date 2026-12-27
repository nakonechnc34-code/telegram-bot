"""STAGED ONLY: read-only owner projection from the actual V2 PG17 schema.

No HTTP endpoint, session implementation, external I/O, claim or changes to V1.
A trusted future server must independently authenticate the owner session.
"""
from datetime import timedelta, timezone
import hashlib
import hmac

from psycopg2.extras import RealDictCursor
from labs import vendor_v2_protocol as v2

MAX_PAGE=100
STATES=("unqualified_witness","pending_unclaimed","attempted","unconfirmed","confirmed","inconsistent")
MOSCOW=timezone(timedelta(hours=3))

# Fixed SQL, all filter inputs are parameters. Current presence and one
# immutable claim/result are joined separately; storage ACK never says sent.
BASE="""WITH latest AS (
 SELECT snapshot_sha,observed_at,expires_at FROM wokker_vendor_v2.storage_receipt
 ORDER BY observed_at DESC LIMIT 1
), all_witnesses AS (
 SELECT o.review_hash,o.route_key,o.revision,o.rating,o.display_day,o.first_seen,
        w.restaurant_key,w.stored_observed_at,false AS unqualified
 FROM wokker_vendor_v2.observation o LEFT JOIN wokker_vendor_v2.source_witness w USING(review_hash)
 UNION ALL
 SELECT w.review_hash,w.route_key,w.revision,w.rating,w.display_day,NULL::timestamptz,
        w.restaurant_key,w.stored_observed_at,true
 FROM wokker_vendor_v2.source_witness w LEFT JOIN wokker_vendor_v2.observation o USING(review_hash)
 WHERE o.review_hash IS NULL
), exact AS (
 SELECT o.review_hash,o.route_key,o.revision::text AS revision,o.rating,o.display_day,o.first_seen,
        o.restaurant_key,o.stored_observed_at,
        l.snapshot_sha AS current_snapshot,l.observed_at,l.expires_at,p.proof_state,p.checked_at,
        a.claimed_at,a.snapshot_sha AS claim_snapshot,d.recorded_at,
        CASE WHEN o.unqualified AND a.review_hash IS NULL AND d.review_hash IS NULL THEN 'unqualified_witness'
             WHEN NOT o.unqualified AND a.review_hash IS NULL AND d.review_hash IS NULL THEN 'pending_unclaimed'
             WHEN a.review_hash IS NOT NULL AND d.review_hash IS NULL THEN 'attempted'
             WHEN a.review_hash IS NOT NULL AND d.state='unconfirmed' AND d.message_id IS NULL
                  AND d.chat_id IS NULL AND d.topic_id IS NULL THEN 'unconfirmed'
             WHEN a.review_hash IS NOT NULL AND d.state='confirmed' AND d.message_id>0
                  AND d.chat_id=a.chat_id AND d.topic_id=a.topic_id THEN 'confirmed'
             ELSE 'inconsistent' END AS state
 FROM all_witnesses o
 LEFT JOIN latest l ON true
 LEFT JOIN wokker_vendor_v2.presence p ON p.review_hash=o.review_hash AND p.snapshot_sha=l.snapshot_sha
 LEFT JOIN wokker_vendor_v2.claim a ON a.review_hash=o.review_hash
 LEFT JOIN wokker_vendor_v2.delivery_result d ON d.review_hash=a.review_hash
)
"""


def _selector(key,c,x):
    if type(key) is not bytes or len(key)<32:raise v2.Reject
    evidence=[c["owner_id"],str(c["generation"]),c["scope_sha"],c["route_sha"],x["review_hash"],
              x["route_key"],x["revision"],x["state"],x["current_snapshot"],x["claim_snapshot"]]
    return hmac.new(key,b"vendor-v2-exception-ref\x00"+v2.canonical(evidence),hashlib.sha256).hexdigest()


def _iso(value):
    return value.isoformat() if value is not None else None


def _reason(x,c,legacy_block,route_block,now):
    if x["state"] in ("attempted","unconfirmed"):return "previous_delivery_unknown_never_retry"
    if x["state"]=="confirmed":return "provider_receipt_recorded"
    if x["state"]=="unqualified_witness":return "first_seen_evidence_unqualified"
    if x["state"]!="pending_unclaimed":return "inconsistent_evidence_stop"
    if legacy_block:return "legacy_lane_unresolved_or_untransferred"
    if route_block:return "route_lane_unresolved"
    if not c["boundary"]<now<c["until_at"]:return "source_permission_inactive"
    if x["display_day"]!=now.astimezone(MOSCOW).date():return "date_not_current"
    if x["current_snapshot"] is None or x["proof_state"] is None:return "current_presence_missing"
    if x["proof_state"] not in ("visible","absent"):return "comment_proof_unverified"
    if (x["checked_at"] is None or not x["first_seen"]<=x["checked_at"]<=x["observed_at"]<=now
            or now-x["checked_at"]>timedelta(seconds=225)
            or min(x["expires_at"],c["until_at"])<=now+timedelta(seconds=75)):
        return "source_lease_or_proof_stale"
    return "restaurant_order_evidence_missing"


def read_owner_exceptions(db, session, verify_owner, selector_key, seal, seal_signature, seal_key, now,
                          *, route=None, state=None, include_confirmed=False, limit=50, attest=None):
    """Owner-only read-only bounded projection; never claims, previews or sends.

    verify_owner is a trusted server-side identity adapter (fake in this lab),
    not request body/URL data. No owner/session implementation is mounted.
    Expired source grant does not conceal history: actions stay unavailable.
    """
    actor=verify_owner(session)
    if type(actor) is not int or actor<=0 or type(limit) is not int or not 1<=limit<=MAX_PAGE or type(selector_key) is not bytes or len(selector_key)<32:
        raise v2.Reject
    if route is not None and type(route) is not str:raise v2.Reject
    if state is not None and state not in (*STATES,"unknown_result"):raise v2.Reject
    if type(include_confirmed) is not bool or (state=="confirmed" and not include_confirmed):raise v2.Reject
    with db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cur.execute("SHOW transaction_read_only")
        if cur.fetchone()["transaction_read_only"]!="on":raise v2.Reject
        cur.execute("SET LOCAL search_path=pg_catalog")
        cur.execute("SET LOCAL statement_timeout='2s'")
        cur.execute("SET LOCAL lock_timeout='500ms'")
        if attest is not None:attest(cur)
        c,routes,_,legacy_blocked=v2.scope(cur,seal,seal_signature,seal_key,now,require_active=False)
        if actor!=c["owner_id"] or (route is not None and route not in routes):raise v2.Reject
        # Counts stay full for all authorized lanes, not just the selected page.
        cur.execute(BASE+"SELECT route_key,state,count(*) AS n FROM exact GROUP BY route_key,state ORDER BY route_key,state")
        lane_counts={k:{s:0 for s in STATES} for k in sorted(routes)}
        for x in cur.fetchall():
            if x["route_key"] not in lane_counts or x["state"] not in STATES:raise v2.Reject
            lane_counts[x["route_key"]][x["state"]]=x["n"]
        route_blocked={k for k,counts in lane_counts.items() if counts["attempted"] or counts["unconfirmed"] or counts["inconsistent"]}
        # No raw id, source order number, comment, destination, claim or receipt
        # is serialized. The opaque ref is NOT a manual action capability.
        where=" WHERE (%s::text IS NULL OR route_key=%s) AND (%s::text[] IS NULL OR state=ANY(%s::text[])) AND (%s OR state<>'confirmed')"
        selected=None if state is None else ["attempted","unconfirmed","inconsistent"] if state=="unknown_result" else [state]
        params=(route,route,selected,selected,include_confirmed)
        cur.execute(BASE+"SELECT count(*) AS n FROM exact"+where,params)
        total=cur.fetchone()["n"]
        cur.execute(BASE+"SELECT * FROM exact"+where+" ORDER BY COALESCE(first_seen,stored_observed_at) DESC,review_hash LIMIT %s",(*params,limit))
        rows=[]
        for x in cur.fetchall():
            k=x["route_key"]
            if k not in routes or x["revision"]!=routes[k]["revision"]:raise v2.Reject
            rows.append({"review_ref":_selector(selector_key,c,x),"route_key":k,"rating":x["rating"],
                         "display_day":_iso(x["display_day"]),"first_seen":_iso(x["first_seen"]),
                         "restaurant_key":x["restaurant_key"],"stored_observed_at":_iso(x["stored_observed_at"]),
                         "state":x["state"],"reason":_reason(x,c,k in legacy_blocked,k in route_blocked,now),
                         "claimed_at":_iso(x["claimed_at"]),"result_at":_iso(x["recorded_at"]),
                         "manual_claim_allowed":False,"never_retry":x["state"] in ("attempted","unconfirmed","confirmed","inconsistent")})
        again=verify_owner(session)
        if type(again) is not int or again!=actor:raise v2.Reject
        return {"staged_read_only":True,"source_permission_active":c["boundary"]<now<c["until_at"],
                "restaurant_order_data_available":False,"short_order_available":False,"manual_claim_allowed":False,"total":total,"truncated":total>limit,
                "lanes":[{"route_key":k,"legacy_lane_blocked":k in legacy_blocked,"route_unresolved":k in route_blocked,
                          **lane_counts[k]} for k in sorted(routes)],"rows":rows}
