#!/usr/bin/env python3
"""Source-only #1116 compatibility wrapper for an approved CONTROL peer delta.

No command to install, alter roles, write HBA/ACL or expose CONTROL routes.
A future independently reviewed transition operator may install this exact
restart/stop wrapper BEFORE an additive peer change. Current portal remains
the original #1116 UI and Sales runtime throughout; no fake baseline hashes.
"""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import control_peer_review_off as review
STATE=Path("/mnt/wokker-db-secure/employee-control-composed-v1")
DROP=Path("/etc/systemd/system/wokker-employee-entry.service.d/90-sales-preview.conf")
DROP_BODY=b"""[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-control-composed-v1/control_composed_restart_guard.py run
ExecStop=
ExecStop=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-control-composed-v1/control_composed_restart_guard.py stop
"""
FILES=("control_peer_review_off.py","control_composed_restart_guard.py","employee_control_public_usage_exact_callable_postverify.sql","employee_control_public_usage_exact_callable_active_catalog.sql","employee_control_public_usage_exact_callable_catalog.sql")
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
    q=json.loads(review.raw(STATE/"composed-state.json"))
    need(type(q)is dict and set(q)=={"format","review_plan_pin","approval_pin","source_sha256","old_drop_sha256","new_drop_sha256","public_routes_changed","business_writes","provider_calls"}
      and q["format"]=="WOKKER_CONTROL_COMPOSED_RESTART_GUARD_V1" and pin(q["review_plan_pin"]) and pin(q["approval_pin"])
      and q["approval_pin"]!=q["review_plan_pin"] and q["new_drop_sha256"]==sha(DROP_BODY)
      and q["public_routes_changed"] is q["business_writes"] is q["provider_calls"] is False
      and set(q["source_sha256"])==set(FILES))
    for f in FILES:need(pin(q["source_sha256"][f]) and sha(review.raw(STATE/f))==q["source_sha256"][f])
    need(review.gitblob(review.raw(STATE/"employee_control_public_usage_exact_callable_postverify.sql"))==review.POSTVERIFY_BLOB
      and review.gitblob(review.raw(STATE/"employee_control_public_usage_exact_callable_catalog.sql"))==review.CALLABLE_BLOB)
    r=json.loads(review.raw(STATE/"review.json"));need(set(r)=={"plan","plan_pin"} and r["plan_pin"]==q["review_plan_pin"]==sha(canon(r["plan"])))
    p=r["plan"];need(p["format"]=="WOKKER_CONTROL_PRIVATE_PEER_REVIEW_OFF_V1" and p["composed_restart_operator_required"] is True and p["role_nologin"] is True and p["public_ingress"] is p["business_writes"] is p["provider_calls"] is False)
    before=tuple(review.raw(STATE/(x+".before")) for x in ("hba","ident","acl"))
    after=tuple(review.raw(STATE/(x+".after")) for x in ("hba","ident","acl"))
    for x,b,a in zip(("hba","ident","acl"),before,after):need(sha(b)==p[x+"_before"] and sha(a)==p[x+"_after"])
    return q,p,before,after
def actual_acl(p,identity):
    d=p.SOCKET.lstat();s=(p.SOCKET/".s.PGSQL.55432").lstat()
    need(p.SOCKET.resolve()==p.SOCKET and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(s.st_mode)
      and stat.S_IMODE(d.st_mode)==0o710 and stat.S_IMODE(s.st_mode)==0o777)
    observed=dict(dir_device=d.st_dev,dir_inode=d.st_ino,dir_uid=d.st_uid,dir_gid=d.st_gid,socket_device=s.st_dev,socket_inode=s.st_ino,socket_uid=s.st_uid,socket_gid=s.st_gid)
    need(observed==identity)
    return os.getxattr(p.SOCKET,p.ACL_XATTR,follow_symlinks=False)
def verify_control(p,plan,before,after,old_role_plan,old_peer,h):
    need(plan["target"]==old_peer["plan"]["identity"] and plan["socket_identity"]==old_peer["plan"]["socket_identity"]
      and sha(before[0])==old_role_plan["hba_after"] and sha(before[1])==old_role_plan["ident_after"] and before[2]==p.ACL_EXTENDED_RAW
      and review.candidate(before[0],before[1],p.HBA_PREFIX,h.PREFIX,before[2])==after)
    state=p.pg("SELECT rolcanlogin,rolconnlimit,rolpassword IS NULL FROM pg_authid WHERE rolname='wokker_control_read';")
    need(state in ("f|-1|t","f|0|t","t|2|t"))
    active_role=state=="t|2|t"
    observed=(p.config(p.HBA)[0],p.config(p.IDENT)[0],actual_acl(p,plan["socket_identity"]))
    current=phase(*observed,active_role,before,after)
    if current in ("HBA_STAGED","ACL_STAGED","PRIVATE_LOGIN"):review.verify_candidate_map(p.pg)
    if active_role:need(review.account()=="EXISTING_LOCKED_ACCOUNT")
    catalog=STATE/("employee_control_public_usage_exact_callable_active_catalog.sql" if active_role else "employee_control_public_usage_exact_callable_postverify.sql")
    expected="CONTROL_LOGIN_CATALOG_OK_HOLD_PRIVATE_RUNTIME" if active_role else "CONTROL_NOLOGIN_CATALOG_OK_HOLD_RUNTIME"
    need(p.pg(review.raw(catalog).decode())==expected+"|t|t|t|t|t|t|"+plan["view_digest"])
    need(p.pg(review.raw(STATE/"employee_control_public_usage_exact_callable_catalog.sql").decode()).splitlines()[-1]=="t|t|0|4|16|"+plan["routine_digest"]+"|0|t")
    return current
def native_state(require_fresh=True):
    # All #1116 original immutable source/state validations retained. Only the
    # HBA/ident/socket proof is explicitly composed below; no synthetic old bytes.
    cq,cp,before,after=load_state()
    need(sha(review.raw(review.UI))==review.UI_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_control_current_ui",review.UI);ui=importlib.util.module_from_spec(spec);spec.loader.exec_module(ui)
    ui.directory(ui.STATE);q=json.loads(ui.raw(ui.STATE/"state.json"));plan=q["plan"]
    need(q["format"]=="WOKKER_NATIVE_SALES_UI_OVERLAY_STATE_V1" and q["plan_pin"]==ui.sha(ui.canon(plan)) and pin(q["approval_pin"])
      and plan["operator_sha256"]==review.UI_SHA and plan["new_drop_sha256"]==ui.sha(ui.DROP) and plan["source_sha256"]==ui.SOURCES and plan["shadow_only"] is False
      and plan["session_continuity"] is True and plan["provider_calls"] is plan["db_role_writes"] is plan["business_writes"] is plan["caddy_restart"] is False)
    need(all(ui.sha(ui.raw(ui.STATE/n,0o600 if n=="employee_sales_button_shadow.py" else 0o444))==h for n,h in ui.SOURCES.items()))
    m=ui.helper(ui.STATE/"employee_sales_button_shadow.py");v=m.module()
    need(ui.raw(ui.STATE/"old-drop")==v.DROP_BODY and ui.sha(v.DROP_BODY)==plan["old_drop_sha256"])
    need(cq["old_drop_sha256"]==sha(ui.DROP) and ui.raw(DROP,0o644)==DROP_BODY)
    r,b,st,op,p,peer,im,pub,h=v.get_state(require_drop=False)
    need(r["plan_pin"]==plan["v3_plan_pin"] and ui.sha(v.raw(v.STATE/"state.json"))==plan["v3_state_sha256"] and im["local_config_id"]==plan["base_image_id"]
      and cp["base_ui_plan_pin"]==q["plan_pin"] and cp["base_sales_plan_pin"]==r["plan_pin"] and cp["base_image_id"]==im["local_config_id"] and cp["base_ui_operator_sha256"]==review.UI_SHA and cq["approval_pin"] not in (q["approval_pin"],r["approval_pin"]))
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
    current=verify_control(p,cp,before,after,old,peer,h)
    need(sha(op.config()[0])==plan["caddy_config_sha256"]==cp["caddy_sha256"] and v.preview()[0]==old["preview_sha256"] and v.roster(p,v.preview()[1])==old["directory_roster_sha256"])
    return ui,q,m,v,r,b,st,op,p,peer,im,pub,h,current
def run():
    ui,q,m,v,r,b,st,op,p,peer,im,pub,h,current=native_state()
    pid,proxy=op.service(st["plan"]["caddy_binary_sha256"])
    # Identical #1116 portal process/arguments and receipts. No Control mount.
    v.cleanup(b,op,pub);ui.remove_ui(v);auth=v.prepare_receipts(r,st,peer,pub,proxy);ui.create_ui(v,q,False)
    op.HTTP.parent.mkdir(mode=0o700);os.chown(op.HTTP.parent,ui.UID,ui.UID);os.chmod(op.HTTP.parent,0o700)
    os.setxattr(op.HTTP.parent,op.ACL_XATTR,op.acl(proxy,7,1),follow_symlinks=False)
    need(stat.S_IMODE(op.HTTP.parent.stat().st_mode)==0o710 and os.getxattr(op.HTTP.parent,op.ACL_XATTR)==op.acl(proxy,7,1))
    child=subprocess.Popen(ui.args_ui(v,op,r["plan"]),env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    try:
        s=v.wait_ready_socket(op,proxy,child);need(b"PUBLIC_EMPLOYEE_SALES_UI_OVERLAY_PINS_OK" in op.docker(["logs",op.NAME]))
        code,body=op.probe("/portal-module-launch.js");need(code==200 and sha(body)==ui.JS_SHA)
        v.probes(op);need(op.service(st["plan"]["caddy_binary_sha256"])==(pid,proxy))
        c=op.inspect_container();need(c is not None and c["Image"]==im["local_config_id"] and c["State"]["Running"])
        v.write(v.RUN/"ready.json",v.canon({"plan_pin":r["plan_pin"],"container_id":c["Id"],"socket_device":s.st_dev,"socket_inode":s.st_ino}))
        ui.profile(q,v,r,op,im)
        print("EMPLOYEE_SALES_UI_READY_CONTROL_DELTA_"+current,flush=True);return child.wait()
    except BaseException:
        try:op.stop_exact(im["local_config_id"])
        except Exception:pass
        raise
    finally:
        if op.inspect_container() is None:v.cleanup(b,op,auth);ui.remove_ui(v)
def stop():
    ui,q,m,v,r,b,st,op,p,peer,im,pub,h,current=native_state(require_fresh=False)
    op.stop_exact(im["local_config_id"])
def check():
    ui,q,m,v,r,b,st,op,p,peer,im,pub,h,current=native_state()
    ui.profile(q,v,r,op,im);print("CONTROL_COMPOSED_RESTART_GUARD_"+current+"_SALES_UNCHANGED",flush=True)
if __name__=="__main__":
    try:
        a=argparse.ArgumentParser();a.add_argument("mode",choices=["check","run","stop"]);v=a.parse_args();result=globals()[v.mode]();raise SystemExit(result or 0)
    except SystemExit:raise
    except BaseException:print("HOLD_CONTROL_COMPOSED_RESTART_GUARD",flush=True);raise SystemExit(78) from None
