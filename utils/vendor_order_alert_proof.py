"""Private, explicitly permitted order-observation proof, never a feedback identity.

Only already redacted text leaves the reader. A short-lived proof is tied to
one full canonical snapshot and the separate root-owned transfer grant.
"""
from datetime import timedelta
from hashlib import sha256
import os
from uuid import UUID

from utils import vendor_periodic_stage as stage
from utils import vendor_order_standing_grant as standing
from utils import vendor_reverse_snapshot as wire
from utils.vendor_observation_outbox import clean_comment

FLAG="WOKKER_VENDOR_PERIODIC_ORDER_PROOFS"
VERSION="wokker-vendor-order-alert-proof-v1"
PATH="/vendor-periodic/order-alert-proof"
FILE="order-alert-proofs.json"
TTL=timedelta(minutes=10)


def enabled():
    return os.getenv(FLAG)=="1"


def permission(raw,base,stamp,*,env=None):
    try:
        g=wire.decode(raw,limit=16384)
        v2=standing.enabled(env)
        common={"version","not_before","until","base_grant_sha256",
                "provider_allows_comment_transfer","provider_permission_reference"}
        fields=common|({"scope_id","scope","technical_lease_seconds","route_sha256",
                       "provider_allows_standing_comment_transfer"} if v2 else {"epoch"})
        if (type(g) is not dict or set(g)!=fields
                or g["version"]!=(standing.VERSION if v2 else VERSION)
                or g["provider_allows_comment_transfer"] is not True
                or type(g["provider_permission_reference"]) is not str
                or not 1<=len(g["provider_permission_reference"].strip())<=512
                or not base[2] or g["base_grant_sha256"]!=base[3].hex()):
            raise stage.Stop("permission_required")
        digest=sha256(raw).digest()
        if v2:
            if (str(UUID(g["scope_id"]))!=g["scope_id"] or g["scope"]!=standing.SCOPE
                    or type(g["technical_lease_seconds"]) is not int
                    or g["technical_lease_seconds"]!=standing.LEASE_SECONDS
                    or standing.LEASE_SECONDS!=stage.INTERVAL
                    or g["provider_allows_standing_comment_transfer"] is not True):
                raise stage.Stop("permission_required")
            epoch=standing.effective_epoch(digest.hex(),g["route_sha256"])
        else:
            if str(UUID(g["epoch"]))!=g["epoch"]:raise stage.Stop("permission_required")
            epoch=g["epoch"]
        start=stage.timestamp(g["not_before"]);end=stage.timestamp(g["until"])
        if not standing.window(start,end,stamp,v2) or end>base[1]:
            raise stage.Stop("permission_expired")
        # Same immutable grant tuple across all fresh five-minute snapshot
        # leases; the operator/provider window is never advanced by code.
        return epoch,start,end,digest
    except stage.Stop:raise
    except Exception:raise stage.Stop("permission_required") from None

def config(group,base,stamp):
    fd=stage.open_directory(stage.CONFIG,0,group,0o750)
    try:return permission(stage.read_file(fd,"alerts-grant.json",16384,0,group),base,stamp)
    except OSError:raise stage.Stop("permission_required") from None
    finally:os.close(fd)


def key(row):
    return row["restaurant_key"],row["visible_order_number"]


def witness(row):
    return (*key(row),row["display_group_day"],row["rating"])


def evidence(row,raw,stamp):
    """Sanitize before spool/transport; null must be explicitly proved by DOM."""
    if raw is None:state="absent";comment=None
    else:
        if type(raw) is not str or not raw.strip() or len(raw)>8000:raise stage.Stop("comment_unverified")
        comment=clean_comment(raw)
        if not comment:raise stage.Stop("comment_unverified")
        state="visible"
    return {k:row[k] for k in ("restaurant_key","visible_order_number","display_group_day","rating")} | {
        "first_seen":stamp.isoformat(),"state":state,"comment":comment}


def build(raw_snapshot,epoch,proofs):
    return wire.encode({"version":VERSION,"epoch":epoch,"snapshot_sha256":sha256(raw_snapshot).hexdigest(),
                        "proofs":sorted(proofs,key=key)})


def parse(raw,snapshot,raw_snapshot,epoch,stamp,not_before,*,allow_expired=False):
    """Revalidate exact tuple, current-day presence, age and canonical sanitized data."""
    try:
        p=wire.decode(raw)
        if (type(p) is not dict or set(p)!={"version","epoch","snapshot_sha256","proofs"}
                or p["version"]!=VERSION or p["epoch"]!=epoch
                or p["snapshot_sha256"]!=sha256(raw_snapshot).hexdigest()
                or type(p["proofs"]) is not list or len(p["proofs"])>=200
                or wire.encode(p)!=raw):raise ValueError
        index={key(x):witness(x) for x in snapshot["rows"]}
        if len(index)!=len(snapshot["rows"]):raise ValueError
        seen={}
        observed=stage.timestamp(snapshot["observed_at"])
        for x in p["proofs"]:
            if (type(x) is not dict or set(x)!={"restaurant_key","visible_order_number","display_group_day",
                         "rating","first_seen","state","comment"}
                    or any(type(x[k]) is not str for k in ("restaurant_key","visible_order_number","display_group_day","first_seen"))
                    or type(x["rating"]) is not int or key(x) in seen or index.get(key(x))!=witness(x)
                    or x["display_group_day"]!=snapshot["through_date"]):raise ValueError
            first=stage.timestamp(x["first_seen"])
            if not_before>first or first>observed or first>stamp or first.astimezone(stage.MOSCOW).date()!=observed.astimezone(stage.MOSCOW).date():
                raise ValueError
            if (x["state"]=="absent" and x["comment"] is None):pass
            elif (x["state"]=="visible" and type(x["comment"]) is str
                    and x["comment"] and clean_comment(x["comment"])==x["comment"]):pass
            else:raise ValueError
            if not allow_expired and stamp-first>TTL:raise ValueError
            seen[key(x)]=x
        if p["proofs"]!=sorted(p["proofs"],key=key):raise ValueError
        return seen
    except Exception:raise stage.Stop("comment_unverified") from None


def carry(previous,current,prior,stamp):
    """Only still-visible unchanged current-day proofs, capped to ten minutes."""
    if previous is None or previous["through_date"]!=current["through_date"]:return []
    index={key(x):witness(x) for x in current["rows"]}
    kept=[]
    for ident,row in prior.items():
        if index.get(ident)!=witness(row):raise stage.Stop("comment_unverified")
        if stamp-stage.timestamp(row["first_seen"])<=TTL:kept.append(row)
    return kept


def discard(fd):
    try:os.unlink(FILE,dir_fd=fd);os.fsync(fd)
    except FileNotFoundError:pass
