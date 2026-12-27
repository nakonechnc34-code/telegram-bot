"""Explicit per-order ordinary proof v2; never equate unverified with absence."""
import os
from datetime import timedelta
from hashlib import sha256
from utils import vendor_order_alert_proof as v1
from utils import vendor_periodic_stage as stage
from utils import vendor_reverse_snapshot as wire
from utils.vendor_observation_outbox import clean_comment

FLAG="WOKKER_VENDOR_PERIODIC_PARTIAL_PROOF"
VERSION="wokker-vendor-order-alert-proof-v2"
LEDGER_VERSION="wokker-vendor-order-witnesses-v1"
LEDGER="order-alert-witnesses.json"
FIELDS=("restaurant_key","visible_order_number","display_group_day","rating")
REASONS=("layout_unverified","comment_changed","scan_budget","proof_budget")
key=v1.key
witness=v1.witness

def enabled():return os.getenv(FLAG)=="1"

def marker(row,first):
    return {k:row[k] for k in FIELDS}|{"first_seen":first.isoformat()}

def evidence(row,first,stamp,raw=None,reason=None):
    base=marker(row,first)|{"checked_at":stamp.isoformat()}
    if reason is not None:
        if reason not in REASONS or raw is not None:raise stage.Stop("comment_unverified")
        return base|{"state":"unverified","comment":None,"reason":reason}
    item=v1.evidence(row,raw,first)
    return base|{"state":item["state"],"comment":item["comment"],"reason":None}

def _validate_marker(x,index,observed,stamp,not_before):
    if (type(x) is not dict or set(x)!=set(FIELDS)|{"first_seen"}
            or any(type(x[k]) is not str for k in ("restaurant_key","visible_order_number","display_group_day","first_seen"))
            or type(x["rating"]) is not int or index.get(key(x))!=witness(x)
            or x["display_group_day"]!=observed.astimezone(stage.MOSCOW).date().isoformat()):
        raise ValueError
    first=stage.timestamp(x["first_seen"])
    if not not_before<=first<=observed<=stamp or first.astimezone(stage.MOSCOW).date()!=observed.astimezone(stage.MOSCOW).date():
        raise ValueError
    return first

def build(raw_snapshot,epoch,proofs):
    return wire.encode({"version":VERSION,"epoch":epoch,"snapshot_sha256":sha256(raw_snapshot).hexdigest(),
                        "proofs":sorted(proofs,key=key)})

def bounded(raw_snapshot,epoch,proofs):
    """Keep an exact marker for every witness if text exceeds transport cap."""
    # Absence and explicit unknown are already bounded; reserve a null
    # marker for every visible text before admitting text in source priority.
    items={key(x):(x|{"state":"unverified","comment":None,"reason":"proof_budget"} if x["state"]=="visible" else x) for x in proofs}
    if len(items)!=len(proofs):raise stage.Stop("source_incomplete")
    remaining=wire.MAX_BODY-len(build(raw_snapshot,epoch,list(items.values())))
    for item in proofs:
        ident=key(item)
        if item["state"]!="visible":continue
        cost=len(wire.encode(item))-len(wire.encode(items[ident]))
        if cost<=remaining:
            items[ident]=item;remaining-=cost
    return build(raw_snapshot,epoch,list(items.values()))

def parse(raw,snapshot,raw_snapshot,epoch,stamp,not_before,*,allow_expired=False):
    try:
        p=wire.decode(raw)
        if (type(p) is not dict or set(p)!={"version","epoch","snapshot_sha256","proofs"}
                or p["version"]!=VERSION or p["epoch"]!=epoch
                or p["snapshot_sha256"]!=sha256(raw_snapshot).hexdigest()
                or type(p["proofs"]) is not list or len(p["proofs"])>=200 or wire.encode(p)!=raw):
            raise ValueError
        index={key(x):witness(x) for x in snapshot["rows"]}
        if len(index)!=len(snapshot["rows"]):raise ValueError
        observed=stage.timestamp(snapshot["observed_at"]);seen={}
        if p["proofs"]!=sorted(p["proofs"],key=key):raise ValueError
        for x in p["proofs"]:
            if (type(x) is not dict or set(x)!=set(FIELDS)|{"first_seen","checked_at","state","comment","reason"} or key(x) in seen):
                raise ValueError
            first=_validate_marker({k:x[k] for k in (*FIELDS,"first_seen")},index,observed,stamp,not_before)
            checked=stage.timestamp(x["checked_at"])
            if not first<=checked<=observed or (not allow_expired and stamp-checked>v1.TTL):
                raise ValueError
            if (x["state"]=="unverified" and x["comment"] is None and x["reason"] in REASONS):pass
            elif x["reason"] is None and x["state"]=="absent" and x["comment"] is None:pass
            elif (x["reason"] is None and x["state"]=="visible" and type(x["comment"]) is str
                    and x["comment"] and clean_comment(x["comment"])==x["comment"]):pass
            else:raise ValueError
            seen[key(x)]=x
        return seen
    except Exception:raise stage.Stop("comment_unverified") from None

def ledger(raw_snapshot,epoch,items):
    """Private witness metadata only; no text or absence assertion across restart."""
    return wire.encode({"version":LEDGER_VERSION,"epoch":epoch,
                        "snapshot_sha256":sha256(raw_snapshot).hexdigest(),"items":sorted(items,key=key)})

def parse_ledger(raw,previous,raw_snapshot,grant,stamp):
    try:
        p=wire.decode(raw)
        if (type(p) is not dict or set(p)!={"version","epoch","snapshot_sha256","items"}
                or p["version"]!=LEDGER_VERSION or p["epoch"]!=grant[0]
                or p["snapshot_sha256"]!=sha256(raw_snapshot).hexdigest()
                or type(p["items"]) is not list or len(p["items"])>=200
                or wire.encode(p)!=raw or p["items"]!=sorted(p["items"],key=key)):
            raise ValueError
        index={key(x):witness(x) for x in previous["rows"]}
        at=stage.timestamp(previous["observed_at"])
        seen={}
        for row in p["items"]:
            _validate_marker(row,index,at,stamp,grant[1])
            if key(row) in seen:raise ValueError
            seen[key(row)]=row
        return seen
    except Exception:raise stage.Stop("stage_unavailable") from None

def advance(previous,current,prior,grant,stamp,fresh):
    if previous is None or previous["through_date"]!=current["through_date"]:return {}
    index={key(x):witness(x) for x in current["rows"]};items=dict(prior)
    for ident,row in items.items():
        if index.get(ident)!=witness(row):raise stage.Stop("observation_changed")
    if stage.timestamp(previous["observed_at"])>=grant[1]:
        first=stage.timestamp(current["observed_at"])
        for row in fresh:
            if key(row) in items:raise stage.Stop("observation_changed")
            items[key(row)]=marker(row,first)
    if len(items)>=200:raise stage.Stop("source_incomplete")
    return items


ROLLOVER_FLAG="WOKKER_VENDOR_PERIODIC_ROLLOVER_CURRENT"


def rollover_enabled():return os.getenv(ROLLOVER_FLAG)=="1"


def rollover(previous,current,mapping,grant,stamp):
    """Exact adjacent-date first observations within one continuous grant.

    Return None on missing continuity, never synthetic proof. Current full source
    validation remains independent. The receiving DB independently compares its
    own prior visible witnesses and refuses any absent exact proof.
    """
    if previous is None:return None
    old_at=stage.timestamp(previous["observed_at"]);at=stage.timestamp(current["observed_at"])
    old_day=old_at.astimezone(stage.MOSCOW).date();day=at.astimezone(stage.MOSCOW).date()
    if (day!=old_day+timedelta(days=1) or not grant[1]<=old_at<at<=stamp<grant[2]
            or at-old_at>timedelta(minutes=15)):return None
    stage.proof(mapping,previous,old_at);stage.proof(mapping,current,stamp)
    old={key(x):witness(x) for x in previous["rows"]}
    new={key(x):witness(x) for x in current["rows"]}
    if any(new.get(key(x))!=witness(x) for x in previous["rows"] if x["display_group_day"]==old_day.isoformat()):
        return None
    if any(new[k]!=old[k] for k in old.keys()&new.keys()):return None
    items={key(x):marker(x,at) for x in current["rows"]
           if x["display_group_day"]==day.isoformat() and key(x) not in old}
    if len(items)>=200:raise stage.Stop("source_incomplete")
    return items


GROUP_SHIFT_FLAG="WOKKER_VENDOR_PERIODIC_GROUP_SHIFT"
GROUP_CANDIDATE="group-shift-candidate.json"


def group_shift_enabled():return os.getenv(GROUP_SHIFT_FLAG)=="1"


def group_shift(previous,current,mapping,grant,stamp):
    """Same-day display labels may change once; identity/rating/point may not.

    A provisional result is not notification proof. The reader must confirm
    it with the next full capture and retain first-observed witness times.
    """
    if previous is None or not grant:raise stage.Stop("observation_changed")
    old_at=stage.timestamp(previous["observed_at"]);at=stage.timestamp(current["observed_at"])
    day=current["through_date"];prior=current["from_date"]
    if (previous["through_date"]!=day or previous["from_date"]!=prior
            or not grant[1]<=old_at<at<=stamp<grant[2]
            or at-old_at>timedelta(minutes=15)):raise stage.Stop("observation_changed")
    stage.proof(mapping,previous,old_at);stage.proof(mapping,current,stamp)
    old={key(x):x for x in previous["rows"]};new={key(x):x for x in current["rows"]}
    if not old.keys()<=new.keys():raise stage.Stop("observation_changed")
    moved=set()
    for ident,row in old.items():
        candidate=new[ident]
        if candidate==row:continue
        if row["display_group_day"]!=day or candidate!=dict(row,display_group_day=prior):
            raise stage.Stop("observation_changed")
        moved.add(ident)
    fresh=[r for ident,r in new.items() if ident not in old]
    if not moved or any(r["display_group_day"]!=day for r in fresh):
        raise stage.Stop("observation_changed")
    return fresh,moved


def confirm_group_shift(previous,first,current,mapping,grant,stamp):
    """No disappearing provisional identity, no newly shifted old row."""
    fresh_a,moved_a=group_shift(previous,first,mapping,grant,stamp)
    fresh_b,moved_b=group_shift(previous,current,mapping,grant,stamp)
    first_at=stage.timestamp(first["observed_at"]);at=stage.timestamp(current["observed_at"])
    first_index={key(x):x for x in first["rows"]};latest={key(x):x for x in current["rows"]}
    if (moved_a!=moved_b or not timedelta(seconds=15)<=at-first_at<=timedelta(minutes=10)
            or any(latest.get(k)!=v for k,v in first_index.items())):raise stage.Stop("observation_changed")
    return fresh_b,moved_b,{key(x):first_at for x in fresh_a}
