"""OFF-by-default exact prior day claim/delivery lane; no background worker.
Never recover a token from persisted attempted/unknown state.
"""
from datetime import timedelta
from hashlib import sha256
import os
from psycopg2.extras import RealDictCursor

from utils import vendor_observation_transport as obs
from utils import vendor_periodic_intake as auto
from utils import vendor_order_alert_sender as sender
from utils import vendor_order_standing_grant as standing
from utils import vendor_observation_territories as territorial
from utils import vendor_prior_day_authority as authority
from utils import vendor_prior_day_proof as prior
from utils import vendor_periodic_stage as stage
from utils import vendor_reverse_snapshot as wire
from utils.vendor_observation_outbox import render
from utils import vendor_deferred_comment as deferred

FLAG="WOKKER_VENDOR_PERIODIC_PRIOR_DAY_RECEIVER"


def context(stamp):
    """Separate prior transfer authorization is independently required."""
    if (os.getenv(FLAG)!="1" or os.getenv("WOKKER_VENDOR_PERIODIC_PRIOR_DAY_SOURCE_ALLOWED")!="1"
            or not prior.enabled() or os.getenv(authority.FLAG)!="1"):
        raise obs.Reject
    initial=auto.config()
    permit=sender.config(stamp)
    base=os.getenv("WOKKER_VENDOR_PERIODIC_PRIOR_DAY_BASE_SHA256")
    grant_sha=os.getenv(standing.SCOPE_SHA)
    if (not initial or not standing.enabled() or not prior._hash(base)
            or not prior._hash(grant_sha) or not sender.authorized(initial,permit,stamp)):
        raise obs.Reject
    try:
        start=stage.timestamp(os.environ["WOKKER_VENDOR_PERIODIC_PRIOR_DAY_PERMISSION_FROM"])
        end=stage.timestamp(os.environ["WOKKER_VENDOR_PERIODIC_PRIOR_DAY_PERMISSION_UNTIL"])
    except (KeyError,stage.Stop):raise obs.Reject from None
    if not permit[1]<=start<=stamp<end<=permit[2]:raise obs.Reject
    return initial,(*permit,bytes.fromhex(grant_sha)),base


def _locked(cur, session, uid, approval, authority_read, body, stamp, ctx, claimed=None):
    if context(stamp)!=ctx:raise obs.Reject
    initial,grant,base_sha=ctx
    if type(body) is not dict or set(body)!={"manifest","before","after","proof"}:raise obs.Reject
    raw_manifest=wire.encode(body["manifest"]);item=body["manifest"]["item"]
    if not stage.timestamp(os.environ["WOKKER_VENDOR_PERIODIC_PRIOR_DAY_PERMISSION_FROM"])<=stage.timestamp(body["manifest"]["not_before"])<stage.timestamp(body["manifest"]["until"])<=stage.timestamp(os.environ["WOKKER_VENDOR_PERIODIC_PRIOR_DAY_PERMISSION_UNTIL"]):raise obs.Reject
    ident=item["observation_hash"]
    entries=authority.locked_manifests(cur,initial,session,uid,approval,grant=grant,
                      base_sha=base_sha,stamp=stamp,authority=lambda:authority_read(cur),
                      subset=(ident,),claimed=claimed)
    cfg,owner,b,mapping,names,allowed,feed,route=auto.locked(cur,initial,stamp)
    if owner!=uid or body["manifest"]["route_sha256"]!=route:raise obs.Reject
    checked_owner=authority._seal(cfg[4],b"vendor-prior-owner-v1",str(uid))
    # independently reconstructed manifest, route and current scope
    result=authority.validate_candidate(wire.encode(body["proof"]),raw_manifest,
                wire.encode(body["before"]),wire.encode(body["after"]),locked_entries=entries,
                pins=initial[0].pins,grant=grant,owner=checked_owner,base_sha=base_sha,
                mapping=mapping,stamp=stamp,stable_key=cfg[4])
    if (stamp-result["verified_at"]>stage.MAX_AGE
            or stage.timestamp(body["manifest"]["until"])<=stamp+timedelta(seconds=75)):
        raise obs.Reject
    cur.execute("SELECT * FROM "+deferred.SEEN+" WHERE observation_hash=%s FOR UPDATE",(ident,))
    row=cur.fetchone()
    if not row or row["state"]!="pending" or row["receipt"] is not None:raise obs.Reject
    plan=territorial.routing(cur,b,allowed)
    pin=territorial.pinned(cur,plan,b,allowed,row)
    if pin is None:raise obs.Reject
    target=territorial.destination(pin)
    if target["binding_revision"]!=item["binding_revision"] or context(stamp)!=ctx:raise obs.Reject
    return dict(row),result,target,pin["binding"],names


def _claim(session,uid,approval,authority_read,body,stamp,ctx):
    """Internal, returns a fresh in-memory token ONLY after commit."""
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        row,result,target,_,_=_locked(cur,session,uid,approval,authority_read,body,stamp,ctx)
        ident=row["observation_hash"]
        cur.execute("INSERT INTO "+authority.CLAIMS+"""
              (observation_hash,receipt_id,owner_id,origin_receipt_sha256,manifest_sha256,proof_sha256,
               route_sha256,binding_revision,chat_id,topic_id,claimed_at,state)
             VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'attempted') RETURNING *""",
             (ident,body["manifest"]["receipt"],uid,result["origin_receipt_sha256"],
              result["manifest_sha256"],result["proof_sha256"],body["manifest"]["route_sha256"],
              target["binding_revision"],target["chat_id"],target["topic_id"],stamp))
        claim=cur.fetchone()
        if not claim or context(stamp)!=ctx or authority_read(cur)!=approval:raise obs.Reject
        token=(dict(claim),row,target,sha256(wire.encode(body)).hexdigest())
    return token


def _deliver(session,uid,approval,authority_read,body,stamp,ctx,token,clock):
    claim,original,target,digest=token
    if sha256(wire.encode(body)).hexdigest()!=digest:raise obs.Reject
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        row,result,actual,binding,names=_locked(cur,session,uid,approval,authority_read,body,stamp,ctx,claim)
        if (row!=original or target!=actual or result["proof_sha256"]!=claim["proof_sha256"]
                or result["manifest_sha256"]!=claim["manifest_sha256"]
                or result["origin_receipt_sha256"]!=claim["origin_receipt_sha256"]
                or context(stamp)!=ctx or authority_read(cur)!=approval):raise obs.Reject
        actual_time=clock()
        if (context(actual_time)!=ctx or actual_time-row["first_seen"]>=timedelta(hours=24)
                or stage.timestamp(body["manifest"]["until"])<=actual_time+timedelta(seconds=75)
                or actual_time-result["verified_at"]>stage.MAX_AGE):raise obs.Reject
        receipt=None;state="unconfirmed"
        # Existing authorized Telegram binding/function, distinct prior date label.
        # Any uncertainty is terminal in this lane; the original deferred row
        # remains pending and excluded from today's ordinary queue.
        try:
            client=obs.v.api()
            obs.v.verify_group(client,binding["chat_id"])
            message=render(row,names[row["restaurant_key"]],result["comment"])
            message+="\nГруппа даты в Vendor: "+row["display_day"].isoformat()
            receipt=obs.v.send(client,binding["chat_id"],binding["topic_id"],message)
            if type(receipt) is int and receipt>0:state="sent"
        except Exception:pass
        cur.execute("UPDATE "+authority.CLAIMS+""" SET state=%s,provider_receipt=%s
                     WHERE observation_hash=%s AND state='attempted'""",
                    (state,receipt if state=="sent" else None,row["observation_hash"]))
        if cur.rowcount!=1:raise obs.Reject
        if state=="sent":
            cur.execute("UPDATE "+deferred.SEEN+""" SET state='sent',receipt=%s,order_number=NULL
                        WHERE observation_hash=%s AND state='pending' AND receipt IS NULL AND order_number=%s""",
                        (receipt,row["observation_hash"],row["order_number"]))
            if cur.rowcount!=1:raise obs.Reject
        return state


def send_one(session,uid,approval,authority_read,fetch,clock):
    """Synchronous internal owner-authorized operation, not a bulk retry loop.

    fetch is a pinned mTLS read of exactly one signed source artifact, called
    twice independently. No claim is created from caller-supplied proof.
    Claim remains attempted on any interruption, no automatic retry.
    """
    stamp=clock();ctx=context(stamp)
    body=fetch();stamp=clock()
    if context(stamp)!=ctx:raise obs.Reject
    token=_claim(session,uid,approval,authority_read,body,stamp,ctx)
    fresh=fetch()
    return _deliver(session,uid,approval,authority_read,fresh,clock(),ctx,token,clock)
