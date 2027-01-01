#!/usr/bin/env python3
"""Root-only durable employee entry transition. No Sales, role writes or password resets."""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess,time
from pathlib import Path
from datetime import datetime,timezone
PILOT_SHA="1e683a05db723fc64fd95a9f158e28cffd4dcbab45422e595ed924ee0df10c46"
PEER_SHA="06b23044a12426b310f3832ecf9657010c5f3f95be29a25ad8079a035c6efcf8"
RUNTIME_SHA="d2149358d6df7855d647615397bf0bbcb62179206738750e102e34b080f818f0"
OVERLAYS={"private_employee_launcher.py" : "54afea3a0754ebe3fa1f04baee28820f4b6648fa51de8ba79bc1e393b70e96e8","portal_pilot.py" : "e1b661a5e6bb59252441abeec6a9833ff882ae57581c91f2c427a50ba857a328","portal-pilot.js" : "45e44df018fba1022719caccdfa423667d47f5910afdac0f69c4c5912e8dfb48","portal-mobile.js" : "aa57b8d742f710203307c4e42022abc1107987f44ae3829ec834bdbd6a525f63"}
GUARD_SHA="881cb072a772cf3fac4bea1fe6ccbbf232c9a492d19f8a0c276edd1c12d6d9c5"
STATE=Path("/mnt/wokker-db-secure/employee-entry-durable-v1")
RUN=Path("/run/wokker-employee-durable-receipt")
UNIT=Path("/etc/systemd/system/wokker-employee-entry.service")
SERVICE=UNIT.name
UID=19002
SCOPE="DURABLE_EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES_NO_MODULE_WRITES"
UNIT_BODY="""[Unit]
Description=WOKKER durable existing employee entry only
Requires=docker.service wokker-maintenance-public.service
After=docker.service wokker-maintenance-public.service
PartOf=wokker-maintenance-public.service
RequiresMountsFor=/mnt/wokker-db-secure
StartLimitIntervalSec=120
StartLimitBurst=3

[Service]
Type=simple
User=root
UMask=0077
ExecStart=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-entry-durable-v1/employee_durable_operator.py run
ExecStop=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-entry-durable-v1/employee_durable_operator.py stop
Restart=on-failure
RestartSec=10
TimeoutStopSec=45
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/run
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
""".encode()
def need(x):
    if not x:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def raw(path,mode=0o600):
    q=Path(path);s=q.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISREG(s.st_mode) and s.st_uid==0
        and stat.S_IMODE(s.st_mode)==mode and s.st_nlink==1 and 0<s.st_size<2_000_000)
    return q.read_bytes()
def load(path,pin):
    need(sha(raw(path))==pin)
    spec=importlib.util.spec_from_file_location("reviewed_"+Path(path).stem,path)
    p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p);return p
def directory(q):
    s=q.lstat();need(q.is_absolute() and q.resolve()==q and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700)
    return q
def write(q,b,mode=0o600,gid=None):
    fd=os.open(q,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as f:
        if gid is not None:os.fchown(f.fileno(),0,gid)
        os.fchmod(f.fileno(),mode);f.write(b);f.flush();os.fsync(f.fileno())
def command(args,timeout=40,ok=True):
    p=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    if ok:need(p.returncode==0)
    return p
def dbgate(op,p,peer):
    plan=peer["plan"];ident=plan["identity"]
    need(peer["format"]=="PRIVATE_EMPLOYEE_PEER_APPLIED_V1" and peer["result"]=="TWO_PEER_ROLES_VERIFIED_NO_PUBLIC"
       and peer["plan_pin"]==sha(p.canonical(plan)) and plan["format"]=="PRIVATE_EMPLOYEE_PEER_REVIEW_V1"
       and plan["uid"]==plan["gid"]==UID and plan["public_ingress"] is False
       and re.fullmatch(r"[1-9][0-9]{0,19}",ident["target_system_id"]) and type(ident["target_db_oid"])is int)
    condition="rolcanlogin AND rolconnlimit=2"
    q="SELECT count(*) FROM pg_authid WHERE rolname IN ("+p.ROLE_SQL+") AND NOT(rolsuper OR rolinherit OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls) AND rolpassword IS NULL AND (CASE WHEN rolname IN ("+p.APP_SQL+") THEN ("+condition+") ELSE NOT rolcanlogin AND rolconnlimit=0 END);"
    need(p.pg(q)=="4");p.verify_map();op.verify_function_bodies(p)
    need(p.socket_acl()==(p.ACL_AFTER,plan["socket_identity"]) and p.sha(p.config(p.HBA)[0])==plan["hba_after"] and p.sha(p.config(p.IDENT)[0])==plan["ident_after"])
    q="SELECT current_setting('port')='55432' AND current_setting('listen_addresses')='' AND current_setting('unix_socket_directories')='"+op.PG+"' AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL AND (SELECT system_identifier::text FROM pg_control_system())='"+ident["target_system_id"]+"' AND (SELECT oid::bigint FROM pg_database WHERE datname=current_database())="+str(ident["target_db_oid"])+";"
    need(p.pg(q)=="t")
    need(p.pg("SELECT count(*) FROM central_pilot.web_sessions;")=="0")
def imagegate(op,peer,im):
    need(im["format"]=="PRIVATE_EMPLOYEE_OVERLAY_BUILD_ONLY_V1" and im["tag"]==op.IMAGE_TAG
         and im["source_revision"]==op.IMAGE_REV and im["runtime_started"] is im["public_ingress"] is False and im["activation"]=="HOLD"
         and op.inspect_image()==im["local_config_id"]==peer["plan"]["image_id"])
def current_pilot(op,v,a,pub,im):
    c=op.inspect_container()
    if c is None:
        need(datetime.now(timezone.utc)>=datetime.fromisoformat(a["expires_at"]))
        return False
    h=c["HostConfig"];cfg=c["Config"]
    need(c["State"]["Running"] and c["Image"]==im["local_config_id"] and c["Name"]=="/"+op.NAME
         and cfg["User"]=="19002:19002" and cfg["Entrypoint"]==["python"] and h["NetworkMode"]=="none"
         and h["ReadonlyRootfs"] is True and h["CapDrop"]==["ALL"] and not h.get("PortBindings")
         and h.get("Memory")==512*1024*1024 and h.get("PidsLimit")==64
         and set(h.get("SecurityOpt",()))<={"no-new-privileges=true","no-new-privileges:true"}
         and bool(h.get("SecurityOpt")))
    d=Path(v.pilot_apply)
    expected={(op.PG,op.PG,False),(str(d/"public-receipt"),"/run/wokker-employee-receipt",False),
       (str(op.HTTP.parent),str(op.HTTP.parent),True),(str(d/"public_employee_runtime.py"),"/run/public_employee_runtime.py",False),
       (str(d/"public_proxy_guard_off.py"),"/run/public_proxy_guard_off.py",False)}
    need({(m["Source"],m["Destination"],m["RW"]) for m in c["Mounts"] if m["Type"]=="bind"}==expected)
    s=op.HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and (s.st_dev,s.st_ino)==(a["socket_device"],a["socket_inode"])
         and os.getxattr(op.HTTP,op.ACL_XATTR)==op.acl(pub["proxy_uid"],6,6))
    return True
def collect(v,review):
    op=load(v.pilot_operator,PILOT_SHA);p=load(v.peer_helper,PEER_SHA)
    pr=raw(v.peer_applied);peer=json.loads(pr);ir=raw(v.image_receipt);im=json.loads(ir)
    dbgate(op,p,peer);imagegate(op,peer,im);need(sha(ir)==peer["plan"]["overlay_receipt_sha256"])
    pd=directory(Path(v.pilot_apply));r0=raw(v.pilot_review);r=json.loads(r0);plan0=r["plan"]
    a0=raw(pd/"applied.json");a=json.loads(a0);pub0=op.group_receipt(pd/"public-receipt/public.json");pub=json.loads(pub0)
    pending=json.loads(raw(pd/"pending.json"));old=raw(pd/"old-Caddyfile");cand=raw(pd/"candidate-Caddyfile")
    need(r["plan_pin"]==sha(canon(plan0))==a["plan_pin"]==pending["plan_pin"]
      and plan0["scope"]=="EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES_NO_MODULE_WRITES"
      and a["format"]=="WOKKER_EMPLOYEE_PUBLIC_BROWSER_APPLIED_V1" and a["public_scope"]=="EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES"
      and a["approval_pin"]==pending["approval_pin"]==pub["public_approval_pin"]
      and a["public_receipt_sha256"]==sha(pub0) and a["peer_receipt_sha256"]==plan0["peer_receipt_sha256"]==pub["peer_receipt_sha256"]==sha(pr)
      and plan0["image_receipt_sha256"]==pub["image_receipt_sha256"]==sha(ir)
      and a["image_id"]==pending["image_id"]==plan0["image_id"]==im["local_config_id"]
      and pub["format"]=="WOKKER_EMPLOYEE_PUBLIC_BROWSER_PILOT_V1" and pub["mode"]=="EXISTING_EMPLOYEE_ENTRY_ONLY"
      and pub["runtime_uid"]==pub["runtime_gid"]==UID and op.pin(pub["session_secret"])
      and pub["runtime_source_sha256"]==op.RUNTIME_SHA and pub["guard_source_sha256"]==GUARD_SHA and pub["caddy_config_sha256"]==op.CADDY_SHA
      and pub["sales_public"] is pub["module_writes"] is False and pub["public_ingress"] is True
      and sha(old)==op.STATIC_SHA and sha(cand)==op.CADDY_SHA and op.config()[0]==cand)
    _pid,uid=op.service(plan0["caddy_binary_sha256"])
    active=current_pilot(op,v,a,pub,im)
    if review:need(active and uid==pub["proxy_uid"])
    n=p.pg("SELECT count(*) FROM central_employee.web_sessions;");need(n.isdigit() and int(n)>=0)
    need(re.fullmatch(r"[A-Za-z0-9_:-]{10,120}",v.browser_ref))
    rt=raw(v.durable_runtime);gd=raw(v.guard_source)
    overlays={name:raw(Path(v.overlay_source_dir)/name) for name in OVERLAYS}
    need(sha(rt)==RUNTIME_SHA and sha(gd)==GUARD_SHA and all(sha(overlays[name])==pin0 for name,pin0 in OVERLAYS.items()))
    need(not os.path.lexists(STATE) and not os.path.lexists(UNIT))
    plan={"format":"WOKKER_EMPLOYEE_DURABLE_ENTRY_REVIEW_V1","scope":SCOPE,"browser_ref":v.browser_ref,"owner_attested_successful_employee_login":True,
      "pilot_applied_sha256":sha(a0),"pilot_review_sha256":sha(r0),"pilot_receipt_sha256":sha(pub0),"peer_receipt_sha256":sha(pr),
      "image_receipt_sha256":sha(ir),"image_id":im["local_config_id"],"operator_sha256":sha(Path(__file__).read_bytes()),
      "pilot_operator_sha256":PILOT_SHA,"peer_helper_sha256":PEER_SHA,"runtime_source_sha256":RUNTIME_SHA,"guard_source_sha256":GUARD_SHA,"overlay_source_sha256":OVERLAYS,
      "old_caddy_sha256":op.STATIC_SHA,"caddy_config_sha256":op.CADDY_SHA,"caddy_binary_sha256":plan0["caddy_binary_sha256"],
      "caddy_unit_sha256":sha(op.command(["systemctl","cat",op.SERVICE])),"unit_sha256":sha(UNIT_BODY),"session_continuity":True,
      "sales_public":False,"module_writes":False}
    return plan,(op,p,peer,im,pr,ir,pub0,old,cand,rt,gd,overlays)
def review(v):
    plan,_=collect(v,True);pp=sha(canon(plan));out=directory(Path(v.output_dir));need(not list(out.iterdir()))
    write(out/"review.json",canon({"plan":plan,"plan_pin":pp}));print("EMPLOYEE_DURABLE_ENTRY_REVIEW_OK_NO_CHANGES",pp)
def get_state():
    directory(STATE);q=json.loads(raw(STATE/"state.json"));plan=q["plan"]
    need(q["format"]=="WOKKER_EMPLOYEE_DURABLE_ENTRY_STATE_V1" and q["plan_pin"]==sha(canon(plan))
      and plan["scope"]==SCOPE and plan["sales_public"] is plan["module_writes"] is False
      and plan["operator_sha256"]==sha(Path(__file__).read_bytes()) and plan["unit_sha256"]==sha(UNIT_BODY)
      and op_pin(q["approval_pin"]))
    op=load(STATE/"pilot_operator.py",PILOT_SHA);p=load(STATE/"peer_helper.py",PEER_SHA)
    pr=raw(STATE/"peer-applied.json");ir=raw(STATE/"image-receipt.json");br=raw(STATE/"pilot-public.json")
    need(sha(pr)==plan["peer_receipt_sha256"] and sha(ir)==plan["image_receipt_sha256"] and sha(br)==plan["pilot_receipt_sha256"]
      and sha(raw(STATE/"old-Caddyfile"))==plan["old_caddy_sha256"] and sha(raw(STATE/"candidate-Caddyfile"))==plan["caddy_config_sha256"]
      and sha(raw(STATE/"public_employee_durable_runtime.py",0o444))==RUNTIME_SHA and sha(raw(STATE/"public_proxy_guard_off.py",0o444))==GUARD_SHA
      and plan["overlay_source_sha256"]==OVERLAYS and all(sha(raw(STATE/name,0o444))==pin0 for name,pin0 in OVERLAYS.items())
      and raw(UNIT,0o644)==UNIT_BODY)
    return q,op,p,json.loads(pr),json.loads(ir),json.loads(br)
def op_pin(v):return isinstance(v,str) and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def cleanup(op,pub):
    need(op.inspect_container() is None)
    if os.path.lexists(op.HTTP.parent):
        d=op.HTTP.parent.lstat()
        need(op.HTTP.parent.resolve()==op.HTTP.parent and stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==UID
             and stat.S_IMODE(d.st_mode)==0o710 and os.getxattr(op.HTTP.parent,op.ACL_XATTR)==op.acl(pub["proxy_uid"],7,1))
        if os.path.lexists(op.HTTP):
            s=op.HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o660
               and os.getxattr(op.HTTP,op.ACL_XATTR)==op.acl(pub["proxy_uid"],6,6))
            op.HTTP.unlink()
        need(not list(op.HTTP.parent.iterdir()));op.HTTP.parent.rmdir()
    if os.path.lexists(RUN):
        d=RUN.lstat();need(RUN.resolve()==RUN and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o750)
        need({x.name for x in RUN.iterdir()}<={"public.json","ready.json"})
        for name,mode in (("ready.json",0o600),("public.json",0o440)):
            f=RUN/name
            if os.path.lexists(f):raw(f,mode);f.unlink()
        RUN.rmdir()
def prior_receipt(op,fallback):
    if os.path.lexists(RUN/"public.json"):
        q=json.loads(op.group_receipt(RUN/"public.json"));need(q["format"]=="WOKKER_EMPLOYEE_PUBLIC_DURABLE_V1")
        return q
    return fallback
def probes(op):
    code,body=op.probe("/",report=True)
    need(code==200 and b'<form id="login" method="post" action="/api/portal/login">' in body
         and b'<section id="workspace" hidden' in body and b'"turnover"' not in body)
    code,body=op.probe("/mobile",report=True,mobile=True)
    need(code==200 and b'id="login" method="post" action="/api/portal/mobile/login"' in body and b'id="workspace" hidden' in body)
    need(op.probe("/",report=True,mobile=True,location="/mobile")[0]==303)
    for asset,revision in (("login-fir.png","b7605008057be923"),("home-fir.png","dc9765938eb84cd8"),("login-gifts.png","7a79c99a3cfcbade"),("home-gifts.png","0817353d6989bd62"),("tree.webp","6a7b52a35d922cd5")):
        need(op.probe("/portal-vitrine-v1/"+asset+"?v="+revision,report=True)[0]==200)
    need(op.probe("/portal-vitrine-v1/tree.webp?v=wrong",report=True)[0]==404)
    for path,expected in (("/api/portal/session",401),("/api/portal/workspace",401),("/api/portal/mobile/workspace",401),("/sales",404),("/sales/mobile",404),("/api/portal/closed/sales/revenue-preview",404),("/admin",404)):
        need(op.probe(path,report=True)[0]==expected)
def run():
    state,op,p,peer,im,pub=get_state();plan=state["plan"];dbgate(op,p,peer);imagegate(op,peer,im)
    need(sha(op.config()[0])==plan["caddy_config_sha256"] and sha(op.command(["systemctl","cat",op.SERVICE]))==plan["caddy_unit_sha256"])
    pid,proxy=op.service(plan["caddy_binary_sha256"]);cleanup(op,prior_receipt(op,pub))
    need(p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename IN ('wokker_native_employee_login','wokker_native_employee_session');")=="0")
    op.HTTP.parent.mkdir(mode=0o700);os.chown(op.HTTP.parent,UID,UID);os.chmod(op.HTTP.parent,0o700)
    os.setxattr(op.HTTP.parent,op.ACL_XATTR,op.acl(proxy,7,1),follow_symlinks=False)
    need(stat.S_IMODE(op.HTTP.parent.stat().st_mode)==0o710 and os.getxattr(op.HTTP.parent,op.ACL_XATTR)==op.acl(proxy,7,1))
    RUN.mkdir(mode=0o750);os.chown(RUN,0,UID);os.chmod(RUN,0o750)
    receipt={"format":"WOKKER_EMPLOYEE_PUBLIC_DURABLE_V1","mode":"EXISTING_EMPLOYEE_ENTRY_DURABLE","runtime_uid":UID,"runtime_gid":UID,"proxy_uid":proxy,
       "session_secret":pub["session_secret"],"peer_receipt_sha256":plan["peer_receipt_sha256"],"image_receipt_sha256":plan["image_receipt_sha256"],
       "runtime_source_sha256":RUNTIME_SHA,"guard_source_sha256":GUARD_SHA,"caddy_config_sha256":plan["caddy_config_sha256"],
       "public_approval_pin":state["approval_pin"],"release_plan_pin":state["plan_pin"],"target_db_oid":peer["plan"]["identity"]["target_db_oid"],
       "socket_identity":peer["plan"]["socket_identity"],"created_at":datetime.now(timezone.utc).isoformat(),"public_ingress":True,"sales_public":False,"module_writes":False}
    write(RUN/"public.json",canon(receipt),0o440,UID)
    mounts=[op.PG+":"+op.PG+":ro",str(RUN)+":/run/wokker-employee-receipt:ro",str(op.HTTP.parent)+":"+str(op.HTTP.parent)+":rw",
       str(STATE/"public_employee_durable_runtime.py")+":/run/public_employee_durable_runtime.py:ro",str(STATE/"public_proxy_guard_off.py")+":/run/public_proxy_guard_off.py:ro",
       str(STATE/"private_employee_launcher.py")+":/app/deploy/closed_portal_owner_off/private_employee_launcher.py:ro",
       str(STATE/"portal_pilot.py")+":/app/routes/portal_pilot.py:ro",str(STATE/"portal-pilot.js")+":/app/frontend/portal-pilot.js:ro",
       str(STATE/"portal-mobile.js")+":/app/frontend/portal-mobile.js:ro"]
    args=["/usr/bin/docker","--host","unix:///var/run/docker.sock","run","--rm","--name",op.NAME,"--network","none","--read-only","--cap-drop","ALL",
       "--security-opt","no-new-privileges=true","--user","19002:19002","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m",
       "--memory","512m","--cpus","1","--pids-limit","64"]
    for m in mounts:args+=["-v",m]
    args+=["--entrypoint","python",plan["image_id"],"-I","-B","/run/public_employee_durable_runtime.py","--receipt","/run/wokker-employee-receipt/public.json"]
    child=subprocess.Popen(args,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    try:
        for _ in range(50):
            need(child.poll() is None)
            if op.HTTP.exists():break
            time.sleep(.2)
        s=op.HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==UID
             and stat.S_IMODE(s.st_mode)==0o660 and os.getxattr(op.HTTP,op.ACL_XATTR)==op.acl(proxy,6,6))
        need(b"PUBLIC_EMPLOYEE_DURABLE_ENTRY_ONLY_UNIX_PROXY_READY" in op.docker(["logs",op.NAME]))
        probes(op);need(op.service(plan["caddy_binary_sha256"])==(pid,proxy))
        c=op.inspect_container();need(c is not None and c["Image"]==plan["image_id"] and c["State"]["Running"])
        write(RUN/"ready.json",canon({"plan_pin":state["plan_pin"],"container_id":c["Id"],"socket_device":s.st_dev,"socket_inode":s.st_ino}))
        print("EMPLOYEE_DURABLE_ENTRY_READY",flush=True);return child.wait()
    except BaseException:
        try:op.stop_exact(plan["image_id"])
        except Exception:pass
        raise
    finally:
        if op.inspect_container() is None:cleanup(op,receipt)
def stop():
    q,op,p,peer,im,pub=get_state()
    op.stop_exact(q["plan"]["image_id"])
def transition(v):
    plan,items=collect(v,False);op,p,peer,im,pr,ir,pub0,old,cand,rt,gd,overlays=items
    r0=raw(v.review_receipt);r=json.loads(r0);pp=sha(canon(plan))
    need(r=={"plan":plan,"plan_pin":pp} and v.approved_plan==pp and re.fullmatch(r"[A-Za-z0-9_:-]{10,120}",v.approval_ref))
    ap=sha(canon({"plan":pp,"review":sha(r0),"ref":v.approval_ref}))
    STATE.mkdir(mode=0o700)
    for name,b,mode in (("employee_durable_operator.py",Path(__file__).read_bytes(),0o600),("pilot_operator.py",raw(v.pilot_operator),0o600),("peer_helper.py",raw(v.peer_helper),0o600),
      ("peer-applied.json",pr,0o600),("image-receipt.json",ir,0o600),("pilot-public.json",pub0,0o600),("old-Caddyfile",old,0o600),("candidate-Caddyfile",cand,0o600),
      ("public_employee_durable_runtime.py",rt,0o444),("public_proxy_guard_off.py",gd,0o444)):
        write(STATE/name,b,mode)
    for name,b in overlays.items():write(STATE/name,b,0o444)
    write(STATE/"state.json",canon({"format":"WOKKER_EMPLOYEE_DURABLE_ENTRY_STATE_V1","plan":plan,"plan_pin":pp,"approval_pin":ap}))
    write(UNIT,UNIT_BODY,0o644)
    try:
        command(["systemd-analyze","verify",str(UNIT)])
        command(["systemctl","daemon-reload"])
        # Exact same secret + session table; successful switch never revokes sessions.
        op.stop_exact(plan["image_id"]);cleanup(op,json.loads(pub0))
        command(["systemctl","enable","--now",SERVICE],timeout=45)
        for _ in range(90):
            if (RUN/"ready.json").is_file():break
            time.sleep(.5)
        ready=json.loads(raw(RUN/"ready.json"));need(ready["plan_pin"]==pp)
        c=op.inspect_container();need(c is not None and c["Id"]==ready["container_id"] and c["State"]["Running"])
        need(command(["systemctl","is-active",SERVICE]).stdout.strip()==b"active")
        need(command(["systemctl","is-enabled",SERVICE]).stdout.strip()==b"enabled")
        probes(op)
        write(STATE/"applied.json",canon({"format":"WOKKER_EMPLOYEE_DURABLE_ENTRY_APPLIED_V1","plan_pin":pp,"session_continuity_preserved":True,
          "sales_public":False,"module_writes":False,"checked_at":datetime.now(timezone.utc).isoformat()}))
    except BaseException:
        # Keep isolated sessions and secret for recovery; no authenticated route remains.
        command(["systemctl","disable","--now",SERVICE],timeout=45,ok=False)
        op.stop_exact(plan["image_id"]);cleanup(op,prior_receipt(op,json.loads(pub0)))
        _,meta=op.config();op.restore(old,meta,plan["caddy_binary_sha256"])
        print("HOLD_EMPLOYEE_DURABLE_TRANSITION_STATIC_RESTORED_SESSIONS_PRESERVED");return 78
    print("EMPLOYEE_DURABLE_ENTRY_HTTPS_READY_SESSIONS_PRESERVED https://wokkeruser.ru/")
    return 0
def rollback(v):
    q,op,p,peer,im,pub=get_state();plan=q["plan"];need(v.approved_plan==q["plan_pin"] and v.approved_rollback)
    command(["systemctl","disable","--now",SERVICE],timeout=45);op.stop_exact(plan["image_id"]);cleanup(op,prior_receipt(op,pub))
    _,meta=op.config();op.restore(raw(STATE/"old-Caddyfile"),meta,plan["caddy_binary_sha256"])
    print("EMPLOYEE_DURABLE_ENTRY_CLOSED_STATIC_503_SESSIONS_PRESERVED")
def main():
    need(os.geteuid()==0);os.umask(0o077)
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","transition","run","stop","rollback"))
    for name in ("pilot-operator","peer-helper","peer-applied","image-receipt","pilot-apply","pilot-review","durable-runtime","guard-source","overlay-source-dir","browser-ref","output-dir","review-receipt","approved-plan","approval-ref"):
        a.add_argument("--"+name)
    a.add_argument("--approved-rollback",action="store_true");v=a.parse_args()
    return {"review":lambda:review(v),"transition":lambda:transition(v),"run":run,"stop":stop,"rollback":lambda:rollback(v)}[v.mode]() or 0
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception:print("HOLD_EMPLOYEE_DURABLE_ENTRY");raise SystemExit(78) from None
