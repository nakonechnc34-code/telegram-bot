"""STAGED ONLY: privacy-minimised source contract adapter from existing Vendor proofs.

No source fetch, browser, transport, storage receipt, DB or sender. A real V2
source/receiver wire and schema for unqualified witnesses are still required.
"""
from datetime import timedelta
import hashlib
import hmac
import re
from uuid import UUID

from labs import vendor_v2_protocol as v2
from utils import vendor_periodic_stage as stage
from utils import vendor_reverse_snapshot as wire
from utils import vendor_partial_order_proof as partial
from utils.yandex_ui_poll import vendor_all_order_window


def valid_uuid(value):
    try:return type(value) is str and str(UUID(value))==value
    except (ValueError,TypeError,AttributeError):return False


def route_manifest(mapping, routes):
    if (type(routes) is not dict or set(routes)!=set(mapping)
            or any(type(r) is not dict or set(r)!={"route_key","revision"}
                    or type(r["route_key"]) is not str or re.fullmatch(r"[a-z0-9_]{1,32}",r["route_key"]) is None
                    or not valid_uuid(r["revision"]) for r in routes.values())):
        raise v2.Reject
    groups={}
    for r in routes.values():
        groups.setdefault(r["route_key"],set()).add(r["revision"])
    if len(groups)!=2 or any(len(x)!=1 for x in groups.values()) or len(set(next(iter(x)) for x in groups.values()))!=2:raise v2.Reject
    return v2.digest(routes)


def witness_sha(ident,restaurant,route,rating,display):
    return v2.digest([ident,restaurant,route["route_key"],route["revision"],rating,display])


def keyed_digest(key, domain, raw):
    if type(key) is not bytes or len(key)<32:raise v2.Reject
    return hmac.new(key,domain+b"\x00"+raw,hashlib.sha256).hexdigest()


def build_contract(raw_snapshot,raw_partial,*,expected_pins,mapping,stable_key,privacy_key,sign_key,
                   owner,generation,expected_scope,route_map,expected_route_map_sha,
                   proof_epoch,grant_from,grant_until,boundary,lease_until,now,
                   legacy_witnesses,known_v2_witnesses,source_authorized=False):
    """Reuse exact existing all-service visible source/partial proof validators.

    Missing first-seen proof stays unqualified. Never infer publication date,
    absent comment or fresh first_seen. HMAC reference is not a displayed
    order number. No output is a V1 ACK, V2 storage ACK or delivery receipt.
    """
    if (source_authorized is not True or type(owner) is not int or owner<=0
            or not valid_uuid(generation) or not valid_uuid(proof_epoch)
            or type(stable_key) is not bytes or len(stable_key)!=32
            or type(privacy_key) is not bytes or len(privacy_key)<32
            or type(sign_key) is not bytes or len(sign_key)<32
            or type(mapping) is not dict or len(mapping)!=14
            or not grant_from<=boundary<now<grant_until or not now<lease_until<=grant_until):
        raise v2.Reject
    for known in (legacy_witnesses,known_v2_witnesses):
        if (type(known) is not dict or len(known)>v2.MAX_IDENTITIES
                or any(not v2.valid_hash(k) or not v2.valid_hash(x) for k,x in known.items())):raise v2.Reject
    if set(legacy_witnesses)&set(known_v2_witnesses):raise v2.Reject
    routes_sha=route_manifest(mapping,route_map)
    if routes_sha!=expected_route_map_sha:raise v2.Reject
    try:
        snap=wire.parse(raw_snapshot,expected_pins)
        full=stage.proof(mapping,snap.observation,now) # rating/completeness guard
        stable=vendor_all_order_window(mapping,snap.observation,now,stable_key)
        at=stable["observed_at"]
        if (full["visible_rows"]!=stable["visible_rows"] or stable["scope"]!=expected_scope
                or not grant_from<=boundary<at<=now<lease_until<=at+timedelta(minutes=5)):
            raise ValueError
        proofs=partial.parse(raw_partial,snap.observation,raw_snapshot,proof_epoch,now,grant_from)
    except (ValueError,stage.Stop,wire.PullError):raise v2.Reject from None
    index={partial.key(x):x for x in snap.observation["rows"]}
    by_identity={}
    # stable identity must exactly match V1 semantics, not a new identity epoch.
    from utils.yandex_collector_contract import stable_hash
    for row in snap.observation["rows"]:
        ident=stable_hash(stable_key,"vendor",row["source_key"],"all-order-observation:"+row["visible_order_number"])
        if ident in by_identity or stable["order_observations"].get(ident)!=(row["restaurant_key"],row["display_group_day"],row["rating"]):
            raise v2.Reject
        by_identity[ident]=row
    result=[]
    for ident,row in sorted(by_identity.items()):
        restaurant=row["restaurant_key"];route=route_map[restaurant];rating=row["rating"];display=row["display_group_day"]
        witness=witness_sha(ident,restaurant,route,rating,display)
        old=legacy_witnesses.get(ident);known=known_v2_witnesses.get(ident)
        if (old is not None and old!=witness) or (known is not None and known!=witness):raise v2.Reject
        marker=None;item=proofs.get(partial.key(row))
        if old is not None:
            kind="legacy_match" # no new queue or migration of old state
        else:
            if item is not None:
                marker={"first_seen":item["first_seen"],"checked_at":item["checked_at"],
                        "proof_state":item["state"],"reason":item["reason"],
                        "proof_sha":keyed_digest(privacy_key,b"vendor-v2-partial-witness",wire.encode(item))}
            if known is not None:kind="known_v2"
            elif marker is not None and stage.timestamp(marker["first_seen"])>boundary:kind="new_marker"
            else:kind="unqualified_witness"
        # Raw short order number and guest text remain only in the transient
        # input proof. No persisted/displayed guessed order, no raw comment.
        result.append({"review_hash":ident,"restaurant_key":restaurant,
                       "route_key":route["route_key"],"revision":route["revision"],
                       "display_group_day":display,"rating":rating,"witness_sha":witness,
                       "short_order_ref":keyed_digest(privacy_key,b"vendor-v2-short-order",row["visible_order_number"].encode()),
                       "classification":kind,"marker":marker})
    if len(result)!=len(index) or len(result)!=stable["visible_rows"]:raise v2.Reject
    packet={"version":"vendor-v2-source-contract-lab","owner_id":owner,"generation":generation,
            "source_scope":stable["scope"],"route_map_sha":routes_sha,"source_pins":list(snap.pins),
            "source_snapshot_sha":snap.digest,"partial_proof_sha":keyed_digest(privacy_key,b"vendor-v2-partial-full",raw_partial),
            "proof_epoch":proof_epoch,"observed_at":at.isoformat(),"expires_at":lease_until.isoformat(),
            "window":list(stable["window"]),"visible_total":stable["visible_rows"],"witnesses":result}
    return {"packet":packet,"signature":v2.signed(sign_key,"vendor-v2-source-contract-lab",packet),
            "unqualified_count":sum(x["classification"]=="unqualified_witness" for x in result),
            "v2_ingest_ready":False,"storage_ack":False,"delivery_ready":False}
