#!/usr/bin/env python3
"""Composed restart guard for existing entry independent of full Sales sidecar.

No source monkeypatch: revalidate exact legacy state and approved peer deltas.
Only additional Caddy digest allowed is root-approved exact sidecar config;
entry probes are direct to its own socket so Sales failure cannot block entry.
"""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess,sys,traceback
from pathlib import Path
STATE=Path("/mnt/wokker-db-secure/employee-full-sales-web-v2")
COMBINED=Path("/mnt/wokker-db-secure/employee-combined-peer-composed-v1/control_sales_combined_restart_guard.py")
COMBINED_BLOB="54948f8989748f3bfe69ee6e07c83bb75e23bb3a"
PRIMARY_RUNTIME="public_employee_guest_composed_runtime.py"
PRIMARY_RUNTIME_BLOB="32ae04735f02a0b889a0f992692a479f1b275633"
EMERGENCY=Path("/mnt/wokker-db-secure/employee-primary-composed-emergency-v1/emergency_primary_restart_guard.py")
EMERGENCY_SHA="acdca0f12aa29db39c711568e6fe42665b69072ee2433afca87cdb9eb4a34a05"
DROP=Path("/etc/systemd/system/wokker-employee-entry.service.d/90-sales-preview.conf")
OLD_DROP_BODY=b"""[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-full-sales-web-v2/full_sales_entry_restart_guard.py run
ExecStop=
ExecStop=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-full-sales-web-v2/full_sales_entry_restart_guard.py stop
"""
MGMT=Path("/mnt/wokker-db-secure/employee-owner-management-v1")
OLD_GUARD=STATE/"full_sales_entry_restart_guard.py"
SOURCE_BLOBS={"Caddyfile.old-exact":"5b7413de5399a15876b4397d395f9e521ef1cab6","public_employee_management_runtime.py":"6a97d602fbb9a67a2cb7e480610bedae3e830c7d","owner_management_status_donor.py":"c56ba7fdba42bbcaad4c7d4904daffd4ed33ee6e","admin_management_status.py":"077033bd6ba720cc16d98a2daf6733317ca86d88","admin_management_metrics_schema.py":"6e24c93250730fceb6ae9211cb670e64930885f5","admin_management_metrics_export_off.py":"2aa5c56d892ee5b1c671d3941d8c37609d2b6305","management.html":"0158bd0ac2e8eef26a7d534e46a9dabd344bb9b0","management.css":"7c6e453d998753c2a7588769e04565decd17c6d1","management.js":"514dbcddb8ab572b952b5369abcd40c4d01bbce7","Caddyfile.employee-management":"74304fdd29cf104620edc65231dfd4f9ff05dc55"}
DROP_BODY=OLD_DROP_BODY.replace(b"/mnt/wokker-db-secure/employee-full-sales-web-v2/full_sales_entry_restart_guard.py",b"/mnt/wokker-db-secure/employee-owner-management-v1/management_primary_restart_guard.py")
def need(v):
    if not v:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def gitblob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def raw(p):
    p=Path(p);s=p.lstat();need(p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and s.st_size<=1000000);return p.read_bytes()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def management_state():
    q=json.loads(raw(MGMT/"state.json"));p=q["plan"]
    need(q["format"]=="WOKKER_OWNER_MANAGEMENT_PRIMARY_STATE_V1" and pin(q["approval_pin"]) and q["plan_pin"]==sha(canon(p)) and p["provider_calls"] is p["business_writes"] is p["session_revoke"] is False
      and p["old_guard_sha256"]==sha(raw(OLD_GUARD)) and p["guard_sha256"]==sha(raw(Path(__file__)))
      and p["old_drop_sha256"]==sha(OLD_DROP_BODY) and p["new_drop_sha256"]==sha(DROP_BODY)
      and p["new_caddy_sha256"]==sha(raw(MGMT/"profile-source"/"Caddyfile.employee-management"))
      and p["old_caddy_sha256"]==sha(raw(MGMT/"profile-source"/"Caddyfile.old-exact")))
    need(p["runtime_sha256"]==sha(raw(MGMT/"profile-source"/"public_employee_management_runtime.py")) and p["source_blobs"]==SOURCE_BLOBS==json.loads(raw(MGMT/"sources.json")))
    for name,b in p["source_blobs"].items():need(gitblob(raw(MGMT/"profile-source"/name))==b)
    need(p["owner_receipt_sha256"]==sha(raw(MGMT/"owner-source"/"owner.json")))
    for name in ("owner_management_status_donor.py","admin_management_status.py","admin_management_metrics_schema.py","management.html","management.css","management.js"):need(gitblob(raw(MGMT/"owner-source"/name))==SOURCE_BLOBS[name])
    return q
def management_caddy(op,release):
    p=management_state()["plan"]
    need(p["old_caddy_sha256"]==release["plan"]["new_caddy_sha256"])
    return sha(op.config()[0]) in (p["old_caddy_sha256"],p["new_caddy_sha256"])
def emergency():
    need(sha(raw(EMERGENCY))==EMERGENCY_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_recovered_primary",EMERGENCY);e=importlib.util.module_from_spec(spec);spec.loader.exec_module(e);return e
def release_state():
    e=emergency();g,eq=e.release_state()
    q=json.loads(raw(STATE/"state.json"));p=q["plan"];ea=raw(e.STATE/"applied.json")
    need(q["format"]=="WOKKER_FULL_SALES_WEB_SIDECAR_STATE_V2" and q["plan_pin"]==sha(canon(p)) and pin(q["approval_pin"]) and
      p["entry_guard_sha256"]==sha(raw(OLD_GUARD)) and p["old_drop_sha256"]==sha(e.DROP_BODY) and p["new_drop_sha256"]==sha(OLD_DROP_BODY)
      and p["emergency_state_sha256"]==sha(raw(e.STATE/"state.json")) and p["emergency_applied_sha256"]==sha(ea)
      and json.loads(ea)==dict(format="WOKKER_EMERGENCY_PRIMARY_COMPOSED_APPLIED_V1",plan_pin=eq["plan_pin"],primary_restarted=True,caddy_changed=False,session_revoke=False,worker_preserved=True)
      and sha(raw(STATE/"old-drop"))==p["old_drop_sha256"] and sha(raw(STATE/"old-Caddyfile"))==p["old_caddy_sha256"]
      and sha(raw(STATE/"Caddyfile.employee-full-sales-sidecar"))==p["new_caddy_sha256"]
      and p["provider_calls"] is p["business_writes"] is p["session_revoke"] is False and p["future_primary_composed_restart"] is p["primary_restart"] is p["caddy_restart"] is True
      and p["source_blobs"][PRIMARY_RUNTIME]==PRIMARY_RUNTIME_BLOB and gitblob(raw(STATE/PRIMARY_RUNTIME))==PRIMARY_RUNTIME_BLOB)
    return g,q
def legacy_state(guest,release):
    # Same immutable state/pins as exact guest and Android operators. The only
    # dynamic config difference is the separately approved old/new Caddy file.
    a=guest.load();a.directory(guest.STATE);gq=json.loads(a.raw(guest.STATE/"state.json"));gplan=gq["plan"]
    need(gq["format"]=="WOKKER_GUEST_HELD_WEB_ASSETS_STATE_V1" and gq["plan_pin"]==guest.sha(guest.canon(gplan)) and a.pin(gq["approval_pin"])
      and gplan["operator_sha256"]==sha(raw(Path(guest.__file__))) and gplan["source_sha256"]==guest.SOURCES and gplan["new_drop_sha256"]==sha(guest.DROP_BODY)
      and gplan["session_continuity"] is True and gplan["provider_calls"] is gplan["business_writes"] is gplan["db_role_writes"] is gplan["caddy_restart"] is gplan["apk_changed"] is False)
    guest.sources(a,guest.STATE,True);a.directory(a.STATE);aq=json.loads(a.raw(a.STATE/"state.json"));ap=aq["plan"]
    need(aq["format"]=="WOKKER_EXISTING_ANDROID_OVERLAY_STATE_V1" and aq["plan_pin"]==a.sha(a.canon(ap)) and a.pin(aq["approval_pin"])
      and ap["shadow_only"] is False and ap["operator_sha256"]==sha(raw(Path(a.__file__))) and ap["sources"]==a.SOURCES and ap["new_drop_sha256"]==sha(a.DROP_BODY)
      and ap["session_continuity"] is True and ap["apk_changed"] is ap["provider_calls"] is ap["db_role_writes"] is ap["business_writes"] is ap["push_enabled"] is ap["ota_enabled"] is False)
    files=a.sources(a.STATE,True);u=a.load_base();u.directory(a.BASE);q=json.loads(u.raw(a.BASE/"state.json"));plan=q["plan"]
    need(q["format"]=="WOKKER_NATIVE_SALES_UI_OVERLAY_STATE_V1" and q["plan_pin"]==sha(u.canon(plan)) and pin(q["approval_pin"])
      and plan["operator_sha256"]==a.BASE_SHA and plan["new_drop_sha256"]==sha(u.DROP) and plan["source_sha256"]==u.SOURCES
      and plan["shadow_only"] is False and plan["session_continuity"] is True
      and plan["provider_calls"] is plan["db_role_writes"] is plan["business_writes"] is plan["caddy_restart"] is False)
    need(all(sha(u.raw(a.BASE/n,0o600 if n=="employee_sales_button_shadow.py" else 0o444))==h for n,h in u.SOURCES.items()))
    m=u.helper(a.BASE/"employee_sales_button_shadow.py");v=m.module();need(u.raw(a.BASE/"old-drop")==v.DROP_BODY and sha(v.DROP_BODY)==plan["old_drop_sha256"])
    r,b,st,op,p,peer,im,pub,h=v.get_state(require_drop=False)
    need(r["plan_pin"]==plan["v3_plan_pin"] and sha(v.raw(v.STATE/"state.json"))==plan["v3_state_sha256"] and im["local_config_id"]==plan["base_image_id"])
    need(plan["caddy_config_sha256"]==a.OLD_CADDY_SHA and management_caddy(op,release)
      and sha(op.command(["systemctl","cat",op.SERVICE]))==st["plan"]["caddy_unit_sha256"])
    base=(q,m,v,r,b,st,op,p,peer,im,pub,h)
    old=a.raw(a.STATE/"old-Caddyfile");a.native_caddy(old,files["Caddyfile.employee-android-pilot"])
    need(a.raw(a.STATE/"old-drop")==u.DROP and sha(u.DROP)==ap["old_drop_sha256"] and sha(u.raw(a.BASE/"state.json"))==ap["base_ui_state_sha256"]
      and q["plan_pin"]==ap["base_ui_plan_pin"] and plan["fresh_source"]==ap["base_source"] and im["local_config_id"]==ap["base_image_id"])
    need(sha(a.raw(guest.BASE/"state.json"))==gplan["base_android_state_sha256"] and aq["plan_pin"]==gplan["base_android_plan_pin"] and im["local_config_id"]==gplan["base_image_id"]
      and a.raw(guest.STATE/"old-drop")==a.DROP_BODY and sha(a.DROP_BODY)==gplan["old_drop_sha256"] and gplan["caddy_sha256"]==guest.CADDY_SHA==release["plan"]["old_caddy_sha256"])
    return gq,a,aq,u,base
def native_state(require_fresh=True):
    g,release=release_state();review=g.review;dual=g.dual;STATE=g.STATE
    # Exact current guest-held v2 state loader skips only old whole-HBA readiness.
    # Explicitly restore all omitted native/Android/Sales gates against approved delta.
    cq,cp,sp,baseline,ca,sa=g.load_state()
    need(sha(review.raw(review.GUEST))==review.GUEST_SHA and sha(review.raw(review.ANDROID))==review.ANDROID_SHA and sha(review.raw(review.UI))==review.UI_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_control_current_guest",review.GUEST);guest=importlib.util.module_from_spec(spec);spec.loader.exec_module(guest)
    gq,android,aq,ui,base=legacy_state(guest,release)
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
    current=dual.verify_pair(p,cp,sp,baseline,ca,sa,old,peer,h,g.actual_acl,STATE)
    g.approved_phases(cq,current);need(current==("BASELINE","PRIVATE_LOGIN"))
    need(management_caddy(op,release) and review.ANDROID_CADDY_SHA==guest.CADDY_SHA==cp["caddy_sha256"]==release["plan"]["old_caddy_sha256"] and v.preview()[0]==old["preview_sha256"] and v.roster(p,v.preview()[1])==old["directory_roster_sha256"])
    return guest,gq,android,aq,ui,base,current

def primary_args(guest,android,ui,v,op,r,composed):
    args=list(guest.args_guest(android,ui,v,op,r["plan"]))
    if composed:
        orig="/run/public_employee_guest_held_runtime.py";new="/run/"+PRIMARY_RUNTIME
        need(args.count(orig)==1 and args.count("--entrypoint")==1)
        args[args.index(orig)]=new
        i=args.index("--entrypoint");args[i:i]=["-v",str(STATE/PRIMARY_RUNTIME)+":"+new+":ro"]
        need(len({x.rsplit(":",2)[1] for i,x in enumerate(args) if i and args[i-1]=="-v"})==sum(1 for x in args if x=="-v"))
    # Dedicated owner management runtime; preserve original runtime bind.
    orig="/run/"+PRIMARY_RUNTIME;new="/run/public_employee_management_runtime.py"
    need(composed and args.count(orig)==1 and args.count("--entrypoint")==1)
    args[args.index(orig)]=new;i=args.index("--entrypoint")
    args[i:i]=["-v",str(MGMT/"profile-source"/"public_employee_management_runtime.py")+":"+new+":ro","-v",str(MGMT/"owner-source")+":/run/wokker-portal-management-source-v1:ro","-v","/run/wokker-portal-management-status-v1:/run/wokker-portal-management-status-v1:ro"]
    need(len({x.rsplit(":",2)[1] for i,x in enumerate(args) if i and args[i-1]=="-v"})==sum(1 for x in args if x=="-v"))
    return args
def exact_primary_args(c,guest,android,ui,v,op,r):
    need(type(c)is dict and type(c.get("Config"))is dict)
    b=primary_args(guest,android,ui,v,op,r,True)
    options=[]
    for args in (b,):
        mounts={(src,dst,mode=="rw") for src,dst,mode in [x.rsplit(":",2) for i,x in enumerate(args) if i and args[i-1]=="-v"]}
        if c["Config"]["Cmd"]==args[args.index("--entrypoint")+3:] and {(m["Source"],m["Destination"],m["RW"]) for m in c["Mounts"] if m["Type"]=="bind"}==mounts:options.append(args)
    need(len(options)==1)
    return options[0]
def base_profile(guest,gq,android,aq,ui,base):
    prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    c=op.inspect_container();cid=android.verify_container(c,exact_primary_args(c,guest,android,ui,v,op,r),im["local_config_id"])
    ready=json.loads(v.raw(v.RUN/"ready.json"));doc=json.loads(v.raw(guest.RUN/"guest.json",0o440,19002));pid,proxy,gid=android.peer(op,st);s=op.HTTP.lstat()
    need(ready["container_id"]==cid and ready["plan_pin"]==r["plan_pin"] and (s.st_dev,s.st_ino)==(ready["socket_device"],ready["socket_inode"])
         and os.getxattr(op.HTTP,op.ACL_XATTR)==op.acl(proxy,6,6)
         and doc["base_android_receipt_sha256"]==sha(v.raw(android.RUN/"android.json",0o440,19002)) and doc["approval_sha256"]==gq["approval_pin"] and doc["shadow_only"] is False)
    probe=lambda path,**kw:android.direct_probe(proxy,gid,op.HTTP,path,**kw)
    v.probes(op,probe,"PRIMARY_ENTRY_DIRECT");android.native_probes(probe);guest.asset_probes(probe)
    need(probe("/management")[0]==303 and probe("/api/portal/owner/management/status")[0]==401 and probe("/api/portal/owner/management/metrics")[0]==401)
    need(op.probe("/")[0]==200)
    return cid
def run():
    guest,gq,android,aq,ui,base,current=native_state()
    prev,m,v,r,b,st,op,p,peerinfo,im,pub,h=base
    pid,proxy,gid=android.peer(op,st)
    # Exact current guest-held native+browser runtime, 26 binds unchanged.
    v.cleanup(b,op,pub);ui.remove_ui(v);android.remove_receipt(v);guest.remove_receipt(v)
    auth=v.prepare_receipts(r,st,peerinfo,pub,proxy);ui.create_ui(v,prev,False);android.receipt(v,ui,aq,False);guest.receipt(android,v,gq,False)
    android.socket_dir(op.HTTP,op,proxy)
    args=primary_args(guest,android,ui,v,op,r,True);child=subprocess.Popen(args,env=guest.ENV)
    try:
        s=guest.wait_ready(op,proxy,child,op.HTTP,op.NAME)
        c=op.inspect_container();cid=android.verify_container(c,args,im["local_config_id"])
        need(android.peer(op,st)==(pid,proxy,gid))
        probe=lambda path,**kw:android.direct_probe(proxy,gid,op.HTTP,path,**kw)
        v.probes(op,probe,"PRIMARY_ENTRY_DIRECT");android.native_probes(probe);guest.asset_probes(probe)
        v.write(v.RUN/"ready.json",v.canon({"plan_pin":r["plan_pin"],"container_id":cid,"socket_device":s.st_dev,"socket_inode":s.st_ino}))
        base_profile(guest,gq,android,aq,ui,base)
        print("PRIMARY_ENTRY_READY_OWNER_MANAGEMENT_DELTA_"+"_".join(current),flush=True);return child.wait()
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
        a=exact_primary_args(c,guest,android,ui,v,op,r);need(c["Config"]["Cmd"]==a[a.index("--entrypoint")+3:] and c["Image"]==im["local_config_id"])
        op.stop_exact(im["local_config_id"])

def check():
    guest,gq,android,aq,ui,base,current=native_state()
    base_profile(guest,gq,android,aq,ui,base)
    print("PRIMARY_ENTRY_EXACT_OWNER_MANAGEMENT_COMPOSED_GUARD_OK",flush=True)
if __name__=="__main__":
    try:
        p=argparse.ArgumentParser();p.add_argument("mode",choices=("run","stop","check"));v=p.parse_args();raise SystemExit(globals()[v.mode]() or 0)
    except SystemExit:raise
    except Exception as e:
        print("HOLD_PRIMARY_ENTRY_SIDECAR_GUARD",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
