#!/usr/bin/env python3
"""Root-only combined owner+Sales receipt. No new grants, app start or public ingress."""
import argparse
from datetime import datetime,timedelta,timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import stat

PEER_HELPER_SHA="b2052b8d663815f049cc42abf14d9c5674ae861477ad37dbb863d8c11f24297a"
REV="6eb8042ef0c94b618f9ad2919b28684d9c4d0b46"
BASE_REV="2d2d6c5a4d7ef06b6793c4bee82b42ef84df2747"
BASE_TAG="wokker-private-owner-off/runtime:"+BASE_REV
TAG="wokker-private-owner-sales-off/runtime:"+REV
ENTRY=["python","-I","-B","/app/deploy/closed_portal_owner_off/launcher.py"]
PINS={
 "routes/portal_control.py": "bb00122766981456eb5dbc8d748d44434073ef51",
 "routes/portal_pilot.py": "4f6e21f9350f62f6f7322896d58b8dfa548555e9",
 "routes/portal_timesheet.py": "d11c8dd4fa2343b4c80e4f84394babcf81a2f5d1",
 "routes/procurement.py": "f2c91b92346dcafaaf3615cbbeeaf00d4b59ae14",
 "routes/timesheet.py": "4fd091f7735c179c8f6de696f49bcd9a60a564da",
 "utils/closed_read_gateway_off.py": "68e88cd427c67386728f158d292febcccdf3273f",
 "deploy/closed_portal_owner_off/launcher.py": "c20e9bb19bc4209db5f90e78effe481bb59096e8",
 "deploy/closed_portal_owner_off/private_owner_runtime.py": "da7e79ff05567ac43e8e41a5cb018c96f3758ad4",
 "deploy/closed_portal_owner_off/sales_private_mount.py": "2641100db018f10750357c1c7b7ec50eb056bccb",
 "deploy/closed_portal_owner_off/private_sales_owner_runtime.py": "29163cb4fae372bf437679cc40b08c0544ac86ca",
 "deploy/closed_portal_owner_off/sales_legacy_history.py": "5014a5fd36d0b64beb121fc4964bcddee9823d38"
}
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(s):return isinstance(s,str) and bool(re.fullmatch(r"[a-f0-9]{64}",s)) and s!="0"*64
def load_peer(path):
    q=Path(path); st=q.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISREG(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o600)
    need(sha(q.read_bytes())==PEER_HELPER_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_peer",q)
    p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
    return p
def combined(raw,base_id):
    x=json.loads(raw)
    need(x["format"]=="PRIVATE_OWNER_SALES_OVERLAY_BUILD_ONLY_V1" and x["source_revision"]==REV
         and x["base_tag"]==BASE_TAG and x["base_config_id"]==base_id and x["tag"]==TAG
         and x["activation"]=="HOLD" and x["containers_unchanged"] is True
         and x["public_ingress"] is x["runtime_started"] is x["historical_peer_enabled"] is x["publication_allowed"] is False
         and x["source_blob_pins"]==PINS and set(x["source_file_sha256"])==set(PINS)
         and all(pin(v) for v in x["source_file_sha256"].values()) and pin(x["dockerfile_sha256"]))
    need(re.fullmatch(r"sha256:[a-f0-9]{64}",x["local_config_id"]) is not None)
    return x
def read_group_receipt(path,gid):
    q=Path(path);need(q.is_absolute() and q.resolve()==q)
    d=q.parent.lstat()
    need(stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==gid and stat.S_IMODE(d.st_mode)==0o750)
    fd=os.open(q,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_gid==gid and stat.S_IMODE(st.st_mode)==0o440 and 0<st.st_size<=8192)
        return f.read(8193)
def sales(raw,owner_id,uid,gid,now):
    x=json.loads(raw)
    need(set(x)==set("format mode owner_uid runtime_uid runtime_gid preview_path preview_sha256 transfer_receipt_sha256 runtime_approval_pin checked_at expires_at publication_allowed public_ingress business_writes historical_peer_enabled".split()))
    need(x["format"]=="WOKKER_OWNER_PRIVATE_SALES_MOUNT_V1" and x["mode"]=="PRIVATE_OWNER_REVENUE_ONLY"
         and x["owner_uid"]==owner_id and x["runtime_uid"]==uid and x["runtime_gid"]==gid
         and x["publication_allowed"] is x["public_ingress"] is x["business_writes"] is x["historical_peer_enabled"] is False)
    need(all(pin(x[k]) for k in ("preview_sha256","transfer_receipt_sha256","runtime_approval_pin")))
    path=Path(x["preview_path"])
    need(path.parent.parent==Path("/mnt/wokker-db-secure") and path.name=="preview.json")
    start=datetime.fromisoformat(x["checked_at"]);end=datetime.fromisoformat(x["expires_at"])
    need(start.utcoffset() is not None and end.utcoffset() is not None and start<=now<end<=start+timedelta(minutes=30))
    return x,end
def verify_image(p,x):
    iid=x["local_config_id"]
    result=json.loads(p.cmd(["docker","image","inspect",TAG]))
    need(type(result) is list and len(result)==1 and result[0]["Id"]==iid)
    c=result[0]["Config"]
    need(c.get("Entrypoint")==ENTRY and not c.get("Cmd") and not c.get("ExposedPorts") and not c.get("Volumes")
         and c.get("Labels",{}).get("org.wokker.private-owner-overlay")==BASE_REV
         and c.get("Labels",{}).get("org.wokker.private-owner-sales-overlay")==REV)
    code="import hashlib,os,stat\nfiles="+repr(x["source_file_sha256"])+"\nfor k,v in files.items():\n p='/app/'+k\n assert stat.S_IMODE(os.stat(p).st_mode)==0o644 and hashlib.sha256(open(p,'rb').read()).hexdigest()==v\nassert all(os.access('/app/frontend/'+x,os.R_OK) for x in ('portal-pilot.html','portal-pilot.css','portal-pilot.js'))\nprint('COMBINED_RUNTIME_FILES_READABLE_EXACT')"
    need(p.cmd(["docker","run","--rm","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true","--user",str(p.UID)+":"+str(p.UID),"--pids-limit","32","--memory","128m","--entrypoint","python",iid,"-I","-B","-c",code])=="COMBINED_RUNTIME_FILES_READABLE_EXACT")
    p.proof(iid)
def make_runtime_dirs(out,path,uid):
    path.mkdir(mode=0o700);os.chown(path,uid,uid);os.chmod(path,0o700)
    rdir=out/"runtime-receipt";rdir.mkdir(mode=0o750);os.chown(rdir,0,uid);os.chmod(rdir,0o750)
    return rdir
def main():
    need(os.geteuid()==0)
    a=argparse.ArgumentParser()
    for name in ("peer-helper","peer-applied","owner-recovery","combined-overlay","sales-receipt","output-dir","approved-peer-plan","approval-ref"):
        a.add_argument("--"+name,required=True)
    v=a.parse_args();p=load_peer(v.peer_helper)
    peer_raw=p.protected(v.peer_applied); peer=json.loads(peer_raw);plan=peer["plan"]
    need(peer["format"]=="PRIVATE_OWNER_PEER_APPLIED_V1" and peer["result"]=="TWO_PEER_ROLES_VERIFIED_NO_PUBLIC"
         and peer["plan_pin"]==p.sha(p.canonical(plan))==v.approved_peer_plan and plan["format"]=="PRIVATE_OWNER_PEER_REVIEW_V2"
         and plan["uid"]==plan["gid"]==p.UID and plan["public_ingress"] is False)
    need(v.approval_ref and len(v.approval_ref)<200)
    owner=json.loads(p.protected(v.owner_recovery));uid=owner["owner_uid"]
    need(owner.get("format")=="HISTORICAL_OWNER_CHAIN_READONLY_V1" and owner.get("aggregate_target_outcome")=="OWNER_AGGREGATE_MATCH_ONLY" and type(uid) is int and 0<uid<10**18)
    need(p.pg("SELECT count(*) FROM central_pilot.owner_binding WHERE active AND user_id="+str(uid)+" AND plan_pin='"+plan["stage_plan_pin"]+"';")=="1")
    overlay_raw=p.protected(v.combined_overlay);x=combined(overlay_raw,plan["image_id"])
    sales_raw=read_group_receipt(v.sales_receipt,p.UID);now=datetime.now(timezone.utc);s,sales_end=sales(sales_raw,uid,p.UID,p.UID,now)
    p.verify_roles(True);p.verify_map()
    need(p.socket_acl()==(p.ACL_AFTER,plan["socket_identity"]))
    need(p.sha(p.config(p.HBA)[0])==plan["hba_after"] and p.sha(p.config(p.IDENT)[0])==plan["ident_after"])
    verify_image(p,x)
    st=(p.SOCKET/".s.PGSQL.55432").lstat();need(stat.S_ISSOCK(st.st_mode))
    out=p.rootdir(v.output_dir);need(not list(out.iterdir()))
    path=Path("/run/wokker-portal-owner-pilot")
    rdir=make_runtime_dirs(out,path,p.UID)
    now=datetime.now(timezone.utc);end=min(sales_end,now+timedelta(minutes=20));need(now<end)
    approval_pin=sha(p.canonical({"peer":sha(peer_raw),"overlay":sha(overlay_raw),"sales":sha(sales_raw),"ref":v.approval_ref}))
    need(approval_pin!=s["runtime_approval_pin"])
    receipt={"format":"WOKKER_OWNER_PRIVATE_RUNTIME_V1","mode":"PRIVATE_OWNER_SMOKE_ONLY","runtime_uid":p.UID,"runtime_gid":p.UID,"owner_uid":uid,"session_secret":secrets.token_hex(32),"stage_plan_pin":plan["stage_plan_pin"],"stage_applied_manifest_pin":plan["stage_applied_manifest_pin"],"runtime_approval_pin":approval_pin,"hba_peer_review_pin":peer["plan_pin"],"source_receipt_pin":sha(overlay_raw),"target_system_id":str(plan["identity"]["target_system_id"]),"target_db_oid":int(plan["identity"]["target_db_oid"]),"pg_socket_device":st.st_dev,"pg_socket_inode":st.st_ino,"created_at":now.isoformat(),"expires_at":end.isoformat(),"public_ingress":False,"module_writes":False}
    fd=os.open(rdir/"runtime.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o440)
    with os.fdopen(fd,"wb") as f:
        os.fchown(f.fileno(),0,p.UID);os.fchmod(f.fileno(),0o440);f.write(p.canonical(receipt));f.flush();os.fsync(f.fileno())
    print("PRIVATE_COMBINED_OWNER_SALES_RECEIPT_READY_NO_APP_NO_PUBLIC")
if __name__=="__main__":
    try:main()
    except Exception:print("HOLD_PRIVATE_COMBINED_RECEIPT");raise SystemExit(78) from None
