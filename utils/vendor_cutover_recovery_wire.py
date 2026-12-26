"""One-time current cutover *pending order* re-read proof.

Separate from automatic new-order proof. This never indicates publication or a
new feedback ID. Root-only manifest is authorized by the owner receiver.
"""
from datetime import timedelta
from hashlib import sha256
import os
from uuid import UUID

from utils import vendor_periodic_stage as stage, vendor_reverse_snapshot as wire
from utils import vendor_order_alert_proof as order

FLAG="WOKKER_VENDOR_PERIODIC_CUTOVER_PROOF"
VERSION="wokker-vendor-cutover-recovery-v1"
MANIFEST="cutover-recovery-manifest.json"
FILE="cutover-recovery-proof.json"
PATH="/vendor-periodic/cutover-recovery-proof"


def enabled():
    return os.getenv(FLAG)=="1"


def canonical(manifest):
    return wire.encode(manifest)


def manifest(raw,base,grant,stamp):
    try:
        g=wire.decode(raw)
        if (type(g) is not dict or set(g)!={"version","receipt","epoch","not_before","until","feed_observed_at",
                   "pins","route_sha256","items"}
                or g["version"]!=VERSION or str(UUID(g["receipt"]))!=g["receipt"]
                or g["epoch"]!=grant[0] or g["pins"]!=list(base[0])
                or type(g["route_sha256"]) is not str or not wire.HASH.fullmatch(g["route_sha256"])
                or type(g["items"]) is not list or not 1<=len(g["items"])<=199
                or canonical(g)!=raw):raise ValueError
        start=stage.timestamp(g["not_before"]);end=stage.timestamp(g["until"])
        feed=stage.timestamp(g["feed_observed_at"])
        if (not grant[1]<=start<=stamp<end<=grant[2] or end-start>timedelta(minutes=30)
                or feed>start or feed.astimezone(stage.MOSCOW).date()!=stamp.astimezone(stage.MOSCOW).date()
                or end.astimezone(stage.MOSCOW).date()!=stamp.astimezone(stage.MOSCOW).date()):raise ValueError
        seen=set()
        for row in g["items"]:
            if (type(row) is not dict or set(row)!={"restaurant_key","visible_order_number","display_group_day","rating","binding_revision"}
                    or any(type(row[k]) is not str for k in ("restaurant_key","visible_order_number","display_group_day","binding_revision"))
                    or not 1<=len(row["restaurant_key"])<=100
                    or type(row["rating"]) is not int or not 1<=row["rating"]<=5
                    or str(UUID(row["binding_revision"]))!=row["binding_revision"]
                    or row["display_group_day"]!=feed.astimezone(stage.MOSCOW).date().isoformat()
                    or order.key(row) in seen):raise ValueError
            # Reuse exact order format; the backend also validates the full date.
            import re
            if not re.fullmatch(r"[0-9]{6}-[0-9]{7}",row["visible_order_number"]):raise ValueError
            seen.add(order.key(row))
        if g["items"]!=sorted(g["items"],key=order.key):raise ValueError
        return g,sha256(raw).hexdigest()
    except Exception:raise stage.Stop("permission_required") from None


def config(group,base,grant,stamp):
    fd=stage.open_directory(stage.CONFIG,0,group,0o750)
    try:return manifest(stage.read_file(fd,MANIFEST,wire.MAX_BODY,0,group),base,grant,stamp)
    except OSError:raise stage.Stop("permission_required") from None
    finally:os.close(fd)


def build(raw_snapshot,manifest_config,proofs):
    g,digest=manifest_config
    return wire.encode({"version":VERSION,"receipt":g["receipt"],"epoch":g["epoch"],
                        "manifest_sha256":digest,"snapshot_sha256":sha256(raw_snapshot).hexdigest(),
                        "proofs":sorted(proofs,key=order.key)})


def exact_rows(observation,manifest_config):
    g,_=manifest_config
    rows={order.key(x):x for x in observation["rows"]}
    selected=[]
    for item in g["items"]:
        row=rows.get(order.key(item))
        if row is None or order.witness(row)!=order.witness(item):raise stage.Stop("comment_unverified")
        selected.append((row,item["binding_revision"]))
    return selected


def parse(raw,observation,raw_snapshot,manifest_config,stamp):
    g,digest=manifest_config
    try:
        p=wire.decode(raw)
        if (type(p) is not dict or set(p)!={"version","receipt","epoch","manifest_sha256","snapshot_sha256","proofs"}
                or p["version"]!=VERSION or p["receipt"]!=g["receipt"] or p["epoch"]!=g["epoch"]
                or p["manifest_sha256"]!=digest or p["snapshot_sha256"]!=sha256(raw_snapshot).hexdigest()
                or type(p["proofs"]) is not list or len(p["proofs"])!=len(g["items"])
                or wire.encode(p)!=raw):raise ValueError
        if not stage.timestamp(g["not_before"])<=stamp<stage.timestamp(g["until"]):raise ValueError
        verified=stage.timestamp(observation["observed_at"])
        if not stage.timestamp(g["not_before"])<=verified<=stamp or stamp-verified>stage.MAX_AGE:raise ValueError
        expected={order.key(x):x for x in g["items"]};actual={}
        for x in p["proofs"]:
            if type(x) is not dict or set(x)!={"restaurant_key","visible_order_number","display_group_day","rating",
                                                  "binding_revision","verified_at","state","comment"}:raise ValueError
            ident=order.key(x)
            if (ident in actual or ident not in expected or
                    any(x[k]!=v or type(x[k]) is not type(v) for k,v in expected[ident].items())
                    or stage.timestamp(x["verified_at"])!=verified):raise ValueError
            if x["state"]=="absent" and x["comment"] is None:pass
            elif x["state"]=="visible" and type(x["comment"]) is str and x["comment"] and order.clean_comment(x["comment"])==x["comment"]:pass
            else:raise ValueError
            actual[ident]=x
        if set(actual)!=set(expected) or p["proofs"]!=sorted(p["proofs"],key=order.key):raise ValueError
        exact_rows(observation,manifest_config)
        return actual
    except Exception:raise stage.Stop("comment_unverified") from None


def discard(fd):
    try:os.unlink(FILE,dir_fd=fd);os.fsync(fd)
    except FileNotFoundError:pass
