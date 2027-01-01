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
        and p["uid"]==review.UID and p["gid"]==review.GID and p["portal_uid"]==review.PORTAL_UID and p["view_digest"]==review.VIEW_DIGEST and p["control_active"] is False and p["control_plan_pin"] is None and p["base_android_operator_blob"]==review.ANDROID_BLOB and p["base_android_operator_sha256"]==review.ANDROID_SHA and p["base_guest_operator_blob"]==review.GUEST_BLOB and p["base_guest_operator_sha256"]==review.GUEST_SHA)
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
def native_state(require_fresh=True,installed=True):
    sq,sp,before,after=load_state()
    need(not review.CONTROL_STATE.exists() and sha(review.raw(review.UI))==review.UI_SHA and review.gitblob(review.raw(review.ANDROID))==review.ANDROID_BLOB and sha(review.raw(review.ANDROID))==review.ANDROID_SHA
       and review.gitblob(review.raw(review.GUEST))==review.GUEST_BLOB and sha(review.raw(review.GUEST))==review.GUEST_SHA)
    guest=review.module(review.GUEST,"reviewed_full_sales_current_guest")
    gq,android,aq,u,base=guest.get_state(require_drop=False,readiness=False)
    q,m,v,r,b,st,op,p,peer,im,pub,h=base;old=r["plan"]
    need(gq["plan_pin"]==sp["base_guest_plan_pin"] and gq["plan"]["operator_sha256"]==review.GUEST_SHA and sha(review.raw(review.GUEST.parent/"state.json"))==sp["base_guest_state_sha256"]
      and aq["plan_pin"]==sp["base_android_plan_pin"] and aq["plan"]["operator_sha256"]==review.ANDROID_SHA and sha(review.raw(review.ANDROID.parent/"state.json"))==sp["base_android_state_sha256"]
      and sq["old_drop_sha256"]==sha(guest.DROP_BODY) and android.raw(DROP,0o644)==(DROP_BODY if installed else guest.DROP_BODY) and sp["base_ui_plan_pin"]==q["plan_pin"] and sp["base_preview_plan_pin"]==r["plan_pin"]
      and sp["base_image_id"]==im["local_config_id"] and sp["base_ui_operator_sha256"]==review.UI_SHA and sq["approval_pin"] not in (q["approval_pin"],r["approval_pin"],aq["approval_pin"],gq["approval_pin"]))
    need(json.loads(android.raw(android.STATE/"shadow-result.json"))==dict(plan_pin=aq["plan_pin"],public_unchanged=True,provider_calls=False,db_writes=False))
    need(json.loads(android.raw(guest.STATE/"shadow-result.json"))==dict(plan_pin=gq["plan_pin"],public_unchanged=True,provider_calls=False,db_writes=False))
    if require_fresh:
        fresh,keys=u.fresh_info(v);need(fresh==q["plan"]["fresh_source"] and v.roster(p,keys)==old["directory_roster_sha256"])
    # All actual native auth/old Sales directory gates retained; only HBA,
    # ident and socket ACL are explicitly composed with reviewed exact bytes.
    b.imagegate(op,peer,im);h.verify_role(p,r["plan_pin"],True);h.verify_map(p);op.verify_function_bodies(p)
    ident=peer["plan"]["identity"];need(sp["target"]==ident and sp["socket_identity"]==peer["plan"]["socket_identity"])
    need(p.pg("SELECT current_setting('port')='55432' AND current_setting('listen_addresses')='' AND current_setting('unix_socket_directories')='"+op.PG+"' AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL AND (SELECT system_identifier::text FROM pg_control_system())='"+ident["target_system_id"]+"' AND (SELECT oid::bigint FROM pg_database WHERE datname=current_database())="+str(ident["target_db_oid"])+";")=="t")
    need(p.pg("SELECT count(*) FROM central_pilot.web_sessions;")=="0")
    proof=json.loads(v.raw(v.STATE/"directory-peer-applied.json"))
    need(proof=={"format":"EMPLOYEE_SALES_DIRECTORY_PEER_APPLIED_V1","plan_pin":r["plan_pin"],"role":h.ROLE,"hba_after":old["hba_after"],"ident_after":old["ident_after"],"roster_sha256":old["directory_roster_sha256"],"no_business_writes":True})
    need(sha(before[0])==old["hba_after"] and sha(before[1])==old["ident_after"] and before[2]==p.ACL_EXTENDED_RAW)
    need(review.candidate(before[0],before[1],p.HBA_PREFIX,h.PREFIX,before[2],False)==after)
    role=p.pg("SELECT rolcanlogin,rolconnlimit,rolpassword IS NULL FROM pg_authid WHERE rolname='"+review.ROLE+"';")
    need(role in ("f|0|t","t|2|t"));active=role=="t|2|t"
    observed=(p.config(p.HBA)[0],p.config(p.IDENT)[0],actual_acl(p,sp["socket_identity"]))
    current=review.phase(*observed,active,before,after)
    if not installed:need(current=="BASELINE")
    if current in ("HBA_STAGED","ACL_STAGED","PRIVATE_LOGIN"):review.verify_candidate_map(p.pg,False)
    if active:need(review.account()=="EXISTING_LOCKED_ACCOUNT")
    peer_catalog(active)
    need(sha(op.config()[0])==review.ANDROID_CADDY_SHA==sp["caddy_sha256"] and v.preview()[0]==old["preview_sha256"] and v.roster(p,v.preview()[1])==old["directory_roster_sha256"])
    return guest,gq,android,aq,u,base,current
def run():
    guest,gq,android,aq,u,base,current=native_state();prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    pid,proxy,gid=android.peer(op,st)
    # Exact current guest-held v2, Android and Sales preview process. No new Sales mount.
    v.cleanup(b,op,pub);u.remove_ui(v);android.remove_receipt(v);guest.remove_receipt(v)
    auth=v.prepare_receipts(r,st,peerinfo,pub,proxy);u.create_ui(v,prev,False);android.receipt(v,u,aq,False);guest.receipt(android,v,gq,False);android.socket_dir(op.HTTP,op,proxy)
    args=guest.args_guest(android,u,v,op,r["plan"]);child=subprocess.Popen(args,env=guest.ENV)
    try:
        s=guest.wait_ready(op,proxy,child,op.HTTP,op.NAME);c=op.inspect_container();cid=android.verify_container(c,args,im["local_config_id"])
        need(android.peer(op,st)==(pid,proxy,gid));v.probes(op);android.native_probes(op.probe);guest.asset_probes(op.probe)
        v.write(v.RUN/"ready.json",v.canon({"plan_pin":r["plan_pin"],"container_id":cid,"socket_device":s.st_dev,"socket_inode":s.st_ino}))
        guest.profile(gq,android,aq,u,base)
        print("EXISTING_GUEST_HELD_ANDROID_SALES_PREVIEW_READY_FULL_PEER_DELTA_"+current,flush=True);return child.wait()
    except BaseException:
        try:
            c=op.inspect_container()
            if c is not None:need(c["Config"]["Cmd"]==args[args.index("--entrypoint")+3:]);op.stop_exact(im["local_config_id"])
        except Exception:pass
        raise
    finally:
        if op.inspect_container() is None:v.cleanup(b,op,auth);u.remove_ui(v);android.remove_receipt(v);guest.remove_receipt(v)
def stop():
    guest,gq,android,aq,u,base,current=native_state(require_fresh=False);prev,m,v,r,b,st,op,p,peer,im,pub,h=base
    c=op.inspect_container()
    if c is not None:
        args=guest.args_guest(android,u,v,op,r["plan"]);need(c["Config"]["Cmd"]==args[args.index("--entrypoint")+3:] and c["Image"]==im["local_config_id"]);op.stop_exact(im["local_config_id"])
def check():
    guest,gq,android,aq,u,base,current=native_state();guest.profile(gq,android,aq,u,base);print("SALES_FULL_COMPOSED_RESTART_GUARD_"+current+"_GUEST_ANDROID_PREVIEW_UNCHANGED",flush=True)
def check_preinstall():
    guest,gq,android,aq,u,base,current=native_state(installed=False);guest.profile(gq,android,aq,u,base);print("SALES_FULL_COMPOSED_RESTART_PREINSTALL_OK_GUEST_ANDROID_PREVIEW_UNCHANGED",flush=True)
if __name__=="__main__":
    try:
        a=argparse.ArgumentParser();a.add_argument("mode",choices=["check","check_preinstall","run","stop"]);x=a.parse_args();result=globals()[x.mode]();raise SystemExit(result or 0)
    except SystemExit:raise
    except BaseException:print("HOLD_SALES_FULL_COMPOSED_RESTART_GUARD",flush=True);raise SystemExit(78) from None
