#!/usr/bin/env python3
"""Approved full original Sales web sidecar and private reader supervisor.

Controlled short Caddy 2.6.2 route switch after sidecar direct proof.
Primary/sidecar dependency restart is explicit; session secret, DB history
and private worker remain unchanged. Exact emergency rollback.
"""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess,sys,time,traceback
from pathlib import Path
STATE=Path("/mnt/wokker-db-secure/employee-full-sales-web-v2")
HTTP=Path("/run/wokker-sales-full-web/portal.sock")
NAME="wokker-sales-full-web"
UID=19002
SIDE_UNIT=Path("/etc/systemd/system/wokker-sales-full-web.service")
WORK_UNIT=Path("/etc/systemd/system/wokker-sales-full-reader-supervisor.service")
PRIMARY="wokker-employee-entry.service"
SOURCE_HEAD="68a0965e9bd0a08a9ab7171de8673cc47096d596"
PINS={"public_employee_full_sales_sidecar_runtime.py":"8e4459ee7bbddc66c580ee04e889ddc8d020afc9","sales_full_sidecar_paths.py":"9f13e238218b869047002ef033a7c436684a670c","Caddyfile.employee-full-sales-sidecar":"5b7413de5399a15876b4397d395f9e521ef1cab6","full_sales_entry_restart_guard.py":"43e3ce8fe5d4c10cdaf7529f1af735df8b29b969","full_sales_web_shadow_off.py":"78d1fdf2175789c807bc3afbb2d982c077ab39af","public_employee_guest_composed_runtime.py":"32ae04735f02a0b889a0f992692a479f1b275633"}
OP=STATE/"full_sales_web_sidecar_operator.py"
WORK_BODY=f"""[Unit]
Description=WOKKER full Sales private reader supervisor
Requires=docker.service
After=docker.service {PRIMARY}
[Service]
Type=simple
User=root
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/run
ExecStart=/usr/bin/python3 -I -B {OP} worker-run
Restart=on-failure
RestartSec=10s
[Install]
WantedBy=multi-user.target
""".encode()
SIDE_BODY=f"""[Unit]
Description=WOKKER full Sales native web sidecar
Requires=docker.service {PRIMARY} {WORK_UNIT.name}
After=docker.service {PRIMARY} {WORK_UNIT.name}
PartOf={PRIMARY} {WORK_UNIT.name}
[Service]
Type=simple
User=root
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/run
ExecStart=/usr/bin/python3 -I -B {OP} run
ExecStop=/usr/bin/python3 -I -B {OP} stop
Restart=on-failure
RestartSec=10s
[Install]
WantedBy=multi-user.target
""".encode()
def need(v):
    if not v:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def gitblob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def raw(p,maxsize=1000000):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=maxsize);return p.read_bytes()
def folder(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022);return p
def write(p,b,mode=0o600):
    f=os.open(p,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,mode)
    with os.fdopen(f,"wb") as w:os.fchmod(w.fileno(),mode);w.write(b);w.flush();os.fsync(w.fileno())
def module(p,name):
    spec=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def sources(folder0):
    source=folder(folder0);need({p.name for p in source.iterdir()}==set(PINS))
    v={k:raw(source/k) for k in PINS};need(all(gitblob(v[k])==p for k,p in PINS.items()));return source,v
def exact_paths(old,new):
    # Route-only Caddy equality outside named Sales additions and proxy block.
    from sales_full_sidecar_paths import READS,POSTS
    before=old.decode();after=new.decode()
    need(before.count(" /sales /sales/mobile ")==1 and before.count("wokkeruser.ru {")==1)
    start=after.index("(wokker_full_sales_proxy) {");end=after.index("wokkeruser.ru {")
    proxy=after[start:end];orig=before[before.index("(wokker_native_proxy) {"):before.index("wokkeruser.ru {")]
    need(proxy==orig.replace("(wokker_native_proxy)","(wokker_full_sales_proxy)").replace("unix//run/wokker-employee-public/portal.sock","unix//run/wokker-sales-full-web/portal.sock"))
    x=after[:start]+after[end:];start=x.index("        @fullSalesRead {");end=x.index("        @nativeRead {")
    block=x[start:end];m=re.fullmatch(r"        @fullSalesRead \{\n            method GET\n            path ([^\n]+)\n        \}\n        handle @fullSalesRead \{\n            import wokker_full_sales_proxy\n        \}\n        @fullSalesPost \{\n            method POST\n            path ([^\n]+)\n        \}\n        handle @fullSalesPost \{\n            request_body \{\n                max_size 16KB\n            \}\n            import wokker_full_sales_proxy\n        \}\n",block)
    need(m is not None and set(m.group(1).split())==READS and set(m.group(2).split())==POSTS and len(m.group(1).split())==len(READS) and len(m.group(2).split())==len(POSTS))
    need(x[:start]+x[end:]==before.replace(" /sales /sales/mobile "," "))
def collect(opt):
    source,files=sources(opt.source_dir);sys.path.insert(0,str(source))
    sh=module(source/"full_sales_web_shadow_off.py","reviewed_full_web_shadow")
    shadow_source,helpers,shadow_files=sh.verify_sources(opt.shadow_source_dir,opt.helper_dir)
    sr=json.loads(raw(opt.shadow_review));done=json.loads(raw(opt.shadow_result))
    need(sr["plan_pin"]==sha(canon(sr["plan"])) and done=={"format":"WOKKER_FULL_SALES_WEB_SHADOW_RESULT_V1","plan_pin":sr["plan_pin"],"base_container_id":sr["plan"]["base_container_id"],"worker_container_id":sr["plan"]["worker_container_id"],"worker_applied_sha256":sr["plan"]["worker_applied_sha256"],"public_changes":False,"provider_calls":False,"business_writes":False,"anonymous_shadow_ready":True})
    now,guest,gq,android,aq,ui,base=sh.current(shadow_source,helpers)
    need(now==sr["plan"] and not any(os.path.lexists(p) for p in (STATE,SIDE_UNIT,WORK_UNIT,HTTP.parent)))
    prev,_,v,r,b,st,op,p,peer,im,pub,h=base;g=sh.emergency()
    guard=module(source/"full_sales_entry_restart_guard.py","reviewed_new_entry_guard")
    old_caddy=op.config()[0];new=files["Caddyfile.employee-full-sales-sidecar"]
    # Imported route list must be exact separately pinned source.
    exact_paths(old_caddy,new);android.validate_caddy(op,st,source/"Caddyfile.employee-full-sales-sidecar")
    need(android.raw(g.DROP,0o644)==g.DROP_BODY)
    op.caddy_binary(st["plan"]["caddy_binary_sha256"])
    version=subprocess.run([str(op.CADDY_BIN),"version"],capture_output=True,timeout=10,env=guest.ENV);need(version.returncode==0 and version.stdout.decode().split()[0].lstrip("v")=="2.6.2")
    plan=dict(format="WOKKER_FULL_SALES_WEB_SIDECAR_REVIEW_V2",source_head=SOURCE_HEAD,source_blobs=PINS,shadow_source_blobs=sh.SOURCES,helper_blobs=sh.HELPERS,
      shadow_review_sha256=sha(raw(opt.shadow_review)),shadow_result_sha256=sha(raw(opt.shadow_result)),shadow_plan_pin=sr["plan_pin"],
      base_container_id=now["base_container_id"],emergency_state_sha256=now["emergency_state_sha256"],emergency_applied_sha256=now["emergency_applied_sha256"],worker_applied_sha256=now["worker_applied_sha256"],worker_container_id=now["worker_container_id"],combined_sales_plan_pin=now["combined_sales_plan_pin"],
      old_drop_sha256=sha(g.DROP_BODY),new_drop_sha256=sha(guard.DROP_BODY),old_caddy_sha256=sha(old_caddy),new_caddy_sha256=sha(new),
      entry_guard_sha256=sha(files["full_sales_entry_restart_guard.py"]),operator_sha256=sha(raw(Path(__file__))),worker_unit_sha256=sha(WORK_BODY),sidecar_unit_sha256=sha(SIDE_BODY),
      provider_calls=False,business_writes=False,session_revoke=False,primary_restart=True,future_primary_composed_restart=True,apk_changed=False,caddy_restart=True,cutover_mode="CONTROLLED_CADDY_RESTART_PARTOF_PRIMARY_2_6_2")
    return plan,files,shadow_files,{k:raw(helpers/k) for k in sh.HELPERS},old_caddy,g,guard,base
def review(opt):
    plan,*_=collect(opt);out=folder(opt.output_dir);need(not list(out.iterdir()));pin=sha(canon(plan));write(out/"review.json",canon({"plan":plan,"plan_pin":pin}));print("FULL_SALES_SIDECAR_DURABLE_REVIEW_OK_NO_CHANGES",pin,flush=True)
def load_state():
    q=json.loads(raw(STATE/"state.json"));p=q["plan"]
    need(q["format"]=="WOKKER_FULL_SALES_WEB_SIDECAR_STATE_V2" and q["plan_pin"]==sha(canon(p)) and re.fullmatch(r"[a-f0-9]{64}",q["approval_pin"]) and
      p["operator_sha256"]==sha(raw(Path(__file__))) and p["source_blobs"]==PINS and p["worker_unit_sha256"]==sha(WORK_BODY)==sha(raw(WORK_UNIT)) and p["sidecar_unit_sha256"]==sha(SIDE_BODY)==sha(raw(SIDE_UNIT))
      and all(gitblob(raw(STATE/name))==x for name,x in PINS.items()) and p["provider_calls"] is p["business_writes"] is p["session_revoke"] is p["apk_changed"] is False and p["primary_restart"] is p["caddy_restart"] is True and p["cutover_mode"]=="CONTROLLED_CADDY_RESTART_PARTOF_PRIMARY_2_6_2")
    guard=module(STATE/"full_sales_entry_restart_guard.py","current_full_entry_guard")
    sh=module(STATE/"full_sales_web_shadow_off.py","current_full_web_shadow")
    source,helper,_=sh.verify_sources(STATE/"shadow-source",STATE/"helper")
    return q,guard,sh,source,helper
def worker_status(guard,sh,helper,base,require_running=True):
    m=sh.module(helper);actual=raw(m.STATE/"applied.json");a=json.loads(actual);p=m.plan_read(a["plan_pin"]);q=json.loads(raw(STATE/"state.json"))
    need(sha(actual)==q["plan"]["worker_applied_sha256"] and a["combined_sales_plan_pin"]==q["plan"]["combined_sales_plan_pin"] and p["image_id"]==base[9]["local_config_id"])
    c=m.inspect()
    if c is None:need(not require_running);return m,p,None
    cid=m.exact_container(c,p);need(c["State"]["Running"])
    d=m.SOCKET_DIR.lstat();s=m.SOCKET.lstat();need(d.st_uid==10008 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o2750 and stat.S_ISDIR(d.st_mode)
      and stat.S_ISSOCK(s.st_mode) and s.st_uid==10008 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o660)
    return m,p,cid
def primary(guard):
    for _ in range(90):
        try:
            x=guard.native_state();guest,gq,android,aq,ui,base,phases=x
            # Role already approved. No opening/revoking during supervision.
            need(phases[1]=="PRIVATE_LOGIN");guard.base_profile(guest,gq,android,aq,ui,base);return x
        except Exception:time.sleep(.5)
    raise RuntimeError("HOLD_PRIMARY_READY")
def worker_run():
    q,g,sh,source,helper=load_state();guest,gq,android,aq,ui,base,phase=primary(g)
    m,p,cid=worker_status(g,sh,helper,base,False)
    if cid is None:
        need(not m.SOCKET.exists()) # unexpected stale socket: HOLD, not delete.
        if not m.SOCKET_DIR.exists():m.SOCKET_DIR.mkdir(mode=0o700);os.chown(m.SOCKET_DIR,10008,UID);os.chmod(m.SOCKET_DIR,0o2750)
        d=m.SOCKET_DIR.lstat();need(d.st_uid==10008 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o2750 and not list(m.SOCKET_DIR.iterdir()))
        args=p["worker_args"];m.docker(args[1:2]+["-d"]+args[2:],25)
        for _ in range(80):
            if m.SOCKET.exists():break
            time.sleep(.25)
        m,p,cid=worker_status(g,sh,helper,base)
    m.smoke(p["image_id"]);print("FULL_SALES_PRIVATE_READER_SUPERVISED_NO_PROVIDER",flush=True)
    # A supervisor stop does not stop the separately approved worker; Docker
    # itself stops containers at shutdown. Reboot recreates from exact plan.
    z=subprocess.run(["docker","wait",m.NAME],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=m.ENV)
    return 78 # unexpected worker exit (even zero) requires exact supervisor restart
def side_args(sh,guest,android,ui,v,op,r,source):
    a=sh.args_shadow(guest,android,ui,v,op,r,source);need(a[-1]=="--shadow-http")
    a[-1]="--sidecar-http";a[a.index("--name")+1]=NAME
    old=str(sh.SHADOW_HTTP.parent)+":"+str(sh.SHADOW_HTTP.parent)+":rw";need(a.count(old)==1);a[a.index(old)]=str(HTTP.parent)+":"+str(HTTP.parent)+":rw"
    oldmount=str(source/"public_employee_full_sales_runtime.py")+":/run/public_employee_full_sales_runtime.py:ro";need(a.count(oldmount)==1)
    a[a.index(oldmount)]=str(STATE/"public_employee_full_sales_sidecar_runtime.py")+":/run/public_employee_full_sales_runtime.py:ro"
    i=a.index("--entrypoint");a[i:i]=["-v",str(STATE/"sales_full_sidecar_paths.py")+":/run/sales_full_sidecar_paths.py:ro"]
    return a
def direct(guest,android,ui,base,sh,source):
    prev,_,v,r,b,st,op,p,peer,im,pub,h=base;pid,proxy,gid=android.peer(op,st);args=side_args(sh,guest,android,ui,v,op,r,source)
    c=json.loads(op.docker(["container","inspect",NAME]))[0];cid=android.verify_container(c,args,im["local_config_id"])
    s=HTTP.lstat();need(s.st_uid==s.st_gid==UID and stat.S_ISSOCK(s.st_mode) and stat.S_IMODE(s.st_mode)==0o660 and os.getxattr(HTTP,op.ACL_XATTR)==op.acl(proxy,6,6))
    probe=lambda path,**kw:android.direct_probe(proxy,gid,HTTP,path,**kw)
    for path in ("/sales","/sales/mobile","/sales/revenue-preview","/sales.css","/api/portal/sales/restaurants"):need(probe(path)[0]==401)
    for path in ("/","/mobile","/api/wokker/native/v1/workspace","/api/portal/session"):need(probe(path)[0]==404)
    return cid
def run():
    q,g,sh,source,helper=load_state();guest,gq,android,aq,ui,base,phase=primary(g);prev,_,v,r,b,st,op,p,peer,im,pub,h=base
    for _ in range(80):
        try:worker_status(g,sh,helper,base);break
        except Exception:time.sleep(.5)
    else:raise RuntimeError("HOLD_WORKER_READY")
    pid,proxy,gid=android.peer(op,st);need(op.docker(["container","inspect",NAME],missing=True) is None and not os.path.lexists(HTTP.parent))
    android.socket_dir(HTTP,op,proxy);args=side_args(sh,guest,android,ui,v,op,r,source);child=subprocess.Popen(args,env=guest.ENV)
    try:
        for _ in range(120):
            need(child.poll() is None)
            if HTTP.exists():
                try:direct(guest,android,ui,base,sh,source);break
                except Exception:pass
            time.sleep(.25)
        else:raise RuntimeError("HOLD_SIDECAR_READY")
        print("FULL_SALES_WEB_SIDECAR_READY_PRIVATE_SOCKET",flush=True);return child.wait()
    finally:
        if op.docker(["container","inspect",NAME],missing=True) is None:cleanup_http()
def cleanup_http():
    if HTTP.exists():
        s=HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==UID);HTTP.unlink()
    if HTTP.parent.exists():
        s=HTTP.parent.lstat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==UID and HTTP.parent.resolve()==HTTP.parent and not list(HTTP.parent.iterdir()));HTTP.parent.rmdir()
def stop():
    q,g,sh,source,helper=load_state();guest,gq,android,aq,ui,base,phase=g.native_state(require_fresh=False);prev,_,v,r,b,st,op,p,peer,im,pub,h=base
    x=op.docker(["container","inspect",NAME],missing=True)
    if x is not None:
        c=json.loads(x)[0];a=side_args(sh,guest,android,ui,v,op,r,source)
        need(c["Name"]=="/"+NAME and c["Image"]==im["local_config_id"] and c["Config"]["Cmd"]==a[a.index("--entrypoint")+3:] and c["HostConfig"]["NetworkMode"]=="none")
        op.docker(["stop","--time","8",NAME],timeout=20)
    need(op.docker(["container","inspect",NAME],missing=True) is None);cleanup_http()
def rollback(base,guard,g,old_caddy,new_caddy):
    # Roll back Caddy bytes while exact v2 guard is still installed. Stop the
    # failed sidecar and exact primary, then restore emergency drop BEFORE
    # restarting Caddy, so its PartOf dependency can only start safe wrapper.
    prev,_,v,r,b,st,op,p,peer,im,pub,h=base
    guest,gq,android,aq,ui,base,_=guard.native_state(require_fresh=False)
    current=op.config()[0];need(current in (old_caddy,new_caddy))
    changed=current==new_caddy
    if changed:
        cur,meta=op.config();need(cur==new_caddy);op.replace_config(new_caddy,old_caddy,meta)
    b.command(["systemctl","stop",SIDE_UNIT.name,WORK_UNIT.name],timeout=60,ok=False)
    b.command(["systemctl","disable",SIDE_UNIT.name,WORK_UNIT.name],timeout=30,ok=False)
    need(op.docker(["container","inspect",NAME],missing=True) is None)
    c=op.inspect_container();preserve=False
    if not changed and b.command(["systemctl","is-active",op.SERVICE],ok=False).returncode==0 and c is not None:
        preserve=(guard.exact_primary_args(c,guest,android,ui,v,op,r)==g.primary_args(guest,android,ui,v,op,r,True))
    if not preserve:
        b.command(["systemctl","stop",b.SERVICE],timeout=45,ok=False)
        need(op.inspect_container() is None)
    if android.raw(g.DROP,0o644)==guard.DROP_BODY:ui.replace_drop(guard.DROP_BODY,g.DROP_BODY)
    else:need(android.raw(g.DROP,0o644)==g.DROP_BODY)
    for f,body in ((SIDE_UNIT,SIDE_BODY),(WORK_UNIT,WORK_BODY)):
        if f.exists():need(raw(f)==body);f.unlink()
    b.command(["systemctl","daemon-reload"])
    if changed or b.command(["systemctl","is-active",op.SERVICE],ok=False).returncode!=0:
        op.caddy_binary(st["plan"]["caddy_binary_sha256"]);op.command(["systemctl","restart",op.SERVICE],timeout=45)
    if not preserve:
        b.command(["systemctl","reset-failed",b.SERVICE]);b.command(["systemctl","start",b.SERVICE],timeout=45)
    for _ in range(90):
        try:
            gg,gq,aa,aq,uu,bb,phase=g.native_state();g.base_profile(gg,gq,aa,aq,uu,bb);break
        except Exception:time.sleep(.5)
    else:raise RuntimeError("HOLD_EMERGENCY_PRIMARY_ROLLBACK_READY")
    sh=module(STATE/"full_sales_web_shadow_off.py","rollback_full_shadow");_,_,worker_id=worker_status(g,sh,STATE/"helper",bb)
    need(worker_id==json.loads(raw(STATE/"state.json"))["plan"]["worker_container_id"])
    print("FULL_SALES_SIDECAR_ROLLBACK_EMERGENCY_PRIMARY_READY_PRIVATE_WORKER_PRESERVED",flush=True)
def activate(opt):
    plan,files,shadow_files,helpers,old_caddy,g,guard,base=collect(opt)
    pin=sha(canon(plan));reviewed=raw(opt.review_receipt);need(json.loads(reviewed)=={"plan":plan,"plan_pin":pin} and opt.approved_plan==pin and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",opt.approval_ref))
    q=dict(format="WOKKER_FULL_SALES_WEB_SIDECAR_STATE_V2",plan=plan,plan_pin=pin,approval_pin=sha(canon({"plan":pin,"review":sha(reviewed),"ref":opt.approval_ref})))
    STATE.mkdir(mode=0o700);(STATE/"shadow-source").mkdir(mode=0o700);(STATE/"helper").mkdir(mode=0o700)
    write(OP,raw(Path(__file__)))
    for k,data in files.items():write(STATE/k,data,0o444 if k.endswith((".py","sidecar")) else 0o600)
    for k,data in shadow_files.items():write(STATE/"shadow-source"/k,data,0o444)
    for k,data in helpers.items():write(STATE/"helper"/k,data)
    write(STATE/"old-drop",g.DROP_BODY);write(STATE/"old-Caddyfile",old_caddy);write(STATE/"state.json",canon(q))
    prev,_,v,r,b,st,op,p,peer,im,pub,h=base;guest,gq,android,aq,ui,base,phase=g.native_state()
    need(g.base_profile(guest,gq,android,aq,ui,base)==plan["base_container_id"])
    touched=False;new=files["Caddyfile.employee-full-sales-sidecar"]
    try:
        write(WORK_UNIT,WORK_BODY,0o644);write(SIDE_UNIT,SIDE_BODY,0o644);ui.replace_drop(g.DROP_BODY,guard.DROP_BODY);touched=True
        b.command(["systemd-analyze","verify",str(b.UNIT),str(WORK_UNIT),str(SIDE_UNIT)])
        b.command(["systemctl","daemon-reload"]);b.command(["systemctl","start",WORK_UNIT.name,SIDE_UNIT.name],timeout=45)
        guard=module(STATE/"full_sales_entry_restart_guard.py","staged_entry_guard");sh=module(STATE/"full_sales_web_shadow_off.py","staged_full_shadow")
        for _ in range(90):
            try:cid=direct(guest,android,ui,base,sh,STATE/"shadow-source");break
            except Exception:time.sleep(.5)
        else:raise RuntimeError("HOLD_SIDECAR_DIRECT_BEFORE_CADDY")
        need(guard.base_profile(guest,gq,android,aq,ui,base)==plan["base_container_id"])
        # Caddy 2.6.2/admin off cannot reload without restart; PartOf causes
        # primary/sidecar restart. Exact composed guard is installed first.
        android.switch_caddy(op,st,old_caddy,new)
        b.command(["systemctl","start",WORK_UNIT.name,SIDE_UNIT.name],timeout=45)
        for _ in range(120):
            try:
                guest,gq,android,aq,ui,base,phases=guard.native_state()
                primary_id=guard.base_profile(guest,gq,android,aq,ui,base)
                cid=direct(guest,android,ui,base,sh,STATE/"shadow-source")
                _,_,worker_id=worker_status(guard,sh,STATE/"helper",base);need(worker_id==plan["worker_container_id"])
                break
            except Exception:time.sleep(.5)
        else:raise RuntimeError("HOLD_EXACT_COMPOSED_PRIMARY_SIDECAR_AFTER_CADDY")
        for path in ("/sales","/sales/mobile","/sales/revenue-preview","/sales.css","/api/portal/sales/restaurants"):need(op.probe(path)[0]==401)
        need(op.probe("/")[0]==200 and op.probe("/api/wokker/native/v1/workspace")[0]==401)
        b.command(["systemctl","enable",WORK_UNIT.name,SIDE_UNIT.name])
        write(STATE/"applied.json",canon({"format":"WOKKER_FULL_SALES_WEB_SIDECAR_APPLIED_V2","plan_pin":pin,"prior_primary_container_id":plan["base_container_id"],"primary_container_id":primary_id,"sidecar_container_id":cid,"primary_restart":primary_id!=plan["base_container_id"],"session_revoke":False,"provider_calls":False,"business_writes":False,"caddy_changed":True}),0o400)
    except BaseException as e:
        print("FULL_SALES_SIDECAR_ACTIVATION_FAILED",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True)
        if touched:
            try:rollback(base,guard,g,old_caddy,new)
            except BaseException as q:print("HOLD_FULL_SALES_SIDECAR_ROLLBACK",type(q).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(q.__traceback__)),flush=True)
        else:
            # Unit creation may have failed before changing the drop. Remove
            # only our exact files; no service/primary change in this case.
            for f,body in ((SIDE_UNIT,SIDE_BODY),(WORK_UNIT,WORK_BODY)):
                if f.exists():need(raw(f)==body);f.unlink()
            b.command(["systemctl","daemon-reload"])
        raise
    print("FULL_SALES_WEB_SIDECAR_DURABLE_HTTPS_READY_COMPOSED_PRIMARY_SESSIONS_PRESERVED",pin,flush=True)
def main():
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","activate","worker-run","run","stop"))
    for name in ("source-dir","shadow-source-dir","helper-dir","shadow-review","shadow-result","output-dir","review-receipt","approved-plan","approval-ref"):a.add_argument("--"+name)
    o=a.parse_args();need(os.geteuid()==0)
    if o.mode in ("review","activate"):return globals()[o.mode](o)
    return globals()[o.mode.replace("-","_")]()
if __name__=="__main__":
    try:raise SystemExit(main() or 0)
    except SystemExit:raise
    except Exception as e:
        print("HOLD_FULL_SALES_WEB_SIDECAR_OPERATOR",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
