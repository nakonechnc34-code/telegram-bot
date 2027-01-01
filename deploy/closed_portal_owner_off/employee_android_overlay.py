"""Guarded existing Android server overlay over exact installed #1116.

No APK/OTA/FCM, DB role/schema/data, provider, or main changes. Native runtime
and Caddy allowlist switch only after exact review and anonymous isolated
shadow. Reverse only our exact drop/config, keep central sessions.
"""
import argparse,fcntl,hashlib,importlib.util,json,os,re,socket,stat,subprocess as sp,tempfile,time,traceback
from datetime import datetime,timezone
from pathlib import Path
BASE=Path("/mnt/wokker-db-secure/employee-sales-ui-overlay-v1")
NORMAL_STATE=Path("/mnt/wokker-db-secure/employee-android-overlay-v1")
SHADOW_STATE=Path("/mnt/wokker-db-secure/employee-android-shadow-v1")
STATE=SHADOW_STATE if Path(__file__).resolve().parent==SHADOW_STATE else NORMAL_STATE
RUN=Path("/run/wokker-employee-android-overlay-receipt")
SHADOW_RUN=Path("/run/wokker-employee-android-shadow-receipt")
SHADOW_HTTP=Path("/run/wokker-employee-android-shadow-http-v1/portal.sock")
SHADOW_NAME="wokker-employee-android-shadow-v1"
DROP=Path("/etc/systemd/system/wokker-employee-entry.service.d/90-sales-preview.conf")
DROP_BODY=b"""[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-android-overlay-v1/employee_android_overlay.py run
ExecStop=
ExecStop=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-android-overlay-v1/employee_android_overlay.py stop
"""
BASE_SHA="9bf4f3c9a31c553121f8e7702c5c72a15527d82fb280717e7e4fa297d916b42a"
OLD_CADDY_SHA="ad0464b63ba8066f8d10d6764c67f72ace41e1f9b21523afe93587e091f8f52e"
SOURCES={"public_employee_android_runtime.py":"df487a19bde5a63c749f04782fb46c00af1adb49ea02d0b4e2dec7e4b9143efb",
 "android_existing_native_mount.py":"ecb16808137866982b74f33bc72ef3d1f7c2a85c0171084d842f598f3e084987",
 "public_employee_android_guard.py":"2ae051ab1c28c8c80d5b6ffa15c7445216f59a1cd97cdc48a0b791886c00178a",
 "Caddyfile.employee-android-pilot":"4070f69c0128c4d68b93251e9308a66b4d1ea1570cb1949b618fde6c7e19b84f",
 "wokker_native_token.py":"c0de2778e2174d75cc121008f3a002295963e3336191e97f2154e71afbc0f4ef"}
ENV={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"}
UID=19002
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def raw(path,mode=0o600):
    p=Path(path);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0
        and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==mode and 0<s.st_size<2_000_000)
    return p.read_bytes()
def directory(path):
    p=Path(path);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700);return p
def write(p,b,mode=0o600):
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:os.fchmod(w.fileno(),mode);w.write(b);w.flush();os.fsync(w.fileno())
def sync(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def load_base():
    p=BASE/"employee_sales_ui_overlay.py";need(sha(raw(p))==BASE_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_employee_sales_ui",p);u=importlib.util.module_from_spec(spec);spec.loader.exec_module(u)
    need(u.STATE==BASE and u.DROPPATH==DROP);return u
def sources(folder,staged=False):
    d=directory(folder);names={x.name for x in d.iterdir()};need((set(SOURCES)<=names<=set(SOURCES)|{"employee_android_overlay.py","state.json","old-drop","old-Caddyfile","shadow-result.json","applied.json"}) if staged else names==set(SOURCES))
    data={n:raw(d/n,0o444 if staged else 0o600) for n in SOURCES};need(all(sha(data[n])==h for n,h in SOURCES.items()));return data
def native_caddy(old,new):
    # Prove every old line unchanged except the two explicit method+path
    # allowlists and comment. No route wildcard or header trust change.
    need(sha(old)==OLD_CADDY_SHA and sha(new)==SOURCES["Caddyfile.employee-android-pilot"])
    expected=old.replace(b"# OFF CANDIDATE for existing staff HTTPS + scoped Sales revenue preview only.",b"# OFF CANDIDATE: exact existing Android native paths plus current browser scope.")
    a=b"/api/portal/closed/sales/revenue-preview\n";b=b"/api/portal/sales/home-preview\n"
    need(expected.count(a)==expected.count(b)==1)
    expected=expected.replace(a,a[:-1]+b" /api/wokker/native/v1/workspace /api/wokker/native/v1/sales/restaurants\n")
    expected=expected.replace(b,b[:-1]+b" /api/wokker/native/v1/login /api/wokker/native/v1/logout /api/wokker/native/v1/sales/overview /api/wokker/native/v1/sales/plans /api/wokker/native/v1/sales/rating\n")
    need(expected==new)
def base_state(u,require_old=False,readiness=True):
    # Revalidate exact prior state, roles, HBA, directory and protected
    # receipts; allow only reviewed old/new Caddy, no fabricated base config.
    u.directory(BASE);q=json.loads(u.raw(BASE/"state.json"));plan=q["plan"]
    need(q["format"]=="WOKKER_NATIVE_SALES_UI_OVERLAY_STATE_V1" and q["plan_pin"]==sha(u.canon(plan)) and pin(q["approval_pin"])
      and plan["operator_sha256"]==BASE_SHA and plan["new_drop_sha256"]==sha(u.DROP) and plan["source_sha256"]==u.SOURCES
      and plan["shadow_only"] is False and plan["session_continuity"] is True
      and plan["provider_calls"] is plan["db_role_writes"] is plan["business_writes"] is plan["caddy_restart"] is False)
    need(all(sha(u.raw(BASE/n,0o600 if n=="employee_sales_button_shadow.py" else 0o444))==h for n,h in u.SOURCES.items()))
    m=u.helper(BASE/"employee_sales_button_shadow.py");v=m.module()
    need(u.raw(BASE/"old-drop")==v.DROP_BODY and sha(v.DROP_BODY)==plan["old_drop_sha256"])
    r,b,st,op,p,peer,im,pub,h=v.get_state(require_drop=False)
    need(r["plan_pin"]==plan["v3_plan_pin"] and sha(v.raw(v.STATE/"state.json"))==plan["v3_state_sha256"] and im["local_config_id"]==plan["base_image_id"])
    if readiness:
        fresh,keys=u.fresh_info(v);need(fresh==plan["fresh_source"] and v.roster(p,keys)==r["plan"]["directory_roster_sha256"])
        v.active_db(r,b,st,op,p,peer,im,h)
    old=sha(op.config()[0]);need(plan["caddy_config_sha256"]==OLD_CADDY_SHA and old in ((OLD_CADDY_SHA,) if require_old else (OLD_CADDY_SHA,SOURCES["Caddyfile.employee-android-pilot"])))
    if readiness:need(v.preview()[0]==r["plan"]["preview_sha256"] and v.roster(p,v.preview()[1])==r["plan"]["directory_roster_sha256"])
    need(sha(op.command(["systemctl","cat",op.SERVICE]))==st["plan"]["caddy_unit_sha256"])
    return q,m,v,r,b,st,op,p,peer,im,pub,h
def peer(op,st):
    pid,uid=op.service(st["plan"]["caddy_binary_sha256"])
    s=Path("/proc/"+str(pid)+"/status").read_text();g=re.search(r"^Gid:\s+([0-9]+)\s+([0-9]+)\s+([0-9]+)\s+([0-9]+)",s,re.M)
    need(g is not None and len(set(g.groups()))==1 and int(g.group(1))>0);return pid,uid,int(g.group(1))
def args_android(u,v,op,plan,shadow=False):
    a=list(u.args_ui(v,op,plan));need(a.count("/run/public_employee_sales_ui_runtime.py")==1 and a.count("--entrypoint")==1)
    # Keep old UI runtime as pinned read-only dependency; replace only executable
    # command. The new source receives exactly same auth/sales/ui receipts.
    a[a.index("/run/public_employee_sales_ui_runtime.py")]="/run/public_employee_android_runtime.py"
    if shadow:
        need(a[a.index("--name")+1]==op.NAME)
        a[a.index("--name")+1]=SHADOW_NAME
        old=str(op.HTTP.parent)+":"+str(op.HTTP.parent)+":rw";need(a.count(old)==1)
        a[a.index(old)]=str(SHADOW_HTTP.parent)+":"+str(SHADOW_HTTP.parent)+":rw"
    rr=SHADOW_RUN if shadow else RUN
    mounts=[str(STATE/"public_employee_android_runtime.py")+":/run/public_employee_android_runtime.py:ro",
        str(STATE/"android_existing_native_mount.py")+":/app/deploy/closed_portal_owner_off/android_existing_native_mount.py:ro",
        str(STATE/"public_employee_android_guard.py")+":/app/deploy/closed_portal_owner_off/public_employee_android_guard.py:ro",
        str(STATE/"wokker_native_token.py")+":/app/utils/wokker_native_token.py:ro",str(rr)+":/run/wokker-android-receipt:ro"]
    i=a.index("--entrypoint")
    for x in mounts:a[i:i]=["-v",x];i+=2
    a+=["--android-receipt","/run/wokker-android-receipt/android.json"]
    if shadow:a.append("--shadow-http")
    need(len({x.rsplit(":",2)[1] for i,x in enumerate(a) if i and a[i-1]=="-v"})==sum(1 for x in a if x=="-v"))
    return a
def receipt(v,u,q,shadow):
    rr=SHADOW_RUN if shadow else RUN;need(not os.path.lexists(rr))
    rr.mkdir(mode=0o750);os.chown(rr,0,UID);os.chmod(rr,0o750)
    prior=v.raw(u.RUN/"ui.json",0o440,UID)
    v.write(rr/"android.json",canon(dict(format="WOKKER_EXISTING_ANDROID_NATIVE_OVERLAY_V1",
      base_ui_receipt_sha256=sha(prior),runtime_sha256=SOURCES["public_employee_android_runtime.py"],
      android_mount_sha256=SOURCES["android_existing_native_mount.py"],guard_sha256=SOURCES["public_employee_android_guard.py"],
      caddy_config_sha256=SOURCES["Caddyfile.employee-android-pilot"],approval_sha256=q["approval_pin"],
      created_at=datetime.now(timezone.utc).isoformat(),shadow_only=shadow,apk_changed=False,ota_enabled=False,push_enabled=False,module_writes=False,provider_calls=False)),0o440,UID)
def remove_receipt(v,shadow=False):
    rr=SHADOW_RUN if shadow else RUN
    if not os.path.lexists(rr):return
    s=rr.lstat();need(rr.resolve()==rr and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o750 and {p.name for p in rr.iterdir()}<={"android.json"})
    if (rr/"android.json").exists():v.raw(rr/"android.json",0o440,UID);(rr/"android.json").unlink()
    rr.rmdir()
def socket_dir(path,op,proxy):
    need(not os.path.lexists(path.parent));path.parent.mkdir(mode=0o700);os.chown(path.parent,UID,UID);os.chmod(path.parent,0o700)
    os.setxattr(path.parent,op.ACL_XATTR,op.acl(proxy,7,1),follow_symlinks=False)
    need(stat.S_IMODE(path.parent.stat().st_mode)==0o710 and os.getxattr(path.parent,op.ACL_XATTR)==op.acl(proxy,7,1))
def wait_ready(op,proxy,child,path,name):
    for _ in range(75):
        need(child.poll() is None)
        if os.path.lexists(path):
            s=path.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==UID)
            try:exact=stat.S_IMODE(s.st_mode)==0o660 and os.getxattr(path,op.ACL_XATTR)==op.acl(proxy,6,6)
            except OSError:exact=False
            if exact:
                logs=op.docker(["logs",name])
                if b"EXISTING_ANDROID_NATIVE_CENTRAL_SCOPE_PRECHECK_OK" in logs and b"PUBLIC_EMPLOYEE_DURABLE_ENTRY_ONLY_UNIX_PROXY_READY" in logs:return s
        time.sleep(.2)
    raise RuntimeError("HOLD socket")
def verify_container(c,args,image):
    idx=args.index("--entrypoint");expected={(a,d,m=="rw") for a,d,m in [x.rsplit(":",2) for i,x in enumerate(args) if i and args[i-1]=="-v"]}
    need(c is not None and c["State"]["Running"] and c["Image"]==image
      and c["Name"]=="/"+args[args.index("--name")+1] and c["Config"]["Cmd"]==args[idx+3:] and c["Config"]["Entrypoint"]==["python"]
      and c["Config"]["User"]=="19002:19002" and c["HostConfig"]["NetworkMode"]=="none"
      and c["HostConfig"]["ReadonlyRootfs"] is True and c["HostConfig"]["CapDrop"]==["ALL"] and not c["HostConfig"].get("PortBindings")
      and c["HostConfig"].get("Memory")==512*1024*1024 and c["HostConfig"].get("PidsLimit")==64
      and {(x["Source"],x["Destination"],x["RW"]) for x in c["Mounts"] if x["Type"]=="bind"}==expected)
    return c["Id"]
def direct_probe(proxy,gid,path,request,mobile=False,location=None,method="GET"):
    cmd=["setpriv","--reuid="+str(proxy),"--regid="+str(gid),"--clear-groups","curl","--noproxy","*","--silent","--show-error","--max-time","8","--http1.1","--include",
      "-H","Host: wokkeruser.ru","-H","X-Wokker-Verified-Client-IP: 127.0.0.1","-A","Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)" if mobile else "Mozilla/5.0 Desktop",
      "--unix-socket",str(path),"-X",method,"http://wokkeruser.ru"+request]
    z=sp.run(cmd,stdout=sp.PIPE,stderr=sp.PIPE,timeout=12,env=ENV);need(z.returncode==0 and len(z.stdout)<=1000000)
    head,body=z.stdout.split(b"\r\n\r\n",1);status=re.match(rb"HTTP/1\.[01] ([1-5][0-9]{2})(?: |\r|$)",head)
    need(status is not None and b"\r\nset-cookie:" not in head.lower())
    if location is not None:need(re.findall(rb"(?im)^location:\s*([^\r\n]+)",head)==[location.encode()])
    return int(status.group(1)),body
def native_probes(probe):
    for path in ("/api/wokker/native/v1/workspace","/api/wokker/native/v1/sales/restaurants"):
        code,body=probe(path);need(code==401 and json.loads(body)=={"error":"unauthorized"})
        print("EXISTING_ANDROID_ANON_GATE",path,code,flush=True)
    for path in ("/api/wokker/native/v1/updates/push","/api/wokker/native/v1/control/registry"):
        need(probe(path)[0]==404)
def collect(folder):
    files=sources(folder);u=load_base();need(not os.path.lexists(STATE))
    base=base_state(u,True);q,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    need(raw(DROP,0o644)==u.DROP)
    need(b.command(["systemctl","is-active",b.SERVICE]).stdout.strip()==b"active" and b.command(["systemctl","is-enabled",b.SERVICE]).stdout.strip()==b"enabled")
    cid=u.profile(q,v,r,op,im);pid,proxy,gid=peer(op,st)
    old,meta=op.config();native_caddy(old,files["Caddyfile.employee-android-pilot"])
    plan=dict(format="WOKKER_EXISTING_ANDROID_OVERLAY_REVIEW_V1",base_ui_state_sha256=sha(u.raw(BASE/"state.json")),
         base_ui_plan_pin=q["plan_pin"],base_container_id=cid,base_image_id=im["local_config_id"],
         base_ui_receipt_sha256=sha(v.raw(u.RUN/"ui.json",0o440,UID)),old_drop_sha256=sha(u.DROP),new_drop_sha256=sha(DROP_BODY),
         old_caddy_sha256=sha(old),new_caddy_sha256=SOURCES["Caddyfile.employee-android-pilot"],operator_sha256=sha(Path(__file__).read_bytes()),
         sources=SOURCES,shadow_only=STATE==SHADOW_STATE,base_source=q["plan"]["fresh_source"],proxy_pid=pid,proxy_uid=proxy,session_continuity=True,apk_changed=False,
         provider_calls=False,db_role_writes=False,business_writes=False,push_enabled=False,ota_enabled=False)
    return plan,files,old,u,base
def get_state(require_drop=True,readiness=True):
    directory(STATE);q=json.loads(raw(STATE/"state.json"));plan=q["plan"]
    need(q["format"]=="WOKKER_EXISTING_ANDROID_OVERLAY_STATE_V1" and q["plan_pin"]==sha(canon(plan)) and pin(q["approval_pin"])
        and plan["shadow_only"] is (STATE==SHADOW_STATE) and plan["operator_sha256"]==sha(Path(__file__).read_bytes()) and plan["sources"]==SOURCES and plan["new_drop_sha256"]==sha(DROP_BODY)
        and plan["session_continuity"] is True and plan["apk_changed"] is plan["provider_calls"] is plan["db_role_writes"] is plan["business_writes"] is plan["push_enabled"] is plan["ota_enabled"] is False)
    files=sources(STATE,True);u=load_base();base=base_state(u,readiness=readiness)
    old=raw(STATE/"old-Caddyfile");native_caddy(old,files["Caddyfile.employee-android-pilot"])
    need(raw(STATE/"old-drop")==u.DROP and sha(u.DROP)==plan["old_drop_sha256"]
      and sha(u.raw(BASE/"state.json"))==plan["base_ui_state_sha256"] and base[0]["plan_pin"]==plan["base_ui_plan_pin"] and base[0]["plan"]["fresh_source"]==plan["base_source"]
      and base[9]["local_config_id"]==plan["base_image_id"])
    if require_drop:need(raw(DROP,0o644)==DROP_BODY)
    return q,files,old,u,base
def shadow(q,u,base):
    prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    cid=u.profile(prev,v,r,op,im);need(cid==q["plan"]["base_container_id"] and raw(DROP,0o644)==u.DROP and sha(op.config()[0])==OLD_CADDY_SHA)
    pid,proxy,gid=peer(op,st);need(not os.path.lexists(SHADOW_RUN) and not os.path.lexists(SHADOW_HTTP.parent)
        and op.docker(["container","inspect",SHADOW_NAME],missing=True) is None)
    child=None
    try:
        # Original active receipts remain read-only, no copies or session reset.
        receipt(v,u,q,True);socket_dir(SHADOW_HTTP,op,proxy)
        args=args_android(u,v,op,r["plan"],True)
        child=sp.Popen(args,stdout=sp.DEVNULL,stderr=sp.DEVNULL,env=ENV)
        wait_ready(op,proxy,child,SHADOW_HTTP,SHADOW_NAME)
        c=json.loads(op.docker(["container","inspect",SHADOW_NAME]))[0];verify_container(c,args,im["local_config_id"])
        probe=lambda path,**kw:direct_probe(proxy,gid,SHADOW_HTTP,path,**kw)
        v.probes(op,probe,"ANDROID_SHADOW");native_probes(probe)
        need(probe("/api/wokker/native/v1/login",method="POST")[0]==403)
        need(probe("/portal-module-launch.js")[0]==200)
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
    need(u.profile(prev,v,r,op,im)==cid and peer(op,st)==(pid,proxy,gid))
    print("EXISTING_ANDROID_ISOLATED_SHADOW_OK_PUBLIC_UNCHANGED",flush=True)


def shadow_run():
    q,files,old,u,base=get_state(require_drop=False)
    shadow(q,u,base);return 0

def shadow_check():
    args=["systemd-run","--wait","--collect","--pipe","--quiet","--unit=wokker-employee-android-shadow-v1.service",
      "--property=RuntimeMaxSec=100","--property=User=root","--property=UMask=0077","--property=NoNewPrivileges=true","--property=PrivateTmp=true","--property=ProtectHome=true","--property=ProtectSystem=strict","--property=ReadWritePaths=/run",
      "/usr/bin/python3","-I","-B",str(STATE/"employee_android_overlay.py"),"shadow-run"]
    z=sp.run(args,stdout=sp.PIPE,stderr=sp.PIPE,timeout=120,env=ENV)
    for line in z.stdout.decode("ascii","replace").splitlines():
        if re.fullmatch(r"(?:EXISTING_ANDROID_ANON_GATE|EMPLOYEE_SALES_ANON_GATE ANDROID_SHADOW) /[A-Za-z0-9_/-]+ [1-5][0-9]{2}",line) or re.fullmatch(r"HOLD_EXISTING_ANDROID_OVERLAY [A-Z]+ [A-Za-z_]+ [A-Za-z0-9_.:<>-]+",line):print(line,flush=True)
    need(z.returncode==0 and b"EXISTING_ANDROID_ISOLATED_SHADOW_OK_PUBLIC_UNCHANGED" in z.stdout)
    print("EXISTING_ANDROID_EXACT_SYSTEMD_SHADOW_OK",flush=True)

def validate_caddy(op,st,path):
    op.caddy_binary(st["plan"]["caddy_binary_sha256"])
    z=sp.run([str(op.CADDY_BIN),"validate","--config",str(path),"--adapter","caddyfile"],stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=20,env=ENV)
    need(z.returncode==0)
def profile(q,u,base):
    prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    c=op.inspect_container();cid=verify_container(c,args_android(u,v,op,r["plan"]),im["local_config_id"])
    ready=json.loads(v.raw(v.RUN/"ready.json"));receipt_doc=json.loads(v.raw(RUN/"android.json",0o440,UID))
    pid,proxy,gid=peer(op,st);s=op.HTTP.lstat()
    need(ready["container_id"]==cid and ready["plan_pin"]==r["plan_pin"] and (s.st_dev,s.st_ino)==(ready["socket_device"],ready["socket_inode"])
         and os.getxattr(op.HTTP,op.ACL_XATTR)==op.acl(proxy,6,6)
         and receipt_doc["base_ui_receipt_sha256"]==sha(v.raw(u.RUN/"ui.json",0o440,UID)) and receipt_doc["approval_sha256"]==q["approval_pin"]
         and receipt_doc["shadow_only"] is False)
    need(sha(op.config()[0])==SOURCES["Caddyfile.employee-android-pilot"])
    v.probes(op);native_probes(op.probe)
    code,body=op.probe("/portal-module-launch.js");need(code==200 and sha(body)==u.JS_SHA)
    return cid
def run():
    q,files,old,u,base=get_state();prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    need(sha(op.config()[0])==SOURCES["Caddyfile.employee-android-pilot"] and json.loads(raw(STATE/"shadow-result.json"))==dict(plan_pin=q["plan_pin"],public_unchanged=True,provider_calls=False,db_writes=False))
    pid,proxy,gid=peer(op,st)
    v.cleanup(b,op,pub);u.remove_ui(v);remove_receipt(v)
    auth=v.prepare_receipts(r,st,peerinfo,pub,proxy);u.create_ui(v,prev,False);receipt(v,u,q,False)
    socket_dir(op.HTTP,op,proxy)
    args=args_android(u,v,op,r["plan"]);child=sp.Popen(args,env=ENV)
    try:
        s=wait_ready(op,proxy,child,op.HTTP,op.NAME)
        c=op.inspect_container();cid=verify_container(c,args,im["local_config_id"])
        need(peer(op,st)==(pid,proxy,gid))
        v.probes(op);native_probes(op.probe)
        v.write(v.RUN/"ready.json",v.canon({"plan_pin":r["plan_pin"],"container_id":cid,"socket_device":s.st_dev,"socket_inode":s.st_ino}))
        profile(q,u,base)
        print("EXISTING_ANDROID_CENTRAL_PORTAL_READY",flush=True);return child.wait()
    except BaseException:
        try:
            c=op.inspect_container()
            if c is not None:need(c["Config"]["Cmd"]==args[args.index("--entrypoint")+3:]);op.stop_exact(im["local_config_id"])
        except Exception:pass
        raise
    finally:
        if op.inspect_container() is None:
            v.cleanup(b,op,auth);u.remove_ui(v);remove_receipt(v)
def stop():
    q,files,old,u,base=get_state(readiness=False);prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    c=op.inspect_container()
    if c is not None:
        a=args_android(u,v,op,r["plan"]);need(c["Config"]["Cmd"]==a[a.index("--entrypoint")+3:] and c["Image"]==im["local_config_id"])
        op.stop_exact(im["local_config_id"])
def switch_caddy(op,st,before,after):
    cur,meta=op.config();need(cur==before)
    op.replace_config(before,after,meta)
    op.caddy_binary(st["plan"]["caddy_binary_sha256"])
    op.command(["systemctl","restart",op.SERVICE],timeout=45)
    peer(op,st)
def restore():
    q,files,old,u,base=get_state(require_drop=False,readiness=False);prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    cur=raw(DROP,0o644);need(cur in (DROP_BODY,u.DROP))
    caddy=op.config()[0];new=files["Caddyfile.employee-android-pilot"];need(caddy in (old,new))
    active=b.command(["systemctl","is-active",b.SERVICE],ok=False).returncode==0
    if cur==u.DROP and caddy==old and active:
        complete=base_state(u,True);u.profile(complete[0],complete[2],complete[3],complete[6],complete[9])
        print("EXISTING_ANDROID_ROLLBACK_OLD_UI_READY_SESSIONS_PRESERVED",flush=True);return
    if cur==DROP_BODY:
        # Stop exact new service before changing Caddy; its ExecStop checks
        # reviewed old/new config and does not touch business/session state.
        b.command(["systemctl","stop",b.SERVICE],timeout=45,ok=False)
        c=op.inspect_container()
        if c is not None:
            a=args_android(u,v,op,r["plan"]);need(c["Config"]["Cmd"]==a[a.index("--entrypoint")+3:] and c["Image"]==im["local_config_id"])
            op.stop_exact(im["local_config_id"])
    else:
        # Old service was already stopped by our activation. Never stop an
        # unexpected running original with modified Caddy.
        need(not active and op.inspect_container() is None)
    v.cleanup(b,op,pub);u.remove_ui(v);remove_receipt(v)
    if caddy==new:switch_caddy(op,st,new,old)
    elif b.command(["systemctl","is-active",op.SERVICE],ok=False).returncode!=0:
        op.caddy_binary(st["plan"]["caddy_binary_sha256"]);b.command(["systemctl","restart",op.SERVICE],timeout=45);peer(op,st)
    if cur==DROP_BODY:u.replace_drop(DROP_BODY,u.DROP)
    b.command(["systemctl","daemon-reload"]);b.command(["systemctl","reset-failed",b.SERVICE]);b.command(["systemctl","start",b.SERVICE],timeout=45)
    for _ in range(90):
        if (v.RUN/"ready.json").is_file():break
        time.sleep(.5)
    complete=base_state(u,True);u.profile(complete[0],complete[2],complete[3],complete[6],complete[9])
    need(op.probe("/api/wokker/native/v1/workspace")[0]==404)
    print("EXISTING_ANDROID_ROLLBACK_OLD_UI_READY_SESSIONS_PRESERVED",flush=True)
def review(opt):
    plan,files,old,u,base=collect(opt.source_dir)
    validate_caddy(base[6],base[5],Path(opt.source_dir)/"Caddyfile.employee-android-pilot")
    out=directory(opt.output_dir);need(not list(out.iterdir()));pp=sha(canon(plan));write(out/"review.json",canon({"plan":plan,"plan_pin":pp}));sync(out)
    print("EXISTING_ANDROID_OVERLAY_REVIEW_OK_NO_CHANGES",pp,flush=True)
def activate(opt):
    plan,files,old,u,base=collect(opt.source_dir);pp=sha(canon(plan));reviewed=raw(opt.review_receipt)
    need(json.loads(reviewed)=={"plan":plan,"plan_pin":pp} and opt.approved_plan==pp
         and type(opt.approval_ref)is str and re.fullmatch(r"[A-Za-z0-9_:-]{10,120}",opt.approval_ref))
    ap=sha(canon({"plan":pp,"review":sha(reviewed),"ref":opt.approval_ref}))
    q=dict(format="WOKKER_EXISTING_ANDROID_OVERLAY_STATE_V1",plan=plan,plan_pin=pp,approval_pin=ap)
    STATE.mkdir(mode=0o700);write(STATE/"employee_android_overlay.py",Path(__file__).read_bytes())
    for name,value in files.items():write(STATE/name,value,0o444)
    write(STATE/"old-Caddyfile",old);write(STATE/"old-drop",u.DROP);write(STATE/"state.json",canon(q));sync(STATE)
    touched=False
    try:
        validate_caddy(base[6],base[5],STATE/"Caddyfile.employee-android-pilot")
        shadow_check()
        write(STATE/"shadow-result.json",canon(dict(plan_pin=pp,public_unchanged=True,provider_calls=False,db_writes=False)));sync(STATE)
        prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
        need(u.profile(prev,v,r,op,im)==plan["base_container_id"] and sha(v.raw(u.RUN/"ui.json",0o440,UID))==plan["base_ui_receipt_sha256"]
              and raw(DROP,0o644)==u.DROP and op.config()[0]==old)
        if opt.shadow_only:
            print("EXISTING_ANDROID_SHADOW_ONLY_OLD_PUBLIC_UNCHANGED",flush=True);return 0
        # DynamicUser proxy UID may CHANGE at Caddy restart. Stop old portal
        # while it still sees the exact old config/UID; restart Caddy then
        # new portal derives fresh UID for SO_PEERCRED and socket ACL.
        touched=True
        b.command(["systemctl","stop",b.SERVICE],timeout=45);op.stop_exact(im["local_config_id"]);v.cleanup(b,op,pub);u.remove_ui(v)
        switch_caddy(op,st,old,files["Caddyfile.employee-android-pilot"])
        u.replace_drop(u.DROP,DROP_BODY);b.command(["systemd-analyze","verify",str(b.UNIT)])
        b.command(["systemctl","daemon-reload"]);b.command(["systemctl","reset-failed",b.SERVICE]);b.command(["systemctl","start",b.SERVICE],timeout=45)
        for _ in range(90):
            if (v.RUN/"ready.json").is_file():break
            time.sleep(.5)
        profile(q,u,base_state(u))
        write(STATE/"applied.json",canon(dict(plan_pin=pp,session_continuity=True,apk_changed=False,provider_calls=False,db_role_writes=False,caddy_changed=True)));sync(STATE)
    except BaseException as e:
        diagnostic("ACTIVATE",e)
        if touched:
            try:restore()
            except BaseException as e:diagnostic("ROLLBACK",e);print("HOLD_EXISTING_ANDROID_ROLLBACK_UNCERTAIN",flush=True)
        else:print("HOLD_EXISTING_ANDROID_SHADOW_ORIGINAL_UNCHANGED",flush=True)
        return 78
    print("EXISTING_ANDROID_HTTPS_READY_ORIGINAL_APK_SESSIONS_PRESERVED",flush=True);return 0
def rollback(opt):
    q,*_=get_state(require_drop=False,readiness=False)
    need(opt.approved_rollback and opt.approved_plan==q["plan_pin"]);restore()
def diagnostic(stage,e):
    print("HOLD_EXISTING_ANDROID_OVERLAY",stage,type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True)
def main():
    global STATE
    if len(os.sys.argv)==1:print("EXISTING_ANDROID_OPERATOR_OFF_NO_CHANGES");return 0
    need(os.geteuid()==0);os.umask(0o077)
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","activate","shadow-run","run","stop","rollback"))
    for name in ("source-dir","output-dir","review-receipt","approved-plan","approval-ref"):a.add_argument("--"+name)
    a.add_argument("--approved-rollback",action="store_true");a.add_argument("--shadow-only",action="store_true");opt=a.parse_args()
    if opt.shadow_only:
        need(opt.mode in ("review","activate") and STATE==NORMAL_STATE);STATE=SHADOW_STATE
    if opt.mode=="shadow-run":return shadow_run()
    if opt.mode in ("run","stop","rollback"):need(STATE==NORMAL_STATE)
    if opt.mode in ("run","stop"):return {"run":run,"stop":stop}[opt.mode]() or 0
    # Only serialize operator review/activation/rollback, not service children.
    fd=os.open("/run/wokker-existing-android-overlay.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd);need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600)
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return {"review":lambda:review(opt),"activate":lambda:activate(opt),"rollback":lambda:rollback(opt)}[opt.mode]() or 0
    finally:os.close(fd)
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as e:diagnostic("OPERATOR",e);raise SystemExit(78) from None
