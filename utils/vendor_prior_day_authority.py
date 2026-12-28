"""Read-only issuer for exact prior-day manifests from locked existing pending data.

No route, sender, database writes, transport or automatic reader changes.
An authenticated, durable owner decision must supply exact identity->UUID pairs;
the caller's independent authority callback must reread that decision.
"""
from datetime import timedelta
import hmac
from hashlib import sha256
import os

from utils import vendor_observation_transport as obs
from utils import vendor_periodic_intake as auto
from utils import vendor_deferred_comment as deferred
from utils import vendor_attempted_hold as hold
from utils import vendor_observation_territories as territorial
from utils import vendor_periodic_stage as stage
from utils import vendor_reverse_snapshot as wire
from utils import vendor_prior_day_proof as prior
from utils.yandex_collector_contract import stable_hash

FLAG = "WOKKER_VENDOR_PERIODIC_PRIOR_DAY_ISSUER"
CLAIMS = "wokker_vendor_reviews.order_observation_prior_day_claim"


def _seal(secret, domain, value):
    return hmac.new(secret, domain+b"\x00"+wire.encode(value), sha256).hexdigest()


def _manifest(row, origin, old, target, *, cfg, uid, pins, grant, route, base_sha,
              mapping, receipt, start, end, stamp):
    """Only explicit existing pending, visible, prior day and <24h."""
    ident=row["observation_hash"]
    first=row["first_seen"]
    today=stamp.astimezone(stage.MOSCOW).date()
    if (row["state"]!="pending" or row["visible"] is not True or row["receipt"] is not None
            or not row["order_number"] or row["display_day"]!=today-timedelta(days=1)
            or not stamp-timedelta(hours=24)<first<=stamp
            or old["observation_hash"]!=ident or old["route_sha256"]!=route
            or str(old["binding_revision"])!=target["binding_revision"]
            or origin["snapshot_sha256"]!=old["origin_snapshot_sha256"]
            or origin["owner_id"]!=uid or tuple(map(str,(origin["generation"],origin["binding_revision"],
                origin["mapping_revision"])))!=tuple(map(str,cfg[:3]))
            or origin["kind"]!="current" or origin["queued"]<=0
            or origin["observed_at"]!=first or origin["display_day"]!=row["display_day"]
            or origin["route_sha256"]!=route
            or not old["source_first_seen"]<=first<=origin["prepared_at"]<=old["deferred_at"]
            or row["restaurant_key"] not in mapping
            or stable_hash(cfg[4],"vendor",mapping[row["restaurant_key"]],
                          "all-order-observation:"+row["order_number"])!=ident):
        raise obs.Reject
    original=dict(identity=ident,snapshot=origin["snapshot_sha256"],owner=str(uid),
                  pins=list(map(str,cfg[:3])),route=route,first_seen=first.isoformat(),
                  day=row["display_day"].isoformat(),kind=origin["kind"],queued=origin["queued"],
                  prepared=origin["prepared_at"].isoformat(),deferred=old["deferred_at"].isoformat(),
                  origin_proof=old["proof_sha256"],origin_epoch=str(old["proof_epoch"]),
                  target=target["binding_revision"])
    owner=_seal(cfg[4],b"vendor-prior-owner-v1",str(uid))
    content=dict(version=prior.VERSION,receipt=receipt,owner=owner,route_sha256=route,
                 base_grant_sha256=base_sha,grant_sha256=grant[3].hex(),epoch=grant[0],pins=list(pins),
                 not_before=start,until=end,item=dict(restaurant_key=row["restaurant_key"],
                 source_key=mapping[row["restaurant_key"]],visible_order_number=row["order_number"],
                 display_group_day=row["display_day"].isoformat(),rating=row["rating"],
                 kind="restaurant_feedback",binding_revision=target["binding_revision"],
                 observation_hash=ident,origin_receipt_sha256=_seal(cfg[4],b"vendor-prior-origin-v1",original)))
    raw=wire.encode(content)
    prior._manifest(raw,pins,grant,owner,route,base_sha,mapping,stamp)
    return raw,route


def locked_manifests(cur, initial, session, uid, approval, *, grant, base_sha,
                     stamp, authority, subset=None, claimed=None):
    """Call inside same shared advisory-lock transaction; caller controls rollback.

    Approval tuple: (start ISO, expiry ISO, exact tuple of (identity, receipt UUID)).
    Authority callback is independent, reads a durable owner-approved exact scope,
    not a manifest received from the source. Never expose the returned raw orders.
    This adapter intentionally requires the separately deployed prior claim relation
    before issuing candidate proofs. No production DDL or sender is wired.
    """
    if os.getenv(FLAG)!="1" or not prior.enabled():raise obs.Reject
    if type(approval) is not tuple or len(approval)!=3 or authority()!=approval:raise obs.Reject
    start,end,selected=approval
    if (type(selected) is not tuple or not 1<=len(selected)<=35
            or any(type(x) is not tuple or len(x)!=2 or not prior._hash(x[0])
                   or not prior._uuid(x[1]) for x in selected)
            or len({x[0] for x in selected})!=len(selected)
            or len({x[1] for x in selected})!=len(selected)):
        raise obs.Reject
    if subset is not None:
        if (type(subset) is not tuple or not subset or len(set(subset))!=len(subset)
                or not set(subset)<={x[0] for x in selected}):
            raise obs.Reject
        selected=tuple(x for x in selected if x[0] in subset)
    if claimed is not None and (len(selected)!=1 or claimed["observation_hash"]!=selected[0][0]
            or str(claimed["receipt_id"])!=selected[0][1]):
        raise obs.Reject
    cfg,owner,b,mapping,names,allowed,feed,route=auto.locked(cur,initial,stamp)
    if owner!=uid or authority()!=approval:raise obs.Reject
    obs.v.actor(cur,session,uid)
    obs._check_fresh(feed,stamp)
    if feed["display_day"]!=stamp.astimezone(stage.MOSCOW).date():raise obs.Reject
    plan=territorial.routing(cur,b,allowed)
    if plan is None:raise obs.Reject
    old_records=deferred.records(cur,cfg,uid)
    if not {x[0] for x in selected}<=set(old_records):raise obs.Reject
    cur.execute("SELECT to_regclass(%s) AS relation",(CLAIMS,))
    if not cur.fetchone()["relation"]:raise obs.Reject
    output=[]
    for ident,receipt in selected:
        hold.guard(cur,ident)
        cur.execute("SELECT * FROM "+CLAIMS+" WHERE observation_hash=%s FOR UPDATE",(ident,))
        saved_claim=cur.fetchone()
        if claimed is None:
            if saved_claim:raise obs.Reject
        elif not saved_claim or dict(saved_claim)!=dict(claimed) or saved_claim["state"]!="attempted":
            raise obs.Reject
        cur.execute("SELECT * FROM "+deferred.SEEN+" WHERE observation_hash=%s FOR UPDATE",(ident,))
        row=cur.fetchone()
        old=old_records[ident]
        cur.execute("SELECT * FROM "+deferred.RECEIPTS+" WHERE snapshot_sha256=%s FOR UPDATE",
                    (old["origin_snapshot_sha256"],))
        origin=cur.fetchone()
        if not row or not origin:raise obs.Reject
        pin=territorial.pinned(cur,plan,b,allowed,row)
        if pin is None:raise obs.Reject
        output.append(_manifest(row,origin,old,territorial.destination(pin),cfg=cfg,uid=uid,
           pins=initial[0].pins,grant=grant,route=route,base_sha=base_sha,mapping=mapping,
           receipt=receipt,start=start,end=end,stamp=stamp))
    if authority()!=approval or not auto.authorized(initial):raise obs.Reject
    return tuple(output)


def validate_candidate(raw_proof, raw_manifest, raw_before, raw_after, *, locked_entries,
                       pins, grant, owner, base_sha, mapping, stamp, stable_key):
    """Receiver-side independent approval/manifest match; no durable claim or send."""
    exact=[route for raw,route in locked_entries if raw==raw_manifest]
    if len(exact)!=1:raise obs.Reject
    return prior.parse(raw_proof,raw_manifest,raw_before,raw_after,pins=pins,grant=grant,
                       owner=owner,route=exact[0],base_sha=base_sha,mapping=mapping,stamp=stamp,
                       stable_key=stable_key,expected_manifest_sha256=sha256(raw_manifest).hexdigest())
