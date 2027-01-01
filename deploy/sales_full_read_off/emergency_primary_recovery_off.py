#!/usr/bin/env python3
"""Approved recovery only: primary absent, exact old Caddy, existing Sales peer.
Preserve private worker and immutable prior stage; no Caddy/HBA/role/provider.
"""
import argparse,hashlib,importlib.util,json,os,re,stat,sys,time,traceback
from pathlib import Path
STATE=Path("/mnt/wokker-db-secure/employee-primary-composed-emergency-v1")
PINS={"emergency_primary_restart_guard.py":"7a6019f5e7e42fa939e74c9dd36af28fae5f00a8","public_employee_guest_composed_runtime.py":"32ae04735f02a0b889a0f992692a479f1b275633"}
HELPERS={"stage_full_worker_off.py":"4fd2e962bca9bad1c6ac71e676934c46d0831ced","start_full_worker_private_off.py":"5f308d1bdf04fc13086543e3d4dc6ccc28d1825e","sales_full_peer_review.py":"e65dac269ce6f157df0ab7185777c1deef1fa67d"}
def need(v):
    if not v:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def gitblob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def raw(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=1000000);return p.read_bytes()
def folder(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022);return p
def module(p,name):
    spec=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def collect(opt):
    source,helpers=folder(opt.source_dir),folder(opt.helper_dir)
    need({p.name for p in source.iterdir()}==set(PINS) and not STATE.exists())
    files={k:raw(source/k) for k in PINS};need(all(gitblob(files[k])==v for k,v in PINS.items()))
    for k,v in HELPERS.items():need(gitblob(raw(helpers/k))==v)
    guard=module(source/"emergency_primary_restart_guard.py","emergency_new_guard");g=guard.original()
    guest,gq,android,aq,ui,base,phases=g.native_state(require_fresh=False);need(phases==("BASELINE","PRIVATE_LOGIN"))
    prev,_,v,r,b,st,op,p,peer,im,pub,h=base
    need(op.inspect_container() is None and b.command(["systemctl","is-active",b.SERVICE],ok=False).returncode!=0
      and android.raw(g.DROP,0o644)==g.DROP_BODY and sha(op.config()[0])==guest.CADDY_SHA
      and op.docker(["container","inspect","wokker-sales-full-web"],missing=True) is None)
    sys.path.insert(0,str(helpers));worker=module(helpers/"start_full_worker_private_off.py","emergency_existing_reader")
    a=raw(worker.STATE/"applied.json");ar=json.loads(a);wp=worker.plan_read(ar["plan_pin"]);c=worker.inspect()
    need(ar["container_id"]==worker.exact_container(c,wp) and c["State"]["Running"] and ar["private_smoke_no_business_query"] is True)
    so=worker.SOCKET.lstat();need((so.st_dev,so.st_ino)==(ar["socket_device"],ar["socket_inode"]) and stat.S_ISSOCK(so.st_mode) and so.st_uid==10008 and so.st_gid==19002 and stat.S_IMODE(so.st_mode)==0o660)
    plan=dict(format="WOKKER_EMERGENCY_PRIMARY_COMPOSED_REVIEW_V1",guard_sha256=sha(files["emergency_primary_restart_guard.py"]),runtime_blob=PINS["public_employee_guest_composed_runtime.py"],source_blobs=PINS,operator_sha256=sha(raw(Path(__file__))),
      combined_state_sha256=sha(raw(g.STATE/"combined-state.json")),old_drop_sha256=sha(g.DROP_BODY),new_drop_sha256=sha(guard.DROP_BODY),
      caddy_sha256=sha(op.config()[0]),worker_applied_sha256=sha(a),worker_container_id=ar["container_id"],primary_absent=True,
      provider_calls=False,business_writes=False,session_revoke=False,caddy_changed=False)
    return plan,files,guard,g,base,ui
def write(p,b,mode=0o600):
    f=os.open(p,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,mode)
    with os.fdopen(f,"wb") as w:os.fchmod(w.fileno(),mode);w.write(b);w.flush();os.fsync(w.fileno())
def review(opt):
    p,*_=collect(opt);out=folder(opt.output_dir);need(not list(out.iterdir()));pin=sha(canon(p));write(out/"review.json",canon({"plan":p,"plan_pin":pin}));print("EMERGENCY_PRIMARY_REVIEW_ABSENT_NO_CHANGES",pin,flush=True)
def apply(opt):
    p,files,guard,g,base,ui=collect(opt);pin=sha(canon(p));reviewed=raw(opt.review_receipt)
    need(json.loads(reviewed)=={"plan":p,"plan_pin":pin} and opt.approved_plan==pin and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",opt.approval_ref))
    q=dict(format="WOKKER_EMERGENCY_PRIMARY_COMPOSED_STATE_V1",plan=p,plan_pin=pin,approval_pin=sha(canon({"plan":pin,"review":sha(reviewed),"ref":opt.approval_ref})))
    STATE.mkdir(mode=0o700)
    for k,data in files.items():write(STATE/k,data,0o444)
    write(STATE/"old-drop",g.DROP_BODY);write(STATE/"state.json",canon(q));write(STATE/"emergency_primary_recovery_off.py",raw(Path(__file__)))
    prev,_,v,r,b,st,op,db,peer,im,pub,h=base
    need(op.inspect_container() is None and sha(op.config()[0])==p["caddy_sha256"])
    ui.replace_drop(g.DROP_BODY,guard.DROP_BODY);b.command(["systemctl","daemon-reload"]);b.command(["systemctl","reset-failed",b.SERVICE]);b.command(["systemctl","start",b.SERVICE],timeout=45)
    guard=module(STATE/"emergency_primary_restart_guard.py","emergency_active_guard")
    for _ in range(90):
        try:guard.check();break
        except Exception:time.sleep(.5)
    else:raise RuntimeError("HOLD_PRIMARY_START_AFTER_APPROVED_COMPOSED_RECOVERY")
    write(STATE/"applied.json",canon({"format":"WOKKER_EMERGENCY_PRIMARY_COMPOSED_APPLIED_V1","plan_pin":pin,"primary_restarted":True,"caddy_changed":False,"session_revoke":False,"worker_preserved":True}),0o400)
    print("EMERGENCY_PRIMARY_HTTPS_READY_WORKER_AND_SESSIONS_PRESERVED",pin,flush=True)
def main():
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","apply"));a.add_argument("--source-dir",required=True);a.add_argument("--helper-dir",required=True);a.add_argument("--output-dir");a.add_argument("--review-receipt");a.add_argument("--approved-plan");a.add_argument("--approval-ref");opt=a.parse_args();need(os.geteuid()==0);globals()[opt.mode](opt)
if __name__=="__main__":
    try:main()
    except Exception as e:
        print("HOLD_EMERGENCY_PRIMARY_RECOVERY",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
