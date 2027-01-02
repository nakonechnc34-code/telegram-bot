"""OFF exact #1166/#1170 owner management overlay review; no release execution."""
import argparse,hashlib,importlib.util,json,os,stat,sys
from pathlib import Path
SOURCE_BLOBS={"Caddyfile.old-exact":"5b7413de5399a15876b4397d395f9e521ef1cab6","public_employee_management_runtime.py":"c70333252b7ffda9e46bee285fc1ae4497b5a9d5","owner_management_status_donor.py":"031eef833b9f7602b056b0952cf57b53d74dccf7","admin_management_status.py":"077033bd6ba720cc16d98a2daf6733317ca86d88","admin_management_metrics_schema.py":"6e24c93250730fceb6ae9211cb670e64930885f5","admin_management_metrics_export_off.py":"2aa5c56d892ee5b1c671d3941d8c37609d2b6305","management.html":"0158bd0ac2e8eef26a7d534e46a9dabd344bb9b0","management.css":"7c6e453d998753c2a7588769e04565decd17c6d1","management.js":"514dbcddb8ab572b952b5369abcd40c4d01bbce7","Caddyfile.employee-management":"74304fdd29cf104620edc65231dfd4f9ff05dc55"}
HOT=Path("/mnt/wokker-db-secure/employee-sales-static-assets-hotfix-v1/sales_static_assets_hotfix_off.py")
HOT_BLOB="545ba4827d78e4f715afd40652b282c03156aa47"
OLD_GUARD=Path("/mnt/wokker-db-secure/employee-full-sales-web-v2/full_sales_entry_restart_guard.py")
OLD_GUARD_BLOB="43e3ce8fe5d4c10cdaf7529f1af735df8b29b969"
REVIEW_STATE=Path("/mnt/wokker-db-secure/employee-owner-management-v1")
SOURCE_RUNTIME=REVIEW_STATE/"profile-source"/"public_employee_management_runtime.py"
MOUNT_SOURCE="/run/wokker-portal-management-source-v1"
MOUNT_PROJECTION="/run/wokker-portal-management-status-v1"
FIVE=("/management","/management.css","/management.js","/api/portal/owner/management/status","/api/portal/owner/management/metrics")
def need(v):
    if not v:raise RuntimeError("HOLD")
def blob(raw):return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest()
def sha(raw):return hashlib.sha256(raw).hexdigest()
def raw(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=1000000);return p.read_bytes()
def verify_source(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and {x.name for x in p.iterdir()}==set(SOURCE_BLOBS))
    files={n:raw(p/n) for n in SOURCE_BLOBS};need(all(blob(files[n])==v for n,v in SOURCE_BLOBS.items()));return files
def exact_caddy(old,new):
    need(blob(old)==SOURCE_BLOBS["Caddyfile.old-exact"] and blob(new)==SOURCE_BLOBS["Caddyfile.employee-management"])
    marker=b" /api/wokker/native/v1/sales/restaurants\n";need(old.count(marker)==1 and new==old.replace(marker,marker[:-1]+b" "+b" ".join(s.encode() for s in FIVE)+b"\n"))
def overlay_args(a):
    a=list(a);old="/run/public_employee_guest_composed_runtime.py";new="/run/public_employee_management_runtime.py"
    need(a.count(old)==1 and a.count("--entrypoint")==1 and a.count("--read-only")==1 and a[a.index("--network")+1]=="none")
    a[a.index(old)]=new;i=a.index("--entrypoint")
    a[i:i]=["-v",str(SOURCE_RUNTIME)+":"+new+":ro","-v",str(REVIEW_STATE/"owner-source")+":"+MOUNT_SOURCE+":ro","-v",MOUNT_PROJECTION+":"+MOUNT_PROJECTION+":ro"]
    binds=[x.rsplit(":",2)[1] for j,x in enumerate(a) if j and a[j-1]=="-v"];need(len(binds)==len(set(binds)))
    return a
def module(p,name):
    spec=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def check(source):
    need(os.geteuid()==0 and not os.path.lexists(REVIEW_STATE));files=verify_source(source)
    need(blob(raw(HOT))==HOT_BLOB and blob(raw(OLD_GUARD))==OLD_GUARD_BLOB)
    hot=module(HOT,"exact_sales_static_hotfix");q,prior=hot.load_state();o,guest,android,base=hot.context(q,prior)
    side=hot.direct(q,o,guest,android,base);guard=module(OLD_GUARD,"exact_primary_guard")
    gg,gq,aa,aq,ui,bb,phase=guard.native_state();primary=guard.base_profile(gg,gq,aa,aq,ui,bb)
    prev,_,v,r,b,st,op,p,peer,im,pub,h=bb
    c=op.inspect_container();a=guard.exact_primary_args(c,gg,aa,ui,v,op,r);new=overlay_args(a)
    old=op.config()[0];exact_caddy(old,files["Caddyfile.employee-management"])
    # No credential material or container args emitted. Existing user and
    # core drain proof/rollback still separately required for actual release.
    result={"format":"WOKKER_OWNER_MANAGEMENT_COMPOSED_PROFILE_REVIEW_V1","source_blobs":SOURCE_BLOBS,"old_caddy_sha256":sha(old),"new_caddy_sha256":sha(files["Caddyfile.employee-management"]),"primary_container_id":primary,"sidecar_container_id":side,"old_mount_count":a.count("-v"),"new_mount_count":new.count("-v"),"primary_image_id":im["local_config_id"],"old_primary_profile_sha256":sha(json.dumps(a,separators=(",",":")).encode()),"new_primary_profile_sha256":sha(json.dumps(new,separators=(",",":")).encode()),"provider_calls":False,"business_writes":False,"activation_allowed":False,"needs_successor_guards":True}
    return result,hot,q,prior,o,guard,gg,gq,aa,aq,ui,bb
if __name__=="__main__":
    try:
        p=argparse.ArgumentParser();p.add_argument("--source-dir",required=True);v=p.parse_args();print(json.dumps(check(Path(v.source_dir))[0],sort_keys=True,separators=(",",":")))
    except Exception:print("HOLD_OWNER_MANAGEMENT_COMPOSED_PROFILE",flush=True);raise SystemExit(78) from None
