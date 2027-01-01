"""OFF exact two browser asset repair + no-PII native diagnostic over active #1127.

No Caddy update, no new routes, roles or business/provider writes. Preserve
existing native bearer/browser cookie authority and exact original sessions.
"""
import argparse,fcntl,hashlib,importlib.util,json,os,re,stat,subprocess as sp,time,traceback
from datetime import datetime,timezone
from pathlib import Path
BASE=Path("/mnt/wokker-db-secure/employee-android-overlay-v1")
STATE=Path("/mnt/wokker-db-secure/employee-guest-held-web-v2")
RUN=Path("/run/wokker-employee-guest-held-web-receipt")
SHADOW_RUN=Path("/run/wokker-employee-guest-held-shadow-receipt")
SHADOW_HTTP=Path("/run/wokker-employee-guest-held-shadow-http-v1/portal.sock")
SHADOW_NAME="wokker-employee-guest-held-shadow-v1"
DROP=Path("/etc/systemd/system/wokker-employee-entry.service.d/90-sales-preview.conf")
DROP_BODY=b"""[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-guest-held-web-v2/employee_guest_held_overlay.py run
ExecStop=
ExecStop=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-guest-held-web-v2/employee_guest_held_overlay.py stop
"""
BASE_SHA="e12f952b35b7aeea1a6ef14533961424f666710762eb026fb2f4207ff588b1cf"
CADDY_SHA="4070f69c0128c4d68b93251e9308a66b4d1ea1570cb1949b618fde6c7e19b84f"
ASSETS={"frontend/portal-pilot.js":"b2514a968515ba7a0bc0e5117f0e2cbfc37d097997db7864bde20ff527a34848","frontend/portal-mobile.js":"e00870e7698f992d04136535c904a2b68fc2dbc15a24c47ed609331bb2d2198b"}
SOURCES={"portal-pilot.js":ASSETS["frontend/portal-pilot.js"],"portal-mobile.js":ASSETS["frontend/portal-mobile.js"],"public_employee_guest_held_runtime.py":"279a6437fa998a3331f90e30cb2ed93ed05c8f4198a6a02855c3b4695230f3a3","android_existing_native_mount.py":"2dbe86f061aa896bc86923b28d3690e9e2410c43a8f1ad89acef9fd205eaceef"}
QUERIES={"/portal-pilot.js?v=13-project-visible-grants":SOURCES["portal-pilot.js"],"/portal-mobile.js?v=workdesk-tiles-2-roster-v7-calendar-notifications-point-map-window-v7-active-gates":SOURCES["portal-mobile.js"]}
ENV={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"};UID=19002
def need(v):
    if not v:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def load():
    p=BASE/"employee_android_overlay.py";s=p.lstat()
    need(p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o600 and sha(p.read_bytes())==BASE_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_android_overlay",p);a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
    need(a.STATE==BASE and a.DROP==DROP);return a
def sources(a,path,staged=False):
    d=a.directory(path);names={x.name for x in d.iterdir()}
    need(set(SOURCES)<=names<=set(SOURCES)|{"employee_guest_held_overlay.py","state.json","old-drop","shadow-result.json","applied.json"} if staged else names==set(SOURCES))
    data={n:a.raw(d/n,0o444 if staged else 0o600) for n in SOURCES};need(all(sha(data[n])==h for n,h in SOURCES.items()));return data
def args_guest(a,u,v,op,plan,shadow=False):
    args=list(a.args_android(u,v,op,plan));need(args.count("/run/public_employee_android_runtime.py")==1)
    args[args.index("/run/public_employee_android_runtime.py")]="/run/public_employee_guest_held_runtime.py"
    replaced=set()
    for i,x in enumerate(args):
        if i and args[i-1]=="-v":
            dest=x.rsplit(":",2)[1]
            for n in ("portal-pilot.js","portal-mobile.js"):
                if dest=="/app/frontend/"+n:
                    args[i]=str(STATE/n)+":"+dest+":ro";replaced.add(n)
    native_dest="/app/deploy/closed_portal_owner_off/android_existing_native_mount.py"
    for i,x in enumerate(args):
        if i and args[i-1]=="-v" and x.rsplit(":",2)[1]==native_dest:
            args[i]=str(STATE/"android_existing_native_mount.py")+":"+native_dest+":ro";replaced.add("native-trace")
    need(replaced=={"portal-pilot.js","portal-mobile.js","native-trace"})
    if shadow:
        need(args[args.index("--name")+1]==op.NAME);args[args.index("--name")+1]=SHADOW_NAME
        old=str(op.HTTP.parent)+":"+str(op.HTTP.parent)+":rw";need(args.count(old)==1)
        args[args.index(old)]=str(SHADOW_HTTP.parent)+":"+str(SHADOW_HTTP.parent)+":rw"
    rr=SHADOW_RUN if shadow else RUN;i=args.index("--entrypoint")
    for x in (str(STATE/"public_employee_guest_held_runtime.py")+":/run/public_employee_guest_held_runtime.py:ro",str(rr)+":/run/wokker-guest-assets-receipt:ro"):
        args[i:i]=["-v",x];i+=2
    args+=["--guest-assets-receipt","/run/wokker-guest-assets-receipt/guest.json"]
    if shadow:args.append("--shadow-http")
    need(len({x.rsplit(":",2)[1] for i,x in enumerate(args) if i and args[i-1]=="-v"})==sum(1 for x in args if x=="-v"))
    return args
def receipt(a,v,q,shadow):
    rr=SHADOW_RUN if shadow else RUN;need(not os.path.lexists(rr))
    rr.mkdir(mode=0o750);os.chown(rr,0,UID);os.chmod(rr,0o750)
    prior=v.raw(a.RUN/"android.json",0o440,UID)
    v.write(rr/"guest.json",canon(dict(format="WOKKER_GUEST_HELD_WEB_ASSETS_OVERLAY_V1",base_android_receipt_sha256=sha(prior),
      runtime_sha256=SOURCES["public_employee_guest_held_runtime.py"],assets=ASSETS,native_trace_sha256=SOURCES["android_existing_native_mount.py"],approval_sha256=q["approval_pin"],
      created_at=datetime.now(timezone.utc).isoformat(),shadow_only=shadow,business_writes=False,provider_calls=False,apk_changed=False)),0o440,UID)
def remove_receipt(v,shadow=False):
    rr=SHADOW_RUN if shadow else RUN
    if not os.path.lexists(rr):return
    s=rr.lstat();need(rr.resolve()==rr and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o750 and {p.name for p in rr.iterdir()}<={"guest.json"})
    if (rr/"guest.json").exists():v.raw(rr/"guest.json",0o440,UID);(rr/"guest.json").unlink()
    rr.rmdir()
def precheck_trace(child):
    if child.stdout is None:return
    out,_=child.communicate(timeout=2)
    for line in out.decode('ascii','replace').splitlines():
        if re.fullmatch(r'HOLD_GUEST_HELD_WEB_ASSETS_PRECHECK [A-Za-z_]+ [A-Za-z0-9_.:<>-]+',line):print(line,flush=True)
def wait_ready(op,proxy,child,path,name):
    for _ in range(75):
        if child.poll() is not None:
            precheck_trace(child)
            raise RuntimeError('HOLD child exit')
        if os.path.lexists(path):
            s=path.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==UID)
            try:exact=stat.S_IMODE(s.st_mode)==0o660 and os.getxattr(path,op.ACL_XATTR)==op.acl(proxy,6,6)
            except OSError:exact=False
            if exact:
                logs=op.docker(["logs",name])
                if b"GUEST_HELD_WEB_ASSETS_PRECHECK_OK" in logs and b"PUBLIC_EMPLOYEE_DURABLE_ENTRY_ONLY_UNIX_PROXY_READY" in logs:return s
        time.sleep(.2)
    raise RuntimeError("HOLD socket")
def asset_probes(probe):
    for path,pin in QUERIES.items():
        code,body=probe(path);need(code==200 and sha(body)==pin)
    # Guest remains held; frontend makes no grant.
    need(probe("/api/control/guest/home")[0]==404)
def collect(folder):
    a=load();files=sources(a,folder);need(not os.path.lexists(STATE))
    aq,_,_,u,base=a.get_state();prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    need(a.raw(DROP,0o644)==a.DROP_BODY and sha(op.config()[0])==CADDY_SHA)
    cid=a.profile(aq,u,base);pid,proxy,gid=a.peer(op,st)
    plan=dict(format="WOKKER_GUEST_HELD_WEB_ASSETS_REVIEW_V1",base_android_state_sha256=sha(a.raw(BASE/"state.json")),
      base_android_plan_pin=aq["plan_pin"],base_android_receipt_sha256=sha(v.raw(a.RUN/"android.json",0o440,UID)),base_container_id=cid,
      old_drop_sha256=sha(a.DROP_BODY),new_drop_sha256=sha(DROP_BODY),caddy_sha256=CADDY_SHA,source_sha256=SOURCES,
      base_image_id=im["local_config_id"],operator_sha256=sha(Path(__file__).read_bytes()),proxy_pid=pid,proxy_uid=proxy,
      session_continuity=True,provider_calls=False,business_writes=False,db_role_writes=False,caddy_restart=False,apk_changed=False)
    return plan,files,a,aq,u,base
def get_state(require_drop=True,readiness=True):
    a=load();a.directory(STATE);q=json.loads(a.raw(STATE/"state.json"));plan=q["plan"]
    need(q["format"]=="WOKKER_GUEST_HELD_WEB_ASSETS_STATE_V1" and q["plan_pin"]==sha(canon(plan)) and a.pin(q["approval_pin"])
      and plan["operator_sha256"]==sha(Path(__file__).read_bytes()) and plan["source_sha256"]==SOURCES and plan["new_drop_sha256"]==sha(DROP_BODY)
      and plan["session_continuity"] is True and plan["provider_calls"] is plan["business_writes"] is plan["db_role_writes"] is plan["caddy_restart"] is plan["apk_changed"] is False)
    sources(a,STATE,True);aq,_,_,u,base=a.get_state(require_drop=False,readiness=readiness);op=base[6]
    need(sha(a.raw(BASE/"state.json"))==plan["base_android_state_sha256"] and aq["plan_pin"]==plan["base_android_plan_pin"] and base[9]["local_config_id"]==plan["base_image_id"]
      and a.raw(STATE/"old-drop")==a.DROP_BODY and sha(a.DROP_BODY)==plan["old_drop_sha256"] and sha(op.config()[0])==plan["caddy_sha256"]==CADDY_SHA)
    if require_drop:need(a.raw(DROP,0o644)==DROP_BODY)
    return q,a,aq,u,base
def shadow_run():
    q,a,aq,u,base=get_state(require_drop=False);prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    cid=a.profile(aq,u,base);need(cid==q["plan"]["base_container_id"] and a.raw(DROP,0o644)==a.DROP_BODY)
    pid,proxy,gid=a.peer(op,st);need(not os.path.lexists(SHADOW_RUN) and not os.path.lexists(SHADOW_HTTP.parent) and op.docker(["container","inspect",SHADOW_NAME],missing=True) is None)
    child=None
    try:
        receipt(a,v,q,True);a.socket_dir(SHADOW_HTTP,op,proxy)
        args=args_guest(a,u,v,op,r["plan"],True);child=sp.Popen(args,stdout=sp.PIPE,stderr=sp.STDOUT,env=ENV)
        wait_ready(op,proxy,child,SHADOW_HTTP,SHADOW_NAME)
        c=json.loads(op.docker(["container","inspect",SHADOW_NAME]))[0];a.verify_container(c,args,im["local_config_id"])
        probe=lambda path,**kw:a.direct_probe(proxy,gid,SHADOW_HTTP,path,**kw)
        v.probes(op,probe,"GUEST_ASSETS_SHADOW");a.native_probes(probe);asset_probes(probe)
        need(probe("/api/wokker/native/v1/login",method="POST")[0]==403)
    finally:
        try:
            data=op.docker(["container","inspect",SHADOW_NAME],missing=True)
            if data is not None:
                c=json.loads(data)[0];need(c["Name"]=="/"+SHADOW_NAME and c["Image"]==im["local_config_id"] and c["Config"]["Cmd"][-1]=="--shadow-http" and c["HostConfig"]["NetworkMode"]=="none")
                if c["State"]["Running"]:op.docker(["kill","--signal","INT",SHADOW_NAME],timeout=15)
            if child is not None:
                try:child.wait(timeout=15)
                except sp.TimeoutExpired:child.kill();child.wait(timeout=5)
            need(op.docker(["container","inspect",SHADOW_NAME],missing=True) is None)
            if os.path.lexists(SHADOW_HTTP):
                s=SHADOW_HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==UID);SHADOW_HTTP.unlink()
            if os.path.lexists(SHADOW_HTTP.parent):
                s=SHADOW_HTTP.parent.lstat();need(stat.S_ISDIR(s.st_mode) and SHADOW_HTTP.parent.resolve()==SHADOW_HTTP.parent and s.st_uid==s.st_gid==UID and not list(SHADOW_HTTP.parent.iterdir()));SHADOW_HTTP.parent.rmdir()
        finally:remove_receipt(v,True)
    need(a.profile(aq,u,base)==cid and a.peer(op,st)==(pid,proxy,gid))
    print("GUEST_HELD_WEB_ASSETS_SHADOW_OK_PUBLIC_UNCHANGED",flush=True);return 0
def shadow_check():
    args=["systemd-run","--wait","--collect","--pipe","--quiet","--unit=wokker-employee-guest-held-shadow-v1.service",
      "--property=RuntimeMaxSec=100","--property=User=root","--property=UMask=0077","--property=NoNewPrivileges=true","--property=PrivateTmp=true","--property=ProtectHome=true","--property=ProtectSystem=strict","--property=ReadWritePaths=/run",
      "/usr/bin/python3","-I","-B",str(STATE/"employee_guest_held_overlay.py"),"shadow-run"]
    z=sp.run(args,stdout=sp.PIPE,stderr=sp.PIPE,timeout=120,env=ENV)
    for line in z.stdout.decode("ascii","replace").splitlines():
        if re.fullmatch(r"(?:EXISTING_ANDROID_ANON_GATE|EMPLOYEE_SALES_ANON_GATE GUEST_ASSETS_SHADOW) /[A-Za-z0-9_/-]+ [1-5][0-9]{2}",line) or re.fullmatch(r"HOLD_GUEST_HELD_WEB_ASSETS [A-Z]+ [A-Za-z_]+ [A-Za-z0-9_.:<>-]+",line) or re.fullmatch(r"HOLD_GUEST_HELD_WEB_ASSETS_PRECHECK [A-Za-z_]+ [A-Za-z0-9_.:<>-]+",line):print(line,flush=True)
    need(z.returncode==0 and b"GUEST_HELD_WEB_ASSETS_SHADOW_OK_PUBLIC_UNCHANGED" in z.stdout)
    print("GUEST_HELD_WEB_ASSETS_EXACT_SYSTEMD_SHADOW_OK",flush=True)
def profile(q,a,aq,u,base):
    prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    c=op.inspect_container();cid=a.verify_container(c,args_guest(a,u,v,op,r["plan"]),im["local_config_id"])
    ready=json.loads(v.raw(v.RUN/"ready.json"));doc=json.loads(v.raw(RUN/"guest.json",0o440,UID))
    pid,proxy,gid=a.peer(op,st);s=op.HTTP.lstat()
    need(ready["container_id"]==cid and ready["plan_pin"]==r["plan_pin"] and (s.st_dev,s.st_ino)==(ready["socket_device"],ready["socket_inode"])
         and os.getxattr(op.HTTP,op.ACL_XATTR)==op.acl(proxy,6,6)
         and doc["base_android_receipt_sha256"]==sha(v.raw(a.RUN/"android.json",0o440,UID)) and doc["approval_sha256"]==q["approval_pin"]
         and doc["shadow_only"] is False and sha(op.config()[0])==CADDY_SHA)
    v.probes(op);a.native_probes(op.probe);asset_probes(op.probe);return cid
def run():
    q,a,aq,u,base=get_state();prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    need(json.loads(a.raw(STATE/"shadow-result.json"))==dict(plan_pin=q["plan_pin"],public_unchanged=True,provider_calls=False,db_writes=False))
    pid,proxy,gid=a.peer(op,st);v.cleanup(b,op,pub);u.remove_ui(v);a.remove_receipt(v);remove_receipt(v)
    auth=v.prepare_receipts(r,st,peerinfo,pub,proxy);u.create_ui(v,prev,False);a.receipt(v,u,aq,False);receipt(a,v,q,False);a.socket_dir(op.HTTP,op,proxy)
    args=args_guest(a,u,v,op,r["plan"]);child=sp.Popen(args,env=ENV)
    try:
        s=wait_ready(op,proxy,child,op.HTTP,op.NAME);c=op.inspect_container();cid=a.verify_container(c,args,im["local_config_id"])
        need(a.peer(op,st)==(pid,proxy,gid));v.probes(op);a.native_probes(op.probe);asset_probes(op.probe)
        v.write(v.RUN/"ready.json",v.canon({"plan_pin":r["plan_pin"],"container_id":cid,"socket_device":s.st_dev,"socket_inode":s.st_ino}));profile(q,a,aq,u,base)
        print("GUEST_HELD_WEB_ASSETS_READY",flush=True);return child.wait()
    except BaseException:
        try:
            c=op.inspect_container()
            if c is not None:need(c["Config"]["Cmd"]==args[args.index("--entrypoint")+3:]);op.stop_exact(im["local_config_id"])
        except Exception:pass
        raise
    finally:
        if op.inspect_container() is None:v.cleanup(b,op,auth);u.remove_ui(v);a.remove_receipt(v);remove_receipt(v)
def stop():
    q,a,aq,u,base=get_state(readiness=False);prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    c=op.inspect_container()
    if c is not None:
        args=args_guest(a,u,v,op,r["plan"]);need(c["Config"]["Cmd"]==args[args.index("--entrypoint")+3:] and c["Image"]==im["local_config_id"]);op.stop_exact(im["local_config_id"])
def restore():
    q,a,aq,u,base=get_state(require_drop=False,readiness=False);prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    cur=a.raw(DROP,0o644);need(cur in (DROP_BODY,a.DROP_BODY));active=b.command(["systemctl","is-active",b.SERVICE],ok=False).returncode==0
    if cur==a.DROP_BODY and active:
        aa,_,_,uu,bb=a.get_state();a.profile(aa,uu,bb)
        print("GUEST_HELD_WEB_ASSETS_ROLLBACK_ANDROID_READY_SESSIONS_PRESERVED",flush=True);return
    if cur==DROP_BODY:
        b.command(["systemctl","stop",b.SERVICE],timeout=45,ok=False)
        c=op.inspect_container()
        if c is not None:
            args=args_guest(a,u,v,op,r["plan"]);need(c["Config"]["Cmd"]==args[args.index("--entrypoint")+3:] and c["Image"]==im["local_config_id"]);op.stop_exact(im["local_config_id"])
    else:need(not active and op.inspect_container() is None)
    v.cleanup(b,op,pub);u.remove_ui(v);a.remove_receipt(v);remove_receipt(v)
    if cur==DROP_BODY:u.replace_drop(DROP_BODY,a.DROP_BODY)
    b.command(["systemctl","daemon-reload"]);b.command(["systemctl","reset-failed",b.SERVICE]);b.command(["systemctl","start",b.SERVICE],timeout=45)
    for _ in range(90):
        if (v.RUN/"ready.json").is_file():break
        time.sleep(.5)
    aa,_,_,uu,bb=a.get_state();a.profile(aa,uu,bb)
    print("GUEST_HELD_WEB_ASSETS_ROLLBACK_ANDROID_READY_SESSIONS_PRESERVED",flush=True)
def review(opt):
    plan,_,a,_,_,_=collect(opt.source_dir);out=a.directory(opt.output_dir);need(not list(out.iterdir()))
    pin=sha(canon(plan));a.write(out/"review.json",canon({"plan":plan,"plan_pin":pin}));a.sync(out)
    print("GUEST_HELD_WEB_ASSETS_REVIEW_OK_NO_CHANGES",pin,flush=True)
def activate(opt):
    plan,files,a,aq,u,base=collect(opt.source_dir);pin=sha(canon(plan));reviewed=a.raw(opt.review_receipt)
    need(json.loads(reviewed)=={"plan":plan,"plan_pin":pin} and opt.approved_plan==pin and type(opt.approval_ref)is str and re.fullmatch(r"[A-Za-z0-9_:-]{10,120}",opt.approval_ref))
    q=dict(format="WOKKER_GUEST_HELD_WEB_ASSETS_STATE_V1",plan=plan,plan_pin=pin,approval_pin=sha(canon({"plan":pin,"review":sha(reviewed),"ref":opt.approval_ref})))
    STATE.mkdir(mode=0o700);a.write(STATE/"employee_guest_held_overlay.py",Path(__file__).read_bytes())
    for name,value in files.items():a.write(STATE/name,value,0o444)
    a.write(STATE/"old-drop",a.DROP_BODY);a.write(STATE/"state.json",canon(q));a.sync(STATE)
    touched=False
    try:
        shadow_check();a.write(STATE/"shadow-result.json",canon(dict(plan_pin=pin,public_unchanged=True,provider_calls=False,db_writes=False)));a.sync(STATE)
        prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
        need(a.profile(aq,u,base)==plan["base_container_id"] and sha(v.raw(a.RUN/"android.json",0o440,UID))==plan["base_android_receipt_sha256"] and a.raw(DROP,0o644)==a.DROP_BODY)
        touched=True;b.command(["systemctl","stop",b.SERVICE],timeout=45);op.stop_exact(im["local_config_id"]);v.cleanup(b,op,pub);u.remove_ui(v);a.remove_receipt(v)
        u.replace_drop(a.DROP_BODY,DROP_BODY);b.command(["systemd-analyze","verify",str(b.UNIT)])
        b.command(["systemctl","daemon-reload"]);b.command(["systemctl","reset-failed",b.SERVICE]);b.command(["systemctl","start",b.SERVICE],timeout=45)
        for _ in range(90):
            if (v.RUN/"ready.json").is_file():break
            time.sleep(.5)
        aq,_,_,u,base=a.get_state(require_drop=False);profile(q,a,aq,u,base)
        a.write(STATE/"applied.json",canon(dict(plan_pin=pin,session_continuity=True,caddy_restart=False,apk_changed=False,provider_calls=False,db_role_writes=False)));a.sync(STATE)
    except BaseException as e:
        diagnostic("ACTIVATE",e)
        if touched:
            try:restore()
            except BaseException as e:diagnostic("ROLLBACK",e);print("HOLD_GUEST_HELD_WEB_ASSETS_ROLLBACK_UNCERTAIN",flush=True)
        return 78
    print("GUEST_HELD_WEB_ASSETS_HTTPS_READY_ANDROID_SESSIONS_PRESERVED_NO_CADDY_RESTART",flush=True);return 0
def diagnostic(stage,e):print("HOLD_GUEST_HELD_WEB_ASSETS",stage,type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True)
def main():
    if len(os.sys.argv)==1:print("GUEST_HELD_WEB_ASSETS_OPERATOR_OFF");return 0
    need(os.geteuid()==0);os.umask(0o077);p=argparse.ArgumentParser();p.add_argument("mode",choices=("review","activate","shadow-run","run","stop","rollback"))
    for name in ("source-dir","output-dir","review-receipt","approved-plan","approval-ref"):p.add_argument("--"+name)
    p.add_argument("--approved-rollback",action="store_true");opt=p.parse_args()
    if opt.mode in ("run","stop","shadow-run"):return {"run":run,"stop":stop,"shadow-run":shadow_run}[opt.mode]() or 0
    fd=os.open("/run/wokker-existing-android-overlay.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd);need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if opt.mode=="rollback":q,*_=get_state(require_drop=False,readiness=False);need(opt.approved_rollback and opt.approved_plan==q["plan_pin"]);return restore() or 0
        return {"review":review,"activate":activate}[opt.mode](opt) or 0
    finally:os.close(fd)
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as e:diagnostic("OPERATOR",e);raise SystemExit(78) from None
