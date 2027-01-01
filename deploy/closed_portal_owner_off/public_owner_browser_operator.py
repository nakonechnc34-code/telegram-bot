#!/usr/bin/env python3
"""Root operator: reviewed owner-only public HTTPS pilot; restore exact static 503."""
import argparse
from datetime import datetime,timedelta,timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import tempfile
import time

STATIC=Path("/srv/wokker-maintenance/Caddyfile.public")
STATIC_SHA="87c26ad4fe5848c3f1a95569be14785978d2ae8d3fab00a8955764564ceb4153"
CADDY_SHA="f185d71515c70ed5a89b41e36215082a2e5e5da9deac09a60a13724eb31c113b"
RUNTIME_SHA="73d2e7e252f5aa31790a9a0ddcc5c8cdeb3aa67c208005dd62e76f244815de55"
GUARD_SHA="881cb072a772cf3fac4bea1fe6ccbbf232c9a492d19f8a0c276edd1c12d6d9c5"
PEER_SHA="b2052b8d663815f049cc42abf14d9c5674ae861477ad37dbb863d8c11f24297a"
SERVICE="wokker-maintenance-public.service"
CADDY_BIN=Path("/srv/wokker-maintenance/bin/caddy")
CADDY_BINARY_SHA="43c709fc86caeab63a9fc1677d15868039c4f4eaf3ef4e5c1328f46af799a589"
UNIT=Path("/etc/systemd/system/wokker-maintenance-public.service")
IMAGE_REV="fe1731701356f765082d8f5a2d7401c6d74bf0ab"
IMAGE_TAG="wokker-private-owner-sales-exclusive-off/runtime:"+IMAGE_REV
NAME="wokker-owner-public-browser"
HTTP=Path("/run/wokker-portal-public/portal.sock")
PG="/mnt/wokker-db-secure/socket"
UID=19001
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
    need(c.get("Labels",{}).get("org.wokker.private-owner-sales-exclusive-patch")==IMAGE_REV
         and not c.get("ExposedPorts") and not c.get("Volumes") and c.get("Entrypoint")==["python","-I","-B","/app/deploy/closed_portal_owner_off/launcher.py"])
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
def collect(v):
    p=load_peer(v.peer_helper)
    peer_raw=raw(v.peer_applied);peer=json.loads(peer_raw);plan=peer["plan"]
    need(peer["format"]=="PRIVATE_OWNER_PEER_APPLIED_V1" and peer["result"]=="TWO_PEER_ROLES_VERIFIED_NO_PUBLIC"
         and plan["format"]=="PRIVATE_OWNER_PEER_REVIEW_V2" and peer["plan_pin"]==sha(p.canonical(plan)))
    rt_raw=group_receipt(v.private_receipt);rt=json.loads(rt_raw)
    patch_raw=raw(v.image_receipt);patch=json.loads(patch_raw)
    need(patch["format"]=="PRIVATE_OWNER_SALES_EXCLUSIVE_ROUTE_PATCH_V1" and patch["source_revision"]==IMAGE_REV
         and patch["tag"]==IMAGE_TAG and patch["public_ingress"] is patch["runtime_started"] is False
         and patch["activation"]=="HOLD" and inspect_image()==patch["local_config_id"])
    need(rt["format"]=="WOKKER_OWNER_PRIVATE_RUNTIME_V1" and rt["mode"]=="PRIVATE_OWNER_SMOKE_ONLY"
         and rt["runtime_uid"]==rt["runtime_gid"]==UID and rt["public_ingress"] is rt["module_writes"] is False
         and rt["source_receipt_pin"]==sha(patch_raw) and rt["hba_peer_review_pin"]==peer["plan_pin"]
         and rt["stage_plan_pin"]==plan["stage_plan_pin"] and rt["stage_applied_manifest_pin"]==plan["stage_applied_manifest_pin"]
         and type(rt["owner_uid"]) is int and rt["owner_uid"]>0
         and re.fullmatch(r"[1-9][0-9]{0,19}",rt["target_system_id"]) and type(rt["target_db_oid"]) is int)
    end=datetime.fromisoformat(rt["expires_at"]);need(end.utcoffset() is not None and end-datetime.now(timezone.utc)>timedelta(minutes=2))
    p.verify_roles(True);p.verify_map();need(p.socket_acl()==(p.ACL_AFTER,plan["socket_identity"]))
    need(p.sha(p.config(p.HBA)[0])==plan["hba_after"] and p.sha(p.config(p.IDENT)[0])==plan["ident_after"])
    q="SELECT current_setting('port')='55432' AND current_setting('listen_addresses')='' AND current_setting('unix_socket_directories')='"+PG+"' AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL AND (SELECT system_identifier::text FROM pg_control_system())='"+rt["target_system_id"]+"' AND (SELECT oid::bigint FROM pg_database WHERE datname=current_database())="+str(rt["target_db_oid"])+";"
    need(p.pg(q)=="t")
    need(p.pg("SELECT count(*) FROM central_pilot.owner_binding WHERE active AND user_id="+str(rt["owner_uid"])+";")=="1")
    need(p.pg("SELECT count(*) FROM central_pilot.web_sessions;")=="0")
    need(not os.path.lexists("/run/wokker-portal-owner-pilot/portal.sock") and inspect_container() is None and not os.path.lexists(HTTP.parent))
    old,meta=config();need(sha(old)==STATIC_SHA);service(v.caddy_binary_sha256)
    cand=raw(v.caddy_candidate);runtime=raw(v.runtime_source);guard=raw(v.guard_source)
    need(sha(cand)==CADDY_SHA and sha(runtime)==RUNTIME_SHA and sha(guard)==GUARD_SHA)
    result={"format":"WOKKER_OWNER_PUBLIC_BROWSER_REVIEW_V1","scope":"OWNER_LOGIN_ONLY_PUBLIC_HTTPS_NO_SALES_NO_MODULE_WRITES",
       "peer_receipt_sha256":sha(peer_raw),"private_runtime_receipt_sha256":sha(rt_raw),"image_receipt_sha256":sha(patch_raw),
       "image_id":patch["local_config_id"],"old_caddy_sha256":STATIC_SHA,"new_caddy_sha256":CADDY_SHA,
       "runtime_source_sha256":RUNTIME_SHA,"guard_source_sha256":GUARD_SHA,"caddy_binary_sha256":v.caddy_binary_sha256,"unit_sha256":sha(command(["systemctl","cat",SERVICE])),
       "private_runtime_expires_at":rt["expires_at"],"public_scope":True,"sales_public":False,"module_writes":False}
    return result,(p,rt,end,old,meta,cand,runtime,guard)
def probe(path,report=False):
    # Local TLS verification against actual hostname/certificate, no cookie/body input.
    with tempfile.TemporaryDirectory() as d:
        body=Path(d)/"body";headers=Path(d)/"headers"
        code=command(["curl","--noproxy","*","--silent","--show-error","--max-time","8","--resolve","wokkeruser.ru:443:127.0.0.1",
                      "-D",str(headers),"-o",str(body),"-w","%{http_code}","https://wokkeruser.ru"+path],timeout=12).decode()
        h=headers.read_bytes().lower();b=body.read_bytes()
        if report:
            print("PUBLIC_ANON_PROBE",path,code if re.fullmatch(r"[1-5][0-9]{2}",code) else "INVALID",
                "NO_COOKIE="+str(b"set-cookie:" not in h),
                "LOGIN_FORM="+str(b'<form id="login" method="post" action="/api/portal/login">' in b),
                "WORKSPACE_HIDDEN="+str(b'<section id="workspace" hidden' in b),
                "NO_TURNOVER="+str(b'"turnover"' not in b),flush=True)
        need(re.fullmatch(r"[1-5][0-9]{2}",code) and len(b)<=1000000 and b"set-cookie:" not in h)
        return int(code),b
def static_probe():
    code,b=probe("/")
    need(code==503 and b==Path("/srv/wokker-maintenance/current/index.html").read_bytes())
def review(v):
    result,_=collect(v)
    out=rootdir(v.output_dir,True);pp=sha(canon(result))
    save(out/"review.json",canon({"plan":result,"plan_pin":pp}))
    print("PUBLIC_OWNER_BROWSER_REVIEW_OK_NO_CHANGES",pp)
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
def revoke(p,uid):
    need(type(uid) is int and uid>0)
    # Only new isolated owner pilot sessions. No legacy/public session table or credential change.
    need(p.pg("SELECT count(*)=0 FROM central_pilot.web_sessions WHERE user_id<>"+str(uid)+";")=="t")
    p.pg("BEGIN; SET LOCAL ROLE wokker_native_pilot_session; DELETE FROM central_pilot.web_sessions WHERE user_id="+str(uid)+"; COMMIT;")
    need(p.pg("SELECT count(*)=0 FROM central_pilot.web_sessions;")=="t")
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
def rollback(p,rt,old,meta,image_id,binary_sha):
    ok=True
    for action in (lambda:stop_exact(image_id),lambda:restore(old,meta,binary_sha),lambda:revoke(p,rt["owner_uid"]),cleanup_public_dir):
        try:action()
        except BaseException:ok=False
    return ok
def install(v):
    out=rootdir(v.output_dir,True)
    reviewed=raw(v.review_receipt);r=json.loads(reviewed);result,items=collect(v)
    p,rt,end,old,meta,cand,runtime,guard=items
    planpin=sha(canon(result));need(r=={"plan":result,"plan_pin":planpin} and v.approved_plan==planpin and v.approval_ref and len(v.approval_ref)<200)
    save(out/"old-Caddyfile",old);save(out/"candidate-Caddyfile",cand)
    save(out/"public_owner_runtime.py",runtime,0o444);save(out/"public_proxy_guard_off.py",guard,0o444)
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
        now=datetime.now(timezone.utc);expires=min(end,now+timedelta(minutes=20));need(expires-now>timedelta(minutes=1))
        receipt={"format":"WOKKER_OWNER_PUBLIC_BROWSER_PILOT_V1","mode":"OWNER_LOGIN_ONLY_PUBLIC_HTTPS",
          "owner_uid":rt["owner_uid"],"runtime_uid":UID,"runtime_gid":UID,"proxy_uid":proxy_uid,
          "private_runtime_receipt_sha256":result["private_runtime_receipt_sha256"],"runtime_source_sha256":RUNTIME_SHA,
          "guard_source_sha256":GUARD_SHA,"caddy_config_sha256":CADDY_SHA,"public_approval_pin":approval,
          "created_at":now.isoformat(),"expires_at":expires.isoformat(),"public_ingress":True,"sales_public":False,"module_writes":False}
        rd=out/"public-receipt";rd.mkdir(mode=0o750);os.chown(rd,0,UID);os.chmod(rd,0o750)
        save(rd/"public.json",canon(receipt),0o440,UID)
        phase="owner_runtime"
        mounts=[PG+":"+PG+":ro",str(Path(v.private_receipt).parent)+":/run/wokker-owner-receipt:ro",
            str(rd)+":/run/wokker-public-receipt:ro",str(HTTP.parent)+":"+str(HTTP.parent)+":rw",
            str(out/"public_owner_runtime.py")+":/run/public_owner_runtime.py:ro",
            str(out/"public_proxy_guard_off.py")+":/run/public_proxy_guard_off.py:ro"]
        args=["run","--rm","-d","--name",NAME,"--network","none","--read-only","--cap-drop","ALL",
              "--security-opt","no-new-privileges=true","--user","19001:19001","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m",
              "--memory","512m","--cpus","1","--pids-limit","64"]
        for mount in mounts:args+=["-v",mount]
        args+=["--entrypoint","python",result["image_id"],"-I","-B","/run/public_owner_runtime.py",
               "--private-receipt","/run/wokker-owner-receipt/runtime.json","--public-receipt","/run/wokker-public-receipt/public.json"]
        docker(args,timeout=45)
        for _ in range(30):
            c=inspect_container();need(c is not None and c["State"]["Running"])
            if HTTP.exists():break
            time.sleep(0.5)
        s=HTTP.lstat()
        need(stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o660
             and os.getxattr(HTTP,ACL_XATTR)==acl(proxy_uid,6,6))
        need(b"PUBLIC_OWNER_LOGIN_ONLY_UNIX_PROXY_READY" in docker(["logs",NAME]))
        phase="https_anon_scope"
        code,body=probe("/",report=True)
        need(code==200 and b'<form id="login" method="post" action="/api/portal/login">' in body
             and b'<section id="workspace" hidden' in body and b'"turnover"' not in body)
        for path,expected in (("/api/portal/session",401),("/api/portal/workspace",401),("/sales",404),
                              ("/api/portal/closed/sales/revenue-preview",404),("/admin",404)):
            need(probe(path,report=True)[0]==expected)
        need(service(result["caddy_binary_sha256"])==(pid,proxy_uid))
        save(out/"applied.json",canon({"format":"WOKKER_OWNER_PUBLIC_BROWSER_APPLIED_V1","plan_pin":planpin,
             "approval_pin":approval,"image_id":result["image_id"],"expires_at":expires.isoformat(),"public_scope":"OWNER_LOGIN_ONLY_NO_SALES",
             "private_runtime_receipt_sha256":result["private_runtime_receipt_sha256"],"public_receipt_sha256":sha(canon(receipt)),
             "socket_device":s.st_dev,"socket_inode":s.st_ino}))
    except BaseException:
        print("PUBLIC_OWNER_INSTALL_HOLD",phase,"STATIC_RESTORED" if rollback(p,rt,old,meta,result["image_id"],result["caddy_binary_sha256"]) else "ROLLBACK_REVIEW_REQUIRED")
        return 78
    print("PUBLIC_OWNER_HTTPS_LOGIN_ONLY_READY https://wokkeruser.ru/")
    return 0
def revert(v):
    need(v.approved_revert)
    out=rootdir(v.output_dir);p=load_peer(v.peer_helper)
    r=json.loads(raw(v.review_receipt));plan=r["plan"];pp=r["plan_pin"]
    need(pp==sha(canon(plan))==v.approved_plan and plan["scope"]=="OWNER_LOGIN_ONLY_PUBLIC_HTTPS_NO_SALES_NO_MODULE_WRITES")
    pending=json.loads(raw(out/"pending.json"))
    need(pending["plan_pin"]==pp and pending["image_id"]==plan["image_id"])
    rt_raw=group_receipt(v.private_receipt);rt=json.loads(rt_raw)
    need(sha(rt_raw)==plan["private_runtime_receipt_sha256"] and type(rt["owner_uid"]) is int and rt["owner_uid"]>0)
    old=raw(out/"old-Caddyfile");need(sha(old)==STATIC_SHA)
    _current,meta=config()
    need(rollback(p,rt,old,meta,plan["image_id"],plan["caddy_binary_sha256"]))
    print("PUBLIC_OWNER_PILOT_CLOSED_STATIC_503_RESTORED_PRIVATE_SESSIONS_ZERO")
def main():
    need(os.geteuid()==0);os.umask(0o077)
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","install","revert"))
    for name in ("peer-helper","peer-applied","private-receipt","image-receipt","caddy-candidate","runtime-source","guard-source",
                 "output-dir","review-receipt","approved-plan","approval-ref","caddy-binary-sha256"):
        a.add_argument("--"+name)
    a.add_argument("--approved-revert",action="store_true");v=a.parse_args()
    try:return {"review":review,"install":install,"revert":revert}[v.mode](v) or 0
    except Exception:print("HOLD_PUBLIC_OWNER_BROWSER_OPERATOR");return 78
if __name__=="__main__":raise SystemExit(main())
