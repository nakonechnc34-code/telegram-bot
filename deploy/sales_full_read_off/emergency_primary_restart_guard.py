#!/usr/bin/env python3
"""Emergency approved primary recovery under exact existing Sales ACL.
No Caddy/HBA/role/provider changes; old combined state remains immutable.
"""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess,sys,traceback
from pathlib import Path
STATE=Path("/mnt/wokker-db-secure/employee-primary-composed-emergency-v1")
COMBINED=Path("/mnt/wokker-db-secure/employee-combined-peer-composed-v1/control_sales_combined_restart_guard.py")
COMBINED_BLOB="54948f8989748f3bfe69ee6e07c83bb75e23bb3a"
PRIMARY_RUNTIME="public_employee_guest_composed_runtime.py"
PRIMARY_RUNTIME_BLOB="32ae04735f02a0b889a0f992692a479f1b275633"
DROP=Path("/etc/systemd/system/wokker-employee-entry.service.d/90-sales-preview.conf")
DROP_BODY=b"""[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-primary-composed-emergency-v1/emergency_primary_restart_guard.py run
ExecStop=
ExecStop=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-primary-composed-emergency-v1/emergency_primary_restart_guard.py stop
"""
def need(v):
    if not v:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def gitblob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def raw(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=1000000);return p.read_bytes()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def original():
    need(gitblob(raw(COMBINED))==COMBINED_BLOB);sys.path.insert(0,str(COMBINED.parent))
    spec=importlib.util.spec_from_file_location("reviewed_emergency_prior_combined",COMBINED);g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g);return g
def release_state():
    g=original();q=json.loads(raw(STATE/"state.json"));p=q["plan"]
    need(q["format"]=="WOKKER_EMERGENCY_PRIMARY_COMPOSED_STATE_V1" and q["plan_pin"]==sha(canon(p)) and pin(q["approval_pin"])
      and p["guard_sha256"]==sha(raw(Path(__file__))) and p["runtime_blob"]==PRIMARY_RUNTIME_BLOB==gitblob(raw(STATE/PRIMARY_RUNTIME))
      and p["old_drop_sha256"]==sha(g.DROP_BODY)==sha(raw(STATE/"old-drop")) and p["new_drop_sha256"]==sha(DROP_BODY)
      and p["combined_state_sha256"]==sha(raw(g.STATE/"combined-state.json")) and p["provider_calls"] is p["business_writes"] is p["session_revoke"] is p["caddy_changed"] is False)
    return g,q
def native_state(require_fresh=True):
    g,recovery=release_state();review=g.review;dual=g.dual;STATE=g.STATE
    # Exact current guest-held v2 state loader skips only old whole-HBA readiness.
    # Explicitly restore all omitted native/Android/Sales gates against approved delta.
    cq,cp,sp,baseline,ca,sa=g.load_state()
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
    current=dual.verify_pair(p,cp,sp,baseline,ca,sa,old,peer,h,g.actual_acl,STATE)
    g.approved_phases(cq,current);need(current[1]=="PRIVATE_LOGIN" and current[0]=="BASELINE")
    need(sha(op.config()[0])==review.ANDROID_CADDY_SHA==guest.CADDY_SHA==cp["caddy_sha256"] and v.preview()[0]==old["preview_sha256"] and v.roster(p,v.preview()[1])==old["directory_roster_sha256"])
    return guest,gq,android,aq,ui,base,current

def primary_args(guest,android,ui,v,op,r,composed):
    args=list(guest.args_guest(android,ui,v,op,r["plan"]))
    if composed:
        orig="/run/public_employee_guest_held_runtime.py";new="/run/"+PRIMARY_RUNTIME
        need(args.count(orig)==1 and args.count("--entrypoint")==1)
        args[args.index(orig)]=new
        i=args.index("--entrypoint");args[i:i]=["-v",str(STATE/PRIMARY_RUNTIME)+":"+new+":ro"]
        need(len({x.rsplit(":",2)[1] for i,x in enumerate(args) if i and args[i-1]=="-v"})==sum(1 for x in args if x=="-v"))
    return args
def exact_primary_args(c,guest,android,ui,v,op,r):
    need(type(c)is dict and type(c.get("Config"))is dict)
    a=primary_args(guest,android,ui,v,op,r,False);b=primary_args(guest,android,ui,v,op,r,True)
    options=[x for x in (a,b) if c["Config"]["Cmd"]==x[x.index("--entrypoint")+3:]]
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
        print("PRIMARY_ENTRY_READY_FULL_SALES_SIDECAR_DELTA_"+"_".join(current),flush=True);return child.wait()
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
    guest,gq,android,aq,ui,base,current=native_state();base_profile(guest,gq,android,aq,ui,base)
    print("EMERGENCY_PRIMARY_COMPOSED_READY_SESSIONS_PRESERVED",flush=True)
if __name__=="__main__":
    try:
        p=argparse.ArgumentParser();p.add_argument("mode",choices=("run","stop","check"));v=p.parse_args();raise SystemExit(globals()[v.mode]() or 0)
    except SystemExit:raise
    except Exception as e:
        print("HOLD_EMERGENCY_PRIMARY_COMPOSED",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
