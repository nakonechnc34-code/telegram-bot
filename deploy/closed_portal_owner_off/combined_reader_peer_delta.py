"""Pure exact two-reader HBA/ident/ACL composition and independent role gates.
No host writes. Both reviewed from same #1139 baseline before either is staged.
"""
import json,os,struct,subprocess
from pathlib import Path
try:
    from . import control_peer_review_off as control
except ImportError:
    import control_peer_review_off as control
SALES_ROLE="wokker_sales_full_reader"
SALES_MAP="wokker_sales_full_reader_peer"
SALES_ACCOUNT="wokker-sales-full-reader"
SALES_UID,SALES_GID=10008,11008
SALES_HBA=(f"# WOKKER private full Sales reader only\nlocal postgres {SALES_ROLE} peer map={SALES_MAP}\nlocal all {SALES_ROLE} reject\nhost all {SALES_ROLE} 0.0.0.0/0 reject\nhost all {SALES_ROLE} ::/0 reject\n").encode()
SALES_IDENT=(f"\n# WOKKER private full Sales reader only\n{SALES_MAP} {SALES_ACCOUNT} {SALES_ROLE}\n").encode()
SALES_CATALOG_BLOB="0cc723fefc68c8a70a291606ff2fa484b8e360fe"
NAMES=("BASELINE","IDENT_STAGED","HBA_STAGED","ACL_STAGED")
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def acl(uids):return control.acl(((1,7,control.UNDEFINED),*((2,1,u) for u in sorted(uids)),(4,0,control.UNDEFINED),(16,1,control.UNDEFINED),(32,0,control.UNDEFINED)))
def candidate(baseline,native_prefix,preview_prefix,control_stage,sales_stage):
    need(type(control_stage)is int and 0<=control_stage<=3 and type(sales_stage)is int and 0<=sales_stage<=3)
    hb,ib,old_acl=baseline;prefix=native_prefix+preview_prefix
    need(hb.startswith(prefix) and old_acl==control.PG_ACL_BEFORE)
    for token in (control.ROLE,control.MAP,control.ACCOUNT,SALES_ROLE,SALES_MAP,SALES_ACCOUNT):need(token.encode() not in hb+ib)
    h=prefix+(control.HBA_DELTA if control_stage>=2 else b"")+(SALES_HBA if sales_stage>=2 else b"")+hb[len(prefix):]
    i=ib+(control.IDENT_DELTA if control_stage>=1 else b"")+(SALES_IDENT if sales_stage>=1 else b"")
    uids={control.PORTAL_UID}|({control.UID} if control_stage>=3 else set())|({SALES_UID} if sales_stage>=3 else set())
    return h,i,acl(uids)
def classify(current,baseline,native_prefix,preview_prefix,control_login,sales_login):
    need(type(control_login)is bool and type(sales_login)is bool)
    matches=[(c,s) for c in range(4) for s in range(4) if current==candidate(baseline,native_prefix,preview_prefix,c,s)]
    need(len(matches)==1);c,s=matches[0]
    need(not control_login or c==3);need(not sales_login or s==3)
    return (("PRIVATE_LOGIN" if control_login else NAMES[c]),("PRIVATE_LOGIN" if sales_login else NAMES[s]))
def validate_reviews(control_plan,sales_plan,baseline,native_prefix,preview_prefix,control_after,sales_after):
    need(control_plan["format"]=="WOKKER_CONTROL_PRIVATE_PEER_REVIEW_GUEST_WEB_OFF_V3" and sales_plan["format"]=="WOKKER_SALES_FULL_PRIVATE_PEER_REVIEW_OFF_V1")
    need(sales_plan["control_active"] is False and sales_plan["control_plan_pin"] is None)
    for k in ("base_ui_plan_pin","base_android_plan_pin","base_android_operator_sha256","base_android_state_sha256","base_guest_plan_pin","base_guest_operator_sha256","base_guest_state_sha256","base_image_id","caddy_sha256","target","socket_identity"):
        need(control_plan[k]==sales_plan[k])
    need(control_plan["base_sales_plan_pin"]==sales_plan["base_preview_plan_pin"])
    for p,uid,gid in ((control_plan,control.UID,control.GID),(sales_plan,SALES_UID,SALES_GID)):
        need(p["uid"]==uid and p["gid"]==gid and p["portal_uid"]==control.PORTAL_UID and p["role_nologin"] is p["composed_restart_operator_required"] is True)
        need(p["public_ingress"] is p["business_writes"] is p["provider_calls"] is False)
        for k,b in zip(("hba_before","ident_before","acl_before"),baseline):need(p[k]==control.sha(b))
    need(control_after==candidate(baseline,native_prefix,preview_prefix,3,0) and sales_after==candidate(baseline,native_prefix,preview_prefix,0,3))
    for p,after in ((control_plan,control_after),(sales_plan,sales_after)):
        for k,b in zip(("hba_after","ident_after","acl_after"),after):need(p[k]==control.sha(b))
def verify_maps(pg,cphase,sphase):
    need(pg("SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL; SELECT count(*) FROM pg_ident_file_mappings WHERE error IS NOT NULL;")=="0\n0")
    offset=8
    for phase,role,mapname,account in ((cphase,control.ROLE,control.MAP,control.ACCOUNT),(sphase,SALES_ROLE,SALES_MAP,SALES_ACCOUNT)):
        if phase in ("HBA_STAGED","ACL_STAGED","PRIVATE_LOGIN"):
            q="SELECT type||'|'||array_to_string(database,',')||'|'||array_to_string(user_name,',')||'|'||auth_method||'|'||coalesce(array_to_string(options,','),'') FROM pg_hba_file_rules ORDER BY rule_number OFFSET "+str(offset)+" LIMIT 4;"
            need(pg(q).splitlines()==["local|postgres|"+role+"|peer|map="+mapname,"local|all|"+role+"|reject|","host|all|"+role+"|reject|","host|all|"+role+"|reject|"]);offset+=4
        if phase!="BASELINE":need(pg("SELECT sys_name||'|'||pg_username FROM pg_ident_file_mappings WHERE map_name='"+mapname+"' ORDER BY map_number;")==account+"|"+role)
def verify_sales_catalog(pg,sql,plan,active):
    need(control.gitblob(sql)==SALES_CATALOG_BLOB)
    ident=plan["target"]
    # Existing exact approved full Sales catalogue, no source rows.
    out=pg(sql.decode(),variables={"expected_database_oid":ident["target_db_oid"],"expected_system_identifier":ident["target_system_id"],"expected_view_digest":plan["view_digest"],"expected_reader_login":"true" if active else "false"}).splitlines()
    need(len(out)==2 and out[-1]=="SALES_FULL_READ_PRIVATE_PEER_CATALOG_OK")
    j=json.loads(out[0])
    need(j==dict(kind="SALES_FULL_READ_PRIVATE_PEER_CATALOG_NO_ROWS",identity_ok=True,roles_expected=True,views_ok=True,data_acl_ok=True,capabilities_ok=True,hba_ident_syntax_ok=True,view_digest=plan["view_digest"],source_columns=82,views=14))
def verify_pair(p,control_plan,sales_plan,baseline,control_after,sales_after,old_role_plan,old_peer,h,actual_acl,source_dir):
    need(control_plan["target"]==old_peer["plan"]["identity"] and control_plan["socket_identity"]==old_peer["plan"]["socket_identity"])
    need(control.sha(baseline[0])==old_role_plan["hba_after"] and control.sha(baseline[1])==old_role_plan["ident_after"] and baseline[2]==p.ACL_EXTENDED_RAW)
    validate_reviews(control_plan,sales_plan,baseline,p.HBA_PREFIX,h.PREFIX,control_after,sales_after)
    def role(name):
        return p.pg("SELECT rolcanlogin,rolconnlimit,rolpassword IS NULL FROM pg_authid WHERE rolname='"+name+"';")
    c,s=role(control.ROLE),role(SALES_ROLE);need(c in ("f|-1|t","f|0|t","t|2|t") and s in ("f|0|t","t|2|t"))
    current=(p.config(p.HBA)[0],p.config(p.IDENT)[0],actual_acl(p,control_plan["socket_identity"]))
    cphase,sphase=classify(current,baseline,p.HBA_PREFIX,h.PREFIX,c=="t|2|t",s=="t|2|t")
    verify_maps(p.pg,cphase,sphase)
    if cphase=="PRIVATE_LOGIN":need(control.account()=="EXISTING_LOCKED_ACCOUNT")
    if sphase=="PRIVATE_LOGIN":
        # Separate account, no shared identity or groups.
        import pwd,grp
        a=pwd.getpwnam(SALES_ACCOUNT);g=grp.getgrnam(SALES_ACCOUNT)
        need(a.pw_uid==SALES_UID and a.pw_gid==g.gr_gid==SALES_GID and a.pw_dir=="/nonexistent" and a.pw_shell=="/usr/sbin/nologin" and os.getgrouplist(SALES_ACCOUNT,SALES_GID)==[SALES_GID] and not g.gr_mem)
        lock=subprocess.run(["passwd","-S",SALES_ACCOUNT],capture_output=True,timeout=5,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
        need(lock.returncode==0 and lock.stdout.decode().split()[1]=="L")
    cat=source_dir/("employee_control_public_usage_exact_callable_active_catalog.sql" if cphase=="PRIVATE_LOGIN" else "employee_control_public_usage_exact_callable_postverify.sql")
    status="CONTROL_LOGIN_CATALOG_OK_HOLD_PRIVATE_RUNTIME" if cphase=="PRIVATE_LOGIN" else "CONTROL_NOLOGIN_CATALOG_OK_HOLD_RUNTIME"
    need(p.pg(control.raw(cat).decode())==status+"|t|t|t|t|t|t|"+control_plan["view_digest"])
    need(p.pg(control.raw(source_dir/"employee_control_public_usage_exact_callable_catalog.sql").decode()).splitlines()[-1]=="t|t|0|4|16|"+control_plan["routine_digest"]+"|0|t")
    verify_sales_catalog(p.pg,control.raw(source_dir/"sales_full_private_peer_catalog.sql"),sales_plan,sphase=="PRIVATE_LOGIN")
    return cphase,sphase
