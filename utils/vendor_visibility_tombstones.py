"""Opt-in visibility lifecycle; never infer dispute or a new publication.

The VPS records minimal keyed tombstones, while WOKKER independently proves
the disappeared visible records are terminal before accepting the snapshot.
No source retries, sends, or permission changes.
"""
from hashlib import sha256
import hmac
import os

from utils import vendor_periodic_stage as stage
from utils import vendor_reverse_snapshot as wire
from utils import vendor_partial_order_proof as partial

FLAG="WOKKER_VENDOR_PERIODIC_TERMINAL_MISSING"
START="WOKKER_VENDOR_PERIODIC_MISSING_START_SHA"
FILE="order-alert-visibility-tombstones.json"
VERSION="wokker-vendor-visibility-tombstones-v1"
LIMIT=1500


def enabled():
    return os.getenv(FLAG)=="1"


def _hash(key,domain,value):
    return hmac.new(key,domain+b"\x00"+wire.encode(value),"sha256").hexdigest()


def identity(grant,row):
    return _hash(grant[3],b"vendor-visible-order-identity",list(partial.key(row)))


def witness(grant,row):
    return _hash(grant[3],b"vendor-visible-order-witness",list(partial.witness(row)))


def encode(raw,grant,items):
    if (type(grant[3]) is not bytes or len(grant[3])!=32 or len(items)>LIMIT
            or any(type(k) is not str or type(v) is not str or not wire.HASH.fullmatch(k)
                   or not wire.HASH.fullmatch(v) for k,v in items.items())):
        raise stage.Stop("stage_unavailable")
    return wire.encode({"version":VERSION,"epoch":grant[0],"snapshot_sha256":sha256(raw).hexdigest(),
                        "items":items})


def load(fd,uid,gid,raw,grant):
    try:
        protected=stage.read_file(fd,FILE,wire.MAX_BODY,uid,gid,mode=0o600)
    except FileNotFoundError:
        # Never construct a replacement for lost history after activation.
        if os.getenv(START)!=sha256(raw).hexdigest():
            raise stage.Stop("stage_unavailable") from None
        return {}
    try:
        obj=wire.decode(protected)
        if (type(obj) is not dict or set(obj)!={"version","epoch","snapshot_sha256","items"}
                or type(obj["items"]) is not dict or encode(raw,grant,obj["items"])!=protected):
            raise ValueError
        return obj["items"]
    except Exception:raise stage.Stop("stage_unavailable") from None


def plan(mapping,previous,current,grant,stamp,tombs):
    """Complete validated snapshots only, permit same-day withdrawal candidate.

    The DB must independently reject nonterminal disappearance. Keep every
    same-day missing identity and exact witness throughout the grant, including
    rows from before permission; reappearance never becomes a new comment proof.
    """
    if previous is None:raise stage.Stop("stage_unavailable")
    old_at=stage.timestamp(previous["observed_at"])
    old=stage.proof(mapping,previous,old_at);new=stage.proof(mapping,current,stamp)
    if not grant[1]<=old_at<new["observed_at"]<=stamp<grant[2]:
        raise stage.Stop("observation_changed")
    if old["scope"]!=new["scope"] or new["window"][1]<old["window"][1]:
        raise stage.Stop("observation_changed")
    old_rows={partial.key(x):x for x in previous["rows"]}
    current_rows={partial.key(x):x for x in current["rows"]}
    items=dict(tombs);reappeared=set()
    for ident,row in current_rows.items():
        marker=identity(grant,row)
        if marker in items:
            if items[marker]!=witness(grant,row):raise stage.Stop("observation_changed")
            reappeared.add(ident)
    if new["window"]!=old["window"]:
        # Normal rollover semantics remain authoritative; only filter already
        # withdrawn identities from any subsequent rollover first-seen ledger.
        fresh,baseline=stage.compare(mapping,previous,current,stamp)
        return fresh,baseline,items,reappeared,set()
    if any(old_rows[k]!=current_rows[k] for k in old_rows.keys()&current_rows.keys()):
        raise stage.Stop("observation_changed")
    missing=old_rows.keys()-current_rows.keys()
    for ident in missing:
        row=old_rows[ident];k=identity(grant,row);v=witness(grant,row)
        if k in items and items[k]!=v:raise stage.Stop("observation_changed")
        items[k]=v
    if len(items)>LIMIT:raise stage.Stop("stage_unavailable")
    fresh=[x for k,x in current_rows.items() if k not in old_rows and k not in reappeared
           and x["display_group_day"]==current["through_date"]]
    return fresh,False,items,reappeared,missing
