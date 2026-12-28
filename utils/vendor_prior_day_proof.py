"""Separate prior-display-day proof codec; NO network, DB, claims or sender.

The caller must authenticate source, independently validate provider grants,
and construct the immutable manifest from owner-approved locked pending
records. A valid proof is only a candidate, never permission to send.
"""
from datetime import datetime, timedelta
from hashlib import sha256
import os
import re
from uuid import UUID

from utils import vendor_periodic_stage as stage, vendor_reverse_snapshot as wire
from utils import vendor_order_alert_proof as order
from utils.vendor_observation_outbox import clean_comment

FLAG = "WOKKER_VENDOR_PERIODIC_PRIOR_DAY_PROOF"
VERSION = "wokker-vendor-prior-display-day-v2"
_ITEM = {"restaurant_key", "source_key", "visible_order_number", "display_group_day",
         "rating", "kind", "binding_revision", "observation_hash", "origin_receipt_sha256"}
_CARD = {"restaurant_key", "source_key", "visible_order_number", "display_label",
         "rating", "verified_at", "state", "comment"}


def enabled():
    return os.getenv(FLAG) == "1"


def _hash(value):
    return type(value) is str and wire.HASH.fullmatch(value) is not None


def _uuid(value):
    return type(value) is str and str(UUID(value)) == value


def _manifest(raw, pins, grant, owner, route, base_sha, mapping, stamp):
    """Trusted expected owner/route/base/pins/grant must be current at both ends.
    Grant is the existing validated (epoch, start, end, raw_digest) tuple.
    """
    if not enabled():
        raise stage.Stop("permission_required")
    try:
        g = wire.decode(raw, limit=16384)
        if (type(g) is not dict or set(g) != {"version", "receipt", "owner",
                "route_sha256", "base_grant_sha256", "grant_sha256", "epoch", "pins",
                "not_before", "until", "item"} or wire.encode(g) != raw
                or g["version"] != VERSION or not _uuid(g["receipt"])
                or not all(_hash(x) for x in (owner, route, base_sha))
                or (g["owner"], g["route_sha256"], g["base_grant_sha256"]) != (owner, route, base_sha)
                or not _uuid(grant[0]) or type(grant[3]) is not bytes or len(grant[3]) != 32
                or g["epoch"] != grant[0] or g["grant_sha256"] != grant[3].hex()
                or g["pins"] != list(wire._pins(pins))
                or not isinstance(stamp, datetime) or stamp.tzinfo is None):
            raise ValueError
        start, end = stage.timestamp(g["not_before"]), stage.timestamp(g["until"])
        today = stamp.astimezone(stage.MOSCOW).date()
        if (not grant[1] <= start <= stamp < end <= grant[2]
                or end-start > timedelta(minutes=30)
                or start.astimezone(stage.MOSCOW).date() != today
                or end.astimezone(stage.MOSCOW).date() != today):
            raise ValueError
        row = g["item"]
        if (type(row) is not dict or set(row) != _ITEM
                or type(row["restaurant_key"]) is not str
                or row["restaurant_key"] not in mapping
                or row["source_key"] != mapping[row["restaurant_key"]]
                or row["kind"] != "restaurant_feedback"
                or type(row["rating"]) is not int or not 1 <= row["rating"] <= 5
                or row["display_group_day"] != (today-timedelta(days=1)).isoformat()
                or type(row["visible_order_number"]) is not str
                or not re.fullmatch(r"[0-9]{6}-[0-9]{7}", row["visible_order_number"])
                or not _uuid(row["binding_revision"])
                or not _hash(row["observation_hash"]) or not _hash(row["origin_receipt_sha256"])):
            raise ValueError
        stage.manifest_keys(mapping)
        return g, start, end
    except Exception:
        raise stage.Stop("permission_required") from None


def continuity(before,after):
    """Only monotonic independent current-day additions; prior rows immutable.
    Does not assign publication time, change date labels, or create send eligibility.
    Complete scope/window and old rows must agree exactly; any disappearance,
    changed identity/rating/point, or added prior-day record refuses the proof.
    """
    if before["window"]!=after["window"] or before["scope"]!=after["scope"]:
        return False
    old,new=before["order_observations"],after["order_observations"]
    if not set(old)<=set(new) or any(new[k]!=v for k,v in old.items()):
        return False
    return all(new[k][1]==after["window"][1] for k in set(new)-set(old))


def _snapshots(raw_before, raw_after, pins, mapping, item, start, stamp):
    a,b = wire.parse(raw_before, pins),wire.parse(raw_after,pins)
    p,q = stage.proof(mapping,a.observation,stamp),stage.proof(mapping,b.observation,stamp)
    ta,tb = p["observed_at"],q["observed_at"]
    if (not start <= ta < tb <= stamp or stamp-ta > stage.MAX_AGE
            or not continuity(p,q)):
        raise ValueError
    expected = {k:v for k,v in item.items() if k not in
                ("binding_revision","observation_hash","origin_receipt_sha256")}
    for snapshot in (a,b):
        matches = [r for r in snapshot.observation["rows"] if order.key(r) == order.key(item)]
        if len(matches) != 1 or matches[0] != expected:
            raise ValueError
    return a.digest,b.digest,ta,tb


def _card(card, item, ta, tb, *, raw=False):
    if (type(card) is not dict or set(card) != _CARD
            or any(type(card[k]) is not type(item[k]) or card[k] != item[k] for k in
                ("restaurant_key","source_key","visible_order_number","rating"))
            or card["display_label"] != "Вчера"):
        raise ValueError
    at = stage.timestamp(card["verified_at"])
    if not ta <= at <= tb:
        raise ValueError
    state, comment = card["state"], card["comment"]
    if state == "absent" and comment is None:
        pass
    elif (state == "visible" and type(comment) is str and comment.strip()
          and clean_comment(comment) and (raw or clean_comment(comment) == comment)):
        pass
    else:
        raise ValueError
    return at


def build(raw_manifest, raw_before, raw_after, before_card, after_card, *,
          pins, grant, owner, route, base_sha, mapping, stamp):
    """Source-side codec. Input cards must come from independently verified DOM.
    Compare raw comments first (redaction/truncation cannot conceal a change);
    only redacted text is included in the canonical output.
    """
    g,start,_ = _manifest(raw_manifest,pins,grant,owner,route,base_sha,mapping,stamp)
    try:
        a,b,ta,tb = _snapshots(raw_before,raw_after,pins,mapping,g["item"],start,stamp)
        t1 = _card(before_card,g["item"],ta,tb,raw=True)
        t2 = _card(after_card,g["item"],ta,tb,raw=True)
        if (not ta < t1 < t2 < tb
                or before_card["comment"] != after_card["comment"]
                or before_card["state"] != after_card["state"]):
            raise ValueError
        cards=[dict(x,comment=clean_comment(x["comment"])) for x in (before_card,after_card)]
        return wire.encode({"version":VERSION,"manifest_sha256":sha256(raw_manifest).hexdigest(),
                            "before_sha256":a,"after_sha256":b,"cards":cards})
    except Exception:
        raise stage.Stop("comment_unverified") from None


def parse(raw, raw_manifest, raw_before, raw_after, *, pins, grant, owner, route,
          base_sha, mapping, stamp, stable_key, expected_manifest_sha256):
    """Receiver codec. Reconstruct the exact approved manifest independently.
    Caller must still lock DB origin/pending/routes/claims/HOLD before any action.
    No delivery or ACK authority is returned; the digest is a candidate binding.
    """
    g,start,_ = _manifest(raw_manifest,pins,grant,owner,route,base_sha,mapping,stamp)
    try:
        from utils.yandex_collector_contract import stable_hash
        item=g["item"]
        if type(stable_key) is not bytes or len(stable_key)!=32:raise ValueError
        actual=stable_hash(stable_key,"vendor",item["source_key"],
                           "all-order-observation:"+item["visible_order_number"])
        if (not _hash(expected_manifest_sha256)
                or sha256(raw_manifest).hexdigest()!=expected_manifest_sha256
                or actual!=item["observation_hash"]):
            raise ValueError
        a,b,ta,tb = _snapshots(raw_before,raw_after,pins,mapping,item,start,stamp)
        p=wire.decode(raw,limit=16384)
        if (type(p) is not dict or set(p)!={"version","manifest_sha256","before_sha256","after_sha256","cards"}
                or p["version"]!=VERSION or wire.encode(p)!=raw
                or (p["manifest_sha256"],p["before_sha256"],p["after_sha256"])!=(expected_manifest_sha256,a,b)
                or type(p["cards"]) is not list or len(p["cards"])!=2):
            raise ValueError
        c1,c2=p["cards"]
        t1,t2=(_card(x,item,ta,tb) for x in p["cards"])
        if (not ta<t1<t2<tb or c1["state"]!=c2["state"] or c1["comment"]!=c2["comment"]):
            raise ValueError
        return {"proof_sha256":sha256(raw).hexdigest(),"manifest_sha256":expected_manifest_sha256,
                "before_sha256":a,"after_sha256":b,"observation_hash":actual,
                "origin_receipt_sha256":item["origin_receipt_sha256"],
                "state":c1["state"],"comment":c1["comment"],"verified_at":t2}
    except Exception:
        raise stage.Stop("comment_unverified") from None
