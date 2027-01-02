#!/usr/bin/env python3
"""OFF owner panel release: exact native confirmation and reversible composed restart.
Never touches Core, data, provider, credentials or main.
"""
import argparse,contextlib,hashlib,importlib.util,json,os,re,stat,subprocess,sys,time,traceback
from pathlib import Path
STATE=Path("/mnt/wokker-db-secure/employee-owner-management-v1")
SOURCE_BLOBS={"Caddyfile.old-exact":"5b7413de5399a15876b4397d395f9e521ef1cab6","public_employee_management_runtime.py":"c70333252b7ffda9e46bee285fc1ae4497b5a9d5","owner_management_status_donor.py":"031eef833b9f7602b056b0952cf57b53d74dccf7","admin_management_status.py":"077033bd6ba720cc16d98a2daf6733317ca86d88","admin_management_metrics_schema.py":"6e24c93250730fceb6ae9211cb670e64930885f5","admin_management_metrics_export_off.py":"2aa5c56d892ee5b1c671d3941d8c37609d2b6305","management.html":"0158bd0ac2e8eef26a7d534e46a9dabd344bb9b0","management.css":"7c6e453d998753c2a7588769e04565decd17c6d1","management.js":"514dbcddb8ab572b952b5369abcd40c4d01bbce7","Caddyfile.employee-management":"74304fdd29cf104620edc65231dfd4f9ff05dc55"}
OPS_BLOBS={"management_profile_review.py":"8e8540d52afcd30938fd6066dfaa006853d0e283","management_primary_restart_guard.py":"dd82ae5547b5f26402b2b453a318b008da6574d3","management_sales_supervisor.py":"a3b8d839edf26bf4733eb06d9a236e68232c5fdc"}
OWNER_NAMES=("owner_management_status_donor.py","admin_management_status.py","admin_management_metrics_schema.py","management.html","management.css","management.js")
UID=19002
PRIMARY="wokker-employee-entry.service";SIDE="wokker-sales-full-web.service";WORKER="wokker-sales-full-reader-supervisor.service";CORE="wokker-core-persistent-standing.service"
SIDE_DROP=Path("/etc/systemd/system/"+SIDE+".d/92-owner-management-composition.conf")
WORK_DROP=Path("/etc/systemd/system/"+WORKER+".d/92-owner-management-composition.conf")
SUP=STATE/"management_sales_supervisor.py"
SIDE_BODY=f"[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B {SUP} run\nExecStop=\nExecStop=/usr/bin/python3 -I -B {SUP} stop\n".encode()
WORK_BODY=f"[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B {SUP} worker-run\n".encode()
PROJ=Path("/run/wokker-portal-management-status-v1")
STATUS=Path("/run/wokker-management-status-v1")
EXPORT_UNIT=Path("/etc/systemd/system/wokker-owner-management-projection.service")
TIMER=Path("/etc/systemd/system/wokker-owner-management-projection.timer")
QUEUE_LOCK=Path("/mnt/wokker-db-secure/wokker-management-off-v1/queue.lock")
OLD_OPERATOR_SHA="714351ba452f852c282ca57c85dfa3959fa913a246b9c4b7cae52fd57983f2f4"
EXPORT_BODY=f"""[Unit]
Description=WOKKER owner sanitized status projector
[Service]
Type=oneshot
User=root
Group=19002
RuntimeDirectory=wokker-management-status-v1 wokker-portal-management-status-v1
RuntimeDirectoryMode=0750
RuntimeDirectoryPreserve=yes
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/run {QUEUE_LOCK}
ExecStart=/usr/bin/python3 -I -B /root/wokkerctl export-status
ExecStart=/usr/bin/python3 -B {STATE}/profile-source/admin_management_metrics_export_off.py --approved-export
""".encode()
OLD_EXPORT_BODY=EXPORT_BODY.replace(b"ReadWritePaths=/run /mnt/wokker-db-secure/wokker-management-off-v1/queue.lock",b"ReadWritePaths=/run")
TIMER_BODY=b"""[Unit]
Description=WOKKER owner status refresh
[Timer]
OnBootSec=15s
OnUnitActiveSec=30s
AccuracySec=5s
Unit=wokker-owner-management-projection.service
[Install]
WantedBy=timers.target
"""
def need(v):
    if not v:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(b):return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\x00"+b).hexdigest()
def canon(q):return json.dumps(q,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
def validpin(s):return type(s)is str and re.fullmatch(r"[a-f0-9]{64}",s) and s!="0"*64
def raw(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=1000000);return p.read_bytes()
def directory(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022);return p
def write(p,b,mode=0o600,gid=0):
    fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,mode)
    with os.fdopen(fd,"wb") as w:os.fchown(w.fileno(),0,gid);os.fchmod(w.fileno(),mode);w.write(b);w.flush();os.fsync(w.fileno())
def cmd(a,timeout=60,ok=True):
    r=subprocess.run(a,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,env={"PATH":"/usr/bin:/bin","LANG":"C","TZ":"UTC"},check=False)
    if ok:need(r.returncode==0)
    return r
def core_held():
    t=cmd(["/usr/bin/systemctl","show",CORE,"--property=ActiveState,SubState"],ok=True).stdout
    need(t in (b"ActiveState=inactive\nSubState=dead\n",b"SubState=dead\nActiveState=inactive\n"))
def module(p,name):
    spec=importlib.util.spec_from_file_location(name,p);x=importlib.util.module_from_spec(spec);spec.loader.exec_module(x);return x
def queue_lock():
    p=QUEUE_LOCK;s=p.lstat();need(p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==0 and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1)
def collect(a):
    need(os.geteuid()==0 and validpin(a.owner_proof_sha) and validpin(a.core_drain_proof_sha) and type(a.owner_id)is int and a.owner_id>0 and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",a.approval_ref))
    core_held();queue_lock();need(not any(os.path.lexists(x) for x in (STATE,SIDE_DROP,WORK_DROP,EXPORT_UNIT,TIMER)))
    od=directory(a.operator_dir);ops={name:raw(od/name) for name in OPS_BLOBS};need(all(blob(ops[n])==v for n,v in OPS_BLOBS.items()))
    review=module(od/"management_profile_review.py","reviewed_management_profile");files=review.verify_source(Path(a.source_dir));result,hot,q,prior,o,guard,gg,gq,aa,aq,ui,bb=review.check(Path(a.source_dir))
    newg=module(od/"management_primary_restart_guard.py","management_successor_guard")
    need(newg.OLD_DROP_BODY==guard.DROP_BODY and newg.SOURCE_BLOBS==SOURCE_BLOBS)
    prev,_,v,r,b,st,op,db,peer,im,pub,h=bb
    aa.validate_caddy(op,st,Path(a.source_dir)/"Caddyfile.employee-management")
    old_caddy=op.config()[0]
    oq,_,sh,source,helper=o.load_state();_,_,worker_id=o.worker_status(guard,sh,helper,bb)
    approval=sha(a.approval_ref.encode());owner=canon({"format":"WOKKER_OWNER_MANAGEMENT_PRIMARY_V1","owner_user_id":a.owner_id,"source_blobs":{n:SOURCE_BLOBS[n] for n in OWNER_NAMES},"approval_sha256":approval,"write_api":False})
    p=dict(result,format="WOKKER_OWNER_MANAGEMENT_RELEASE_REVIEW_V1",activation_allowed=False,needs_successor_guards=False,
      old_guard_sha256=sha(raw(guard.__file__)),guard_sha256=sha(ops["management_primary_restart_guard.py"]),
      sales_supervisor_sha256=sha(ops["management_sales_supervisor.py"]),operator_sha256=sha(raw(Path(__file__))),
      runtime_sha256=sha(files["public_employee_management_runtime.py"]),owner_receipt_sha256=sha(owner),owner_proof_sha256=a.owner_proof_sha,
      core_drain_proof_sha256=a.core_drain_proof_sha,worker_id=worker_id,old_drop_sha256=sha(guard.DROP_BODY),new_drop_sha256=sha(newg.DROP_BODY),
      side_drop_sha256=sha(SIDE_BODY),worker_drop_sha256=sha(WORK_BODY),export_unit_sha256=sha(EXPORT_BODY),timer_sha256=sha(TIMER_BODY),
      session_revoke=False,primary_restart=True,caddy_restart=True,worker_restart=False,provider_calls=False,business_writes=False)
    return p,files,ops,owner,hot,q,prior,o,guard,newg,gg,gq,aa,aq,ui,bb,old_caddy
def install_projection():
    queue_lock()
    for path in (STATUS,PROJ):
        if not path.exists():path.mkdir(mode=0o750);os.chown(path,0,UID);os.chmod(path,0o750)
        s=path.lstat();need(path.resolve()==path and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o750)
    write(EXPORT_UNIT,EXPORT_BODY,0o644);write(TIMER,TIMER_BODY,0o644);cmd(["/usr/bin/systemctl","daemon-reload"])
    cmd(["/usr/bin/systemctl","start",EXPORT_UNIT.name]);need((PROJ/"status.json").exists() and (PROJ/"metrics.json").exists())
    cmd(["/usr/bin/systemctl","enable","--now",TIMER.name])
def remove_exact(p,b):
    if p.exists():need(raw(p)==b);p.unlink()
def stage(p,files,ops,owner,newg,approval):
    STATE.mkdir(mode=0o700);(STATE/"profile-source").mkdir(mode=0o700);(STATE/"owner-source").mkdir(mode=0o750);os.chown(STATE/"owner-source",0,UID);os.chmod(STATE/"owner-source",0o750)
    for n,b in files.items():write(STATE/"profile-source"/n,b,0o444)
    for n,b in ops.items():write(STATE/n,b,0o444)
    for n in OWNER_NAMES:write(STATE/"owner-source"/n,files[n],0o440,UID)
    write(STATE/"owner-source"/"owner.json",owner,0o440,UID);write(STATE/"sources.json",canon(SOURCE_BLOBS))
    write(STATE/"state.json",canon({"format":"WOKKER_OWNER_MANAGEMENT_PRIMARY_STATE_V1","plan":p,"plan_pin":sha(canon(p)),"approval_pin":approval}))
def start(name):cmd(["/usr/bin/systemctl","reset-failed",name],ok=False);cmd(["/usr/bin/systemctl","start",name])
def stop(name,ok=True):cmd(["/usr/bin/systemctl","stop",name],ok=ok)
def wait_ready(newg,hot,q,o,worker_id):
    for _ in range(90):
        try:
            gg,gq,aa,aq,ui,bb,phase=newg.native_state();newg.base_profile(gg,gq,aa,aq,ui,bb)
            side=hot.direct(q,o,gg,aa,bb);oq,_,sh,source,helper=o.load_state();_,_,w=o.worker_status(newg,sh,helper,bb);need(w==worker_id)
            return side,bb
        except Exception:time.sleep(.5)
    raise RuntimeError("HOLD_READY")
def activate(a):
    p,files,ops,owner,hot,q,prior,o,guard,newg,gg,gq,aa,aq,ui,bb,old_caddy=collect(a);pin=sha(canon(p))
    need(a.approved_plan==pin and json.loads(raw(Path(a.review_receipt)))=={"plan":p,"plan_pin":pin})
    need(sys.stdin.isatty() and sys.stdout.isatty())
    print("OWNER MANAGEMENT 5 GET ONLY; Caddy + primary/Sales web controlled restart; Core and reader not stopped; no session revoke. PLAN",pin,flush=True)
    need(input("Confirm exact plan [1]: ").strip("\r\n")=="1")
    core_held();approval=sha(canon({"plan":pin,"ref":a.approval_ref}))
    stage(p,files,ops,owner,newg,approval);install_projection()
    prev,_,v,r,b,st,op,db,peer,im,pub,h=bb
    new=files["Caddyfile.employee-management"];touched=False
    try:
        # Stop exact web sidecar while old primary is still ready. The existing
        # reader supervisor stop does not stop its separately approved container.
        stop(SIDE);stop(WORKER);stop(PRIMARY)
        need(op.inspect_container() is None)
        need(op.docker(["container","inspect",o.NAME],missing=True) is None)
        for d in (SIDE_DROP.parent,WORK_DROP.parent):
            if not d.exists():d.mkdir(mode=0o755)
            directory(d)
        ui.replace_drop(guard.DROP_BODY,newg.DROP_BODY);touched=True
        write(SIDE_DROP,SIDE_BODY,0o644);write(WORK_DROP,WORK_BODY,0o644);cmd(["/usr/bin/systemctl","daemon-reload"])
        cmd(["/usr/bin/systemd-analyze","verify",str(b.UNIT),str(o.SIDE_UNIT),str(o.WORK_UNIT)])
        start(PRIMARY);start(WORKER);start(SIDE)
        newg=module(STATE/"management_primary_restart_guard.py","installed_management_guard")
        side,bb=wait_ready(newg,hot,q,o,p["worker_id"])
        core_held();aa.switch_caddy(op,st,old_caddy,new)
        start(PRIMARY);start(WORKER);start(SIDE);side,bb=wait_ready(newg,hot,q,o,p["worker_id"])
        need(op.probe("/management")[0]==303 and op.probe("/api/portal/owner/management/status")[0]==401 and op.probe("/api/portal/owner/management/metrics")[0]==401 and op.probe("/management.css")[0]==200)
        need(op.probe("/sales")[0]==401 and op.probe("/sales.css")[0]==200 and op.probe("/")[0]==200);core_held()
        write(STATE/"applied.json",canon({"format":"WOKKER_OWNER_MANAGEMENT_PRIMARY_APPLIED_V1","plan_pin":pin,"sidecar_id":side,"worker_id":p["worker_id"],"session_revoke":False,"provider_calls":False,"business_writes":False}))
        print("OWNER_MANAGEMENT_HTTPS_READY_ANONYMOUS_DENIED_SALES_READER_PRESERVED",pin,flush=True)
    except Exception:
        # Preserve evidence. Revert only our exact change set; no blind delete.
        print("OWNER_MANAGEMENT_RELEASE_FAILED_ROLLBACK",flush=True)
        if touched:
            stop(SIDE,False);stop(WORKER,False);stop(PRIMARY,False)
            need(op.inspect_container() is None and op.docker(["container","inspect",o.NAME],missing=True) is None)
            now,meta=op.config();need(now in (new,old_caddy))
            if now==new:op.replace_config(new,old_caddy,meta)
            remove_exact(SIDE_DROP,SIDE_BODY);remove_exact(WORK_DROP,WORK_BODY);ui.replace_drop(newg.DROP_BODY,guard.DROP_BODY);cmd(["/usr/bin/systemctl","daemon-reload"])
            if now==new:cmd(["/usr/bin/systemctl","restart",op.SERVICE])
        start(PRIMARY);start(WORKER);start(SIDE)
        oo,gg,aa,bb=hot.context(q,prior);hot.direct(q,oo,gg,aa,bb)
        core_held();print("OWNER_MANAGEMENT_ROLLBACK_OLD_PORTAL_SALES_READY",flush=True);raise
def recover_projection(a):
    # Previous native-confirmed release failed before portal/Caddy touch.
    # Archive complete immutable failed state and exact unit bytes; no app stop.
    need(os.geteuid()==0 and validpin(a.failed_plan_pin));core_held();queue_lock()
    directory(STATE);q=json.loads(raw(STATE/"state.json"));p=q["plan"]
    need(q["format"]=="WOKKER_OWNER_MANAGEMENT_PRIMARY_STATE_V1" and validpin(q["approval_pin"]) and q["plan_pin"]==a.failed_plan_pin==sha(canon(p)) and p["operator_sha256"]==OLD_OPERATOR_SHA and p["source_blobs"]==SOURCE_BLOBS)
    need(not any(os.path.lexists(x) for x in (STATE/"applied.json",SIDE_DROP,WORK_DROP)))
    need(sha(OLD_EXPORT_BODY)==p["export_unit_sha256"] and raw(EXPORT_UNIT)==OLD_EXPORT_BODY and sha(TIMER_BODY)==p["timer_sha256"] and raw(TIMER)==TIMER_BODY)
    for n,h in SOURCE_BLOBS.items():need(blob(raw(STATE/"profile-source"/n))==h)
    for n,h in OPS_BLOBS.items():need(blob(raw(STATE/n))==h)
    need(sha(raw(STATE/"owner-source"/"owner.json"))==p["owner_receipt_sha256"])
    for n in OWNER_NAMES:need(blob(raw(STATE/"owner-source"/n))==SOURCE_BLOBS[n])
    review=module(STATE/"management_profile_review.py","old_management_profile_review")
    need(blob(raw(review.HOT))==review.HOT_BLOB and blob(raw(review.OLD_GUARD))==review.OLD_GUARD_BLOB)
    hot=module(review.HOT,"old_sales_static_hotfix");hq,prior=hot.load_state();o,guest,android,base=hot.context(hq,prior)
    guard=module(review.OLD_GUARD,"old_primary_guard");gg,gq,aa,aq,ui,bb,phase=guard.native_state()
    primary=guard.base_profile(gg,gq,aa,aq,ui,bb);side=hot.direct(hq,o,guest,android,base)
    oq,_,sh,source,helper=o.load_state();_,_,worker=o.worker_status(guard,sh,helper,bb)
    prev,_,v,r,b,st,op,db,peer,im,pub,h=bb
    need(primary==p["primary_container_id"] and side==p["sidecar_container_id"] and worker==p["worker_id"] and sha(op.config()[0])==p["old_caddy_sha256"] and aa.raw(guard.DROP,0o644)==guard.DROP_BODY)
    unit=cmd(["/usr/bin/systemctl","show",EXPORT_UNIT.name,"--property=ActiveState,SubState,Result"],ok=True).stdout.decode()
    timer=cmd(["/usr/bin/systemctl","show",TIMER.name,"--property=ActiveState,UnitFileState"],ok=True).stdout.decode()
    u=dict(x.split("=",1) for x in unit.splitlines());t=dict(x.split("=",1) for x in timer.splitlines())
    need(u.get("ActiveState") in {"failed","inactive"} and t.get("ActiveState")=="inactive" and t.get("UnitFileState")=="disabled")
    archive=STATE.with_name(STATE.name+"-projection-failed-"+a.failed_plan_pin[:16]);need(not os.path.lexists(archive))
    write(STATE/"failed-projection.service",raw(EXPORT_UNIT));write(STATE/"failed-projection.timer",raw(TIMER))
    write(STATE/"projection-failure-recovery.json",canon({"format":"WOKKER_OWNER_MANAGEMENT_FAILED_PROJECTION_ARCHIVE_V1","plan_pin":a.failed_plan_pin,"state_sha256":sha(raw(STATE/"state.json")),"primary_unchanged":True,"sales_unchanged":True,"worker_unchanged":True,"caddy_unchanged":True,"provider_calls":False,"business_writes":False}))
    # Exact files only; no service start or public restart.
    remove_exact(EXPORT_UNIT,OLD_EXPORT_BODY);remove_exact(TIMER,TIMER_BODY);cmd(["/usr/bin/systemctl","daemon-reload"])
    os.rename(STATE,archive)
    print("OWNER_MANAGEMENT_FAILED_PROJECTION_ARCHIVED_NO_PORTAL_CHANGES",a.failed_plan_pin,flush=True)
def main():
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","activate","recover-projection"));a.add_argument("--source-dir",required=True);a.add_argument("--operator-dir",required=True);a.add_argument("--owner-id",type=int,required=True);a.add_argument("--owner-proof-sha",required=True);a.add_argument("--core-drain-proof-sha",required=True);a.add_argument("--approval-ref",required=True);a.add_argument("--review-receipt");a.add_argument("--approved-plan");a.add_argument("--failed-plan-pin");v=a.parse_args()
    if v.mode=="review":
        with contextlib.redirect_stdout(sys.stderr):p,*_=collect(v)
        print(json.dumps({"plan":p,"plan_pin":sha(canon(p))},sort_keys=True,separators=(",",":")))
    elif v.mode=="recover-projection":recover_projection(v)
    else:activate(v)
if __name__=="__main__":
    try:main()
    except Exception as e:print("HOLD_OWNER_MANAGEMENT_RELEASE",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),file=sys.stderr,flush=True);raise SystemExit(78) from None
