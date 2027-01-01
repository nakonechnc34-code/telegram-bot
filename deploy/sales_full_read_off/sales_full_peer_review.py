#!/usr/bin/env python3
"""Read-only additive full Sales reader peer proposal. NOLOGIN stays OFF.

Preserve exact current native Sales preview and, if already independently
active, exact CONTROL peer delta. Never change HBA/ident/ACL/service/container.
A separately reviewed composed restart operator is mandatory before apply.
"""
import argparse,grp,hashlib,importlib.util,json,os,pwd,re,stat,struct,subprocess
from pathlib import Path
UI=Path("/mnt/wokker-db-secure/employee-sales-ui-overlay-v1/employee_sales_ui_overlay.py")
UI_SHA="9bf4f3c9a31c553121f8e7702c5c72a15527d82fb280717e7e4fa297d916b42a"
ANDROID=Path("/mnt/wokker-db-secure/employee-android-overlay-v1/employee_android_overlay.py")
ANDROID_BLOB="06865d26d3cd7690398dfbeceac213f9268b81fd"
ANDROID_SHA="e12f952b35b7aeea1a6ef14533961424f666710762eb026fb2f4207ff588b1cf"
ANDROID_CADDY_SHA="4070f69c0128c4d68b93251e9308a66b4d1ea1570cb1949b618fde6c7e19b84f"
GUEST=Path("/mnt/wokker-db-secure/employee-guest-held-web-v2/employee_guest_held_overlay.py")
GUEST_BLOB="a0f5aef19eded53ab4b9ca5bd892f4c133ea6a69"
GUEST_SHA="1f07106becb34d77d460c897fced7ec47a8bd2f3525de52e72f276a784160e80"
CONTROL_STATE=Path("/mnt/wokker-db-secure/employee-control-composed-v1")
CONTROL_GUARD_BLOB="d728b6718947d663442687fe071c8cb2b29c74ad"
ROLE="wokker_sales_full_reader"
MAP="wokker_sales_full_reader_peer"
ACCOUNT="wokker-sales-full-reader"
UID,GID,PORTAL_UID,CONTROL_UID=10008,11008,19002,10005
VIEW_DIGEST="a55557ee3ac8776009d6d486228ec34a75f565341cddd144c5cca513953d5f81"
POSTVERIFY_BLOB="3a7a2bbae05215d7fd2b2d7716ce2e70c4e527a3"
HBA_DELTA=(f"# WOKKER private full Sales reader only\nlocal postgres {ROLE} peer map={MAP}\nlocal all {ROLE} reject\nhost all {ROLE} 0.0.0.0/0 reject\nhost all {ROLE} ::/0 reject\n").encode()
IDENT_DELTA=(f"\n# WOKKER private full Sales reader only\n{MAP} {ACCOUNT} {ROLE}\n").encode()
CONTROL_DELTA=b"# WOKKER private CONTROL reader only\nlocal postgres wokker_control_read peer map=wokker_control_reader_peer\nlocal all wokker_control_read reject\nhost all wokker_control_read 0.0.0.0/0 reject\nhost all wokker_control_read ::/0 reject\n"
UNDEFINED=0xffffffff
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def gitblob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def canon(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def acl(uids):return struct.pack("<I",2)+b"".join(struct.pack("<HHI",*x) for x in [(1,7,UNDEFINED),*((2,1,u) for u in sorted(uids)),(4,0,UNDEFINED),(16,1,UNDEFINED),(32,0,UNDEFINED)])
def candidate(hba,ident,native_prefix,preview_prefix,old_acl,control_active):
    need(type(control_active)is bool and native_prefix and preview_prefix)
    prefix=native_prefix+preview_prefix+(CONTROL_DELTA if control_active else b"")
    uids={PORTAL_UID,CONTROL_UID} if control_active else {PORTAL_UID}
    need(hba.startswith(prefix) and old_acl==acl(uids) and ROLE.encode() not in hba+ident and MAP.encode() not in hba+ident and ACCOUNT.encode() not in ident)
    need(control_active==(CONTROL_DELTA in hba))
    return prefix+HBA_DELTA+hba[len(prefix):],ident+IDENT_DELTA,acl(uids|{UID})
def phase(hba,ident,acl_current,role_active,before,after):
    need(type(role_active)is bool and len(before)==len(after)==3 and all(a!=b for a,b in zip(before,after)))
    values=(hba,ident,acl_current)
    if role_active:need(values==after);return "PRIVATE_LOGIN"
    for name,want in (("BASELINE",before),("IDENT_STAGED",(before[0],after[1],before[2])),("HBA_STAGED",(after[0],after[1],before[2])),("ACL_STAGED",after)):
        if values==want:return name
    raise RuntimeError("HOLD_UNREVIEWED_PEER_DELTA")
def verify_candidate_map(pg,control_active):
    offset=12 if control_active else 8
    q="SELECT type||'|'||array_to_string(database,',')||'|'||array_to_string(user_name,',')||'|'||auth_method||'|'||coalesce(array_to_string(options,','),'') FROM pg_hba_file_rules ORDER BY rule_number OFFSET "+str(offset)+" LIMIT 4;"
    need(pg(q).splitlines()==["local|postgres|"+ROLE+"|peer|map="+MAP,"local|all|"+ROLE+"|reject|","host|all|"+ROLE+"|reject|","host|all|"+ROLE+"|reject|"])
    need(pg("SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL; SELECT count(*) FROM pg_ident_file_mappings WHERE error IS NOT NULL;")=="0\n0")
    need(pg("SELECT sys_name||'|'||pg_username FROM pg_ident_file_mappings WHERE map_name='"+MAP+"' ORDER BY map_number;")==ACCOUNT+"|"+ROLE)
def account():
    def find(fn,arg):
        try:return fn(arg)
        except KeyError:return None
    a,b,c,d=find(pwd.getpwnam,ACCOUNT),find(pwd.getpwuid,UID),find(grp.getgrnam,ACCOUNT),find(grp.getgrgid,GID)
    if a is b is c is d is None:return "NEW_LOCKED_ACCOUNT_REQUIRED"
    need(a==b and c==d and a is not None and c is not None and a.pw_uid==UID and a.pw_gid==c.gr_gid==GID and a.pw_dir=="/nonexistent" and a.pw_shell=="/usr/sbin/nologin" and os.getgrouplist(ACCOUNT,GID)==[GID] and not c.gr_mem)
    z=subprocess.run(["passwd","-S",ACCOUNT],capture_output=True,timeout=5,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"});need(z.returncode==0 and z.stdout.decode().split()[1]=="L")
    return "EXISTING_LOCKED_ACCOUNT"
def raw(p,maxsize=1_000_000):
    p=Path(p);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_NOFOLLOW|os.O_RDONLY)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(s.st_uid==0 and stat.S_ISREG(s.st_mode) and not s.st_mode&0o022 and s.st_nlink==1 and 0<s.st_size<=maxsize)
        b=f.read(maxsize+1);need(len(b)==s.st_size);return b
def write(p,b):
    fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o600)
    with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
def module(path,name):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def postverify(sql):
    need(gitblob(sql)==POSTVERIFY_BLOB)
    cmd=["runuser","-u","postgres","--","psql","-X","-At","-h","/mnt/wokker-db-secure/socket","-p","55432","-d","postgres","-v","expected_database_oid=5","-v","expected_system_identifier=7725413652487463386","-v","expected_view_digest="+VIEW_DIGEST]
    z=subprocess.run(cmd,input=sql,capture_output=True,timeout=15,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    need(z.returncode==0)
    lines=z.stdout.decode().splitlines();need(lines[-1]=="SALES_FULL_READ_NOLOGIN_POSTVERIFY_OK")
    j=[json.loads(x) for x in lines if x.startswith("{")];need(len(j)==1)
    need(j[0]=={"kind":"SALES_FULL_READ_NOLOGIN_POSTVERIFY_NO_ROWS","identity_ok":True,"roles_off":True,"views_ok":True,"data_acl_ok":True,"capabilities_ok":True,"hba_ident_off":True,"view_digest":VIEW_DIGEST,"source_columns":82,"views":14})
    return sha(z.stdout)
def review(args):
    need(os.geteuid()==0 and sha(raw(UI))==UI_SHA)
    # Exact current guest-held v2 + Android #1127 profile. Never use
    # failed guest v1 or prior Android-only container as actual readiness.
    need(not CONTROL_STATE.exists() and gitblob(raw(ANDROID))==ANDROID_BLOB and sha(raw(ANDROID))==ANDROID_SHA and gitblob(raw(GUEST))==GUEST_BLOB and sha(raw(GUEST))==GUEST_SHA)
    guest=module(GUEST,"sales_full_baseline_guest")
    gq,android,aq,ui,base=guest.get_state()
    q,m,v,r,b,st,op,p,peer,im,pub,h=base
    need(gq["plan"]["operator_sha256"]==GUEST_SHA and aq["plan"]["operator_sha256"]==ANDROID_SHA and sha(op.config()[0])==ANDROID_CADDY_SHA)
    guest.profile(gq,android,aq,ui,base)
    control_active=False;control_plan_pin=None
    hb,_=p.config(p.HBA);ib,_=p.config(p.IDENT)
    d=p.SOCKET.lstat();sock=(p.SOCKET/".s.PGSQL.55432").lstat()
    ids=dict(dir_device=d.st_dev,dir_inode=d.st_ino,dir_uid=d.st_uid,dir_gid=d.st_gid,socket_device=sock.st_dev,socket_inode=sock.st_ino,socket_uid=sock.st_uid,socket_gid=sock.st_gid)
    need(ids==peer["plan"]["socket_identity"] and p.SOCKET.resolve()==p.SOCKET and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(sock.st_mode) and stat.S_IMODE(d.st_mode)==0o710 and stat.S_IMODE(sock.st_mode)==0o777)
    old_acl=os.getxattr(p.SOCKET,p.ACL_XATTR,follow_symlinks=False)
    nh,ni,na=candidate(hb,ib,p.HBA_PREFIX,h.PREFIX,old_acl,control_active)
    need(p.pg("SELECT rolcanlogin,rolconnlimit,rolpassword IS NULL FROM pg_authid WHERE rolname='"+ROLE+"';")=="f|0|t")
    need(p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename='"+ROLE+"';")=="0")
    proof=postverify(raw(args.postverify,65536))
    out=Path(args.output);s=out.lstat();need(out==out.resolve() and out.is_absolute() and s.st_uid==0 and stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode)==0o700 and not list(out.iterdir()))
    plan=dict(format="WOKKER_SALES_FULL_PRIVATE_PEER_REVIEW_OFF_V1",base_ui_plan_pin=q["plan_pin"],base_preview_plan_pin=r["plan_pin"],base_android_plan_pin=aq["plan_pin"],base_android_operator_blob=ANDROID_BLOB,base_android_operator_sha256=ANDROID_SHA,base_android_state_sha256=sha(raw(ANDROID.parent/"state.json")),base_guest_plan_pin=gq["plan_pin"],base_guest_operator_blob=GUEST_BLOB,base_guest_operator_sha256=GUEST_SHA,base_guest_state_sha256=sha(raw(GUEST.parent/"state.json")),control_active=control_active,control_plan_pin=control_plan_pin,
      base_image_id=im["local_config_id"],base_ui_operator_sha256=UI_SHA,caddy_sha256=ANDROID_CADDY_SHA,target=peer["plan"]["identity"],
      socket_identity=ids,account_status=account(),uid=UID,gid=GID,portal_uid=PORTAL_UID,hba_before=sha(hb),ident_before=sha(ib),hba_after=sha(nh),ident_after=sha(ni),acl_before=sha(old_acl),acl_after=sha(na),view_digest=VIEW_DIGEST,postverify_blob=POSTVERIFY_BLOB,postverify_stdout_sha256=proof,
      role_nologin=True,composed_restart_operator_required=True,public_ingress=False,business_writes=False,provider_calls=False)
    pp=sha(canon(plan))
    for name,payload in (("hba.before",hb),("hba.after",nh),("ident.before",ib),("ident.after",ni),("acl.before",old_acl),("acl.after",na),("review.json",canon({"plan":plan,"plan_pin":pp}))):write(out/name,payload)
    print("SALES_FULL_PEER_REVIEW_OK_NO_CHANGES_COMPOSED_OPERATOR_REQUIRED",pp,flush=True)
if __name__=="__main__":
    try:
        a=argparse.ArgumentParser();a.add_argument("mode",choices=["review"]);a.add_argument("--postverify",required=True);a.add_argument("--output",required=True);review(a.parse_args())
    except BaseException:print("HOLD_SALES_FULL_PEER_REVIEW",flush=True);raise SystemExit(78) from None
