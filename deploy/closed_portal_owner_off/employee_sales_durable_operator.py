#!/usr/bin/env python3
"""Root-only exact durable Sales transition; rollback to original durable entry.
No iiko calls, no business writes, no auth/session changes, no image build.
"""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess,time,traceback,tempfile,socket
from pathlib import Path
from datetime import datetime,timezone
BASE=Path("/mnt/wokker-db-secure/employee-entry-durable-v1")
NORMAL_STATE=Path("/mnt/wokker-db-secure/employee-sales-durable-v3")
SHADOW_STATE=Path("/mnt/wokker-db-secure/employee-sales-shadow-proof-v3")
STATE=SHADOW_STATE if Path(__file__).resolve().parent==SHADOW_STATE else NORMAL_STATE
SHADOW_HTTP=Path("/run/wokker-employee-sales-shadow-http-v3/portal.sock")
SHADOW_NAME="wokker-employee-sales-shadow-v3"
RUN=Path("/run/wokker-employee-sales-durable-receipt-v3")
PREVIEW=Path("/mnt/wokker-db-secure/sales-employee-preview-v1/preview.json")
DROP=Path("/etc/systemd/system/wokker-employee-entry.service.d/90-sales-preview.conf")
BASE_SHA="8a606e9130e13c7890e3fa923b39df13422596f8b0cac9b906d48969719b6a85"
UID=19002
SCOPE="DURABLE_NATIVE_EMPLOYEE_SCOPED_STALE_REVENUE_ONLY_DIRECTORY_PEER_NO_BUSINESS_WRITES"
INDEX="f7bc2e5a8477e2f335f57d149d381b099db79702422ed4bacc0efc7bc3af4868"
TRANSFER="cc3e5ca97d0208ecf54b135f09bf825fe4505f3ad7fb00d86bca2aba4f87230e"
SOURCES={
 "private_employee_launcher.py": "be9eac355d935ee4b9a4bc6b5c2299782218017ac6ca43afc213c6336e6a3066",
 "employee_sales_scope.py": "8677207b81ee583fca8f3a4769161c9d3a9a143314a208ea28afdb3e4976fc8e",
 "employee_sales_mount.py": "9f2df61f2e90342a05f8f7640818374522a693113801a6c6688a20f821a6550c",
 "employee_sales_directory.py": "ad5986452688f6e7c2b66661811562020ee5c2fc8088311782e697eba6d87d6f",
 "employee_sales_directory_peer.py": "fe55eca90a3843fd0cdef9f50f495da255148090e6fc700b8633b727eaa1f4c1",
 "public_employee_sales_durable_runtime.py": "805e891ca45d82d4e7b62c12e2a2f16812c0a97db3fcad861494e00c90d7bf36",
 "portal_pilot.py": "8888b10104744d00921268b87628164e5f06c926f864d40699e4a4fa127170bf",
 "sales_private_mount.py": "8b472957a9aa5a0e0515e03e9d186b73be18874cd98111a4c08b7765bc34e5ee",
 "Caddyfile.employee-sales-pilot": "ad0464b63ba8066f8d10d6764c67f72ace41e1f9b21523afe93587e091f8f52e"
}
DROP_BODY=b"""[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-sales-durable-v3/employee_sales_durable_operator.py run
ExecStop=
ExecStop=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-sales-durable-v3/employee_sales_durable_operator.py stop
"""
def need(x):
    if not x:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def pin(v):need(type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) and v!="0"*64);return v
def raw(q,mode=0o600,gid=None):
    q=Path(q);s=q.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISREG(s.st_mode) and s.st_uid==0
      and (gid is None or s.st_gid==gid) and stat.S_IMODE(s.st_mode)==mode and s.st_nlink==1 and 0<s.st_size<2_000_000)
    return q.read_bytes()
def directory(q):
    q=Path(q);s=q.lstat();need(q.is_absolute() and q.resolve()==q and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700);return q
def load(q,expected,mode=0o600):
    need(sha(raw(q,mode))==expected)
    spec=importlib.util.spec_from_file_location("reviewed_"+Path(q).stem,q);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def base():
    b=load(BASE/"employee_durable_operator.py",BASE_SHA)
    state,op,p,peer,im,pub=b.get_state()
    need(raw(BASE/"applied.json") and json.loads(raw(BASE/"applied.json"))["plan_pin"]==state["plan_pin"])
    return b,state,op,p,peer,im,pub
def write(q,b,mode=0o600,gid=None):
    fd=os.open(q,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:
        if gid is not None:os.fchown(w.fileno(),0,gid)
        os.fchmod(w.fileno(),mode);w.write(b);w.flush();os.fsync(w.fileno())
def source_files(folder):
    folder=directory(folder);need({x.name for x in folder.iterdir()}==set(SOURCES))
    files={k:raw(folder/k) for k in SOURCES};need(all(sha(files[k])==v for k,v in SOURCES.items()));return files
def preview():
    d=PREVIEW.parent.lstat();need(PREVIEW.parent.resolve()==PREVIEW.parent and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o750)
    b=raw(PREVIEW,0o440,UID);v=json.loads(b)
    need(v["format"]=="WOKKER_SALES_PRIVATE_REVENUE_VIEW_V1" and v["scope"]=="PRIVATE_REVENUE_PREVIEW_ONLY"
      and v["source_index_sha256"]==INDEX and v["transfer_receipt_sha256"]==TRANSFER
      and v["metrics_qualified"] is v["publication_allowed"] is v["last_good_write_allowed"] is False
      and len(v["names"])==14 and len(v["days"])==2)
    counts=[x["coverage"] for d in v["days"] for x in d["points"]]
    need(counts.count("PRESENT")==22 and counts.count("UNKNOWN_NO_ROWS")==6 and len(counts)==28)
    return sha(b),tuple(sorted(v["names"]))
def roster(p,keys):
    q="BEGIN READ ONLY; SET LOCAL statement_timeout='3s'; SET LOCAL lock_timeout='1500ms'; SELECT coalesce(jsonb_agg(key ORDER BY key),'[]'::jsonb) FROM public.restaurants WHERE lower(btrim(coalesce(force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed') AND lower(btrim(key))<>'office' AND lower(btrim(name))<>'офис'; COMMIT;"
    actual=json.loads(p.pg(q));need(type(actual)is list and len(actual)==len(set(actual))==14 and set(actual)==set(keys))
    return sha(canon(sorted(actual)))
def durable_active(b,state,op,im,pub):
    need(b.command(["systemctl","is-active",b.SERVICE]).stdout.strip()==b"active" and b.command(["systemctl","is-enabled",b.SERVICE]).stdout.strip()==b"enabled")
    ready=json.loads(raw(b.RUN/"ready.json"));receipt=op.group_receipt(b.RUN/"public.json");r=json.loads(receipt)
    need(ready["plan_pin"]==state["plan_pin"] and r["format"]=="WOKKER_EMPLOYEE_PUBLIC_DURABLE_V1" and r["release_plan_pin"]==state["plan_pin"]
      and r["session_secret"]==pub["session_secret"] and r["sales_public"] is r["module_writes"] is False)
    c=op.inspect_container();need(c is not None and c["State"]["Running"] and c["Id"]==ready["container_id"] and c["Image"]==im["local_config_id"])
    need(c["Config"]["User"]=="19002:19002" and c["Config"]["Entrypoint"]==["python"] and c["HostConfig"]["NetworkMode"]=="none"
      and c["HostConfig"]["ReadonlyRootfs"] is True and c["HostConfig"]["CapDrop"]==["ALL"] and not c["HostConfig"].get("PortBindings")
      and c["HostConfig"]["Memory"]==512*1024*1024 and c["HostConfig"]["PidsLimit"]==64
      and c["Config"]["Cmd"]==["-I","-B","/run/public_employee_durable_runtime.py","--receipt","/run/wokker-employee-receipt/public.json"]
      and bool(c["HostConfig"].get("SecurityOpt")) and set(c["HostConfig"]["SecurityOpt"])<={"no-new-privileges=true","no-new-privileges:true"})
    expected={(op.PG,op.PG,False),(str(b.RUN),"/run/wokker-employee-receipt",False),(str(op.HTTP.parent),str(op.HTTP.parent),True),
      (str(BASE/"public_employee_durable_runtime.py"),"/run/public_employee_durable_runtime.py",False),(str(BASE/"public_proxy_guard_off.py"),"/run/public_proxy_guard_off.py",False),
      (str(BASE/"private_employee_launcher.py"),"/app/deploy/closed_portal_owner_off/private_employee_launcher.py",False),(str(BASE/"portal_pilot.py"),"/app/routes/portal_pilot.py",False),
      (str(BASE/"portal-pilot.js"),"/app/frontend/portal-pilot.js",False),(str(BASE/"portal-mobile.js"),"/app/frontend/portal-mobile.js",False)}
    need({(m["Source"],m["Destination"],m["RW"]) for m in c["Mounts"] if m["Type"]=="bind"}==expected)
    s=op.HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and (s.st_dev,s.st_ino)==(ready["socket_device"],ready["socket_inode"])
      and op.service(state["plan"]["caddy_binary_sha256"])[1]==r["proxy_uid"] and os.getxattr(op.HTTP,op.ACL_XATTR)==op.acl(r["proxy_uid"],6,6))
    return c["Id"],sha(receipt),r
def collect(v):
    b,st,op,p,peer,im,pub=base();b.dbgate(op,p,peer);b.imagegate(op,peer,im)
    need(not os.path.lexists(STATE) and not os.path.lexists(DROP.parent))
    old,meta=op.config();need(sha(old)==st["plan"]["caddy_config_sha256"] and sha(op.command(["systemctl","cat",op.SERVICE]))==st["plan"]["caddy_unit_sha256"])
    cid,authpin,auth=durable_active(b,st,op,im,pub)
    files=source_files(v.source_dir);helper=load(Path(v.source_dir)/"employee_sales_directory_peer.py",SOURCES["employee_sales_directory_peer.py"])
    need(not helper.exists(p) and p.account()=="EXISTING_LOCKED_ACCOUNT")
    hb,hs=p.config(p.HBA);ib,its=p.config(p.IDENT);nh,ni=helper.candidate(p,hb,ib)
    previewpin,keys=preview();rp=roster(p,keys)
    plan=dict(format="WOKKER_EMPLOYEE_SALES_DURABLE_REVIEW_V1",scope=SCOPE,shadow_only=STATE==SHADOW_STATE,base_plan_pin=st["plan_pin"],base_state_sha256=sha(raw(BASE/"state.json")),
      base_image_id=im["local_config_id"],base_container_id=cid,base_auth_receipt_sha256=authpin,source_sha256=SOURCES,operator_sha256=sha(Path(__file__).read_bytes()),
      old_caddy_sha256=sha(old),new_caddy_sha256=sha(files["Caddyfile.employee-sales-pilot"]),hba_before=sha(hb),ident_before=sha(ib),hba_after=sha(nh),ident_after=sha(ni),
      directory_role=helper.ROLE,directory_columns=helper.COLS,dropin_sha256=sha(DROP_BODY),preview_sha256=previewpin,directory_roster_sha256=rp,source_transfer_sha256=TRANSFER,
      public_ingress=STATE==NORMAL_STATE,sales_public=STATE==NORMAL_STATE,metrics_qualified=False,historical_peer_enabled=False,business_writes=False,session_continuity=True)
    return plan,(b,st,op,p,peer,im,pub,auth,files,old,hb,ib,helper)
def review(v):
    plan,_=collect(v);out=directory(v.output_dir);need(not list(out.iterdir()))
    pp=sha(canon(plan));write(out/"review.json",canon({"plan":plan,"plan_pin":pp}));print("EMPLOYEE_SALES_DURABLE_REVIEW_OK_NO_CHANGES",pp)
def get_state(require_drop=True):
    directory(STATE);q=json.loads(raw(STATE/"state.json"));plan=q["plan"]
    need(q["format"]=="WOKKER_EMPLOYEE_SALES_DURABLE_STATE_V1" and q["plan_pin"]==sha(canon(plan)) and plan["scope"]==SCOPE
      and plan["shadow_only"] is (STATE==SHADOW_STATE) and plan["public_ingress"] is plan["sales_public"] is (STATE==NORMAL_STATE) and plan["operator_sha256"]==sha(Path(__file__).read_bytes()) and plan["source_sha256"]==SOURCES and plan["dropin_sha256"]==sha(DROP_BODY)
      and plan["metrics_qualified"] is plan["historical_peer_enabled"] is plan["business_writes"] is False and plan["session_continuity"] is True)
    pin(q["approval_pin"])
    need(all(sha(raw(STATE/k,0o444))==v for k,v in SOURCES.items()))
    if require_drop:need(raw(DROP,0o644)==DROP_BODY)
    b,st,op,p,peer,im,pub=base()
    need(st["plan_pin"]==plan["base_plan_pin"] and sha(raw(BASE/"state.json"))==plan["base_state_sha256"] and im["local_config_id"]==plan["base_image_id"])
    helper=load(STATE/"employee_sales_directory_peer.py",SOURCES["employee_sales_directory_peer.py"],0o444)
    need(sha(raw(STATE/"hba.before"))==plan["hba_before"] and sha(raw(STATE/"ident.before"))==plan["ident_before"] and sha(raw(STATE/"old-Caddyfile"))==plan["old_caddy_sha256"])
    return q,b,st,op,p,peer,im,pub,helper
def active_db(q,b,st,op,p,peer,im,helper):
    plan=q["plan"];b.imagegate(op,peer,im);helper.verify_role(p,q["plan_pin"],True);helper.verify_map(p);op.verify_function_bodies(p)
    need(p.sha(p.config(p.HBA)[0])==plan["hba_after"] and p.sha(p.config(p.IDENT)[0])==plan["ident_after"]
      and p.socket_acl()==(p.ACL_AFTER,peer["plan"]["socket_identity"]))
    ident=peer["plan"]["identity"]
    need(p.pg("SELECT current_setting('port')='55432' AND current_setting('listen_addresses')='' AND current_setting('unix_socket_directories')='"+op.PG+"' AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL AND (SELECT system_identifier::text FROM pg_control_system())='"+ident["target_system_id"]+"' AND (SELECT oid::bigint FROM pg_database WHERE datname=current_database())="+str(ident["target_db_oid"])+";")=="t")
    need(p.pg("SELECT count(*) FROM central_pilot.web_sessions;")=="0")
    proof=json.loads(raw(STATE/"directory-peer-applied.json"))
    need(proof=={"format":"EMPLOYEE_SALES_DIRECTORY_PEER_APPLIED_V1","plan_pin":q["plan_pin"],"role":helper.ROLE,"hba_after":plan["hba_after"],"ident_after":plan["ident_after"],"roster_sha256":plan["directory_roster_sha256"],"no_business_writes":True})
def peer_proof(p,op,im,peer,plan):
    # Physical exact UID peer proof, no application startup, no database writes.
    code="import sys,json,psycopg2; sys.path[:0]=['/run','/app']; from employee_sales_directory import DirectoryPeer,ROLE; from utils.sales_directory import is_sales_office; from pathlib import Path; v=json.loads(Path('/preview/preview.json').read_bytes()); f=lambda:psycopg2.connect(host='"+op.PG+"',port=55432,dbname='postgres',user=ROLE,passfile='/dev/null',connect_timeout=3,options='-c statement_timeout=5000 -c lock_timeout=1500'); rows=DirectoryPeer(f,"+str(peer["plan"]["identity"]["target_db_oid"])+").read_sync(); assert {r['key'] for r in rows if r['active'] and not is_sales_office(r['name'],r['key'])}==set(v['names']) and len(v['names'])==14; print('EMPLOYEE_SALES_DIRECTORY_PEER_14_READ_ONLY')"
    args=["docker","run","--rm","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true","--user","19002:19002","--pids-limit","32","--memory","128m","--cpus","0.5",
      "-v",op.PG+":"+op.PG+":ro","-v",str(STATE/"employee_sales_directory.py")+":/run/employee_sales_directory.py:ro","-v",str(PREVIEW.parent)+":/preview:ro",
      "--entrypoint","python",im["local_config_id"],"-I","-B","-c",code]
    need(p.cmd(args)=="EMPLOYEE_SALES_DIRECTORY_PEER_14_READ_ONLY")
def remove_receipts():
    if os.path.lexists(RUN):
        d=RUN.lstat();need(RUN.resolve()==RUN and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o750)
        need({x.name for x in RUN.iterdir()}<={"auth.json","sales.json","ready.json"})
        for name,mode,gid in (("ready.json",0o600,None),("auth.json",0o440,UID),("sales.json",0o440,UID)):
            f=RUN/name
            if os.path.lexists(f):raw(f,mode,gid);f.unlink()
        RUN.rmdir()
def cleanup(b,op,pub):
    need(op.inspect_container() is None)
    if os.path.lexists(RUN/"auth.json"):pub=json.loads(raw(RUN/"auth.json",0o440,UID))
    remove_receipts();b.cleanup(op,pub)
def probes(op,probe=None,tag="PUBLIC"):
    probe=op.probe if probe is None else probe
    code,body=probe("/");need(code==200 and b'<form id="login"' in body and b'"turnover"' not in body)
    code,body=probe("/mobile",mobile=True);need(code==200 and b'id="login"' in body)
    need(probe("/",mobile=True,location="/mobile")[0]==303)
    statuses=[]
    for path in ("/api/portal/session","/api/portal/workspace","/api/portal/mobile/workspace","/sales","/sales/mobile","/api/portal/closed/sales/revenue-preview"):
        code=probe(path)[0];print("EMPLOYEE_SALES_ANON_GATE",tag,path,code,flush=True);statuses.append(code)
    need(statuses==[401]*6)
    for path in ("/admin","/api/portal/closed/sales/history","/api/sales/iiko/emergency-sync"):need(probe(path)[0]==404)
    need(probe("/portal-vitrine-v1/tree.webp?v=6a7b52a35d922cd5")[0]==200)
def prepare_receipts(q,st,peer,pub,proxy):
    plan=q["plan"]
    RUN.mkdir(mode=0o750);os.chown(RUN,0,UID);os.chmod(RUN,0o750)
    now=datetime.now(timezone.utc).isoformat();bp=st["plan"]
    auth={"format":"WOKKER_EMPLOYEE_PUBLIC_DURABLE_V1","mode":"EXISTING_EMPLOYEE_ENTRY_DURABLE","runtime_uid":UID,"runtime_gid":UID,"proxy_uid":proxy,
      "session_secret":pub["session_secret"],"peer_receipt_sha256":bp["peer_receipt_sha256"],"image_receipt_sha256":bp["image_receipt_sha256"],"runtime_source_sha256":bp["runtime_source_sha256"],"guard_source_sha256":bp["guard_source_sha256"],"caddy_config_sha256":bp["caddy_config_sha256"],"public_approval_pin":st["approval_pin"],"release_plan_pin":st["plan_pin"],"target_db_oid":peer["plan"]["identity"]["target_db_oid"],"socket_identity":peer["plan"]["socket_identity"],"created_at":now,"public_ingress":True,"sales_public":False,"module_writes":False}
    authraw=canon(auth);write(RUN/"auth.json",authraw,0o440,UID)
    sales={"format":"WOKKER_EMPLOYEE_SALES_DURABLE_PREVIEW_V1","mode":"EXISTING_NATIVE_EMPLOYEE_SCOPED_REVENUE_DURABLE","runtime_uid":UID,"runtime_gid":UID,"auth_entry_receipt_sha256":sha(authraw),"directory_peer_receipt_sha256":sha(raw(STATE/"directory-peer-applied.json")),"preview_path":str(PREVIEW),"preview_sha256":plan["preview_sha256"],"transfer_receipt_sha256":TRANSFER,"public_approval_pin":q["approval_pin"],"release_plan_pin":q["plan_pin"],"caddy_config_sha256":plan["new_caddy_sha256"],"runtime_source_sha256":SOURCES["public_employee_sales_durable_runtime.py"],"created_at":now,"public_ingress":True,"sales_public":True,"metrics_qualified":False,"business_writes":False,"historical_peer_enabled":False}
    write(RUN/"sales.json",canon(sales),0o440,UID)
    return auth
def runtime_args(op,plan,shadow=False):
    mounts=[op.PG+":"+op.PG+":ro",str(RUN)+":/run/wokker-employee-sales-receipt:ro",str(PREVIEW.parent)+":"+str(PREVIEW.parent)+":ro",
      str(BASE/"public_employee_durable_runtime.py")+":/run/public_employee_durable_runtime.py:ro",str(BASE/"public_proxy_guard_off.py")+":/run/public_proxy_guard_off.py:ro",
      str(STATE/"portal_pilot.py")+":/app/routes/portal_pilot.py:ro",str(BASE/"portal-pilot.js")+":/app/frontend/portal-pilot.js:ro",str(BASE/"portal-mobile.js")+":/app/frontend/portal-mobile.js:ro",
      str(STATE/"public_employee_sales_durable_runtime.py")+":/run/public_employee_sales_durable_runtime.py:ro"]
    for name in ("private_employee_launcher.py","employee_sales_scope.py","employee_sales_mount.py","employee_sales_directory.py","sales_private_mount.py"):
        mounts.append(str(STATE/name)+":/app/deploy/closed_portal_owner_off/"+name+":ro")
    args=["/usr/bin/docker","--host","unix:///var/run/docker.sock","run","--rm","--name",op.NAME,"--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true","--user","19002:19002","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m","--memory","512m","--cpus","1","--pids-limit","64"]
    if shadow:
        args[args.index("--name")+1]=SHADOW_NAME;mounts.append(str(SHADOW_HTTP.parent)+":"+str(SHADOW_HTTP.parent)+":rw")
    else:mounts.append(str(op.HTTP.parent)+":"+str(op.HTTP.parent)+":rw")
    for m in mounts:args+=["-v",m]
    args+=["--entrypoint","python",plan["base_image_id"],"-I","-B","/run/public_employee_sales_durable_runtime.py","--receipt","/run/wokker-employee-sales-receipt/auth.json","--sales-receipt","/run/wokker-employee-sales-receipt/sales.json"]
    if shadow:args.append("--shadow-http")
    return args

def caddy_shadow_config(raw,port):
    need(type(port)is int and 1024<=port<=65535)
    old=b"wokkeruser.ru {";up=b"reverse_proxy unix//run/wokker-employee-public/portal.sock"
    need(raw.count(old)==raw.count(up)==1 and b"admin off" in raw and b"bind " not in raw)
    return raw.replace(old,("http://wokkeruser.ru:"+str(port)+" {\n    bind 127.0.0.1").encode()).replace(up,("reverse_proxy unix/"+str(SHADOW_HTTP)).encode())
def shadow_probe(proxy,gid,port,path,mobile=False,location=None,direct=False):
    # No cookie, credentials or body. Direct test retains kernel UID guard.
    command=["curl","--noproxy","*","--silent","--show-error","--max-time","8","--http1.1","--include","-H","Host: wokkeruser.ru",
       "-A","Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)" if mobile else "Mozilla/5.0 Desktop"]
    if direct:
        command=["setpriv","--reuid="+str(proxy),"--regid="+str(gid),"--clear-groups"]+command+["--unix-socket",str(SHADOW_HTTP),"-H","X-Wokker-Verified-Client-IP: 127.0.0.1","http://wokkeruser.ru"+path]
    else:command+=["--resolve","wokkeruser.ru:"+str(port)+":127.0.0.1","http://wokkeruser.ru:"+str(port)+path]
    r=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    need(r.returncode==0 and len(r.stdout)<=1000000)
    head,body=r.stdout.split(b"\r\n\r\n",1)
    status=re.match(rb"HTTP/1\.[01] ([1-5][0-9]{2})(?: |\r|$)",head)
    need(status is not None and b"\r\nset-cookie:" not in head.lower())
    if location is not None:
        vals=re.findall(rb"(?im)^location:\s*([^\r\n]+)",head);need(vals==[location.encode()])
    return int(status.group(1)),body
def stop_shadow(op,im,child,proxy):
    # Never use the original listener's name or remove arbitrary containers.
    raw=op.docker(["container","inspect",SHADOW_NAME],missing=True)
    if raw is not None:
        v=json.loads(raw);need(len(v)==1 and v[0]["Name"]=="/"+SHADOW_NAME and v[0]["Image"]==im["local_config_id"] and v[0]["HostConfig"]["NetworkMode"]=="none"
          and v[0]["Config"]["Cmd"][-1]=="--shadow-http")
        if v[0]["State"]["Running"]:op.docker(["kill","--signal","INT",SHADOW_NAME],timeout=15)
    if child is not None:
        try:child.wait(timeout=15)
        except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)
    for _ in range(10):
        if op.docker(["container","inspect",SHADOW_NAME],missing=True) is None:break
        time.sleep(.2)
    else:need(False)
    if os.path.lexists(SHADOW_HTTP):
        s=SHADOW_HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==UID);SHADOW_HTTP.unlink()
    if os.path.lexists(SHADOW_HTTP.parent):
        d=SHADOW_HTTP.parent.lstat();need(stat.S_ISDIR(d.st_mode) and SHADOW_HTTP.parent.resolve()==SHADOW_HTTP.parent and d.st_uid==d.st_gid==UID and not list(SHADOW_HTTP.parent.iterdir()))
        SHADOW_HTTP.parent.rmdir()
def shadow_run():
    # Match the durable unit sandbox before any interruption, while old Caddy remains exact.
    q,b,st,op,p,peer,im,pub,helper=get_state(require_drop=False);plan=q["plan"]
    active_db(q,b,st,op,p,peer,im,helper)
    need(not os.path.lexists(DROP) and sha(op.config()[0])==plan["old_caddy_sha256"] and sha(op.command(["systemctl","cat",op.SERVICE]))==st["plan"]["caddy_unit_sha256"] and preview()[0]==plan["preview_sha256"] and roster(p,preview()[1])==plan["directory_roster_sha256"])
    oldid,_,_=durable_active(b,st,op,im,pub)
    pid,proxy=op.service(st["plan"]["caddy_binary_sha256"])
    status=Path("/proc/"+str(pid)+"/status").read_text();g=re.search(r"^Gid:\s+([0-9]+)\s+([0-9]+)\s+([0-9]+)\s+([0-9]+)",status,re.M)
    need(g is not None and len(set(g.groups()))==1);gid=int(g.group(1));need(gid>0)
    need(not os.path.lexists(RUN) and not os.path.lexists(SHADOW_HTTP.parent) and op.docker(["container","inspect",SHADOW_NAME],missing=True) is None)
    child=None;caddy=None
    try:
        prepare_receipts(q,st,peer,pub,proxy)
        SHADOW_HTTP.parent.mkdir(mode=0o700);os.chown(SHADOW_HTTP.parent,UID,UID);os.chmod(SHADOW_HTTP.parent,0o700)
        os.setxattr(SHADOW_HTTP.parent,op.ACL_XATTR,op.acl(proxy,7,1),follow_symlinks=False)
        need(stat.S_IMODE(SHADOW_HTTP.parent.stat().st_mode)==0o710 and os.getxattr(SHADOW_HTTP.parent,op.ACL_XATTR)==op.acl(proxy,7,1))
        child=subprocess.Popen(runtime_args(op,plan,shadow=True),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
        wait_ready_socket(op,proxy,child,path=SHADOW_HTTP,name=SHADOW_NAME)
        # Test exact direct app status before testing the actual candidate Caddy route table.
        probes(op,lambda path,**kw:shadow_probe(proxy,gid,0,path,direct=True,**kw),"SHADOW_DIRECT")
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        with tempfile.TemporaryDirectory(prefix="wokker-sales-shadow-caddy-v3-",dir="/run") as tmp:
            d=Path(tmp);os.chown(d,proxy,gid);os.chmod(d,0o700)
            config=d/"Caddyfile";cfg=caddy_shadow_config(raw(STATE/"Caddyfile.employee-sales-pilot",0o444),port)
            write(config,cfg,0o600);os.chown(config,proxy,gid)
            env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C","HOME":tmp,"XDG_DATA_HOME":tmp,"XDG_CONFIG_HOME":tmp}
            cmd=["setpriv","--reuid="+str(proxy),"--regid="+str(gid),"--clear-groups",str(op.CADDY_BIN)]
            valid=subprocess.run(cmd+["validate","--config",str(config),"--adapter","caddyfile"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15,env=env);need(valid.returncode==0)
            caddy=subprocess.Popen(cmd+["run","--config",str(config),"--adapter","caddyfile"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env)
            try:
                for _ in range(50):
                    need(caddy.poll() is None)
                    try:
                        with socket.create_connection(("127.0.0.1",port),timeout=.2):break
                    except OSError:time.sleep(.2)
                else:need(False)
                probes(op,lambda path,**kw:shadow_probe(proxy,gid,port,path,**kw),"SHADOW_CADDY")
                need(caddy.poll() is None)
            finally:
                if caddy.poll() is None:
                    caddy.terminate()
                    try:caddy.wait(timeout=8)
                    except subprocess.TimeoutExpired:caddy.kill();caddy.wait(timeout=5)
                caddy=None
        need(durable_active(b,st,op,im,pub)[0]==oldid);b.probes(op)
    finally:
        stop_shadow(op,im,child,proxy);remove_receipts()
    print("EMPLOYEE_SALES_RUNTIME_SHADOW_CHECK_OK_ORIGINAL_ENTRY_ONLINE",flush=True)
    return 0
def shadow_check(q,b,st,op,p,peer,im,pub):
    oldid,_,_=durable_active(b,st,op,im,pub)
    args=["systemd-run","--wait","--collect","--pipe","--quiet","--unit=wokker-employee-sales-shadow-v3.service",
      "--property=RuntimeMaxSec=120","--property=User=root","--property=UMask=0077","--property=NoNewPrivileges=true","--property=PrivateTmp=true","--property=ProtectHome=true","--property=ProtectSystem=strict","--property=ReadWritePaths=/run",
      "/usr/bin/python3","-I","-B",str(STATE/"employee_sales_durable_operator.py"),"shadow-run"]
    x=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=140,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    for line in x.stdout.decode("ascii","replace").splitlines():
        if re.fullmatch(r"HOLD_(?:EMPLOYEE_SALES_DURABLE_STAGE [A-Z]+|PUBLIC_EMPLOYEE_SALES_DURABLE_PRECHECK) [A-Za-z_]+ [A-Za-z0-9_.:<>-]+",line) or re.fullmatch(r"EMPLOYEE_SALES_ANON_GATE SHADOW_(?:DIRECT|CADDY) /[A-Za-z0-9_/-]+ [1-5][0-9]{2}",line):print(line,flush=True)
    need(x.returncode==0 and b"EMPLOYEE_SALES_RUNTIME_SHADOW_CHECK_OK_ORIGINAL_ENTRY_ONLINE" in x.stdout)
    need(durable_active(b,st,op,im,pub)[0]==oldid);b.probes(op)
    print("EMPLOYEE_SALES_EXACT_SYSTEMD_SHADOW_OK",flush=True)
def wait_ready_socket(op,proxy,child,path=None,name=None):
    path=op.HTTP if path is None else path;name=op.NAME if name is None else name
    for _ in range(50):
        need(child.poll() is None)
        if os.path.lexists(path):
            s=path.lstat()
            need(stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==UID)
            try:exact=stat.S_IMODE(s.st_mode)==0o660 and os.getxattr(path,op.ACL_XATTR)==op.acl(proxy,6,6)
            except OSError:exact=False
            if exact:
                logs=op.docker(["logs",name])
                if b"PUBLIC_EMPLOYEE_SALES_DURABLE_SCOPED_REVENUE_ONLY_PRECHECK_OK" in logs and b"PUBLIC_EMPLOYEE_DURABLE_ENTRY_ONLY_UNIX_PROXY_READY" in logs:return s
        time.sleep(.2)
    raise RuntimeError("HOLD")
def run():
    q,b,st,op,p,peer,im,pub,helper=get_state();plan=q["plan"];bp=st["plan"];active_db(q,b,st,op,p,peer,im,helper)
    need(sha(op.config()[0])==plan["new_caddy_sha256"] and sha(op.command(["systemctl","cat",op.SERVICE]))==st["plan"]["caddy_unit_sha256"] and preview()[0]==plan["preview_sha256"] and roster(p,preview()[1])==plan["directory_roster_sha256"])
    pid,proxy=op.service(st["plan"]["caddy_binary_sha256"]);cleanup(b,op,pub)
    auth=prepare_receipts(q,st,peer,pub,proxy)
    op.HTTP.parent.mkdir(mode=0o700);os.chown(op.HTTP.parent,UID,UID);os.chmod(op.HTTP.parent,0o700);os.setxattr(op.HTTP.parent,op.ACL_XATTR,op.acl(proxy,7,1),follow_symlinks=False)
    need(stat.S_IMODE(op.HTTP.parent.stat().st_mode)==0o710 and os.getxattr(op.HTTP.parent,op.ACL_XATTR)==op.acl(proxy,7,1))
    args=runtime_args(op,plan)
    child=subprocess.Popen(args,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    try:
        # Socket creation precedes chmod/ACL and ready marker. Do not fail on
        # that ordinary race; only exact peer-ready state can pass.
        s=wait_ready_socket(op,proxy,child)

        probes(op);need(op.service(bp["caddy_binary_sha256"])==(pid,proxy))
        c=op.inspect_container();need(c is not None and c["Image"]==plan["base_image_id"] and c["State"]["Running"])
        write(RUN/"ready.json",canon({"plan_pin":q["plan_pin"],"container_id":c["Id"],"socket_device":s.st_dev,"socket_inode":s.st_ino}))
        print("EMPLOYEE_SALES_DURABLE_PREVIEW_READY",flush=True);return child.wait()
    except BaseException:
        try:op.stop_exact(plan["base_image_id"])
        except Exception:pass
        raise
    finally:
        if op.inspect_container() is None:cleanup(b,op,auth)
def stop():
    q,b,st,op,p,peer,im,pub,helper=get_state()
    op.stop_exact(q["plan"]["base_image_id"])
def restore_entry(q,b,st,op,p,peer,im,pub,helper):
    # Do not call prior static restore/revoke helpers: sessions and original
    # durable entry are preserved. Reverse only exact new changes.
    if not os.path.lexists(DROP) and not helper.exists(p) and sha(op.config()[0])==q["plan"]["old_caddy_sha256"] and b.command(["systemctl","is-active",b.SERVICE],ok=False).returncode==0:
        b.dbgate(op,p,peer);durable_active(b,st,op,im,pub);b.probes(op)
        print("EMPLOYEE_SALES_ROLLBACK_DURABLE_ENTRY_READY_SESSIONS_PRESERVED",flush=True);return
    b.command(["systemctl","stop",b.SERVICE],timeout=45,ok=False)
    op.stop_exact(im["local_config_id"]);cleanup(b,op,pub)
    helper.rollback(p,q["plan_pin"],raw(STATE/"hba.before"),raw(STATE/"ident.before"))
    old=raw(STATE/"old-Caddyfile");cur,meta=op.config()
    changed=cur!=old
    if changed:
        need(sha(cur)==q["plan"]["new_caddy_sha256"]);op.replace_config(cur,old,meta)
    if os.path.lexists(DROP):
        need(raw(DROP,0o644)==DROP_BODY);DROP.unlink()
    if os.path.lexists(DROP.parent):
        need(DROP.parent.resolve()==DROP.parent and not list(DROP.parent.iterdir()));DROP.parent.rmdir()
    b.command(["systemctl","daemon-reload"]);b.dbgate(op,p,peer)
    op.caddy_binary(st["plan"]["caddy_binary_sha256"])
    if changed or b.command(["systemctl","is-active",op.SERVICE],ok=False).returncode!=0:b.command(["systemctl","restart",op.SERVICE],timeout=45)
    b.command(["systemctl","reset-failed",b.SERVICE]);b.command(["systemctl","start",b.SERVICE],timeout=45)
    for _ in range(90):
        if (b.RUN/"ready.json").is_file():break
        time.sleep(.5)
    durable_active(b,st,op,im,pub);b.probes(op)
    print("EMPLOYEE_SALES_ROLLBACK_DURABLE_ENTRY_READY_SESSIONS_PRESERVED",flush=True)
def transition(v):
    plan,items=collect(v);b,st,op,p,peer,im,pub,auth,files,old,hb,ib,helper=items
    r0=raw(v.review_receipt);pp=sha(canon(plan));need(json.loads(r0)=={"plan":plan,"plan_pin":pp} and v.approved_plan==pp and re.fullmatch(r"[A-Za-z0-9_:-]{10,120}",v.approval_ref))
    ap=sha(canon({"plan":pp,"review":sha(r0),"ref":v.approval_ref}))
    STATE.mkdir(mode=0o700)
    for k,data in files.items():write(STATE/k,data,0o444)
    write(STATE/"employee_sales_durable_operator.py",Path(__file__).read_bytes())
    for k,data in (("old-Caddyfile",old),("hba.before",hb),("ident.before",ib)):write(STATE/k,data)
    q={"format":"WOKKER_EMPLOYEE_SALES_DURABLE_STATE_V1","plan":plan,"plan_pin":pp,"approval_pin":ap};write(STATE/"state.json",canon(q))
    touched=False;entry_stopped=False
    try:
        vh=STATE/"validate-home";vh.mkdir(mode=0o700)
        op.caddy_binary(st["plan"]["caddy_binary_sha256"])
        x=subprocess.run([str(op.CADDY_BIN),"validate","--config",str(STATE/"Caddyfile.employee-sales-pilot"),"--adapter","caddyfile"],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C","HOME":str(vh),"XDG_DATA_HOME":str(vh),"XDG_CONFIG_HOME":str(vh)})
        need(x.returncode==0)
        touched=True;helper.apply(p,pp,hb,ib);peer_proof(p,op,im,peer,plan)
        write(STATE/"directory-peer-applied.json",canon({"format":"EMPLOYEE_SALES_DIRECTORY_PEER_APPLIED_V1","plan_pin":pp,"role":helper.ROLE,"hba_after":plan["hba_after"],"ident_after":plan["ident_after"],"roster_sha256":plan["directory_roster_sha256"],"no_business_writes":True}))
        shadow_check(q,b,st,op,p,peer,im,pub)
        if STATE==SHADOW_STATE:
            helper.rollback(p,pp,hb,ib);b.dbgate(op,p,peer);durable_active(b,st,op,im,pub);b.probes(op)
            write(STATE/"shadow-applied.json",canon({"format":"WOKKER_EMPLOYEE_SALES_SHADOW_ONLY_V1","plan_pin":pp,"role_rolled_back":True,"original_entry_unchanged":True,"no_public_cutover":True}))
            print("EMPLOYEE_SALES_SHADOW_ONLY_HTTPS_UNCHANGED_ROLE_ROLLED_BACK",flush=True);return 0
        entry_stopped=True;b.command(["systemctl","stop",b.SERVICE],timeout=45);op.stop_exact(im["local_config_id"]);cleanup(b,op,auth)
        DROP.parent.mkdir(mode=0o755);os.chmod(DROP.parent,0o755);write(DROP,DROP_BODY,0o644)
        b.command(["systemd-analyze","verify",str(b.UNIT)]);b.command(["systemctl","daemon-reload"])
        cur,meta=op.config();need(cur==old);op.replace_config(old,files["Caddyfile.employee-sales-pilot"],meta)
        b.command(["systemctl","restart",op.SERVICE],timeout=45);b.command(["systemctl","start",b.SERVICE],timeout=45)
        for _ in range(90):
            if (RUN/"ready.json").is_file():break
            time.sleep(.5)
        ready=json.loads(raw(RUN/"ready.json"));need(ready["plan_pin"]==pp)
        c=op.inspect_container();need(c is not None and c["State"]["Running"] and c["Id"]==ready["container_id"])
        need(b.command(["systemctl","is-active",b.SERVICE]).stdout.strip()==b"active" and b.command(["systemctl","is-enabled",b.SERVICE]).stdout.strip()==b"enabled")
        probes(op)
        write(STATE/"applied.json",canon({"format":"EMPLOYEE_SALES_DURABLE_PREVIEW_APPLIED_V1","plan_pin":pp,"session_continuity_preserved":True,"publication_allowed":False,"metrics_qualified":False,"historical_peer_enabled":False,"business_writes":False,"checked_at":datetime.now(timezone.utc).isoformat()}))
    except BaseException as e:
        diagnostic("TRANSITION",e)
        if touched:
            try:
                if not entry_stopped:
                    helper.rollback(p,pp,hb,ib);b.dbgate(op,p,peer)
                    if b.command(["systemctl","is-active",b.SERVICE],ok=False).returncode==0:
                        durable_active(b,st,op,im,pub);b.probes(op)
                        print("HOLD_EMPLOYEE_SALES_SHADOW_ORIGINAL_ENTRY_UNCHANGED",flush=True)
                    else:restore_entry(q,b,st,op,p,peer,im,pub,helper)
                else:restore_entry(q,b,st,op,p,peer,im,pub,helper)
            except BaseException as rollback_error:
                diagnostic("ROLLBACK",rollback_error)
                print("HOLD_EMPLOYEE_SALES_ROLLBACK_UNCERTAIN_NO_SESSION_REVOKE",flush=True)
        else:print("HOLD_EMPLOYEE_SALES_PRECHECK_ORIGINAL_ENTRY_UNCHANGED",flush=True)
        return 78
    print("EMPLOYEE_SALES_DURABLE_HTTPS_PREVIEW_READY_SESSIONS_PRESERVED",flush=True);return 0
def rollback(v):
    q,b,st,op,p,peer,im,pub,helper=get_state(require_drop=False)
    need(v.approved_plan==q["plan_pin"] and v.approved_rollback)
    restore_entry(q,b,st,op,p,peer,im,pub,helper)
def diagnostic(stage,e):
    print("HOLD_EMPLOYEE_SALES_DURABLE_STAGE",stage,type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True)
def main():
    global STATE
    need(os.geteuid()==0);os.umask(0o077)
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","transition","run","stop","rollback","shadow-run"))
    for name in ("source-dir","output-dir","review-receipt","approved-plan","approval-ref"):a.add_argument("--"+name)
    a.add_argument("--approved-rollback",action="store_true");a.add_argument("--shadow-only",action="store_true");v=a.parse_args()
    if v.shadow_only:
        need(v.mode in ("review","transition") and STATE==NORMAL_STATE);STATE=SHADOW_STATE
    if v.mode in ("run","stop","rollback"):need(STATE==NORMAL_STATE)
    return {"review":lambda:review(v),"transition":lambda:transition(v),"run":run,"shadow-run":shadow_run,"stop":stop,"rollback":lambda:rollback(v)}[v.mode]() or 0
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as e:diagnostic("OPERATOR",e);raise SystemExit(78) from None
