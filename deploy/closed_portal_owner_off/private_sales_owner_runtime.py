"""Separate closed Sales-enabled owner smoke, uses exact #1051 owner authority.

Default owner runtime remains unchanged. This launcher requires a separate
root private Sales mount receipt and never enables historical DB peer/public.
"""
import argparse
import asyncio
from datetime import datetime,timedelta,timezone
import json
import os
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import private_owner_runtime as owner
import launcher as p
from sales_private_mount import BoundPreview,OwnerSalesMount,pin

def main():
    a=argparse.ArgumentParser()
    a.add_argument("--receipt",required=True)
    a.add_argument("--sales-receipt",required=True)
    args=a.parse_args()
    uid,gid=os.getuid(),os.getgid();owner.need(uid==os.geteuid()>0 and gid==os.getegid()>0)
    v,end=owner.parse(owner.read_receipt(args.receipt,gid),uid,gid,os.getgroups())
    s=json.loads(owner.read_receipt(args.sales_receipt,gid),object_pairs_hook=owner.pairs)
    owner.need(set(s)==set("format mode owner_uid runtime_uid runtime_gid preview_path preview_sha256 transfer_receipt_sha256 runtime_approval_pin checked_at expires_at publication_allowed public_ingress business_writes historical_peer_enabled".split())
      and s["format"]=="WOKKER_OWNER_PRIVATE_SALES_MOUNT_V1" and s["mode"]=="PRIVATE_OWNER_REVENUE_ONLY"
      and s["owner_uid"]==v["owner_uid"] and s["runtime_uid"]==uid and s["runtime_gid"]==gid
      and s["publication_allowed"] is s["public_ingress"] is s["business_writes"] is s["historical_peer_enabled"] is False
      and pin(s["runtime_approval_pin"]) not in (v["runtime_approval_pin"],v["stage_plan_pin"]))
    checked,expires=owner.stamp(s["checked_at"]),owner.stamp(s["expires_at"])
    now=datetime.now(timezone.utc);owner.need(checked<=now<expires<=checked+timedelta(minutes=30))
    path=Path(s["preview_path"])
    owner.need(path.parent.parent==Path("/mnt/wokker-db-secure") and path.name=="preview.json")
    preview=BoundPreview(path,pin(s["preview_sha256"]),gid)
    owner.need(preview.read()["transfer_receipt_sha256"]==pin(s["transfer_receipt_sha256"]))
    owner.verify_pg_socket(v)
    p.prepare(v["session_secret"])
    l=p.checked_factory(owner.LOGIN,owner.PGSOCKET,55432,"postgres")
    ss=p.checked_factory(owner.SESSION,owner.PGSOCKET,55432,"postgres")
    owner.verify_role_acl(l,owner.LOGIN,v["owner_uid"],v["target_db_oid"])
    owner.verify_role_acl(ss,owner.SESSION,v["owner_uid"],v["target_db_oid"])
    owner.verify_pg_socket(v)
    app=p.build_app(p.owner_backend(l,ss,v["owner_uid"]),sales_mount=OwnerSalesMount(preview,v["owner_uid"]))
    print("PRIVATE_OWNER_SALES_REVENUE_ONLY_PRECHECK_OK",flush=True)
    asyncio.run(owner.run_private(app,min(end,expires)))
    return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception:
        print("HOLD_PRIVATE_OWNER_SALES_PRECHECK");raise SystemExit(78) from None
