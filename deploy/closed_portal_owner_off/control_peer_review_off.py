#!/usr/bin/env python3
"""Read-only additive CONTROL peer review. No HBA/ACL/LOGIN modifications.

Current exact #1116 + #1127 Android + #1139 guest-held v2 validates baseline HBA and ACL. Installing a delta without
a separately reviewed composed restart operator would break restart/rollback.
This tool only verifies the existing state and writes a private proposed plan.
"""
import argparse,grp,hashlib,importlib.util,json,os,pwd,re,stat,struct,subprocess
from pathlib import Path
UI=Path("/mnt/wokker-db-secure/employee-sales-ui-overlay-v1/employee_sales_ui_overlay.py")
GUEST=Path("/mnt/wokker-db-secure/employee-guest-held-web-v2/employee_guest_held_overlay.py")
GUEST_SHA="1f07106becb34d77d460c897fced7ec47a8bd2f3525de52e72f276a784160e80"
ANDROID=Path("/mnt/wokker-db-secure/employee-android-overlay-v1/employee_android_overlay.py")
ANDROID_SHA="e12f952b35b7aeea1a6ef14533961424f666710762eb026fb2f4207ff588b1cf"
ANDROID_CADDY_SHA="4070f69c0128c4d68b93251e9308a66b4d1ea1570cb1949b618fde6c7e19b84f"
UI_SHA="9bf4f3c9a31c553121f8e7702c5c72a15527d82fb280717e7e4fa297d916b42a"
ROLE="wokker_control_read"
MAP="wokker_control_reader_peer"
ACCOUNT="wokker-control-reader"
UID,GID=10005,11005
PORTAL_UID=19002
HBA_DELTA=(f"# WOKKER private CONTROL reader only\nlocal postgres {ROLE} peer map={MAP}\nlocal all {ROLE} reject\nhost all {ROLE} 0.0.0.0/0 reject\nhost all {ROLE} ::/0 reject\n").encode()
IDENT_DELTA=(f"\n# WOKKER private CONTROL reader only\n{MAP} {ACCOUNT} {ROLE}\n").encode()
UNDEFINED=0xffffffff
def acl(entries):return struct.pack("<I",2)+b"".join(struct.pack("<HHI",*e) for e in entries)
PG_ACL_BEFORE=acl(((1,7,UNDEFINED),(2,1,PORTAL_UID),(4,0,UNDEFINED),(16,1,UNDEFINED),(32,0,UNDEFINED)))
PG_ACL_AFTER=acl(((1,7,UNDEFINED),(2,1,UID),(2,1,PORTAL_UID),(4,0,UNDEFINED),(16,1,UNDEFINED),(32,0,UNDEFINED)))
POSTVERIFY_BLOB="2ab27b87112ebe7210fb7dec65b6f498e9eb98b9"
CALLABLE_BLOB="42347de1cdb908196bd5220381a5ed01699e0fe0"
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def gitblob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def canon(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def candidate(hba,ident,native_prefix,sales_prefix,old_acl):
    prefix=native_prefix+sales_prefix
    need(hba.startswith(prefix) and old_acl==PG_ACL_BEFORE and prefix and native_prefix and sales_prefix)
    need(ROLE.encode() not in hba+ident and MAP.encode() not in hba+ident and ACCOUNT.encode() not in ident)
    return prefix+HBA_DELTA+hba[len(prefix):],ident+IDENT_DELTA,PG_ACL_AFTER
def verify_candidate_map(pg):
    q="SELECT type||'|'||array_to_string(database,',')||'|'||array_to_string(user_name,',')||'|'||auth_method||'|'||coalesce(array_to_string(options,','),'') FROM pg_hba_file_rules ORDER BY rule_number OFFSET 8 LIMIT 4;"
    need(pg(q).splitlines()==["local|postgres|"+ROLE+"|peer|map="+MAP,"local|all|"+ROLE+"|reject|","host|all|"+ROLE+"|reject|","host|all|"+ROLE+"|reject|"])
    need(pg("SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL; SELECT count(*) FROM pg_ident_file_mappings WHERE error IS NOT NULL;")=="0\n0")
    need(pg("SELECT sys_name||'|'||pg_username FROM pg_ident_file_mappings WHERE map_name='"+MAP+"' ORDER BY map_number;")==ACCOUNT+"|"+ROLE)
def account():
    def find(fn,arg):
        try:return fn(arg)
        except KeyError:return None
    a,b,c,d=find(pwd.getpwnam,ACCOUNT),find(pwd.getpwuid,UID),find(grp.getgrnam,ACCOUNT),find(grp.getgrgid,GID)
    if a is b is c is d is None:return "NEW_LOCKED_ACCOUNT_REQUIRED"
    need(a==b and c==d and a is not None and c is not None and a.pw_uid==UID and a.pw_gid==c.gr_gid==GID
      and a.pw_dir=="/nonexistent" and a.pw_shell=="/usr/sbin/nologin" and os.getgrouplist(ACCOUNT,GID)==[GID] and not c.gr_mem)
    z=subprocess.run(["passwd","-S",ACCOUNT],capture_output=True,timeout=5,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    need(z.returncode==0 and z.stdout.decode().split()[1]=="L")
    return "EXISTING_LOCKED_ACCOUNT"
def raw(p,maximum=1_000_000):
    p=Path(p);need(p==p.resolve() and p.is_absolute())
    fd=os.open(p,os.O_NOFOLLOW|os.O_RDONLY)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(s.st_uid==0 and stat.S_ISREG(s.st_mode) and not s.st_mode&0o022 and s.st_nlink==1 and 0<s.st_size<=maximum)
        data=f.read(maximum+1);need(len(data)==s.st_size);return data
def write(p,b):
    fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o600)
    with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
def review(args):
    need(os.geteuid()==0 and pin(args.routine_digest) and pin(args.view_digest))
    need(sha(raw(UI))==UI_SHA and sha(raw(ANDROID))==ANDROID_SHA and sha(raw(GUEST))==GUEST_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_control_base_guest",GUEST);guest=importlib.util.module_from_spec(spec);spec.loader.exec_module(guest)
    gq,android,aq,ui,base=guest.get_state()
    q,m,v,r,b,st,op,p,peer,im,pub,h=base
    cid=guest.profile(gq,android,aq,ui,base)
    need(sha(op.config()[0])==ANDROID_CADDY_SHA==guest.CADDY_SHA)
    need(json.loads(raw(ANDROID.parent/"applied.json"))==dict(plan_pin=aq["plan_pin"],session_continuity=True,apk_changed=False,provider_calls=False,db_role_writes=False,caddy_changed=True))
    need(json.loads(raw(GUEST.parent/"applied.json"))==dict(plan_pin=gq["plan_pin"],session_continuity=True,caddy_restart=False,apk_changed=False,provider_calls=False,db_role_writes=False))
    # No output of auth/session or business data; only existing exact plan hashes.
    hb,_=p.config(p.HBA);ib,_=p.config(p.IDENT);sa,ids=p.socket_acl()
    need(sha(hb)==r["plan"]["hba_after"] and sha(ib)==r["plan"]["ident_after"] and sa==p.ACL_AFTER and ids==peer["plan"]["socket_identity"])
    need(p.ACL_EXTENDED_RAW==PG_ACL_BEFORE)
    old_acl=os.getxattr(p.SOCKET,p.ACL_XATTR,follow_symlinks=False)
    nh,ni,na=candidate(hb,ib,p.HBA_PREFIX,h.PREFIX,old_acl)
    post=raw(args.postverify,65536);call=raw(args.callable_catalog,65536)
    need(gitblob(post)==POSTVERIFY_BLOB and gitblob(call)==CALLABLE_BLOB)
    need(p.pg(post.decode())=="CONTROL_NOLOGIN_CATALOG_OK_HOLD_RUNTIME|t|t|t|t|t|t|"+args.view_digest)
    last=p.pg(call.decode()).splitlines()[-1]
    need(last=="t|t|0|4|16|"+args.routine_digest+"|0|t")
    need(p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename='wokker_control_read';")=="0")
    out=Path(args.output);s=out.lstat();need(out==out.resolve() and out.is_absolute() and s.st_uid==0 and stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode)==0o700 and not list(out.iterdir()))
    plan=dict(format="WOKKER_CONTROL_PRIVATE_PEER_REVIEW_GUEST_WEB_OFF_V3",base_ui_plan_pin=q["plan_pin"],base_sales_plan_pin=r["plan_pin"],
      base_android_plan_pin=aq["plan_pin"],base_android_state_sha256=sha(raw(ANDROID.parent/"state.json")),base_android_operator_sha256=ANDROID_SHA,
      base_guest_plan_pin=gq["plan_pin"],base_guest_state_sha256=sha(raw(GUEST.parent/"state.json")),base_guest_operator_sha256=GUEST_SHA,base_guest_container_id=cid,
      base_image_id=im["local_config_id"],base_ui_operator_sha256=UI_SHA,caddy_sha256=ANDROID_CADDY_SHA,
      target=peer["plan"]["identity"],socket_identity=ids,account_status=account(),uid=UID,gid=GID,portal_uid=PORTAL_UID,
      hba_before=sha(hb),ident_before=sha(ib),hba_after=sha(nh),ident_after=sha(ni),acl_before=sha(old_acl),acl_after=sha(na),
      routine_digest=args.routine_digest,view_digest=args.view_digest,postverify_blob=POSTVERIFY_BLOB,callable_blob=CALLABLE_BLOB,
      role_nologin=True,composed_restart_operator_required=True,public_ingress=False,business_writes=False,provider_calls=False)
    pp=sha(canon(plan))
    for name,payload in (("hba.before",hb),("hba.after",nh),("ident.before",ib),("ident.after",ni),("acl.before",old_acl),("acl.after",na),("review.json",canon({"plan":plan,"plan_pin":pp}))):write(out/name,payload)
    print("CONTROL_PEER_REVIEW_OK_NO_CHANGES_COMPOSED_OPERATOR_REQUIRED",pp,flush=True)
if __name__=="__main__":
    try:
        a=argparse.ArgumentParser();a.add_argument("mode",choices=["review"]);a.add_argument("--postverify",required=True);a.add_argument("--callable-catalog",required=True);a.add_argument("--routine-digest",required=True);a.add_argument("--view-digest",required=True);a.add_argument("--output",required=True);review(a.parse_args())
    except BaseException:print("HOLD_CONTROL_PEER_REVIEW",flush=True);raise SystemExit(78) from None
