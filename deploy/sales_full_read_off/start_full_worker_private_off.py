#!/usr/bin/env python3
"""Approved private Sales worker startup after exact combined peer ACL stage.

No public route/Caddy/session/provider/business write. On failed startup,
stop exact worker and restore its NOLOGIN role before leaving peer ACL staged.
Never run while unapproved core coexist is active.
"""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess,sys,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import stage_full_worker_off as stage
import sales_full_peer_review as review
GUARD=Path("/mnt/wokker-db-secure/employee-combined-peer-composed-v1/control_sales_combined_restart_guard.py")
GUARD_BLOB="54948f8989748f3bfe69ee6e07c83bb75e23bb3a"
STATE=stage.STATE
NAME="wokker-sales-full-reader-private"
SOCKET_DIR=Path("/run/wokker-sales-full-reader")
SOCKET=SOCKET_DIR/"reader.sock"
ROLE=review.ROLE
ENV={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"}
need=review.need
def run(args,timeout=30):
    r=subprocess.run(args,capture_output=True,timeout=timeout,env=ENV)
    need(r.returncode==0);return r.stdout
def docker(args,timeout=30):return run(["docker",*args],timeout)
def guard():
    need(review.gitblob(review.raw(GUARD))==GUARD_BLOB)
    sys.path.insert(0,str(GUARD.parent));g=review.module(GUARD,"full_sales_combined_guard")
    return g
def phase(g,want):
    x=g.native_state();guest,gq,android,aq,u,base,current=x
    q,*_=g.load_state();g.approved_phases(q,current)
    need(q["sales_approval_pin"] is not None and current[1]==want)
    guest.profile(gq,android,aq,u,base)
    return q,base
def role(sql):
    run(["runuser","-u","postgres","--","psql","-X","-At","-v","ON_ERROR_STOP=1","-h","/mnt/wokker-db-secure/socket","-p","55432","-d","postgres","-c",sql],10)
def role_off():
    # Termination is not permitted: ensure worker connection closed first.
    p=run(["runuser","-u","postgres","--","psql","-X","-At","-h","/mnt/wokker-db-secure/socket","-p","55432","-d","postgres","-c","SELECT count(*) FROM pg_stat_activity WHERE usename='"+ROLE+"';"],5)
    need(p.strip()==b"0");role("ALTER ROLE "+ROLE+" NOLOGIN CONNECTION LIMIT 0")
def inspect():
    r=subprocess.run(["docker","inspect",NAME],capture_output=True,timeout=5,env=ENV)
    if r.returncode!=0:
        names=docker(["ps","-a","--filter","name=^/"+NAME+"$","--format","{{.Names}}"],5)
        need(not names.strip());return None
    d=json.loads(r.stdout);need(type(d)is list and len(d)==1);return d[0]
def expected_mounts(args):
    out=[]
    for i,x in enumerate(args):
        if x=="-v":
            source,dest,mode=args[i+1].rsplit(":",2);out.append((source,dest,mode=="rw"))
    return sorted(out)
def exact_container(c,plan):
    need(type(c)is dict and c["Name"]=="/"+NAME and c["Image"]==plan["image_id"])
    config=c["Config"];host=c["HostConfig"]
    need(config["User"]==f"{stage.UID}:{stage.GID}" and config["Entrypoint"]==["python"] and config["Cmd"]==["-I","-B","/worker-code/private_reader_runtime.py"]
      and host["NetworkMode"]=="none" and host["ReadonlyRootfs"] is True and host["Privileged"] is False and host["AutoRemove"] is True
      and host["Memory"]==384*1024*1024 and host["NanoCpus"]==1000000000 and host["PidsLimit"]==32
      and host["CapDrop"]==["ALL"] and host["SecurityOpt"] in (["no-new-privileges=true"],["no-new-privileges"]) and not host.get("PortBindings")
      and sorted((m["Source"],m["Destination"],m["RW"]) for m in c["Mounts"] if m["Type"]=="bind")==expected_mounts(plan["worker_args"]))
    need(all(m["Type"] in ("bind","tmpfs") for m in c["Mounts"]))
    return c["Id"]
def plan_read(expected):
    s=STATE.lstat();need(STATE.resolve()==STATE and s.st_uid==0 and stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode)==0o700)
    raw=review.raw(STATE/"start-plan.json");need(review.sha(raw)==expected);p=json.loads(raw)
    need(p["format"]=="WOKKER_SALES_FULL_WORKER_STAGED_OFF_V1" and p["source_head"]==stage.SOURCE_HEAD and p["legacy_head"]==stage.LEGACY_HEAD and p["historical_boundary_sha256"]==stage.HISTORY_SHA
      and p["worker_args"]==stage.runtime_args(p["image_id"],p["current_source_mode"]) and p["worker_started"] is p["public_ingress"] is p["provider_calls"] is p["business_writes"] is False
      and p["peer_hba_login_required_separately"] is p["combined_restart_guard_required"] is True and p["socket_dir_uid"]==stage.UID and p["socket_dir_gid"]==stage.PORTAL_UID and p["socket_dir_mode"]=="2750")
    need(review.sha(review.raw(STATE/"reader-proof/runtime.json"))==p["runtime_receipt_sha256"] and review.sha(review.raw(STATE/"portal-proof/peer.json"))==p["portal_receipt_sha256"])
    return p
SMOKE="""import asyncio,sys,pathlib
sys.path.insert(0,'/code')
from native_gateway import Client
from legacy_reader import Scope
async def go():
    c=Client(pathlib.Path('/run/wokker-sales-full-reader/reader.sock'),pathlib.Path('/proof/peer.key').read_bytes(),10008)
    u={'user_id':1,'position':'Private smoke','is_super_admin':True,'is_blocked':False,'is_fired':False,'permissions':{},'full_name':'Private smoke'}
    s=Scope(u,('fixture',),('fixture',))
    status,d=await c.call('me',{},s)
    assert status==200 and d['full_name']=='Private smoke' and d['can_check_iiko'] is False
    status,_=await c.call('dashboard',{'period':'custom','date_from':'2026-12-29','date_to':'2026-12-29','restaurant_key':'not_fixture'},s)
    assert status==403
    print('SALES_FULL_PRIVATE_UNIX_SMOKE_NO_BUSINESS_QUERY_OK')
asyncio.run(go())
"""
def smoke(image):
    a=["run","--pull","never","--rm","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true","--user",str(stage.PORTAL_UID)+":"+str(stage.PORTAL_UID),"--memory","128m","--cpus","0.5","--pids-limit","16",
      "-v",str(STATE/"portal-code")+":/code:ro","-v",str(STATE/"portal-proof")+":/proof:ro","-v",str(SOCKET_DIR)+":"+str(SOCKET_DIR)+":ro","--entrypoint","python",image,"-I","-B","-c",SMOKE]
    need(docker(a,25).strip()==b"SALES_FULL_PRIVATE_UNIX_SMOKE_NO_BUSINESS_QUERY_OK")
def stop_exact(plan):
    c=inspect()
    if c is not None:exact_container(c,plan);docker(["stop","--time","8",NAME],20)
    need(inspect() is None)
def start(a):
    need(os.geteuid()==0 and review.pin(a.approved_plan) and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",a.approval_reference) and not (STATE/"applied.json").exists())
    p=plan_read(a.approved_plan);g=guard();cq,base=phase(g,"ACL_STAGED")
    need(base[9]["local_config_id"]==p["image_id"] and review.account()=="EXISTING_LOCKED_ACCOUNT" and inspect() is None and not SOCKET_DIR.exists())
    # Dependency check uses no mounts, provider or DB; no wider image pull.
    need(docker(["run","--pull","never","--rm","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true","--user",f"{stage.UID}:{stage.GID}","--entrypoint","python",p["image_id"],"-I","-B","-c","import aiohttp,asyncpg;print('SALES_WORKER_DEPS_OK')"],20).strip()==b"SALES_WORKER_DEPS_OK")
    socket_created=False;socket_inode=None;role_changed=False
    try:
        SOCKET_DIR.mkdir(mode=0o700);os.chown(SOCKET_DIR,stage.UID,stage.PORTAL_UID);os.chmod(SOCKET_DIR,0o2750);socket_created=True;socket_inode=SOCKET_DIR.lstat().st_ino
        role("ALTER ROLE "+ROLE+" LOGIN CONNECTION LIMIT 2");role_changed=True
        phase(g,"PRIVATE_LOGIN")
        args=p["worker_args"];docker(args[1:2]+["-d"]+args[2:],25)
        cid=None
        for _ in range(40):
            c=inspect()
            if c is not None and c["State"]["Running"] and SOCKET.exists():
                cid=exact_container(c,p);x=SOCKET.lstat()
                need(stat.S_ISSOCK(x.st_mode) and x.st_uid==stage.UID and x.st_gid==stage.PORTAL_UID and stat.S_IMODE(x.st_mode)==0o660)
                if b"SALES_FULL_READ_PRIVATE_PEER_READY" in docker(["logs",NAME],5):break
            time.sleep(.25)
        else:raise RuntimeError("HOLD_READY")
        need(cid is not None);smoke(p["image_id"]);phase(g,"PRIVATE_LOGIN")
        result={"format":"WOKKER_SALES_FULL_PRIVATE_WORKER_APPLIED_V1","plan_pin":a.approved_plan,"approval_reference":a.approval_reference,"combined_sales_plan_pin":cq["sales_plan_pin"],"container_id":cid,"image_id":p["image_id"],"runtime_receipt_sha256":p["runtime_receipt_sha256"],"portal_receipt_sha256":p["portal_receipt_sha256"],"socket_device":x.st_dev,"socket_inode":x.st_ino,"private_smoke_no_business_query":True,"public_ingress":False,"provider_calls":False,"business_writes":False}
        stage.write(STATE/"applied.json",stage.canon(result),0,0o400)
        print("SALES_FULL_PRIVATE_WORKER_READY_NO_PUBLIC_INGRESS",stage.sha(stage.canon(result)),flush=True)
    except BaseException:
        try:
            stop_exact(p)
            current_role=run(["runuser","-u","postgres","--","psql","-X","-At","-h","/mnt/wokker-db-secure/socket","-p","55432","-d","postgres","-c","SELECT rolcanlogin,rolconnlimit,rolpassword IS NULL FROM pg_authid WHERE rolname=\'"+ROLE+"\';"],5).strip()
            need(current_role in (b"f|0|t",b"t|2|t"))
            if role_changed or current_role==b"t|2|t":role_off()
            if socket_created and SOCKET_DIR.exists():
                d=SOCKET_DIR.lstat();need(d.st_ino==socket_inode and d.st_uid==stage.UID and d.st_gid==stage.PORTAL_UID)
                if SOCKET.exists():
                    x=SOCKET.lstat();need(stat.S_ISSOCK(x.st_mode) and x.st_uid==stage.UID and x.st_gid==stage.PORTAL_UID);SOCKET.unlink()
                need(not list(SOCKET_DIR.iterdir()));SOCKET_DIR.rmdir()
            phase(g,"ACL_STAGED")
            print("SALES_FULL_PRIVATE_WORKER_ROLLBACK_NOLOGIN_PREVIEW_UNCHANGED",flush=True)
        except BaseException:print("HOLD_SALES_FULL_PRIVATE_WORKER_ROLLBACK_UNCERTAIN_NO_PUBLIC_SWITCH",flush=True)
        raise
if __name__=="__main__":
    try:
        a=argparse.ArgumentParser();a.add_argument("mode",choices=["start"]);a.add_argument("--approved-plan",required=True);a.add_argument("--approval-reference",required=True);start(a.parse_args())
    except BaseException:print("HOLD_SALES_FULL_PRIVATE_WORKER_START",flush=True);raise SystemExit(78) from None
