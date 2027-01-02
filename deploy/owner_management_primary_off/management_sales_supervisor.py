#!/usr/bin/env python3
"""Exact #1170 Sales restart context under successor primary; no new source data."""
import argparse,hashlib,importlib.util,json,os,stat,subprocess,time,traceback
from pathlib import Path
import sys
MGMT=Path("/mnt/wokker-db-secure/employee-owner-management-v1")
HOT=Path("/mnt/wokker-db-secure/employee-sales-static-assets-hotfix-v1/sales_static_assets_hotfix_off.py")
HOT_BLOB="545ba4827d78e4f715afd40652b282c03156aa47"
def need(v):
    if not v:raise RuntimeError("HOLD")
def raw(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=1000000);return p.read_bytes()
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(b):return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\x00"+b).hexdigest()
def module(p,name):
    spec=importlib.util.spec_from_file_location(name,p);x=importlib.util.module_from_spec(spec);spec.loader.exec_module(x);return x
def context(require_worker=True,require_primary=True):
    need(blob(raw(HOT))==HOT_BLOB)
    guard=module(MGMT/"management_primary_restart_guard.py","management_primary_guard")
    state=guard.management_state();plan=state["plan"]
    need(plan["sales_supervisor_sha256"]==sha(raw(Path(__file__))))
    hot=module(HOT,"exact_sales_static_hotfix");q,prior=hot.load_state();pq,o=prior.load_state();oq,_,sh,source,helper=o.load_state()
    guest,gq,android,aq,ui,base,phases=guard.native_state(require_fresh=require_primary)
    need(phases==("BASELINE","PRIVATE_LOGIN"))
    primary=guard.base_profile(guest,gq,android,aq,ui,base) if require_primary else None
    prev,_,v,r,b,st,op,p,peer,im,pub,h=base
    args=o.side_args(sh,guest,android,ui,v,op,r,source)
    need(args==pq["plan"]["old_args"] and prior.new_args(args,o.STATE)==pq["plan"]["new_args"]==q["plan"]["old_args"]
      and hot.new_args(q["plan"]["old_args"],prior)==q["plan"]["new_args"] and q["plan"]["caddy_sha256"]==plan["old_caddy_sha256"]==pq["plan"]["caddy_sha256"]
      and sha(raw(o.SIDE_UNIT))==q["plan"]["old_unit_sha256"])
    m,wp,worker=o.worker_status(guard,sh,helper,base,require_worker)
    return hot,q,o,guard,sh,helper,guest,android,base,m,wp,worker
def worker_run():
    hot,q,o,g,sh,helper,guest,android,base,m,p,cid=context(False)
    if cid is None:
        # During rollout absence is a HOLD; only an already applied release may
        # recreate the previously approved worker during a future reboot.
        proof=json.loads(raw(MGMT/"applied.json"));state=g.management_state()
        need(proof["format"]=="WOKKER_OWNER_MANAGEMENT_PRIMARY_APPLIED_V1" and proof["plan_pin"]==state["plan_pin"] and proof["worker_id"]==state["plan"]["worker_id"] and proof["provider_calls"] is proof["business_writes"] is proof["session_revoke"] is False)
        need(not m.SOCKET.exists())
        if not m.SOCKET_DIR.exists():m.SOCKET_DIR.mkdir(mode=0o700);os.chown(m.SOCKET_DIR,10008,19002);os.chmod(m.SOCKET_DIR,0o2750)
        d=m.SOCKET_DIR.lstat();need(d.st_uid==10008 and d.st_gid==19002 and stat.S_IMODE(d.st_mode)==0o2750 and not list(m.SOCKET_DIR.iterdir()))
        args=p["worker_args"];m.docker(args[1:2]+["-d"]+args[2:],25)
        for _ in range(80):
            if m.SOCKET.exists():break
            time.sleep(.25)
        m,p,cid=o.worker_status(g,sh,helper,base)
    m.smoke(p["image_id"]);print("FULL_SALES_PRIVATE_READER_SUPERVISED_OWNER_MANAGEMENT_NO_PROVIDER",flush=True)
    subprocess.run(["docker","wait",m.NAME],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=m.ENV)
    return 78
def run():
    hot,q,o,g,sh,helper,guest,android,base,_,_,_=context();prev,_,v,r,b,st,op,p,peer,im,pub,h=base;pid,proxy,gid=android.peer(op,st)
    need(op.docker(["container","inspect",o.NAME],missing=True) is None and not os.path.lexists(o.HTTP.parent))
    android.socket_dir(o.HTTP,op,proxy);args=q["plan"]["new_args"];child=subprocess.Popen(args,env=guest.ENV)
    try:
        for _ in range(120):
            need(child.poll() is None)
            if o.HTTP.exists():
                try:hot.direct(q,o,guest,android,base);break
                except Exception:pass
            time.sleep(.25)
        else:raise RuntimeError("HOLD_SALES_OWNER_MANAGEMENT_READY")
        print("SALES_STATIC_ASSETS_OWNER_MANAGEMENT_PRIVATE_SOCKET_READY",flush=True);return child.wait()
    except Exception:
        try:
            d=op.docker(["container","inspect",o.NAME],missing=True)
            if d is not None:
                c=json.loads(d)[0];android.verify_container(c,args,im["local_config_id"]);op.docker(["stop","--time","8",o.NAME],timeout=20)
        except Exception:pass
        raise
    finally:
        if op.docker(["container","inspect",o.NAME],missing=True) is None:o.cleanup_http()
def stop():
    hot,q,o,g,sh,helper,guest,android,base,_,_,_=context(False,False);prev,_,v,r,b,st,op,p,peer,im,pub,h=base
    d=op.docker(["container","inspect",o.NAME],missing=True)
    if d is not None:
        c=json.loads(d)[0];android.verify_container(c,q["plan"]["new_args"],im["local_config_id"]);op.docker(["stop","--time","8",o.NAME],timeout=20)
    need(op.docker(["container","inspect",o.NAME],missing=True) is None);o.cleanup_http()
def check():
    hot,q,o,g,sh,helper,guest,android,base,_,_,_=context();hot.direct(q,o,guest,android,base);print("SALES_OWNER_MANAGEMENT_EXACT_LEGACY_PROFILE_OK",flush=True)
if __name__=="__main__":
    try:
        p=argparse.ArgumentParser();p.add_argument("mode",choices=("run","stop","worker-run","check"));v=p.parse_args();need(os.geteuid()==0);raise SystemExit(globals()[v.mode.replace("-","_")]() or 0)
    except SystemExit:raise
    except Exception as e:print("HOLD_SALES_OWNER_MANAGEMENT_SUPERVISOR",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
