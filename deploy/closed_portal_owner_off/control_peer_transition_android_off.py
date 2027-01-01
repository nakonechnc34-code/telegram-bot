#!/usr/bin/env python3
"""Root-only, explicit approved CONTROL private peer preparation over #1127.

No Caddy/public Control route or Android/Sales restart. Installs only the
compatible future restart guard, exact additive HBA/ACL, gives a bounded
private peer a temporary LOGIN then returns NOLOGIN. On failure reverse only
our exact delta and preserve original Android service. Separate approved rollback.
"""
import argparse,fcntl,hashlib,hmac,importlib.util,json,os,re,secrets,socket,stat,subprocess as sp,sys,time
from datetime import datetime,timedelta,timezone
from pathlib import Path
HERE=Path(__file__).resolve().parent
LOCK=Path("/run/wokker-existing-android-overlay.lock")
PEER_NAME="wokker-control-private-shadow-v1"
PEER_RUN=Path("/run/wokker-control-peer-shadow-receipt-v1")
PEER_SOCK=Path("/run/wokker-control-peer-shadow-v1")
PORTAL_PROBE=Path("/run/wokker-control-peer-probe-v1")
ENV={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"}
BLOBS={"control_peer_review_off.py":"f5a1a86622cb81d50cfb6eef5453e987598c2797","control_composed_restart_guard.py":"efba9d04befd3a786a84454ecc59cc9b1ab5cd9f","employee_control_public_usage_exact_callable_postverify.sql":"2ab27b87112ebe7210fb7dec65b6f498e9eb98b9","employee_control_public_usage_exact_callable_active_catalog.sql":"853a1331275ba4b5fc3282d793d31d8072b24f1c","employee_control_public_usage_exact_callable_catalog.sql":"42347de1cdb908196bd5220381a5ed01699e0fe0","employee_control_public_usage_exact_callable_receipt.sql":"718fd6a59887524e1c3c02d5c1c4e1ff54c4ed46","private_control_shadow_runtime.py":"e57908ed5159cc5cdaee6a0a31d262c82f6f6679","employee_control_peer_runtime.py":"3a26cec0e6c9a2c1fb97f775337ab7196233b021","employee_control_mount.py":"8262b25645989de8c12556cc4d464e0290ce83bb"}
def load_pinned(file):
    p=HERE/file;s=p.lstat()
    if not (p.resolve()==p and s.st_uid==0 and stat.S_ISREG(s.st_mode) and not s.st_mode&0o022 and s.st_nlink==1):raise RuntimeError("HOLD")
    b=p.read_bytes()
    if hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()!=BLOBS[file]:raise RuntimeError("HOLD")
    name=p.stem;spec=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
review=load_pinned("control_peer_review_off.py");guard=load_pinned("control_composed_restart_guard.py")
STATE=guard.STATE;DROP=guard.DROP
COPY_FILES=tuple(BLOBS)
def need(x):
    if not x:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(v):return review.canon(v)
def pin(v):return review.pin(v)
def write(path,data,mode=0o600,gid=None):
    f=os.open(path,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,mode)
    with os.fdopen(f,"wb") as w:
        if gid is not None:os.fchown(w.fileno(),0,gid)
        os.fchmod(w.fileno(),mode);w.write(data);w.flush();os.fsync(w.fileno())
def sync(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def command(args,timeout=10):
    r=sp.run(args,stdout=sp.PIPE,stderr=sp.PIPE,timeout=timeout,env=ENV)
    need(r.returncode==0);return r.stdout
def load_android():
    need(sha(review.raw(review.ANDROID))==review.ANDROID_SHA and sha(review.raw(review.UI))==review.UI_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_control_android_transition_base",review.ANDROID);a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
    return a
def source_files(p):
    guard.protected_root(p)
    names={x.name for x in p.iterdir()};need(set(COPY_FILES)<=names<=set(COPY_FILES)|{"control_peer_transition_android_off.py"})
    if "control_peer_transition_android_off.py" in names:need(review.raw(p/"control_peer_transition_android_off.py")==review.raw(Path(__file__).resolve()))
    files={f:review.raw(p/f) for f in COPY_FILES};need(all(review.gitblob(files[f])==BLOBS[f] for f in COPY_FILES));return files
def read_review(p,want):
    guard.protected_root(p);need(pin(want))
    names={"review.json","hba.before","hba.after","ident.before","ident.after","acl.before","acl.after"}
    need({x.name for x in p.iterdir()}==names)
    files={f:review.raw(p/f) for f in names}
    r=json.loads(files["review.json"]);need(set(r)=={"plan","plan_pin"} and r["plan_pin"]==want==sha(canon(r["plan"])))
    plan=r["plan"];need(plan["format"]=="WOKKER_CONTROL_PRIVATE_PEER_REVIEW_ANDROID_OFF_V2" and plan["role_nologin"] is plan["composed_restart_operator_required"] is True
      and plan["public_ingress"] is plan["business_writes"] is plan["provider_calls"] is False
      and plan["uid"]==review.UID and plan["gid"]==review.GID and plan["portal_uid"]==review.PORTAL_UID)
    for n in ("hba","ident","acl"):
        for side in ("before","after"):need(sha(files[n+"."+side])==plan[n+"_"+side])
    return plan,files
def baseline(plan,files,src):
    a=load_android();aq,af,old,u,base=a.get_state()
    prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    cid=a.profile(aq,u,base)
    need(plan["base_android_plan_pin"]==aq["plan_pin"] and plan["base_android_state_sha256"]==sha(a.raw(a.STATE/"state.json"))
      and plan["base_android_container_id"]==cid and plan["base_android_operator_sha256"]==review.ANDROID_SHA
      and plan["base_ui_plan_pin"]==prev["plan_pin"] and plan["base_sales_plan_pin"]==r["plan_pin"] and plan["base_image_id"]==im["local_config_id"]
      and plan["caddy_sha256"]==review.ANDROID_CADDY_SHA==sha(op.config()[0]) and a.raw(DROP,0o644)==a.DROP_BODY)
    need(json.loads(a.raw(a.STATE/"applied.json"))==dict(plan_pin=aq["plan_pin"],session_continuity=True,apk_changed=False,provider_calls=False,db_role_writes=False,caddy_changed=True))
    hb,_=p.config(p.HBA);ib,_=p.config(p.IDENT);sa,ids=p.socket_acl();acl=os.getxattr(p.SOCKET,p.ACL_XATTR,follow_symlinks=False)
    need((hb,ib,acl)==tuple(files[x+".before"] for x in ("hba","ident","acl")) and ids==plan["socket_identity"]==peerinfo["plan"]["socket_identity"] and sa==p.ACL_AFTER)
    need(review.candidate(hb,ib,p.HBA_PREFIX,h.PREFIX,acl)==tuple(files[x+".after"] for x in ("hba","ident","acl")))
    need(p.pg(src["employee_control_public_usage_exact_callable_postverify.sql"].decode())=="CONTROL_NOLOGIN_CATALOG_OK_HOLD_RUNTIME|t|t|t|t|t|t|"+plan["view_digest"])
    need(p.pg(src["employee_control_public_usage_exact_callable_catalog.sql"].decode()).splitlines()[-1]=="t|t|0|4|16|"+plan["routine_digest"]+"|0|t")
    need(p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename='wokker_control_read';")=="0" and review.account()==plan["account_status"])
    role=p.pg("SELECT rolconnlimit FROM pg_authid WHERE rolname='wokker_control_read' AND NOT rolcanlogin;");need(role in ("-1","0"))
    return a,aq,u,base,int(role)
def stage(plan,files,src,want,approval,oldrole):
    need(pin(approval) and approval!=want and not os.path.lexists(STATE))
    STATE.mkdir(mode=0o700);guard.protected_root(STATE)
    for f,data in files.items():write(STATE/f,data)
    for f,data in src.items():write(STATE/f,data,0o444)
    code=review.raw(Path(__file__).resolve());write(STATE/"control_peer_transition_android_off.py",code)
    st=dict(format="WOKKER_CONTROL_COMPOSED_RESTART_GUARD_ANDROID_V2",review_plan_pin=want,approval_pin=approval,
      source_sha256={f:sha(src[f]) for f in guard.FILES},old_drop_sha256=plan["old_drop_sha256"] if "old_drop_sha256" in plan else sha(load_android().DROP_BODY),
      new_drop_sha256=sha(guard.DROP_BODY),public_routes_changed=False,business_writes=False,provider_calls=False)
    write(STATE/"composed-state.json",canon(st))
    write(STATE/"transition-state.json",canon(dict(format="WOKKER_CONTROL_PRIVATE_TRANSITION_ANDROID_V1",plan_pin=want,approval_pin=approval,operator_sha256=sha(code),original_connlimit=oldrole,role_return_nologin=True,public_routes_changed=False)))
    sync(STATE);sync(STATE.parent)
def read_state(want):
    guard.protected_root(STATE);st=json.loads(review.raw(STATE/"transition-state.json"))
    need(st["format"]=="WOKKER_CONTROL_PRIVATE_TRANSITION_ANDROID_V1" and st["plan_pin"]==want and pin(want) and pin(st["approval_pin"]) and st["original_connlimit"] in (-1,0) and st["role_return_nologin"] is True and st["public_routes_changed"] is False
      and st["operator_sha256"]==sha(review.raw(Path(__file__).resolve())))
    for f,w in BLOBS.items():need(review.gitblob(review.raw(STATE/f))==w)
    q,plan,before,after=guard.load_state();need(q["approval_pin"]==st["approval_pin"] and q["review_plan_pin"]==want)
    return st,plan,before,after
def context(expected=None):
    z=guard.native_state();a,aq,af,u,base,current=z
    if expected is not None:need(current==expected)
    return z
def account():
    state=review.account()
    if state=="NEW_LOCKED_ACCOUNT_REQUIRED":
        command(["groupadd","-g",str(review.GID),review.ACCOUNT])
        command(["useradd","-u",str(review.UID),"-g",str(review.GID),"-M","-d","/nonexistent","-s","/usr/sbin/nologin",review.ACCOUNT])
    need(review.account()=="EXISTING_LOCKED_ACCOUNT")
def change_acl(p,plan,expected,new):
    need(guard.actual_acl(p,plan["socket_identity"])==expected)
    fd=os.open(p.SOCKET,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        s=os.fstat(fd);d=plan["socket_identity"]
        need((s.st_dev,s.st_ino,s.st_uid,s.st_gid)==(d["dir_device"],d["dir_inode"],d["dir_uid"],d["dir_gid"]) and os.getxattr(fd,p.ACL_XATTR)==expected)
        os.setxattr(fd,p.ACL_XATTR,new);need(os.getxattr(fd,p.ACL_XATTR)==new)
    finally:os.close(fd)
    need(guard.actual_acl(p,plan["socket_identity"])==new)
def change_config(p,path,expected,new):
    raw,meta=p.config(path);need(raw==expected);p.atomic(path,expected,new,meta)
def source_args(plan):
    image=plan["base_image_id"];need(re.fullmatch(r"sha256:[0-9a-f]{64}",image))
    args=["docker","run","--rm","--pull","never","--name",PEER_NAME,"--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true","--user",f"{review.UID}:{review.GID}","--pids-limit","96","--memory","512m","--cpus","0.75","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777"]
    pg="/mnt/wokker-db-secure/socket";args+=["-v",pg+":"+pg+":ro","-v",str(PEER_RUN)+":/run/wokker-control-peer-receipt:ro","-v",str(PEER_SOCK)+":/ctrl:rw"]
    for f in ("employee_control_mount.py","employee_control_peer_runtime.py","employee_control_public_usage_exact_callable_receipt.sql","private_control_shadow_runtime.py"):
        args+=["-v",str(STATE/f)+":/app/deploy/closed_portal_owner_off/"+f+":ro"]
    return args+["--entrypoint","python",image,"-I","-B","/app/deploy/closed_portal_owner_off/private_control_shadow_runtime.py","--approved-private-shadow"]
def inspect(op,plan):
    r=op.docker(["container","inspect",PEER_NAME],missing=True)
    if r is None:return None
    data=json.loads(r);need(len(data)==1);c=data[0];cfg=c["Config"];host=c["HostConfig"]
    args=source_args(plan);expected={(x.rsplit(":",2)[0],x.rsplit(":",2)[1],x.rsplit(":",2)[2]=="rw") for i,x in enumerate(args) if i and args[i-1]=="-v"}
    need(c["Name"]=="/"+PEER_NAME and c["Image"]==plan["base_image_id"] and cfg["User"]==f"{review.UID}:{review.GID}" and cfg["Entrypoint"]==["python"] and cfg["Cmd"]==args[args.index("--entrypoint")+3:]
      and host["NetworkMode"]=="none" and host["ReadonlyRootfs"] is True and host["CapDrop"]==["ALL"] and not host.get("PortBindings")
      and host["Memory"]==512*1024*1024 and host["PidsLimit"]==96 and host.get("NanoCpus")==750000000
      and bool(host.get("SecurityOpt")) and set(host["SecurityOpt"])<={"no-new-privileges=true","no-new-privileges:true"} and {(x["Source"],x["Destination"],x["RW"]) for x in c["Mounts"] if x["Type"]=="bind"}==expected)
    return c
def newdir(path,uid,gid,mode):
    need(not os.path.lexists(path));path.mkdir(mode=mode);os.chown(path,uid,gid);os.chmod(path,mode)
def clean_shadow(op,plan,child=None):
    c=inspect(op,plan)
    if c and c["State"]["Running"]:op.docker(["kill","--signal","TERM",c["Id"]],timeout=15)
    if child is not None:
        try:child.wait(timeout=15);need(child.returncode==0)
        except sp.TimeoutExpired:raise RuntimeError("HOLD peer stop")
    need(inspect(op,plan) is None)
    if os.path.lexists(PEER_SOCK):
        d=PEER_SOCK.lstat();need(PEER_SOCK.resolve()==PEER_SOCK and stat.S_ISDIR(d.st_mode) and (d.st_uid,d.st_gid)==(review.UID,review.PORTAL_UID) and stat.S_IMODE(d.st_mode)==0o2710)
        leftover=PEER_SOCK/"read.sock"
        if os.path.lexists(leftover):
            s=leftover.lstat();need(stat.S_ISSOCK(s.st_mode) and (s.st_uid,s.st_gid)==(review.UID,review.PORTAL_UID) and stat.S_IMODE(s.st_mode)==0o660);leftover.unlink()
        need(not list(PEER_SOCK.iterdir()));PEER_SOCK.rmdir()
    for path,names in ((PEER_RUN,{"receipt.json","hmac.key"}),(PORTAL_PROBE,{"hmac.key"})):
        if not os.path.lexists(path):continue
        need(path.resolve()==path and path.lstat().st_uid==0 and set(x.name for x in path.iterdir())<=names)
        for f in path.iterdir():
            need(stat.S_ISREG(f.lstat().st_mode) and f.lstat().st_uid==0 and f.lstat().st_nlink==1);f.unlink()
        path.rmdir()
def private_shadow(op,p,plan,st):
    need(inspect(op,plan) is None and not any(os.path.lexists(x) for x in (PEER_RUN,PEER_SOCK,PORTAL_PROBE)))
    newdir(PEER_RUN,0,review.GID,0o750);newdir(PEER_SOCK,review.UID,review.PORTAL_UID,0o2710);newdir(PORTAL_PROBE,0,review.PORTAL_UID,0o750)
    key=secrets.token_bytes(32);write(PEER_RUN/"hmac.key",key,0o440,review.GID);write(PORTAL_PROBE/"hmac.key",key,0o440,review.PORTAL_UID)
    from datetime import datetime,timedelta,timezone
    now=datetime.now(timezone.utc);v=dict(format="WOKKER_CONTROL_PRIVATE_SHADOW_V1",approval_pin=st["approval_pin"],plan_pin=st["plan_pin"],
      target_db_oid=int(plan["target"]["target_db_oid"]),target_system_id=plan["target"]["target_system_id"],pg_socket_identity=plan["socket_identity"],
      hba_sha256=plan["hba_after"],ident_sha256=plan["ident_after"],acl_sha256=plan["acl_after"],public_digest=plan["routine_digest"],view_digest=plan["view_digest"],
      source_sha256={f:sha(review.raw(STATE/f)) for f in ("employee_control_mount.py","employee_control_peer_runtime.py","employee_control_public_usage_exact_callable_receipt.sql","private_control_shadow_runtime.py")},
      key_sha256=sha(key),created_at=now.isoformat(),expires_at=(now+timedelta(minutes=3)).isoformat(),shadow_only=True,public_ingress=False,business_writes=False,provider_calls=False)
    write(PEER_RUN/"receipt.json",canon(v),0o440,review.GID)
    child=None
    try:
        child=sp.Popen(source_args(plan),stdout=sp.DEVNULL,stderr=sp.DEVNULL,env=ENV)
        sock=PEER_SOCK/"read.sock"
        for _ in range(120):
            need(child.poll() is None)
            if sock.exists():
                s=sock.lstat()
                if stat.S_IMODE(s.st_mode)==0o660 and stat.S_ISSOCK(s.st_mode) and (s.st_uid,s.st_gid)==(review.UID,review.PORTAL_UID):break
            time.sleep(.15)
        else:raise RuntimeError("HOLD peer readiness")
        need(inspect(op,plan)["State"]["Running"] and b"CONTROL_PRIVATE_SHADOW_PEER_READY_NO_PUBLIC" in op.docker(["logs",PEER_NAME]))
        # Technical synthetic empty territory only: no employee/user identity
        # and no actual business data output; explicit actual absence proof.
        need(p.pg("SELECT NOT EXISTS(SELECT 1 FROM public.restaurants WHERE territory_manager_id=9223372036854775807);")=="t")
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as z:
            z.settimeout(4);z.connect(str(sock));need(json.loads(z.makefile("rb").readline())==[403,None,{}])
        client="""import hashlib,hmac,json,socket,sys
from pathlib import Path
p=sys.argv[1];key=Path(sys.argv[2]).read_bytes()
def enc(v):return json.dumps(v,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def request(wrong):
 with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
  s.settimeout(8);s.connect(p);f=s.makefile('rb');n=f.read(32).decode()
  data=enc([{'user_id':9223372036854775807,'position':'Территориальный управляющий','is_admin':False,'is_super_admin':False},'territory',{}])
  path='/internal/control/scope';msg=json.dumps(['POST',path,'',n,hashlib.sha256(data).hexdigest()],ensure_ascii=True,separators=(',',':')).encode()
  sig=hmac.new(b'x'*32 if wrong else key,msg,hashlib.sha256).hexdigest()
  s.sendall(enc([path,n+'.'+sig])+b'\\n'+data+b'\\n');return json.loads(f.readline())
assert request(False)==[200,hashlib.sha256(b'[]').hexdigest(),{}]
assert request(True)[0]!=200
print('CONTROL_PRIVATE_EMPTY_SCOPE_KERNEL_PEER_OK')
"""
        result=command(["setpriv",f"--reuid={review.PORTAL_UID}",f"--regid={review.PORTAL_UID}","--clear-groups","/usr/bin/python3","-I","-B","-c",client,str(sock),str(PORTAL_PROBE/"hmac.key")],timeout=25)
        need(result.strip()==b"CONTROL_PRIVATE_EMPTY_SCOPE_KERNEL_PEER_OK")
        print(result.decode().strip(),flush=True)
    finally:clean_shadow(op,plan,child)
def reverse(st,plan,before,after):
    a=load_android();cur=a.raw(DROP,0o644)
    if cur==a.DROP_BODY:
        # Installation never switched, or already restored. No blind write.
        aq,af,old,u,base=a.get_state();a.profile(aq,u,base);return
    need(cur==guard.DROP_BODY)
    # First disable only our exact named reader even if its active catalogue
    # drifted. Do not leave a LOGIN enabled merely because verification failed.
    aq,af,old,u,base=a.get_state(require_drop=False,readiness=False);prev,m,v,r,b,st0,op,p,peerinfo,im,pub,h=base
    need(aq["plan_pin"]==plan["base_android_plan_pin"] and peerinfo["plan"]["identity"]==plan["target"]
      and sha(op.config()[0])==review.ANDROID_CADDY_SHA)
    role=p.pg("SELECT rolcanlogin,rolpassword IS NULL,NOT(rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls) FROM pg_authid WHERE rolname='wokker_control_read';")
    need(role in ("t|t|t","f|t|t"))
    if role=="t|t|t":p.pg("ALTER ROLE wokker_control_read NOLOGIN CONNECTION LIMIT 0;")
    clean_shadow(op,plan)
    need(p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename='wokker_control_read';")=="0")
    a,aq,af,u,base,current=context();need(current!="PRIVATE_LOGIN")
    prev,m,v,r,b,st0,op,p,peerinfo,im,pub,h=base
    if current=="ACL_STAGED":change_acl(p,plan,after[2],before[2]);current=context("HBA_STAGED")[-1]
    if current=="HBA_STAGED":change_config(p,p.HBA,after[0],before[0]);current=context("IDENT_STAGED")[-1]
    if current=="IDENT_STAGED":change_config(p,p.IDENT,after[1],before[1]);current=context("BASELINE")[-1]
    need(current=="BASELINE");p.reload();h.verify_map(p)
    p.pg("ALTER ROLE wokker_control_read NOLOGIN CONNECTION LIMIT "+str(st["original_connlimit"])+";")
    context("BASELINE");u.replace_drop(guard.DROP_BODY,a.DROP_BODY);b.command(["systemctl","daemon-reload"])
    aq,af,old,u,base=a.get_state();a.profile(aq,u,base)
    print("CONTROL_PRIVATE_PEER_ROLLBACK_ANDROID_SALES_UNCHANGED",flush=True)
def apply(args):
    need(pin(args.approved_plan) and pin(args.approval_ref) and args.approved_plan!=args.approval_ref)
    src=source_files(Path(args.source_dir));plan,files=read_review(Path(args.review_dir),args.approved_plan)
    a,aq,u,base,oldrole=baseline(plan,files,src)
    need(args.approval_ref not in (aq["approval_pin"],base[0]["approval_pin"],base[3]["approval_pin"]))
    stage(plan,files,src,args.approved_plan,args.approval_ref,oldrole)
    st,plan,before,after=read_state(args.approved_plan)
    prev,m,v,r,b,st0,op,p,peerinfo,im,pub,h=base
    try:
        u.replace_drop(a.DROP_BODY,guard.DROP_BODY);b.command(["systemctl","daemon-reload"])
        a,aq,af,u,base,current=context("BASELINE");a.profile(aq,u,base)
        account();p.pg("ALTER ROLE wokker_control_read NOLOGIN CONNECTION LIMIT 0;")
        change_config(p,p.IDENT,before[1],after[1]);context("IDENT_STAGED")
        change_config(p,p.HBA,before[0],after[0]);context("HBA_STAGED")
        change_acl(p,plan,before[2],after[2]);context("ACL_STAGED")
        p.reload();review.verify_candidate_map(p.pg)
        p.pg("ALTER ROLE wokker_control_read LOGIN CONNECTION LIMIT 2;");context("PRIVATE_LOGIN")
        private_shadow(op,p,plan,st)
        need(p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename='wokker_control_read';")=="0")
        p.pg("ALTER ROLE wokker_control_read NOLOGIN CONNECTION LIMIT 0;")
        a,aq,af,u,base,current=context("ACL_STAGED");need(a.profile(aq,u,base)==plan["base_android_container_id"])
        write(STATE/"private-shadow-applied.json",canon(dict(plan_pin=st["plan_pin"],approval_pin=st["approval_pin"],private_shadow=True,role_nologin=True,public_ingress=False,public_control=False,android_sales_unchanged=True,business_writes=False,provider_calls=False)))
        print("CONTROL_PRIVATE_PEER_PROVED_NOLOGIN_ANDROID_SALES_UNCHANGED",flush=True)
    except BaseException:
        reverse(st,plan,before,after);raise
def main():
    need(os.geteuid()==0)
    a=argparse.ArgumentParser();a.add_argument("mode",choices=["apply-private-shadow","rollback"]);a.add_argument("--source-dir");a.add_argument("--review-dir");a.add_argument("--approved-plan",required=True);a.add_argument("--approval-ref");a.add_argument("--approved-rollback",action="store_true");args=a.parse_args()
    fd=os.open(LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd);need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.mode=="apply-private-shadow":
            need(args.source_dir and args.review_dir and args.approval_ref and not args.approved_rollback);apply(args)
        else:
            need(args.approved_rollback and pin(args.approved_plan));reverse(*read_state(args.approved_plan))
    finally:os.close(fd)
if __name__=="__main__":
    try:main()
    except BaseException:print("HOLD_CONTROL_PRIVATE_PEER_TRANSITION",flush=True);raise SystemExit(78) from None
