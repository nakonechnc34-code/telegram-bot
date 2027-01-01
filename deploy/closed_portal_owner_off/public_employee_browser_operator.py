#!/usr/bin/env python3
"""Root operator: reviewed existing employee entry only; restore static 503."""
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
import struct
import subprocess
import tempfile
import time

STATIC=Path("/srv/wokker-maintenance/Caddyfile.public")
STATIC_SHA="87c26ad4fe5848c3f1a95569be14785978d2ae8d3fab00a8955764564ceb4153"
CADDY_SHA="8dd844fdec575c7dcff90cd0a65edb2f08bfb2a67eef78ebf09bbdb52163cdec"
RUNTIME_SHA="a357cc3e42877798a7d1c04f494b5974034e81354440facce935c3ecaa0e2314"
GUARD_SHA="881cb072a772cf3fac4bea1fe6ccbbf232c9a492d19f8a0c276edd1c12d6d9c5"
PEER_SHA="06b23044a12426b310f3832ecf9657010c5f3f95be29a25ad8079a035c6efcf8"
SERVICE="wokker-maintenance-public.service"
CADDY_BIN=Path("/srv/wokker-maintenance/bin/caddy")
CADDY_BINARY_SHA="43c709fc86caeab63a9fc1677d15868039c4f4eaf3ef4e5c1328f46af799a589"
UNIT=Path("/etc/systemd/system/wokker-maintenance-public.service")
IMAGE_REV="9be3d15a08e1ec8b060dea4a5e7b06d691ab5409"
IMAGE_TAG="wokker-private-employee-off/runtime:"+IMAGE_REV
NAME="wokker-employee-public-browser"
HTTP=Path("/run/wokker-employee-public/portal.sock")
PG="/mnt/wokker-db-secure/socket"
UID=19002
ACL_XATTR="system.posix_acl_access"
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def pin(v):return isinstance(v,str) and bool(re.fullmatch(r"[a-f0-9]{64}",v)) and v!="0"*64
def rootdir(path,empty=False):
    q=Path(path);s=q.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700)
    if empty:need(not list(q.iterdir()))
    return q
def raw(path,mode=0o600,gid=None,limit=1000000):
    q=Path(path);need(q.is_absolute() and q.resolve()==q)
    fd=os.open(q,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==mode
           and (gid is None or s.st_gid==gid) and 0<s.st_size<=limit and s.st_nlink==1)
        b=f.read(limit+1);need(len(b)==s.st_size);return b
def save(path,data,mode=0o600,gid=None):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as f:
        if gid is not None:os.fchown(f.fileno(),0,gid)
        os.fchmod(f.fileno(),mode);f.write(data);f.flush();os.fsync(f.fileno())
def command(argv,timeout=30,missing=False):
    r=subprocess.run(argv,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,
        env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C","PGPASSFILE":"/dev/null","PGCONNECT_TIMEOUT":"3"})
    if missing and r.returncode:return None
    need(r.returncode==0);return r.stdout
def docker(args,timeout=45,missing=False):
    return command(["/usr/bin/docker","--host","unix:///var/run/docker.sock"]+args,timeout,missing)
def inspect_image():
    r=json.loads(docker(["image","inspect",IMAGE_TAG]));need(type(r)is list and len(r)==1)
    v=r[0];c=v["Config"]
    need(c.get("Labels",{}).get("org.wokker.private-employee-overlay")==IMAGE_REV
         and c.get("User")=="19002:19002" and not c.get("ExposedPorts") and not c.get("Volumes") and c.get("Entrypoint")==["python","-I","-B","/app/deploy/closed_portal_owner_off/private_employee_launcher.py"])
    return v["Id"]
def inspect_container():
    r=docker(["container","inspect",NAME],missing=True)
    if r is None:return None
    v=json.loads(r);need(type(v)is list and len(v)==1);return v[0]
def caddy_binary(expected):
    need(expected==CADDY_BINARY_SHA and CADDY_BIN.resolve()==CADDY_BIN)
    for d in CADDY_BIN.parents:
        st=d.lstat();need(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022)
    fd=os.open(CADDY_BIN,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022
             and st.st_mode&0o100 and st.st_nlink==1 and 1_000_000<st.st_size<100_000_000)
        h=hashlib.sha256()
        while True:
            chunk=f.read(1024*1024)
            if not chunk:break
            h.update(chunk)
        need(h.hexdigest()==expected)
    need(re.match(r"^v?2\.6\.2(?:\s|$)",command([str(CADDY_BIN),"version"]).decode()) is not None)
    return st
def service(expected):
    binary=caddy_binary(expected)
    out=command(["systemctl","show",SERVICE,"-p","Id","-p","ActiveState","-p","DynamicUser","-p","User","-p","MainPID","-p","ExecStart","-p","FragmentPath"]).decode()
    d=dict(x.split("=",1) for x in out.splitlines() if "=" in x)
    need(d["Id"]==SERVICE and d["ActiveState"]=="active" and d["DynamicUser"]=="yes"
         and d["User"]=="wokker-maint" and str(STATIC) in d["ExecStart"] and str(CADDY_BIN) in d["ExecStart"] and d["FragmentPath"]==str(UNIT))
    pid=int(d["MainPID"]);need(pid>0)
    exe=Path("/proc/"+str(pid)+"/exe");need(exe.resolve()==CADDY_BIN)
    actual=exe.stat();need((actual.st_dev,actual.st_ino)==(binary.st_dev,binary.st_ino))
    status=Path("/proc/"+str(pid)+"/status").read_text()
    u=re.search(r"^Uid:\s+([0-9]+)\s+([0-9]+)\s+([0-9]+)\s+([0-9]+)",status,re.M)
    need(u is not None and len(set(u.groups()))==1)
    uid=int(u.group(1));need(0<uid<2**32-1 and uid!=UID)
    return pid,uid
def config():
    need(STATIC.resolve()==STATIC)
    fd=os.open(STATIC,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and s.st_nlink==1 and 0<s.st_size<100000)
        return f.read(),s
def replace_config(old,new,meta):
    current,s=config()
    need(current==old and (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode))==(meta.st_uid,meta.st_gid,stat.S_IMODE(meta.st_mode)))
    fd,tmp=tempfile.mkstemp(prefix=".wokker-public-",dir=STATIC.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchown(f.fileno(),meta.st_uid,meta.st_gid);os.fchmod(f.fileno(),stat.S_IMODE(meta.st_mode))
            f.write(new);f.flush();os.fsync(f.fileno())
        need(config()[0]==old);os.replace(tmp,STATIC)
        d=os.open(STATIC.parent,os.O_DIRECTORY);os.fsync(d);os.close(d)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def load_peer(path):
    need(sha(raw(path))==PEER_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_peer",path)
    p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p);return p
def group_receipt(path):
    q=Path(path);d=q.parent.lstat()
    need(stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o750)
    return raw(q,0o440,UID)
def acl(uid,owner,peer):
    return struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,n) for tag,perm,n in (
      (1,owner,0xffffffff),(2,peer,uid),(4,0,0xffffffff),(16,peer,0xffffffff),(32,0,0xffffffff)))
def verify_function_bodies(p):
    for name,sig,body in (("login_lookup","text","02098d8065031c21c002fce19f8400352e78c2f8f0b327da89c15465e4d7d7ee"),("rotate_session","bigint,text,text,text","68762374f9e38fbfe62a55992fb7e15893fb2fd9439a8d2660e350ac54560642"),("resolve_session","text","51ee2774e1648dd60836854e0dcd13c0a0a82afd6ed26087058d67c0743dd127"),("logout_session","text","5dc0a370e46fc8178a59a8b1f4c6bc208e71ad3e7357e9aba2f2e30f9a51c3fc"),("revoke_changed_staff","","85584b39860b4403372e90bd546b6ecfbfbdc9355d34ba5e5776967905c60561")):
        need(p.pg("SELECT prosecdef AND proconfig=ARRAY['search_path=pg_catalog'] AND encode(sha256(convert_to(prosrc,'UTF8')),'hex')='"+body+"' FROM pg_proc WHERE oid='central_employee."+name+"("+sig+")'::regprocedure;")=="t")
def collect(v):
    p=load_peer(v.peer_helper);pr=raw(v.peer_applied);peer=json.loads(pr);plan=peer["plan"]
    im=raw(v.image_receipt);img=json.loads(im)
    need(peer["format"]=="PRIVATE_EMPLOYEE_PEER_APPLIED_V1" and peer["result"]=="TWO_PEER_ROLES_VERIFIED_NO_PUBLIC"
       and peer["plan_pin"]==sha(p.canonical(plan)) and plan["format"]=="PRIVATE_EMPLOYEE_PEER_REVIEW_V1"
       and plan["uid"]==plan["gid"]==UID and plan["public_ingress"] is False
       and plan["overlay_receipt_sha256"]==sha(im) and plan["image_id"]==img["local_config_id"])
    need(img["format"]=="PRIVATE_EMPLOYEE_OVERLAY_BUILD_ONLY_V1" and img["source_revision"]==IMAGE_REV
       and img["tag"]==IMAGE_TAG and img["public_ingress"] is img["runtime_started"] is False
       and img["activation"]=="HOLD" and inspect_image()==img["local_config_id"])
    p.verify_roles(True);p.verify_map();verify_function_bodies(p);need(p.socket_acl()==(p.ACL_AFTER,plan["socket_identity"]))
    need(p.sha(p.config(p.HBA)[0])==plan["hba_after"] and p.sha(p.config(p.IDENT)[0])==plan["ident_after"])
    ident=plan["identity"];need(re.fullmatch(r"[1-9][0-9]{0,19}",ident["target_system_id"]) and type(ident["target_db_oid"])is int and ident["target_data_dir"]=="/mnt/wokker-db-secure/pgdata")
    q="SELECT current_setting('port')='55432' AND current_setting('listen_addresses')='' AND current_setting('unix_socket_directories')='"+PG+"' AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL AND (SELECT system_identifier::text FROM pg_control_system())='"+ident["target_system_id"]+"' AND (SELECT oid::bigint FROM pg_database WHERE datname=current_database())="+str(ident["target_db_oid"])+";"
    need(p.pg(q)=="t")
    need(p.pg("SELECT count(*) FROM central_employee.web_sessions; SELECT count(*) FROM central_pilot.web_sessions;")=="0\n0")
    need(not os.path.lexists("/run/wokker-portal-owner-pilot/portal.sock") and not os.path.lexists("/run/wokker-portal-public/portal.sock")
         and inspect_container() is None and not os.path.lexists(HTTP.parent))
    old,meta=config();need(sha(old)==STATIC_SHA);service(v.caddy_binary_sha256)
    cand=raw(v.caddy_candidate);runtime=raw(v.runtime_source);guard=raw(v.guard_source)
    need(sha(cand)==CADDY_SHA and sha(runtime)==RUNTIME_SHA and sha(guard)==GUARD_SHA)
    result={"format":"WOKKER_EMPLOYEE_PUBLIC_BROWSER_REVIEW_V1","scope":"EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES_NO_MODULE_WRITES",
       "peer_receipt_sha256":sha(pr),"image_receipt_sha256":sha(im),"peer_plan_pin":peer["plan_pin"],
       "image_id":img["local_config_id"],"old_caddy_sha256":STATIC_SHA,"new_caddy_sha256":CADDY_SHA,
       "runtime_source_sha256":RUNTIME_SHA,"guard_source_sha256":GUARD_SHA,"unit_sha256":sha(command(["systemctl","cat",SERVICE])),
       "caddy_binary_sha256":v.caddy_binary_sha256,"public_scope":True,"sales_public":False,"module_writes":False}
    return result,(p,plan,old,meta,cand,runtime,guard)
def exact_location(headers,expected):
    # curl -D returns raw CRLF header blocks. A single exact relative
    # Location is required; do not follow redirects or accept absolutes.
    values=[]
    for line in headers.splitlines():
        key,sep,value=line.partition(b":")
        if sep and key.lower()==b"location":values.append(value.strip(b" \t"))
    return expected=="/mobile" and values==[expected.encode("ascii")]
def probe(path,report=False,mobile=False,location=None):
    # Local TLS verification against actual hostname/certificate, no cookie/body input.
    with tempfile.TemporaryDirectory() as d:
        body=Path(d)/"body";headers=Path(d)/"headers"
        code=command(["curl","--noproxy","*","--silent","--show-error","--max-time","8","--resolve","wokkeruser.ru:443:127.0.0.1",
                      "-D",str(headers),"-o",str(body),"-w","%{http_code}","-A","Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)" if mobile else "Mozilla/5.0 Desktop","https://wokkeruser.ru"+path],timeout=12).decode()
        headers_raw=headers.read_bytes();h=headers_raw.lower();b=body.read_bytes()
        if report:
            print("PUBLIC_ANON_PROBE",path,code if re.fullmatch(r"[1-5][0-9]{2}",code) else "INVALID",
                "NO_COOKIE="+str(b"set-cookie:" not in h),
                "LOGIN_FORM="+str(b'<form id="login" method="post" action="/api/portal/login">' in b),
                "WORKSPACE_HIDDEN="+str(b'<section id="workspace" hidden' in b),
                "MOBILE_LOGIN_FORM="+str(b'id="login" method="post" action="/api/portal/mobile/login"' in b),
                "MOBILE_WORKSPACE_HIDDEN="+str(b'id="workspace" hidden' in b),
                "NO_TURNOVER="+str(b'"turnover"' not in b),flush=True)
        need(re.fullmatch(r"[1-5][0-9]{2}",code) and len(b)<=1000000 and b"set-cookie:" not in h)
        if location is not None:
            same=exact_location(headers_raw,location)
            if report:print("PUBLIC_ANON_LOCATION_EXACT",same,flush=True)
            need(same)
        return int(code),b
def static_probe():
    code,b=probe("/")
    need(code==503 and b==Path("/srv/wokker-maintenance/current/index.html").read_bytes())
def review(v):
    result,_=collect(v)
    out=rootdir(v.output_dir,True);pp=sha(canon(result))
    save(out/"review.json",canon({"plan":result,"plan_pin":pp}))
    print("PUBLIC_EMPLOYEE_BROWSER_REVIEW_OK_NO_CHANGES",pp)
def stop_exact(image_id):
    c=inspect_container()
    if c is None:return
    need(c["Image"]==image_id and c["HostConfig"]["NetworkMode"]=="none"
         and c["Config"]["Entrypoint"]==["python"] and c["Name"]=="/"+NAME)
    if c["State"]["Running"]:docker(["kill","--signal","INT",NAME],timeout=15)
    for _ in range(20):
        if inspect_container() is None:return
        time.sleep(0.5)
    c=inspect_container();need(c is not None and not c["State"]["Running"] and c["Image"]==image_id)
    docker(["rm",NAME]);need(inspect_container() is None)
def revoke(p):
    # This isolated table started empty; revoke only sessions created by the public employee pilot.
    p.pg("BEGIN; DELETE FROM central_employee.web_sessions; COMMIT;")
    need(p.pg("SELECT count(*) FROM central_employee.web_sessions;")=="0")
def restore(old,meta,binary_sha):
    cur,_=config()
    if cur!=old:
        need(sha(cur)==CADDY_SHA);replace_config(cur,old,meta)
        caddy_binary(binary_sha);command(["systemctl","restart",SERVICE],timeout=45)
    service(binary_sha);static_probe()
def cleanup_public_dir():
    if not os.path.lexists(HTTP.parent):return
    d=HTTP.parent.lstat()
    need(HTTP.parent.resolve()==HTTP.parent and stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==UID
         and stat.S_IMODE(d.st_mode) in (0o700,0o710) and not list(HTTP.parent.iterdir()))
    HTTP.parent.rmdir()
def rollback(p,old,meta,image_id,binary_sha):
    ok=True
    for action in (lambda:stop_exact(image_id),lambda:restore(old,meta,binary_sha),lambda:revoke(p),cleanup_public_dir):
        try:action()
        except BaseException:ok=False
    return ok
def install(v):
    out=rootdir(v.output_dir,True)
    reviewed=raw(v.review_receipt);r=json.loads(reviewed);result,items=collect(v)
    p,peerplan,old,meta,cand,runtime,guard=items
    planpin=sha(canon(result));need(r=={"plan":result,"plan_pin":planpin} and v.approved_plan==planpin and v.approval_ref and len(v.approval_ref)<200)
    save(out/"old-Caddyfile",old);save(out/"candidate-Caddyfile",cand)
    save(out/"public_employee_runtime.py",runtime,0o444);save(out/"public_proxy_guard_off.py",guard,0o444)
    approval=sha(canon({"plan":planpin,"review":sha(reviewed),"ref":v.approval_ref}))
    save(out/"pending.json",canon({"plan_pin":planpin,"approval_pin":approval,"image_id":result["image_id"],"status":"PENDING"}))
    phase="caddy_validate"
    try:
        vh=out/"validate-home";vh.mkdir(mode=0o700)
        checked=subprocess.run([str(CADDY_BIN),"validate","--config",str(out/"candidate-Caddyfile"),"--adapter","caddyfile"],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C","HOME":str(vh),"XDG_DATA_HOME":str(vh),"XDG_CONFIG_HOME":str(vh)})
        need(checked.returncode==0)
        phase="caddy_swap"
        replace_config(old,cand,meta);caddy_binary(result["caddy_binary_sha256"]);command(["systemctl","restart",SERVICE],timeout=45)
        pid,proxy_uid=service(result["caddy_binary_sha256"]);static_probe()
        phase="public_receipt_socket_acl"
        HTTP.parent.mkdir(mode=0o700);os.chown(HTTP.parent,UID,UID);os.chmod(HTTP.parent,0o700)
        os.setxattr(HTTP.parent,ACL_XATTR,acl(proxy_uid,7,1),follow_symlinks=False)
        need(stat.S_IMODE(HTTP.parent.stat().st_mode)==0o710 and os.getxattr(HTTP.parent,ACL_XATTR)==acl(proxy_uid,7,1))
        now=datetime.now(timezone.utc);expires=now+timedelta(minutes=20)
        receipt={"format":"WOKKER_EMPLOYEE_PUBLIC_BROWSER_PILOT_V1","mode":"EXISTING_EMPLOYEE_ENTRY_ONLY","runtime_uid":UID,"runtime_gid":UID,"proxy_uid":proxy_uid,
          "session_secret":secrets.token_hex(32),"peer_receipt_sha256":result["peer_receipt_sha256"],"image_receipt_sha256":result["image_receipt_sha256"],
          "runtime_source_sha256":RUNTIME_SHA,"guard_source_sha256":GUARD_SHA,"caddy_config_sha256":CADDY_SHA,"public_approval_pin":approval,
          "target_db_oid":peerplan["identity"]["target_db_oid"],"socket_identity":peerplan["socket_identity"],
          "created_at":now.isoformat(),"expires_at":expires.isoformat(),"public_ingress":True,"sales_public":False,"module_writes":False}
        rd=out/"public-receipt";rd.mkdir(mode=0o750);os.chown(rd,0,UID);os.chmod(rd,0o750)
        save(rd/"public.json",canon(receipt),0o440,UID)
        phase="employee_runtime"
        mounts=[PG+":"+PG+":ro",str(rd)+":/run/wokker-employee-receipt:ro",str(HTTP.parent)+":"+str(HTTP.parent)+":rw",
            str(out/"public_employee_runtime.py")+":/run/public_employee_runtime.py:ro",
            str(out/"public_proxy_guard_off.py")+":/run/public_proxy_guard_off.py:ro"]
        args=["run","--rm","-d","--name",NAME,"--network","none","--read-only","--cap-drop","ALL",
              "--security-opt","no-new-privileges=true","--user","19002:19002","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m",
              "--memory","512m","--cpus","1","--pids-limit","64"]
        for mount in mounts:args+=["-v",mount]
        args+=["--entrypoint","python",result["image_id"],"-I","-B","/run/public_employee_runtime.py",
               "--receipt","/run/wokker-employee-receipt/public.json"]
        docker(args,timeout=45)
        for _ in range(30):
            c=inspect_container();need(c is not None and c["State"]["Running"])
            if HTTP.exists():break
            time.sleep(0.5)
        s=HTTP.lstat()
        need(stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o660
             and os.getxattr(HTTP,ACL_XATTR)==acl(proxy_uid,6,6))
        need(b"PUBLIC_EMPLOYEE_ENTRY_ONLY_UNIX_PROXY_READY" in docker(["logs",NAME]))
        phase="https_anon_scope"
        code,body=probe("/",report=True)
        need(code==200 and b'<form id="login" method="post" action="/api/portal/login">' in body
             and b'<section id="workspace" hidden' in body and b'"turnover"' not in body)
        code,body=probe("/mobile",report=True,mobile=True)
        need(code==200 and b'id="login" method="post" action="/api/portal/mobile/login"' in body
             and b'id="workspace" hidden' in body and b'"turnover"' not in body)
        need(probe("/",report=True,mobile=True,location="/mobile")[0]==303)
        for path,expected in (("/api/portal/session",401),("/api/portal/workspace",401),("/api/portal/mobile/workspace",401),
                              ("/sales",404),("/sales/mobile",404),("/api/portal/closed/sales/revenue-preview",404),("/admin",404)):
            need(probe(path,report=True)[0]==expected)
        need(service(result["caddy_binary_sha256"])==(pid,proxy_uid))
        save(out/"applied.json",canon({"format":"WOKKER_EMPLOYEE_PUBLIC_BROWSER_APPLIED_V1","plan_pin":planpin,
             "approval_pin":approval,"image_id":result["image_id"],"expires_at":expires.isoformat(),"public_scope":"EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES",
             "peer_receipt_sha256":result["peer_receipt_sha256"],"public_receipt_sha256":sha(canon(receipt)),
             "socket_device":s.st_dev,"socket_inode":s.st_ino}))
    except BaseException:
        print("PUBLIC_EMPLOYEE_INSTALL_HOLD",phase,"STATIC_RESTORED" if rollback(p,old,meta,result["image_id"],result["caddy_binary_sha256"]) else "ROLLBACK_REVIEW_REQUIRED")
        return 78
    print("PUBLIC_EMPLOYEE_HTTPS_ENTRY_ONLY_READY https://wokkeruser.ru/")
    return 0
def revert(v):
    need(v.approved_revert)
    out=rootdir(v.output_dir);p=load_peer(v.peer_helper)
    r=json.loads(raw(v.review_receipt));plan=r["plan"];pp=r["plan_pin"]
    need(pp==sha(canon(plan))==v.approved_plan and plan["scope"]=="EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES_NO_MODULE_WRITES")
    pending=json.loads(raw(out/"pending.json"));need(pending["plan_pin"]==pp and pending["image_id"]==plan["image_id"])
    pr=raw(v.peer_applied);peer=json.loads(pr);need(sha(pr)==plan["peer_receipt_sha256"] and peer["plan_pin"]==plan["peer_plan_pin"])
    ident=peer["plan"]["identity"]
    need(re.fullmatch(r"[1-9][0-9]{0,19}",ident["target_system_id"]) and type(ident["target_db_oid"])is int)
    need(p.pg("SELECT (SELECT system_identifier::text FROM pg_control_system())='"+ident["target_system_id"]+"' AND (SELECT oid::bigint FROM pg_database WHERE datname=current_database())="+str(ident["target_db_oid"])+" AND current_setting('port')='55432' AND inet_server_addr() IS NULL;")=="t")
    old=raw(out/"old-Caddyfile");need(sha(old)==STATIC_SHA)
    _current,meta=config()
    need(rollback(p,old,meta,plan["image_id"],plan["caddy_binary_sha256"]))
    print("PUBLIC_EMPLOYEE_PILOT_CLOSED_STATIC_503_RESTORED_ISOLATED_SESSIONS_ZERO")
def main():
    need(os.geteuid()==0);os.umask(0o077)
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","install","revert"))
    for name in ("peer-helper","peer-applied","image-receipt","caddy-candidate","runtime-source","guard-source",
                 "output-dir","review-receipt","approved-plan","approval-ref","caddy-binary-sha256"):
        a.add_argument("--"+name)
    a.add_argument("--approved-revert",action="store_true");v=a.parse_args()
    try:return {"review":review,"install":install,"revert":revert}[v.mode](v) or 0
    except Exception:print("HOLD_PUBLIC_EMPLOYEE_BROWSER_OPERATOR");return 78
if __name__=="__main__":raise SystemExit(main())
