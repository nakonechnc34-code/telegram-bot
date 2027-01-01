#!/usr/bin/env python3
"""Build two reviewed exclusive Sales route files; reissue private receipt only."""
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
import subprocess

REV="fe1731701356f765082d8f5a2d7401c6d74bf0ab"
SOURCE_PINS={"routes/portal_pilot.py":"d398d88f55dda5802da30bec7897baf2af223a6bbf3462dc0c0fdaca3ff7e9be","deploy/closed_portal_owner_off/launcher.py":"9359f88b1f0f5ae8906027844e2d3c03ae38fbd436bb7893389eb24dd6999211"}
PEER_SHA="b2052b8d663815f049cc42abf14d9c5674ae861477ad37dbb863d8c11f24297a"
BASE_REV="8ffe501fe86efd3ee31e8bd38e7cd64b64c54d86"
SALES_REV="6eb8042ef0c94b618f9ad2919b28684d9c4d0b46"
BASE_TAG="wokker-private-owner-sales-pg-visible-off/runtime:"+BASE_REV
TAG="wokker-private-owner-sales-exclusive-off/runtime:"+REV
ENTRY=["python","-I","-B","/app/deploy/closed_portal_owner_off/launcher.py"]
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def raw(path,mode=0o600,gid=None):
    q=Path(path);need(q.is_absolute() and q.resolve()==q)
    fd=os.open(q,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==mode
             and (gid is None or st.st_gid==gid) and 0<st.st_size<=1000000)
        return f.read(1000001)
def rootdir(path):
    q=Path(path);s=q.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700 and not list(q.iterdir()))
    return q
def save(path,data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
def canonical(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def docker(args,cfg,timeout=90,missing=False):
    r=subprocess.run(["/usr/bin/docker","--config",str(cfg),"--host","unix:///var/run/docker.sock"]+args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,
        env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C","DOCKER_BUILDKIT":"0"})
    if missing and r.returncode:return None
    need(r.returncode==0);return r.stdout
def inspect(tag,cfg,missing=False):
    r=docker(["image","inspect",tag],cfg,missing=missing)
    if r is None:return None
    v=json.loads(r);need(type(v)is list and len(v)==1);return v[0]
def base(rawdata):
    b=json.loads(rawdata)
    need(b["format"]=="PRIVATE_OWNER_SALES_ROLE_VISIBLE_PG_PATCH_V1" and b["source_revision"]==BASE_REV and b["tag"]==BASE_TAG
         and b["runtime_started"] is b["public_ingress"] is False
         and b["activation"]=="HOLD" and re.fullmatch(r"sha256:[a-f0-9]{64}",b["local_config_id"]))
    return b
def check_image(i,expected,patched=False):
    c=i["Config"]
    need(i["Id"]==expected and i.get("Os")=="linux" and i.get("Architecture")=="amd64"
         and c.get("Entrypoint")==ENTRY and not c.get("Cmd") and not c.get("ExposedPorts") and not c.get("Volumes")
         and c.get("Labels",{}).get("org.wokker.private-owner-sales-overlay")==SALES_REV
         and c.get("Labels",{}).get("org.wokker.private-owner-pg-visible-patch")==BASE_REV)
    if patched:need(c["Labels"].get("org.wokker.private-owner-sales-exclusive-patch")==REV)
def build(v):
    out=rootdir(v.output_dir);cfg=out/"docker-config";cfg.mkdir(mode=0o700)
    original=raw(v.base_receipt);b=base(original)
    files={"routes/portal_pilot.py":raw(v.portal_source),"deploy/closed_portal_owner_off/launcher.py":raw(v.launcher_source)}
    need({k:sha(b) for k,b in files.items()}==SOURCE_PINS)
    check_image(inspect(BASE_TAG,cfg),b["local_config_id"])
    need(inspect(TAG,cfg,missing=True) is None)
    before=docker(["ps","-a","--no-trunc","--format","{{.ID}}|{{.Image}}|{{.State}}|{{.Names}}"],cfg)
    ctx=out/"context";ctx.mkdir(mode=0o700)
    for n,(k,content) in enumerate(files.items()):
        save(ctx/("patch"+str(n)+".py"),content);os.chmod(ctx/("patch"+str(n)+".py"),0o644)
    df=("FROM "+BASE_TAG+"\n"+"".join("COPY patch"+str(n)+".py /app/"+k+"\n" for n,k in enumerate(files))+"LABEL org.wokker.private-owner-sales-exclusive-patch=\""+REV+"\"\nENTRYPOINT "+json.dumps(ENTRY,separators=(",",":"))+"\nCMD []\n").encode()
    save(ctx/"Dockerfile",df)
    docker(["build","--network","none","--pull=false","--platform","linux/amd64","--force-rm","-t",TAG,str(ctx)],cfg,timeout=180)
    after=docker(["ps","-a","--no-trunc","--format","{{.ID}}|{{.Image}}|{{.State}}|{{.Names}}"],cfg)
    need(before==after)
    check_image(inspect(BASE_TAG,cfg),b["local_config_id"])
    i=inspect(TAG,cfg);check_image(i,i["Id"],True)
    receipt={"format":"PRIVATE_OWNER_SALES_EXCLUSIVE_ROUTE_PATCH_V1","source_revision":REV,"source_file_sha256":SOURCE_PINS,
             "base_receipt_sha256":sha(original),"base_config_id":b["local_config_id"],"local_config_id":i["Id"],"tag":TAG,
             "dockerfile_sha256":sha(df),"containers_unchanged":True,"runtime_started":False,"public_ingress":False,"activation":"HOLD"}
    save(out/"patch-receipt.json",canonical(receipt))
    print("EXCLUSIVE_SALES_TWO_FILE_OVERLAY_BUILD_ONLY_OK",sha(canonical(receipt)))
def load_peer(path):
    need(sha(raw(path))==PEER_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_peer",path)
    p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p);return p
def group_receipt(path):
    q=Path(path);d=q.parent.lstat()
    need(stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==19001 and stat.S_IMODE(d.st_mode)==0o750)
    return raw(q,0o440,19001)
def prepare(v):
    out=rootdir(v.output_dir); p=load_peer(v.peer_helper)
    peer_raw=raw(v.peer_applied);peer=json.loads(peer_raw);plan=peer["plan"]
    need(peer["format"]=="PRIVATE_OWNER_PEER_APPLIED_V1" and peer["result"]=="TWO_PEER_ROLES_VERIFIED_NO_PUBLIC"
         and plan["format"]=="PRIVATE_OWNER_PEER_REVIEW_V2" and peer["plan_pin"]==sha(p.canonical(plan))==v.approved_peer_plan
         and plan["uid"]==plan["gid"]==19001 and plan["public_ingress"] is False)
    patch_raw=raw(v.patch_receipt);patch=json.loads(patch_raw)
    need(patch["format"]=="PRIVATE_OWNER_SALES_EXCLUSIVE_ROUTE_PATCH_V1" and patch["source_revision"]==REV and patch["source_file_sha256"]==SOURCE_PINS
         and patch["tag"]==TAG and patch["activation"]=="HOLD" and patch["runtime_started"] is patch["public_ingress"] is False)
    old_raw=group_receipt(v.old_runtime_receipt);old=json.loads(old_raw)
    need(old["format"]=="WOKKER_OWNER_PRIVATE_RUNTIME_V1" and old["mode"]=="PRIVATE_OWNER_SMOKE_ONLY" and old["runtime_uid"]==old["runtime_gid"]==19001
         and old["stage_plan_pin"]==plan["stage_plan_pin"] and old["stage_applied_manifest_pin"]==plan["stage_applied_manifest_pin"]
         and old["hba_peer_review_pin"]==peer["plan_pin"] and old["source_receipt_pin"]==patch["base_receipt_sha256"]
         and old["target_system_id"]==str(plan["identity"]["target_system_id"]) and old["target_db_oid"]==int(plan["identity"]["target_db_oid"])
         and old["public_ingress"] is old["module_writes"] is False and type(old["owner_uid"]) is int and old["owner_uid"]>0
         and re.fullmatch(r"[1-9][0-9]{0,19}",old["target_system_id"]) and 0<old["target_db_oid"]<2**32
         and re.fullmatch(r"[a-f0-9]{64}",plan["stage_plan_pin"]))
    sales_raw=group_receipt(v.sales_receipt);sales=json.loads(sales_raw)
    need(sales["format"]=="WOKKER_OWNER_PRIVATE_SALES_MOUNT_V1" and sales["mode"]=="PRIVATE_OWNER_REVENUE_ONLY"
         and sales["owner_uid"]==old["owner_uid"] and sales["runtime_uid"]==sales["runtime_gid"]==19001
         and sales["publication_allowed"] is sales["public_ingress"] is sales["business_writes"] is sales["historical_peer_enabled"] is False)
    if v.prior_sales_receipt:
        prior=json.loads(group_receipt(v.prior_sales_receipt))
        need(all(sales[k]==prior[k] for k in ("owner_uid","runtime_uid","runtime_gid","preview_path","preview_sha256","transfer_receipt_sha256")))
    now=datetime.now(timezone.utc);start=datetime.fromisoformat(sales["checked_at"]);end=datetime.fromisoformat(sales["expires_at"])
    need(start<=now<end<=start+timedelta(minutes=30))
    need(v.approval_ref and len(v.approval_ref)<200)
    # Re-check all protected root-only exact connection metadata before receipt.
    q="SELECT current_setting('port')='55432' AND current_setting('listen_addresses')='' AND current_setting('unix_socket_directories')='/mnt/wokker-db-secure/socket' AND current_setting('data_directory')='/mnt/wokker-db-secure/pgdata' AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL AND (SELECT system_identifier::text FROM pg_control_system())='"+old["target_system_id"]+"' AND (SELECT oid::bigint FROM pg_database WHERE datname=current_database())="+str(old["target_db_oid"])+";"
    need(p.pg(q)=="t")
    p.verify_roles(True);p.verify_map();need(p.socket_acl()==(p.ACL_AFTER,plan["socket_identity"]))
    need(p.sha(p.config(p.HBA)[0])==plan["hba_after"] and p.sha(p.config(p.IDENT)[0])==plan["ident_after"])
    need(p.pg("SELECT count(*) FROM central_pilot.owner_binding WHERE active AND user_id="+str(old["owner_uid"])+" AND plan_pin='"+plan["stage_plan_pin"]+"';")=="1")
    need(p.pg("SELECT count(*) FROM central_pilot.web_sessions;")=="0")
    path=Path("/run/wokker-portal-owner-pilot");d=path.lstat()
    need(stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==19001 and stat.S_IMODE(d.st_mode)==0o700 and not list(path.iterdir()))
    st=(p.SOCKET/".s.PGSQL.55432").lstat()
    need(stat.S_ISSOCK(st.st_mode) and st.st_dev==old["pg_socket_device"] and st.st_ino==old["pg_socket_inode"])
    cfg=out/"docker-config";cfg.mkdir(mode=0o700)
    check_image(inspect(TAG,cfg),patch["local_config_id"],True)
    code="import hashlib,os,stat\nfor k,v in "+repr(SOURCE_PINS)+".items():\n p='/app/'+k;assert stat.S_IMODE(os.stat(p).st_mode)==0o644 and hashlib.sha256(open(p,'rb').read()).hexdigest()==v\nprint('PATCH_EXACT_READABLE')"
    need(docker(["run","--rm","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true","--user","19001:19001","--entrypoint","python",patch["local_config_id"],"-I","-B","-c",code],cfg).strip()==b"PATCH_EXACT_READABLE")
    p.proof(patch["local_config_id"])
    now=datetime.now(timezone.utc);expires=min(end,now+timedelta(minutes=20));need(now<expires)
    old.update(session_secret=secrets.token_hex(32),source_receipt_pin=sha(patch_raw),
       runtime_approval_pin=sha(canonical({"peer":sha(peer_raw),"patch":sha(patch_raw),"sales":sha(sales_raw),"ref":v.approval_ref})),
       created_at=now.isoformat(),expires_at=expires.isoformat())
    need(old["runtime_approval_pin"]!=sales["runtime_approval_pin"])
    rdir=out/"runtime-receipt";rdir.mkdir(mode=0o750);os.chown(rdir,0,19001);os.chmod(rdir,0o750)
    fd=os.open(rdir/"runtime.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o440)
    with os.fdopen(fd,"wb") as f:
        os.fchown(f.fileno(),0,19001);os.fchmod(f.fileno(),0o440);f.write(canonical(old));f.flush();os.fsync(f.fileno())
    print("EXCLUSIVE_SALES_PATCH_RUNTIME_RECEIPT_READY_NO_APP_NO_PUBLIC")
def renew_sales(v):
    out=rootdir(v.output_dir);p=load_peer(v.peer_helper)
    peer=json.loads(raw(v.peer_applied));plan=peer["plan"]
    need(peer["format"]=="PRIVATE_OWNER_PEER_APPLIED_V1" and peer["result"]=="TWO_PEER_ROLES_VERIFIED_NO_PUBLIC"
         and peer["plan_pin"]==sha(p.canonical(plan))==v.approved_peer_plan)
    old=json.loads(group_receipt(v.old_runtime_receipt))
    prior_raw=group_receipt(v.sales_receipt);s=json.loads(prior_raw)
    need(set(s)==set("format mode owner_uid runtime_uid runtime_gid preview_path preview_sha256 transfer_receipt_sha256 runtime_approval_pin checked_at expires_at publication_allowed public_ingress business_writes historical_peer_enabled".split()))
    need(s["format"]=="WOKKER_OWNER_PRIVATE_SALES_MOUNT_V1" and s["mode"]=="PRIVATE_OWNER_REVENUE_ONLY"
         and s["owner_uid"]==old["owner_uid"] and s["runtime_uid"]==s["runtime_gid"]==19001
         and old["hba_peer_review_pin"]==peer["plan_pin"] and s["publication_allowed"] is s["public_ingress"] is s["business_writes"] is s["historical_peer_enabled"] is False)
    need(type(s["owner_uid"]) is int and s["owner_uid"]>0 and v.approval_ref and len(v.approval_ref)<200)
    need(p.pg("SELECT count(*) FROM central_pilot.owner_binding WHERE active AND user_id="+str(s["owner_uid"])+";")=="1")
    need(p.pg("SELECT count(*) FROM central_pilot.web_sessions;")=="0")
    path=Path(s["preview_path"])
    need(path.parent.parent==Path("/mnt/wokker-db-secure") and path.name=="preview.json")
    preview_raw=group_receipt(path);need(sha(preview_raw)==s["preview_sha256"])
    doc=json.loads(preview_raw)
    need(doc["format"]=="WOKKER_SALES_PRIVATE_REVENUE_VIEW_V1" and doc["scope"]=="PRIVATE_REVENUE_PREVIEW_ONLY"
         and doc["transfer_receipt_sha256"]==s["transfer_receipt_sha256"]
         and doc["publication_allowed"] is doc["metrics_qualified"] is doc["last_good_write_allowed"] is False)
    # This renews only the private viewing permission. The observed revenue
    # snapshot and transfer proof remain byte-identical; no provider request.
    now=datetime.now(timezone.utc)
    s.update(checked_at=now.isoformat(),expires_at=(now+timedelta(minutes=20)).isoformat(),
       runtime_approval_pin=sha(canonical({"prior":sha(prior_raw),"peer":peer["plan_pin"],"ref":v.approval_ref,"same_preview":sha(preview_raw)})))
    rdir=out/"sales-receipt";rdir.mkdir(mode=0o750);os.chown(rdir,0,19001);os.chmod(rdir,0o750)
    fd=os.open(rdir/"sales.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o440)
    with os.fdopen(fd,"wb") as f:
        os.fchown(f.fileno(),0,19001);os.fchmod(f.fileno(),0o440);f.write(canonical(s));f.flush();os.fsync(f.fileno())
    print("SAME_PRIVATE_REVENUE_PREVIEW_RECEIPT_RENEWED_NO_PROVIDER_NO_PUBLIC")
def main():
    need(os.geteuid()==0);os.umask(0o077)
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("build","prepare","renew-sales"))
    for name in ("base-receipt","portal-source","launcher-source","output-dir","peer-helper","peer-applied","patch-receipt","old-runtime-receipt","sales-receipt","prior-sales-receipt","approved-peer-plan","approval-ref"):
        a.add_argument("--"+name)
    v=a.parse_args()
    try:{"build":build,"prepare":prepare,"renew-sales":renew_sales}[v.mode](v)
    except Exception:print("HOLD_EXCLUSIVE_SALES_PATCH");return 78
    return 0
if __name__=="__main__":raise SystemExit(main())
