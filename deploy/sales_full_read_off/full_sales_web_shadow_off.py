#!/usr/bin/env python3
"""Read-only original Sales web sidecar review/shadow only.

Existing employee portal and Caddy remain untouched. Reuse existing native
session receipts read-only; separate UID19002 Unix HTTP shadow, anonymous only.
Requires exact approved combined peer + separately running full reader.
"""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess,sys,time,traceback
from pathlib import Path
UID=19002
SHADOW_NAME="wokker-employee-full-sales-web-shadow-v1"
SHADOW_HTTP=Path("/run/wokker-employee-full-sales-shadow-http-v1/portal.sock")
WORKER=Path("/mnt/wokker-db-secure/sales-full-reader-runtime-v2")
EMERGENCY=Path("/mnt/wokker-db-secure/employee-primary-composed-emergency-v1/emergency_primary_restart_guard.py")
EMERGENCY_SHA="acdca0f12aa29db39c711568e6fe42665b69072ee2433afca87cdb9eb4a34a05"
SOURCE_HEAD="6c80b6908e94ab82f5175980d617fdb0709f7531"
SOURCES={
    "full_sales_portal_mount.py":"b03ac886b890cb2a894ce1a7f531bb428be8832e",
    "full_sales_launcher.py":"c1d2c97025ea0004fbccd5dc4e185b78907cf1d1",
    "public_employee_full_sales_runtime.py":"fc1ff0dd91e4ba9051f31e7aebcfd64e27cc9307",
    "sales_original_frontend.py":"066db1f822e440ed2553d919554c3a1a69a4ca63",
    "sales_original_readonly_guard.js":"b18930539f0472bb7e1c44721021d91f9032fe13",
    "Caddyfile.employee-full-sales-pilot":"81f2b906de027b6857973a9d52cd474120b7e104",
}
HELPERS={"stage_full_worker_off.py":"4fd2e962bca9bad1c6ac71e676934c46d0831ced","start_full_worker_private_off.py":"5f308d1bdf04fc13086543e3d4dc6ccc28d1825e","sales_full_peer_review.py":"e65dac269ce6f157df0ab7185777c1deef1fa67d"}
TARGETS={"full_sales_portal_mount.py":"/run/full_sales_portal_mount.py","full_sales_launcher.py":"/run/full_sales_launcher.py","public_employee_full_sales_runtime.py":"/run/public_employee_full_sales_runtime.py","sales_original_frontend.py":"/app/deploy/closed_portal_owner_off/sales_original_frontend.py","sales_original_readonly_guard.js":"/app/deploy/closed_portal_owner_off/sales_original_readonly_guard.js"}
def need(v):
    if not v:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def gitblob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def read(p,maxsize=1000000):
    p=Path(p);need(p.is_absolute() and p.resolve()==p);f=os.open(p,os.O_NOFOLLOW|os.O_RDONLY)
    with os.fdopen(f,"rb") as r:
        s=os.fstat(r.fileno());need(s.st_uid==0 and stat.S_ISREG(s.st_mode) and not s.st_mode&0o022 and s.st_nlink==1 and 0<s.st_size<=maxsize);b=r.read(maxsize+1);need(len(b)==s.st_size);return b
def folder(path):
    p=Path(path);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022);return p
def verify_sources(source,helper):
    source,helper=folder(source),folder(helper)
    need({p.name for p in source.iterdir()}==set(SOURCES))
    s={name:read(source/name) for name in SOURCES};need(all(gitblob(s[k])==v and stat.S_IMODE((source/k).lstat().st_mode)==0o444 for k,v in SOURCES.items()))
    for name,pin in HELPERS.items():need(gitblob(read(helper/name))==pin)
    return source,helper,s
def module(helper):
    sys.path.insert(0,str(helper));p=helper/"start_full_worker_private_off.py"
    spec=importlib.util.spec_from_file_location("reviewed_full_worker_start",p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def args_shadow(guest,android,ui,v,op,r,source):
    args=list(guest.args_guest(android,ui,v,op,r["plan"]))
    need(args.count("/run/public_employee_guest_held_runtime.py")==1 and args.count("--entrypoint")==1)
    args[args.index("/run/public_employee_guest_held_runtime.py")]="/run/public_employee_full_sales_runtime.py"
    need(args[args.index("--name")+1]==op.NAME);args[args.index("--name")+1]=SHADOW_NAME
    old=str(op.HTTP.parent)+":"+str(op.HTTP.parent)+":rw";need(args.count(old)==1)
    args[args.index(old)]=str(SHADOW_HTTP.parent)+":"+str(SHADOW_HTTP.parent)+":rw"
    i=args.index("--entrypoint")
    mounts=[str(source/name)+":"+target+":ro" for name,target in TARGETS.items()]
    mounts +=[str(WORKER/"portal-code")+":/run/sales-full-portal-code:ro",str(WORKER/"portal-proof")+":/run/sales-full-portal-proof:ro","/run/wokker-sales-full-reader:/run/wokker-sales-full-reader:ro"]
    for x in mounts:args[i:i]=["-v",x];i+=2
    args +=["--full-peer-receipt","/run/sales-full-portal-proof/peer.json","--shadow-http"]
    need(len({x.rsplit(":",2)[1] for i,x in enumerate(args) if i and args[i-1]=="-v"})==sum(1 for x in args if x=="-v"))
    need(args.count("--network")==1 and args[args.index("--network")+1]=="none" and "--read-only" in args)
    return args
def emergency():
    need(sha(read(EMERGENCY))==EMERGENCY_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_emergency_primary",EMERGENCY);e=importlib.util.module_from_spec(spec);spec.loader.exec_module(e);return e
def current(source,helper):
    m=module(helper);g=m.guard();e=emergency();guest,gq,android,aq,ui,base2,phases=e.native_state()
    cq,*_=g.load_state();g.approved_phases(cq,phases);base=base2
    need(phases==("BASELINE","PRIVATE_LOGIN") and cq["sales_approval_pin"] is not None)
    emergency_state=read(e.STATE/"state.json");emergency_applied=read(e.STATE/"applied.json");eq=json.loads(emergency_state);ep=json.loads(emergency_applied)
    need(ep==dict(format="WOKKER_EMERGENCY_PRIMARY_COMPOSED_APPLIED_V1",plan_pin=eq["plan_pin"],primary_restarted=True,caddy_changed=False,session_revoke=False,worker_preserved=True))
    applied=read(WORKER/"applied.json");a=json.loads(applied);p=m.plan_read(a["plan_pin"]);c=m.inspect()
    need(a["format"]=="WOKKER_SALES_FULL_PRIVATE_WORKER_APPLIED_V1" and a["combined_sales_plan_pin"]==cq["sales_plan_pin"]
      and a["container_id"]==m.exact_container(c,p) and c["State"]["Running"] and a["image_id"]==p["image_id"]==base[9]["local_config_id"]
      and a["runtime_receipt_sha256"]==p["runtime_receipt_sha256"] and a["portal_receipt_sha256"]==p["portal_receipt_sha256"]
      and a["private_smoke_no_business_query"] is True and a["public_ingress"] is a["provider_calls"] is a["business_writes"] is False)
    so=m.SOCKET.lstat();d=m.SOCKET_DIR.lstat();need((so.st_dev,so.st_ino)==(a["socket_device"],a["socket_inode"]) and so.st_uid==10008 and so.st_gid==UID and stat.S_ISSOCK(so.st_mode) and stat.S_IMODE(so.st_mode)==0o660 and d.st_uid==10008 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o2750)
    prev,_,v,r,b,st,op,_,peer,im,pub,h=base2
    cid=e.base_profile(guest,gq,android,aq,ui,base2);pid,proxy,gid=android.peer(op,st)
    args=args_shadow(guest,android,ui,v,op,r,source)
    plan=dict(format="WOKKER_FULL_SALES_WEB_SHADOW_REVIEW_V1",source_head=SOURCE_HEAD,source_blobs=SOURCES,helper_blobs=HELPERS,
      operator_sha256=sha(read(Path(__file__))),combined_sales_plan_pin=cq["sales_plan_pin"],worker_applied_sha256=sha(applied),worker_container_id=a["container_id"],
      base_container_id=cid,emergency_state_sha256=sha(emergency_state),emergency_applied_sha256=sha(emergency_applied),caddy_sha256=sha(op.config()[0]),proxy_uid=proxy,proxy_pid=pid,args=args,
      scope="ANONYMOUS_PRIVATE_UNIX_HTTP_SHADOW_ONLY",provider_calls=False,business_writes=False,public_changes=False,session_revoke=False)
    return plan,guest,gq,android,aq,ui,base2
def write(p,b):
    f=os.open(p,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o600)
    with os.fdopen(f,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
def collect(opt):
    source,helper,_=verify_sources(opt.source_dir,opt.helper_dir);return current(source,helper)
def review(opt):
    plan,*_=collect(opt);out=folder(opt.output_dir);need(not list(out.iterdir()))
    pin=sha(canon(plan));write(out/"review.json",canon({"plan":plan,"plan_pin":pin}));print("FULL_SALES_WEB_SHADOW_REVIEW_OK_NO_CHANGES",pin,flush=True)
def shadow(opt):
    plan,guest,gq,android,aq,ui,base=collect(opt)
    pin=sha(canon(plan));need(json.loads(read(opt.review_receipt))=={"plan":plan,"plan_pin":pin} and opt.approved_plan==pin and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",opt.approval_ref))
    prev,_,v,r,b,st,op,p,peer,im,pub,h=base;pid,proxy,gid=android.peer(op,st)
    need(not os.path.lexists(SHADOW_HTTP.parent) and op.docker(["container","inspect",SHADOW_NAME],missing=True) is None)
    child=None
    try:
        # Root protected receipts stay bound read-only in a separate container.
        android.socket_dir(SHADOW_HTTP,op,proxy)
        args=plan["args"];child=subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=guest.ENV)
        for _ in range(120):
            need(child.poll() is None)
            if SHADOW_HTTP.exists():
                s=SHADOW_HTTP.lstat()
                if stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o660 and os.getxattr(SHADOW_HTTP,op.ACL_XATTR)==op.acl(proxy,6,6):
                    log=op.docker(["logs",SHADOW_NAME])
                    if b"FULL_SALES_NATIVE_WEB_PRECHECK_OK" in log and b"PUBLIC_EMPLOYEE_DURABLE_ENTRY_ONLY_UNIX_PROXY_READY" in log:break
            time.sleep(.25)
        else:raise RuntimeError("HOLD_SHADOW_READY")
        c=json.loads(op.docker(["container","inspect",SHADOW_NAME]))[0];android.verify_container(c,args,im["local_config_id"])
        probe=lambda path,**kw:android.direct_probe(proxy,gid,SHADOW_HTTP,path,**kw)
        for path in ("/sales","/sales/mobile","/sales/revenue-preview","/sales.css","/api/portal/sales/restaurants","/sales/mobile/app.js?v=19-history-receipts"):
            need(probe(path)[0]==401);print("FULL_SALES_SHADOW_ANON",path.split("?")[0],401,flush=True)
        for path in ("/api/sales/login","/api/sales/iiko-sync","/api/sales/records","/api/wokker/native/v1/login"):
            need(probe(path,method="POST")[0]==403)
        need(probe("/")[0]==200);android.native_probes(probe);guest.asset_probes(probe)
    finally:
        data=op.docker(["container","inspect",SHADOW_NAME],missing=True)
        if data is not None:
            c=json.loads(data)[0];need(c["Name"]=="/"+SHADOW_NAME and c["Image"]==im["local_config_id"] and c["Config"]["Cmd"][-1]=="--shadow-http" and c["HostConfig"]["NetworkMode"]=="none")
            if c["State"]["Running"]:op.docker(["kill","--signal","INT",SHADOW_NAME],timeout=15)
        if child is not None:
            try:child.wait(timeout=15)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)
        need(op.docker(["container","inspect",SHADOW_NAME],missing=True) is None)
        if os.path.lexists(SHADOW_HTTP):
            s=SHADOW_HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==UID);SHADOW_HTTP.unlink()
        if os.path.lexists(SHADOW_HTTP.parent):
            s=SHADOW_HTTP.parent.lstat();need(stat.S_ISDIR(s.st_mode) and SHADOW_HTTP.parent.resolve()==SHADOW_HTTP.parent and s.st_uid==s.st_gid==UID and not list(SHADOW_HTTP.parent.iterdir()));SHADOW_HTTP.parent.rmdir()
    need(emergency().base_profile(guest,gq,android,aq,ui,base)==plan["base_container_id"] and android.peer(op,st)==(pid,proxy,gid))
    out=folder(Path(opt.review_receipt).parent);need(not (out/"shadow-result.json").exists())
    write(out/"shadow-result.json",canon({"format":"WOKKER_FULL_SALES_WEB_SHADOW_RESULT_V1","plan_pin":pin,"base_container_id":plan["base_container_id"],"worker_container_id":plan["worker_container_id"],"worker_applied_sha256":plan["worker_applied_sha256"],"public_changes":False,"provider_calls":False,"business_writes":False,"anonymous_shadow_ready":True}))
    print("FULL_SALES_WEB_PRIVATE_SHADOW_READY_PUBLIC_UNCHANGED",pin,flush=True)
def main():
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("verify-source","review","shadow"));a.add_argument("--source-dir",required=True);a.add_argument("--helper-dir",required=True);a.add_argument("--output-dir");a.add_argument("--review-receipt");a.add_argument("--approved-plan");a.add_argument("--approval-ref");opt=a.parse_args();need(os.geteuid()==0)
    if opt.mode=="verify-source":verify_sources(opt.source_dir,opt.helper_dir);print("FULL_SALES_WEB_SOURCES_PINNED_OFF");return
    globals()[opt.mode](opt)
if __name__=="__main__":
    try:main()
    except Exception as e:
        print("HOLD_FULL_SALES_WEB_SHADOW",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
