#!/usr/bin/env python3
"""Source-only #1116 + #1127 Android + #1139 guest-held v2 compatibility wrapper for an approved CONTROL peer delta.

No command to install, alter roles, write HBA/ACL or expose CONTROL routes.
A future independently reviewed transition operator may install this exact
restart/stop wrapper BEFORE an additive peer change. Current portal remains
the original #1139 guest-held + Android + Sales UI runtime throughout; no fake baseline hashes.
"""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import control_peer_review_off as review
import combined_reader_peer_delta as dual
STATE=Path("/mnt/wokker-db-secure/employee-combined-peer-composed-v1")
DROP=Path("/etc/systemd/system/wokker-employee-entry.service.d/90-sales-preview.conf")
DROP_BODY=b"""[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-combined-peer-composed-v1/control_sales_combined_restart_guard.py run
ExecStop=
ExecStop=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-combined-peer-composed-v1/control_sales_combined_restart_guard.py stop
"""
FILES=("control_peer_review_off.py","control_sales_combined_restart_guard.py","combined_reader_peer_delta.py","employee_control_public_usage_exact_callable_postverify.sql","employee_control_public_usage_exact_callable_active_catalog.sql","employee_control_public_usage_exact_callable_catalog.sql","sales_full_private_peer_catalog.sql")
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):return review.pin(v)
def canon(v):return review.canon(v)
def phase(hba,ident,acl,role_active,before,after):
    need(type(role_active)is bool and len(before)==len(after)==3 and all(a!=b for a,b in zip(before,after)))
    values=(hba,ident,acl)
    allowed=[
      ("BASELINE",before),
      ("IDENT_STAGED",(before[0],after[1],before[2])),
      ("HBA_STAGED",(after[0],after[1],before[2])),
      ("ACL_STAGED",after)]
    if role_active:
        need(values==after);return "PRIVATE_LOGIN"
    for name,expected in allowed:
        if values==expected:return name
    raise RuntimeError("HOLD unreviewed partial delta")
def protected_root(p):
    p=Path(p);s=p.lstat()
    need(p==p.resolve() and p.is_absolute() and s.st_uid==0 and stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode)==0o700)
def load_state():
    protected_root(STATE)
    q=json.loads(review.raw(STATE/"combined-state.json"))
    need(type(q)is dict and set(q)=={"format","control_plan_pin","sales_plan_pin","control_approval_pin","sales_approval_pin","source_sha256","old_drop_sha256","new_drop_sha256","public_routes_changed","business_writes","provider_calls"}
      and q["format"]=="WOKKER_COMBINED_READER_RESTART_GUEST_WEB_V1" and all(pin(q[k]) for k in ("control_plan_pin","sales_plan_pin"))
      and all(q[k] is None or pin(q[k]) for k in ("control_approval_pin","sales_approval_pin"))
      and len({q[k] for k in ("control_plan_pin","sales_plan_pin","control_approval_pin","sales_approval_pin") if q[k] is not None})==2+sum(q[k] is not None for k in ("control_approval_pin","sales_approval_pin"))
      and q["new_drop_sha256"]==sha(DROP_BODY) and q["public_routes_changed"] is q["business_writes"] is q["provider_calls"] is False
      and set(q["source_sha256"])==set(FILES))
    for f in FILES:need(pin(q["source_sha256"][f]) and sha(review.raw(STATE/f))==q["source_sha256"][f])
    need(review.gitblob(review.raw(STATE/"employee_control_public_usage_exact_callable_postverify.sql"))==review.POSTVERIFY_BLOB
      and review.gitblob(review.raw(STATE/"employee_control_public_usage_exact_callable_catalog.sql"))==review.CALLABLE_BLOB
      and review.gitblob(review.raw(STATE/"sales_full_private_peer_catalog.sql"))==dual.SALES_CATALOG_BLOB)
    plans=[]
    for lane in ("control","sales"):
        r=json.loads(review.raw(STATE/(lane+"-review.json")))
        need(set(r)=={"plan","plan_pin"} and r["plan_pin"]==q[lane+"_plan_pin"]==sha(canon(r["plan"])))
        plans.append(r["plan"])
    baseline=tuple(review.raw(STATE/(x+".before")) for x in ("hba","ident","acl"))
    ca=tuple(review.raw(STATE/("control-"+x+".after")) for x in ("hba","ident","acl"))
    sa=tuple(review.raw(STATE/("sales-"+x+".after")) for x in ("hba","ident","acl"))
    return q,plans[0],plans[1],baseline,ca,sa
def actual_acl(p,identity):
    d=p.SOCKET.lstat();s=(p.SOCKET/".s.PGSQL.55432").lstat()
    need(p.SOCKET.resolve()==p.SOCKET and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(s.st_mode)
      and stat.S_IMODE(d.st_mode)==0o710 and stat.S_IMODE(s.st_mode)==0o777)
    observed=dict(dir_device=d.st_dev,dir_inode=d.st_ino,dir_uid=d.st_uid,dir_gid=d.st_gid,socket_device=s.st_dev,socket_inode=s.st_ino,socket_uid=s.st_uid,socket_gid=s.st_gid)
    need(observed==identity)
    return os.getxattr(p.SOCKET,p.ACL_XATTR,follow_symlinks=False)
def approved_phases(q,current):
    need(len(current)==2 and all(q[lane+"_approval_pin"] is not None or phase=="BASELINE" for lane,phase in zip(("control","sales"),current)))
def native_state(require_fresh=True):
    # Exact current guest-held v2 state loader skips only old whole-HBA readiness.
    # Explicitly restore all omitted native/Android/Sales gates against approved delta.
    cq,cp,sp,baseline,ca,sa=load_state()
    need(sha(review.raw(review.GUEST))==review.GUEST_SHA and sha(review.raw(review.ANDROID))==review.ANDROID_SHA and sha(review.raw(review.UI))==review.UI_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_control_current_guest",review.GUEST);guest=importlib.util.module_from_spec(spec);spec.loader.exec_module(guest)
    gq,android,aq,ui,base=guest.get_state(require_drop=False,readiness=False)
    q,m,v,r,b,st,op,p,peer,im,pub,h=base;plan=q["plan"]
    need(cq["old_drop_sha256"]==sha(guest.DROP_BODY) and android.raw(DROP,0o644)==DROP_BODY
      and cp["base_guest_plan_pin"]==gq["plan_pin"] and cp["base_guest_state_sha256"]==sha(android.raw(guest.STATE/"state.json")) and cp["base_guest_operator_sha256"]==review.GUEST_SHA
      and cp["base_android_plan_pin"]==aq["plan_pin"] and cp["base_android_state_sha256"]==sha(android.raw(android.STATE/"state.json"))
      and cp["base_android_operator_sha256"]==review.ANDROID_SHA and cp["base_ui_plan_pin"]==q["plan_pin"] and cp["base_sales_plan_pin"]==r["plan_pin"]
      and cp["base_image_id"]==im["local_config_id"] and cp["base_ui_operator_sha256"]==review.UI_SHA and all(cq[k] not in (gq["approval_pin"],aq["approval_pin"],q["approval_pin"],r["approval_pin"]) for k in ("control_approval_pin","sales_approval_pin")))
    need(json.loads(android.raw(android.STATE/"applied.json"))==dict(plan_pin=aq["plan_pin"],session_continuity=True,apk_changed=False,provider_calls=False,db_role_writes=False,caddy_changed=True))
    need(json.loads(android.raw(guest.STATE/"applied.json"))==dict(plan_pin=gq["plan_pin"],session_continuity=True,caddy_restart=False,apk_changed=False,provider_calls=False,db_role_writes=False))
    need(json.loads(android.raw(android.STATE/"shadow-result.json"))==dict(plan_pin=aq["plan_pin"],public_unchanged=True,provider_calls=False,db_writes=False) and
      json.loads(android.raw(guest.STATE/"shadow-result.json"))==dict(plan_pin=gq["plan_pin"],public_unchanged=True,provider_calls=False,db_writes=False))
    if require_fresh:
        fresh,keys=ui.fresh_info(v);need(fresh==plan["fresh_source"] and v.roster(p,keys)==r["plan"]["directory_roster_sha256"])
    # Preserve all old active_db checks except the exact three explicitly
    # governed transition objects; do not call/patch old gate with fake values.
    old=r["plan"];b.imagegate(op,peer,im);h.verify_role(p,r["plan_pin"],True);h.verify_map(p);op.verify_function_bodies(p)
    ident=peer["plan"]["identity"]
    need(p.pg("SELECT current_setting('port')='55432' AND current_setting('listen_addresses')='' AND current_setting('unix_socket_directories')='"+op.PG+"' AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL AND (SELECT system_identifier::text FROM pg_control_system())='"+ident["target_system_id"]+"' AND (SELECT oid::bigint FROM pg_database WHERE datname=current_database())="+str(ident["target_db_oid"])+";")=="t")
    need(p.pg("SELECT count(*) FROM central_pilot.web_sessions;")=="0")
    proof=json.loads(v.raw(v.STATE/"directory-peer-applied.json"))
    need(proof=={"format":"EMPLOYEE_SALES_DIRECTORY_PEER_APPLIED_V1","plan_pin":r["plan_pin"],"role":h.ROLE,"hba_after":old["hba_after"],"ident_after":old["ident_after"],"roster_sha256":old["directory_roster_sha256"],"no_business_writes":True})
    current=dual.verify_pair(p,cp,sp,baseline,ca,sa,old,peer,h,actual_acl,STATE)
    approved_phases(cq,current)
    need(sha(op.config()[0])==review.ANDROID_CADDY_SHA==guest.CADDY_SHA==cp["caddy_sha256"] and v.preview()[0]==old["preview_sha256"] and v.roster(p,v.preview()[1])==old["directory_roster_sha256"])
    return guest,gq,android,aq,ui,base,current
def run():
    guest,gq,android,aq,ui,base,current=native_state()
    prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    pid,proxy,gid=android.peer(op,st)
    # Exact current guest-held native+browser runtime, 26 binds unchanged.
    v.cleanup(b,op,pub);ui.remove_ui(v);android.remove_receipt(v);guest.remove_receipt(v)
    auth=v.prepare_receipts(r,st,peerinfo,pub,proxy);ui.create_ui(v,prev,False);android.receipt(v,ui,aq,False);guest.receipt(android,v,gq,False)
    android.socket_dir(op.HTTP,op,proxy)
    args=guest.args_guest(android,ui,v,op,r["plan"]);child=subprocess.Popen(args,env=guest.ENV)
    try:
        s=guest.wait_ready(op,proxy,child,op.HTTP,op.NAME)
        c=op.inspect_container();cid=android.verify_container(c,args,im["local_config_id"])
        need(android.peer(op,st)==(pid,proxy,gid))
        v.probes(op);android.native_probes(op.probe);guest.asset_probes(op.probe)
        v.write(v.RUN/"ready.json",v.canon({"plan_pin":r["plan_pin"],"container_id":cid,"socket_device":s.st_dev,"socket_inode":s.st_ino}))
        guest.profile(gq,android,aq,ui,base)
        print("GUEST_HELD_WEB_ASSETS_READY_CONTROL_DELTA_"+"_".join(current),flush=True);return child.wait()
    except BaseException:
        try:
            c=op.inspect_container()
            if c is not None:need(c["Config"]["Cmd"]==args[args.index("--entrypoint")+3:]);op.stop_exact(im["local_config_id"])
        except Exception:pass
        raise
    finally:
        if op.inspect_container() is None:v.cleanup(b,op,auth);ui.remove_ui(v);android.remove_receipt(v);guest.remove_receipt(v)
def stop():
    guest,gq,android,aq,ui,base,current=native_state(require_fresh=False)
    prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    c=op.inspect_container()
    if c is not None:
        a=guest.args_guest(android,ui,v,op,r["plan"]);need(c["Config"]["Cmd"]==a[a.index("--entrypoint")+3:] and c["Image"]==im["local_config_id"])
        op.stop_exact(im["local_config_id"])
def check():
    guest,gq,android,aq,ui,base,current=native_state()
    guest.profile(gq,android,aq,ui,base);print("CONTROL_COMPOSED_RESTART_GUARD_"+"_".join(current)+"_GUEST_ANDROID_SALES_UNCHANGED",flush=True)
if __name__=="__main__":
    try:
        a=argparse.ArgumentParser();a.add_argument("mode",choices=["check","run","stop"]);v=a.parse_args();result=globals()[v.mode]();raise SystemExit(result or 0)
    except SystemExit:raise
    except BaseException:print("HOLD_CONTROL_COMPOSED_RESTART_GUARD",flush=True);raise SystemExit(78) from None
