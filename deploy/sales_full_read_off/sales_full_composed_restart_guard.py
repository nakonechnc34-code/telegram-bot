#!/usr/bin/env python3
"""OFF composed restart guard for existing #1116 portal while adding full Sales peer.

Only the already-running old preview portal is restarted by run/stop. The
full Sales worker/route and provider remain OFF; exact reviewed HBA/ident/ACL
prefix phases preserve either the unchanged #1116 or complete #1130 peer.
No changes are made by check/import. Install only after separate approval.
"""
import argparse,importlib.util,json,os,stat,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import sales_full_peer_review as review
STATE=Path("/mnt/wokker-db-secure/sales-full-peer-composed-v1")
DROP=Path("/etc/systemd/system/wokker-employee-entry.service.d/90-sales-preview.conf")
DROP_BODY=b"""[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /mnt/wokker-db-secure/sales-full-peer-composed-v1/sales_full_composed_restart_guard.py run
ExecStop=
ExecStop=/usr/bin/python3 -I -B /mnt/wokker-db-secure/sales-full-peer-composed-v1/sales_full_composed_restart_guard.py stop
"""
FILES={"sales_full_peer_review.py","sales_full_composed_restart_guard.py","private_peer_catalog.sql"}
need=review.need;sha=review.sha;pin=review.pin;canon=review.canon
def load_state():
    s=STATE.lstat();need(STATE.resolve()==STATE and s.st_uid==0 and stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode)==0o700)
    q=json.loads(review.raw(STATE/"composed-state.json"))
    need(type(q)is dict and set(q)=={"format","review_plan_pin","approval_pin","source_sha256","old_drop_sha256","new_drop_sha256","public_routes_changed","business_writes","provider_calls"}
      and q["format"]=="WOKKER_SALES_FULL_COMPOSED_RESTART_GUARD_V1" and pin(q["review_plan_pin"]) and pin(q["approval_pin"]) and q["approval_pin"]!=q["review_plan_pin"]
      and q["new_drop_sha256"]==sha(DROP_BODY) and q["public_routes_changed"] is q["business_writes"] is q["provider_calls"] is False and set(q["source_sha256"])==FILES)
    for f in FILES:need(pin(q["source_sha256"][f]) and sha(review.raw(STATE/f))==q["source_sha256"][f])
    r=json.loads(review.raw(STATE/"review.json"));need(set(r)=={"plan","plan_pin"} and r["plan_pin"]==q["review_plan_pin"]==sha(canon(r["plan"])))
    p=r["plan"];need(p["format"]=="WOKKER_SALES_FULL_PRIVATE_PEER_REVIEW_OFF_V1" and p["composed_restart_operator_required"] is True and p["role_nologin"] is True and p["public_ingress"] is p["business_writes"] is p["provider_calls"] is False
        and p["uid"]==review.UID and p["gid"]==review.GID and p["portal_uid"]==review.PORTAL_UID and p["view_digest"]==review.VIEW_DIGEST and type(p["control_active"])is bool)
    before=tuple(review.raw(STATE/(x+".before")) for x in ("hba","ident","acl"));after=tuple(review.raw(STATE/(x+".after")) for x in ("hba","ident","acl"))
    for x,b,a in zip(("hba","ident","acl"),before,after):need(sha(b)==p[x+"_before"] and sha(a)==p[x+"_after"])
    return q,p,before,after
def actual_acl(p,identity):
    d=p.SOCKET.lstat();s=(p.SOCKET/".s.PGSQL.55432").lstat()
    need(p.SOCKET.resolve()==p.SOCKET and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(s.st_mode) and stat.S_IMODE(d.st_mode)==0o710 and stat.S_IMODE(s.st_mode)==0o777)
    observed=dict(dir_device=d.st_dev,dir_inode=d.st_ino,dir_uid=d.st_uid,dir_gid=d.st_gid,socket_device=s.st_dev,socket_inode=s.st_ino,socket_uid=s.st_uid,socket_gid=s.st_gid)
    need(observed==identity)
    return os.getxattr(p.SOCKET,p.ACL_XATTR,follow_symlinks=False)
def peer_catalog(active):
    sql=review.raw(STATE/"private_peer_catalog.sql",65536)
    cmd=["runuser","-u","postgres","--","psql","-X","-At","-h","/mnt/wokker-db-secure/socket","-p","55432","-d","postgres","-v","expected_database_oid=5","-v","expected_system_identifier=7725413652487463386","-v","expected_view_digest="+review.VIEW_DIGEST,"-v","expected_reader_login="+("true" if active else "false")]
    z=subprocess.run(cmd,input=sql,capture_output=True,timeout=15,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"});need(z.returncode==0)
    lines=z.stdout.decode().splitlines();need(lines[-1]=="SALES_FULL_READ_PRIVATE_PEER_CATALOG_OK")
    j=[json.loads(x) for x in lines if x.startswith("{")]
    need(j==[{"kind":"SALES_FULL_READ_PRIVATE_PEER_CATALOG_NO_ROWS","identity_ok":True,"roles_expected":True,"views_ok":True,"data_acl_ok":True,"capabilities_ok":True,"hba_ident_syntax_ok":True,"view_digest":review.VIEW_DIGEST,"source_columns":82,"views":14}])
def control_baseline(plan,before,p,old,peer,h,q,r,im):
    if not plan["control_active"]:
        need(not review.CONTROL_STATE.exists() and plan["control_plan_pin"] is None and sha(before[0])==old["hba_after"] and sha(before[1])==old["ident_after"] and before[2]==p.ACL_EXTENDED_RAW)
        return
    path=review.CONTROL_STATE/"control_composed_restart_guard.py";need(review.gitblob(review.raw(path))==review.CONTROL_GUARD_BLOB)
    sys.path.insert(0,str(review.CONTROL_STATE));cg=review.module(path,"sales_full_composed_control_baseline")
    cq,cp,cb,ca=cg.load_state()
    need(cq["review_plan_pin"]==plan["control_plan_pin"] and ca==before and cp["base_ui_plan_pin"]==q["plan_pin"] and cp["base_sales_plan_pin"]==r["plan_pin"] and cp["base_image_id"]==im["local_config_id"] and cp["target"]==peer["plan"]["identity"] and cp["socket_identity"]==peer["plan"]["socket_identity"])
    need(sha(cb[0])==old["hba_after"] and sha(cb[1])==old["ident_after"] and cb[2]==p.ACL_EXTENDED_RAW and cg.review.candidate(cb[0],cb[1],p.HBA_PREFIX,h.PREFIX,cb[2])==ca)
    need(p.pg("SELECT rolcanlogin,rolconnlimit,rolpassword IS NULL FROM pg_authid WHERE rolname='wokker_control_read';")=="t|2|t" and cg.review.account()=="EXISTING_LOCKED_ACCOUNT")
    cg.review.verify_candidate_map(p.pg)
    need(p.pg(cg.review.raw(review.CONTROL_STATE/"employee_control_public_usage_exact_callable_active_catalog.sql").decode())=="CONTROL_LOGIN_CATALOG_OK_HOLD_PRIVATE_RUNTIME|t|t|t|t|t|t|"+cp["view_digest"])
    need(p.pg(cg.review.raw(review.CONTROL_STATE/"employee_control_public_usage_exact_callable_catalog.sql").decode()).splitlines()[-1]=="t|t|0|4|16|"+cp["routine_digest"]+"|0|t")
def native_state(require_fresh=True):
    sq,sp,before,after=load_state()
    need(sha(review.raw(review.UI))==review.UI_SHA)
    ui=review.module(review.UI,"reviewed_full_sales_current_ui")
    ui.directory(ui.STATE);q=json.loads(ui.raw(ui.STATE/"state.json"));plan=q["plan"]
    need(q["format"]=="WOKKER_NATIVE_SALES_UI_OVERLAY_STATE_V1" and q["plan_pin"]==ui.sha(ui.canon(plan)) and pin(q["approval_pin"])
      and plan["operator_sha256"]==review.UI_SHA and plan["new_drop_sha256"]==ui.sha(ui.DROP) and plan["source_sha256"]==ui.SOURCES and plan["shadow_only"] is False
      and plan["session_continuity"] is True and plan["provider_calls"] is plan["db_role_writes"] is plan["business_writes"] is plan["caddy_restart"] is False)
    need(all(ui.sha(ui.raw(ui.STATE/n,0o600 if n=="employee_sales_button_shadow.py" else 0o444))==h for n,h in ui.SOURCES.items()))
    m=ui.helper(ui.STATE/"employee_sales_button_shadow.py");v=m.module()
    need(ui.raw(ui.STATE/"old-drop")==v.DROP_BODY and ui.sha(v.DROP_BODY)==plan["old_drop_sha256"] and ui.raw(DROP,0o644)==DROP_BODY)
    if sp["control_active"]:
        cgpath=review.CONTROL_STATE/"control_composed_restart_guard.py";need(review.gitblob(review.raw(cgpath))==review.CONTROL_GUARD_BLOB)
        cg=review.module(cgpath,"sales_full_old_drop_control");need(sq["old_drop_sha256"]==sha(cg.DROP_BODY))
    else:need(sq["old_drop_sha256"]==sha(ui.DROP))
    r,b,st,op,p,peer,im,pub,h=v.get_state(require_drop=False)
    need(r["plan_pin"]==plan["v3_plan_pin"] and ui.sha(v.raw(v.STATE/"state.json"))==plan["v3_state_sha256"] and im["local_config_id"]==plan["base_image_id"]
      and sp["base_ui_plan_pin"]==q["plan_pin"] and sp["base_preview_plan_pin"]==r["plan_pin"] and sp["base_image_id"]==im["local_config_id"] and sp["base_ui_operator_sha256"]==review.UI_SHA and sq["approval_pin"] not in (q["approval_pin"],r["approval_pin"]))
    if require_fresh:
        fresh,keys=ui.fresh_info(v);need(fresh==plan["fresh_source"] and v.roster(p,keys)==r["plan"]["directory_roster_sha256"])
    old=r["plan"];b.imagegate(op,peer,im);h.verify_role(p,r["plan_pin"],True);h.verify_map(p);op.verify_function_bodies(p)
    ident=peer["plan"]["identity"];need(sp["target"]==ident and sp["socket_identity"]==peer["plan"]["socket_identity"])
    need(p.pg("SELECT current_setting('port')='55432' AND current_setting('listen_addresses')='' AND current_setting('unix_socket_directories')='"+op.PG+"' AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL AND (SELECT system_identifier::text FROM pg_control_system())='"+ident["target_system_id"]+"' AND (SELECT oid::bigint FROM pg_database WHERE datname=current_database())="+str(ident["target_db_oid"])+";")=="t")
    need(p.pg("SELECT count(*) FROM central_pilot.web_sessions;")=="0")
    proof=json.loads(v.raw(v.STATE/"directory-peer-applied.json"))
    need(proof=={"format":"EMPLOYEE_SALES_DIRECTORY_PEER_APPLIED_V1","plan_pin":r["plan_pin"],"role":h.ROLE,"hba_after":old["hba_after"],"ident_after":old["ident_after"],"roster_sha256":old["directory_roster_sha256"],"no_business_writes":True})
    control_baseline(sp,before,p,old,peer,h,q,r,im)
    need(review.candidate(before[0],before[1],p.HBA_PREFIX,h.PREFIX,before[2],sp["control_active"])==after)
    role=p.pg("SELECT rolcanlogin,rolconnlimit,rolpassword IS NULL FROM pg_authid WHERE rolname='"+review.ROLE+"';")
    need(role in ("f|0|t","t|2|t"));active=role=="t|2|t"
    observed=(p.config(p.HBA)[0],p.config(p.IDENT)[0],actual_acl(p,sp["socket_identity"]))
    current=review.phase(*observed,active,before,after)
    if current in ("HBA_STAGED","ACL_STAGED","PRIVATE_LOGIN"):review.verify_candidate_map(p.pg,sp["control_active"])
    if active:need(review.account()=="EXISTING_LOCKED_ACCOUNT")
    peer_catalog(active)
    need(sha(op.config()[0])==plan["caddy_config_sha256"]==sp["caddy_sha256"] and v.preview()[0]==old["preview_sha256"] and v.roster(p,v.preview()[1])==old["directory_roster_sha256"])
    return ui,q,m,v,r,b,st,op,p,peer,im,pub,h,current
def run():
    ui,q,m,v,r,b,st,op,p,peer,im,pub,h,current=native_state()
    pid,proxy=op.service(st["plan"]["caddy_binary_sha256"])
    # Identical current #1116 portal process/arguments and receipts. No new Sales mount.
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
        print("EMPLOYEE_SALES_PREVIEW_READY_FULL_PEER_DELTA_"+current,flush=True);return child.wait()
    except BaseException:
        try:op.stop_exact(im["local_config_id"])
        except Exception:pass
        raise
    finally:
        if op.inspect_container() is None:v.cleanup(b,op,auth);ui.remove_ui(v)
def stop():
    ui,q,m,v,r,b,st,op,p,peer,im,pub,h,current=native_state(require_fresh=False);op.stop_exact(im["local_config_id"])
def check():
    ui,q,m,v,r,b,st,op,p,peer,im,pub,h,current=native_state();ui.profile(q,v,r,op,im);print("SALES_FULL_COMPOSED_RESTART_GUARD_"+current+"_PREVIEW_UNCHANGED",flush=True)
if __name__=="__main__":
    try:
        a=argparse.ArgumentParser();a.add_argument("mode",choices=["check","run","stop"]);x=a.parse_args();result=globals()[x.mode]();raise SystemExit(result or 0)
    except SystemExit:raise
    except BaseException:print("HOLD_SALES_FULL_COMPOSED_RESTART_GUARD",flush=True);raise SystemExit(78) from None
