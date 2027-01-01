#!/usr/bin/env python3
"""Approved portal-only native RealDictRow hotfix.

Existing worker, primary, Caddy, role, pointer and sessions unchanged.
Restart only the dedicated Sales web sidecar, with exact rollback. Core
coexist transition must be independently approved before actual execution.
"""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess,sys,time,traceback
from pathlib import Path
STATE=Path("/mnt/wokker-db-secure/employee-sales-realdictrow-hotfix-v1")
OLD=Path("/mnt/wokker-db-secure/employee-full-sales-web-v2/full_sales_web_sidecar_operator.py")
OLD_SHA="abc3600aac65931fc5cd0199fe9128c09bbe4a31b1660d29da7a4e6bf81761fc"
WORKER=Path("/mnt/wokker-db-secure/sales-full-reader-runtime-v2")
DROP=Path("/etc/systemd/system/wokker-sales-full-web.service.d/90-native-record-normalization.conf")
OP=STATE/"sales_native_realdictrow_hotfix_off.py"
DROP_BODY=f"""[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B {OP} run
ExecStop=
ExecStop=/usr/bin/python3 -I -B {OP} stop
""".encode()
PINS={"native_gateway.py":"3d116b0834827e786c8fa3875e69ac01e2da0720","public_employee_full_sales_sidecar_realdictrow_runtime.py":"487f56a2f64664596d74cec3b7013342ca90e2fa"}
ORIGINAL={"native_gateway.py":"01b0f85bc14f94cb9d8e1e5ca59ce15861adef6c","legacy_reader.py":"a727d0fc09dc79738fed6d8f473bea455f40fc87","current_source.py":"cf109044f0102de761fe3f60a06eaf79fa0d0ad7"}
UID=19002
def need(v):
    if not v:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def gitblob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def raw(p,mode=None,gid=None):
    p=Path(p);st=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_nlink==1 and not st.st_mode&0o022 and 0<st.st_size<=1000000)
    if mode is not None:need(stat.S_IMODE(st.st_mode)==mode)
    if gid is not None:need(st.st_gid==gid)
    return p.read_bytes()
def folder(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022);return p
def module(p,name):
    spec=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def old():
    need(sha(raw(OLD))==OLD_SHA)
    return module(OLD,"reviewed_full_sales_prior_operator")
def new_args(oldargs,oldstate):
    a=list(oldargs);replacements={
      str(oldstate/"public_employee_full_sales_sidecar_runtime.py")+":/run/public_employee_full_sales_runtime.py:ro":str(STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py")+":/run/public_employee_full_sales_runtime.py:ro",
      str(WORKER/"portal-code")+":/run/sales-full-portal-code:ro":str(STATE/"portal-code")+":/run/sales-full-portal-code:ro"}
    for x,y in replacements.items():need(a.count(x)==1);a[a.index(x)]=y
    need(len(a)==len(oldargs) and a.count("--sidecar-http")==1 and "--read-only" in a and a[a.index("--network")+1]=="none")
    return a
def current(o):
    q,g,sh,source,helper=o.load_state();guest,gq,android,aq,ui,base,phases=g.native_state()
    need(phases==("BASELINE","PRIVATE_LOGIN"))
    primary=g.base_profile(guest,gq,android,aq,ui,base);m,wp,worker=o.worker_status(g,sh,helper,base)
    prev,_,v,r,b,st,op,p,peer,im,pub,h=base
    return q,g,sh,source,helper,guest,gq,android,aq,ui,base,primary,worker,o.side_args(sh,guest,android,ui,v,op,r,source)
def collect(opt):
    f=folder(opt.source_dir);need({p.name for p in f.iterdir()}==set(PINS) and not STATE.exists() and not os.path.lexists(DROP))
    data={n:raw(f/n) for n in PINS};need(all(gitblob(data[k])==v for k,v in PINS.items()))
    if DROP.parent.exists():folder(DROP.parent)
    o=old();q,g,sh,source,helper,guest,gq,android,aq,ui,base,primary,worker,args=current(o)
    cid=o.direct(guest,android,ui,base,sh,source);peer=raw(WORKER/"portal-proof"/"peer.json",0o440,UID);pr=json.loads(peer)
    code={n:raw(WORKER/"portal-code"/n,0o440,UID) for n in ORIGINAL}
    need(all(gitblob(code[n])==v for n,v in ORIGINAL.items()) and pr["format"]=="WOKKER_SALES_FULL_PORTAL_PEER_OFF_V1")
    prev,_,v,r,b,st,op,p,peerinfo,im,pub,h=base
    plan=dict(format="WOKKER_SALES_REALDICTROW_PORTAL_HOTFIX_REVIEW_V1",scope="TRUSTED_NATIVE_REALDICTROW_NORMALIZATION_ONLY",source_blobs=PINS,operator_sha256=sha(raw(Path(__file__))),
      prior_sidecar_state_sha256=sha(raw(o.STATE/"state.json")),prior_sidecar_applied_sha256=sha(raw(o.STATE/"applied.json")),peer_receipt_sha256=sha(peer),
      worker_runtime_receipt_sha256=pr["runtime_receipt_sha256"],primary_container_id=primary,worker_container_id=worker,old_sidecar_container_id=cid,
      caddy_sha256=sha(op.config()[0]),old_unit_sha256=sha(raw(o.SIDE_UNIT)),drop_sha256=sha(DROP_BODY),old_args=args,new_args=new_args(args,o.STATE),
      worker_code_changed=False,provider_calls=False,business_writes=False,session_revoke=False,primary_restart=False,caddy_restart=False,sidecar_restart=True)
    return plan,data,code,o,base
def write(p,b,mode=0o600,gid=0):
    fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,mode)
    with os.fdopen(fd,"wb") as w:os.fchown(w.fileno(),0,gid);os.fchmod(w.fileno(),mode);w.write(b);w.flush();os.fsync(w.fileno())
def review(opt):
    p,*_=collect(opt);out=folder(opt.output_dir);need(not list(out.iterdir()));pin=sha(canon(p));write(out/"review.json",canon({"plan":p,"plan_pin":pin}));print("SALES_REALDICTROW_PORTAL_HOTFIX_REVIEW_OK_NO_CHANGES",pin,flush=True)
def load_state():
    q=json.loads(raw(STATE/"state.json"));p=q["plan"]
    need(q["format"]=="WOKKER_SALES_REALDICTROW_PORTAL_HOTFIX_STATE_V1" and q["plan_pin"]==sha(canon(p)) and re.fullmatch(r"[a-f0-9]{64}",q["approval_pin"]) and
      p["operator_sha256"]==sha(raw(Path(__file__))) and p["source_blobs"]==PINS and sha(raw(DROP))==p["drop_sha256"]==sha(DROP_BODY) and
      p["worker_code_changed"] is p["provider_calls"] is p["business_writes"] is p["session_revoke"] is p["primary_restart"] is p["caddy_restart"] is False and p["sidecar_restart"] is True)
    o=old()
    need(sha(raw(o.STATE/"state.json"))==p["prior_sidecar_state_sha256"] and sha(raw(o.STATE/"applied.json"))==p["prior_sidecar_applied_sha256"] and sha(raw(o.SIDE_UNIT))==p["old_unit_sha256"])
    need(gitblob(raw(STATE/"portal-code"/"native_gateway.py",0o440,UID))==PINS["native_gateway.py"] and gitblob(raw(STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py"))==PINS["public_employee_full_sales_sidecar_realdictrow_runtime.py"])
    for n in ("legacy_reader.py","current_source.py"):need(gitblob(raw(STATE/"portal-code"/n,0o440,UID))==ORIGINAL[n])
    return q,o
def context(q,o):
    oldq,g,sh,source,helper,guest,gq,android,aq,ui,base,primary,worker,args=current(o)
    p=q["plan"];prev,_,v,r,b,st,op,db,peer,im,pub,h=base
    need(primary==p["primary_container_id"] and worker==p["worker_container_id"] and sha(op.config()[0])==p["caddy_sha256"] and args==p["old_args"] and new_args(args,o.STATE)==p["new_args"])
    return guest,android,base
def direct(q,o,guest,android,base):
    prev,_,v,r,b,st,op,p,peer,im,pub,h=base;pid,proxy,gid=android.peer(op,st)
    c=json.loads(op.docker(["container","inspect",o.NAME]))[0];cid=android.verify_container(c,q["plan"]["new_args"],im["local_config_id"])
    so=o.HTTP.lstat();need(stat.S_ISSOCK(so.st_mode) and so.st_uid==so.st_gid==UID and stat.S_IMODE(so.st_mode)==0o660 and os.getxattr(o.HTTP,op.ACL_XATTR)==op.acl(proxy,6,6))
    probe=lambda path,**kw:android.direct_probe(proxy,gid,o.HTTP,path,**kw)
    for path in ("/sales","/sales/mobile","/sales/revenue-preview","/sales.css","/api/portal/sales/restaurants"):need(probe(path)[0]==401)
    for path in ("/","/mobile","/api/portal/session","/api/wokker/native/v1/workspace"):need(probe(path)[0]==404)
    return cid
def run():
    q,o=load_state();guest,android,base=context(q,o);prev,_,v,r,b,st,op,p,peer,im,pub,h=base;pid,proxy,gid=android.peer(op,st)
    need(op.docker(["container","inspect",o.NAME],missing=True) is None and not os.path.lexists(o.HTTP.parent))
    android.socket_dir(o.HTTP,op,proxy);args=q["plan"]["new_args"];child=subprocess.Popen(args,env=guest.ENV)
    try:
        for _ in range(120):
            need(child.poll() is None)
            if o.HTTP.exists():
                try:direct(q,o,guest,android,base);break
                except Exception:pass
            time.sleep(.25)
        else:raise RuntimeError("HOLD_HOTFIX_SIDECAR_READY")
        print("SALES_REALDICTROW_PORTAL_HOTFIX_PRIVATE_SOCKET_READY",flush=True);return child.wait()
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
    q,o=load_state();guest,android,base=context(q,o);prev,_,v,r,b,st,op,p,peer,im,pub,h=base
    d=op.docker(["container","inspect",o.NAME],missing=True)
    if d is not None:
        c=json.loads(d)[0];android.verify_container(c,q["plan"]["new_args"],im["local_config_id"]);op.docker(["stop","--time","8",o.NAME],timeout=20)
    need(op.docker(["container","inspect",o.NAME],missing=True) is None);o.cleanup_http()
def activate(opt):
    plan,data,code,o,base=collect(opt);pin=sha(canon(plan));rr=raw(opt.review_receipt)
    need(json.loads(rr)=={"plan":plan,"plan_pin":pin} and opt.approved_plan==pin and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",opt.approval_ref))
    q=dict(format="WOKKER_SALES_REALDICTROW_PORTAL_HOTFIX_STATE_V1",plan=plan,plan_pin=pin,approval_pin=sha(canon({"plan":pin,"review":sha(rr),"ref":opt.approval_ref})))
    STATE.mkdir(mode=0o700);code_path=STATE/"portal-code";code_path.mkdir(mode=0o750);os.chown(code_path,0,UID);os.chmod(code_path,0o750)
    write(OP,raw(Path(__file__)));write(STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py",data["public_employee_full_sales_sidecar_realdictrow_runtime.py"],0o444)
    for n in ORIGINAL:write(code_path/n,data["native_gateway.py"] if n=="native_gateway.py" else code[n],0o440,UID)
    hot=dict(format="WOKKER_SALES_PORTAL_GATEWAY_REALDICTROW_HOTFIX_V1",scope=plan["scope"],peer_receipt_sha256=plan["peer_receipt_sha256"],worker_runtime_receipt_sha256=plan["worker_runtime_receipt_sha256"],old_gateway_blob=ORIGINAL["native_gateway.py"],new_gateway_blob=PINS["native_gateway.py"],approval_reference=opt.approval_ref,worker_code_changed=False,provider_calls=False,business_writes=False,session_revoke=False)
    write(code_path/"gateway-hotfix.json",canon(hot),0o440,UID);write(STATE/"state.json",canon(q))
    prev,_,v,r,b,st,op,p,peer,im,pub,h=base
    # Core coexist transition must be approved independently, no provider
    # calls here. Do not restart or reload Caddy, primary, worker or core.
    stopped=False;created_dir=False
    try:
        b.command(["systemctl","stop",o.SIDE_UNIT.name],timeout=45);stopped=True;need(op.docker(["container","inspect",o.NAME],missing=True) is None)
        if not DROP.parent.exists():DROP.parent.mkdir(mode=0o755);created_dir=True
        write(DROP,DROP_BODY,0o644);b.command(["systemctl","daemon-reload"]);b.command(["systemctl","reset-failed",o.SIDE_UNIT.name]);b.command(["systemctl","start",o.SIDE_UNIT.name],timeout=45)
        for _ in range(90):
            try:guest,android,base=context(q,o);cid=direct(q,o,guest,android,base);break
            except Exception:time.sleep(.5)
        else:raise RuntimeError("HOLD_HOTFIX_READY")
        for path in ("/sales","/sales/mobile","/sales/css","/api/portal/sales/restaurants"):
            if path=="/sales/css":continue
            need(op.probe(path)[0]==401)
        write(STATE/"applied.json",canon({"format":"WOKKER_SALES_REALDICTROW_PORTAL_HOTFIX_APPLIED_V1","plan_pin":pin,"old_sidecar_container_id":plan["old_sidecar_container_id"],"sidecar_container_id":cid,"primary_container_id":plan["primary_container_id"],"worker_container_id":plan["worker_container_id"],"primary_restart":False,"caddy_restart":False,"worker_code_changed":False,"session_revoke":False}),0o400)
    except Exception as e:
        print("SALES_REALDICTROW_PORTAL_HOTFIX_FAILED",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True)
        if stopped:
            b.command(["systemctl","stop",o.SIDE_UNIT.name],timeout=45,ok=False)
            need(op.docker(["container","inspect",o.NAME],missing=True) is None)
            if DROP.exists():need(raw(DROP)==DROP_BODY);DROP.unlink()
            if created_dir and DROP.parent.exists() and not list(DROP.parent.iterdir()):DROP.parent.rmdir()
            b.command(["systemctl","daemon-reload"]);b.command(["systemctl","reset-failed",o.SIDE_UNIT.name]);b.command(["systemctl","start",o.SIDE_UNIT.name],timeout=45)
            for _ in range(90):
                try:
                    _,g,sh,source,helper,guest,gq,android,aq,ui,bb,primary,worker,args=current(o)
                    o.direct(guest,android,ui,bb,sh,source);need(primary==plan["primary_container_id"] and worker==plan["worker_container_id"]);break
                except Exception:time.sleep(.5)
            else:raise RuntimeError("HOLD_OLD_SIDECAR_ROLLBACK_READY")
            print("SALES_REALDICTROW_HOTFIX_ROLLBACK_OLD_SIDECAR_READY_PRIMARY_WORKER_PRESERVED",flush=True)
        raise
    print("SALES_REALDICTROW_HOTFIX_HTTPS_READY_PRIMARY_WORKER_PRESERVED",pin,flush=True)
def main():
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","activate","run","stop"))
    for name in ("source-dir","output-dir","review-receipt","approved-plan","approval-ref"):a.add_argument("--"+name)
    o=a.parse_args();need(os.geteuid()==0)
    if o.mode in ("review","activate"):return globals()[o.mode](o)
    return globals()[o.mode]()
if __name__=="__main__":
    try:raise SystemExit(main() or 0)
    except SystemExit:raise
    except Exception as e:
        print("HOLD_SALES_REALDICTROW_PORTAL_HOTFIX",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
