"""Current V3 native Sales button asset shadow only. No public switch/DB/provider writes."""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess,traceback
from pathlib import Path
V3=Path("/mnt/wokker-db-secure/employee-sales-durable-v3/employee_sales_durable_operator.py")
V3_SHA="2f53c185441295b2082d5f168051ed24b2f0c9d94da282bbe678c2c5c0f5f478"
ASSET_SHA="bbb7b0555758b5ef33f08005b36395a34434550e84c10bdaf1d846b394d2c03d"
UID=19002
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def module():
    need(V3.resolve()==V3 and V3.stat().st_uid==0 and stat.S_IMODE(V3.stat().st_mode)==0o600 and sha(V3.read_bytes())==V3_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_v3_sales",V3)
    v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v);return v
def add_asset(args,asset):
    need(args.count("--entrypoint")==1)
    i=args.index("--entrypoint")
    return args[:i]+["-v",str(asset)+":/app/frontend/portal-module-launch.js:ro"]+args[i:]
def current(v):
    q,b,st,op,p,peer,im,pub,h=v.get_state();plan=q["plan"]
    v.active_db(q,b,st,op,p,peer,im,h)
    need(v.sha(op.config()[0])==plan["new_caddy_sha256"] and v.preview()[0]==plan["preview_sha256"] and v.roster(p,v.preview()[1])==plan["directory_roster_sha256"])
    need(b.command(["systemctl","is-active",b.SERVICE]).stdout.strip()==b"active" and b.command(["systemctl","is-enabled",b.SERVICE]).stdout.strip()==b"enabled")
    ready=json.loads(v.raw(v.RUN/"ready.json"));auth=json.loads(v.raw(v.RUN/"auth.json",0o440,UID));sales=json.loads(v.raw(v.RUN/"sales.json",0o440,UID))
    c=op.inspect_container();need(c is not None and c["State"]["Running"] and c["Image"]==im["local_config_id"] and c["Id"]==ready["container_id"] and ready["plan_pin"]==q["plan_pin"])
    need(auth["session_secret"]==pub["session_secret"] and auth["release_plan_pin"]==st["plan_pin"] and sales["release_plan_pin"]==q["plan_pin"] and sales["auth_entry_receipt_sha256"]==v.sha(v.raw(v.RUN/"auth.json",0o440,UID)) and sales["preview_sha256"]==plan["preview_sha256"])
    args=v.runtime_args(op,plan);idx=args.index("--entrypoint")
    mounts={tuple(s.rsplit(":",2)) for i,s in enumerate(args) if i and args[i-1]=="-v"}
    expected={(a,d,m=="rw") for a,d,m in mounts}
    host=c["HostConfig"];cfg=c["Config"]
    need({(m["Source"],m["Destination"],m["RW"]) for m in c["Mounts"] if m["Type"]=="bind"}==expected and cfg["Cmd"]==args[idx+3:] and cfg["Entrypoint"]==["python"] and cfg["User"]=="19002:19002" and host["NetworkMode"]=="none"
         and host["ReadonlyRootfs"] is True and host["CapDrop"]==["ALL"] and not host.get("PortBindings") and host.get("Memory")==512*1024*1024 and host.get("PidsLimit")==64)
    socket=op.HTTP.lstat();need(stat.S_ISSOCK(socket.st_mode) and (socket.st_dev,socket.st_ino)==(ready["socket_device"],ready["socket_inode"]))
    pid,proxy=op.service(st["plan"]["caddy_binary_sha256"])
    status=Path("/proc/"+str(pid)+"/status").read_text();g=re.search(r"^Gid:\s+([0-9]+)\s+([0-9]+)\s+([0-9]+)\s+([0-9]+)",status,re.M)
    need(g is not None and len(set(g.groups()))==1);gid=int(g.group(1));need(gid>0 and os.getxattr(op.HTTP,op.ACL_XATTR)==op.acl(proxy,6,6))
    v.probes(op);return q,b,st,op,p,peer,im,pub,h,c["Id"],proxy,gid
def main():
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","shadow"));a.add_argument("--asset",required=True);a.add_argument("--approved-shadow",action="store_true");opt=a.parse_args()
    need(os.geteuid()==0);os.umask(0o077);v=module();asset=Path(opt.asset)
    need(sha(v.raw(asset,0o444))==ASSET_SHA and asset.resolve()==asset)
    q,b,st,op,p,peer,im,pub,h,cid,proxy,gid=current(v)
    print("EMPLOYEE_SALES_BUTTON_SHADOW_REVIEW_OK_NO_CHANGES",ASSET_SHA,flush=True)
    if opt.mode=="review":return
    need(opt.approved_shadow and not os.path.lexists(v.SHADOW_HTTP.parent) and op.docker(["container","inspect",v.SHADOW_NAME],missing=True) is None)
    child=None
    try:
        # Use unchanged live receipts read-only; never delete /run live receipt.
        v.SHADOW_HTTP.parent.mkdir(mode=0o700);os.chown(v.SHADOW_HTTP.parent,UID,UID);os.chmod(v.SHADOW_HTTP.parent,0o700)
        os.setxattr(v.SHADOW_HTTP.parent,op.ACL_XATTR,op.acl(proxy,7,1),follow_symlinks=False)
        need(stat.S_IMODE(v.SHADOW_HTTP.parent.stat().st_mode)==0o710 and os.getxattr(v.SHADOW_HTTP.parent,op.ACL_XATTR)==op.acl(proxy,7,1))
        args=add_asset(v.runtime_args(op,q["plan"],shadow=True),asset)
        child=subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
        v.wait_ready_socket(op,proxy,child,path=v.SHADOW_HTTP,name=v.SHADOW_NAME)
        probe=lambda path,**kw:v.shadow_probe(proxy,gid,0,path,direct=True,**kw)
        code,body=probe("/portal-module-launch.js");need(code==200 and sha(body)==ASSET_SHA)
        v.probes(op,probe,"BUTTON_SHADOW")
    finally:v.stop_shadow(op,im,child,proxy)
    need(current(v)[9]==cid)
    print("EMPLOYEE_SALES_BUTTON_SHADOW_OK_PUBLIC_UNCHANGED_NO_CADDY_DB_OR_SESSION_CHANGES",flush=True)
if __name__=="__main__":
    try:main()
    except Exception as e:
        print("HOLD_EMPLOYEE_SALES_BUTTON_SHADOW",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
