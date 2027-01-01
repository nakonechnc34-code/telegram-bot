#!/usr/bin/env python3
"""Root-only private peer stage. REVIEW never changes PostgreSQL or OS."""
import argparse
import errno
import struct
import hashlib
import json
import os
from pathlib import Path
import pwd
import grp
import re
import stat
import subprocess
import tempfile
import secrets
from datetime import datetime, timedelta, timezone

ROOT=Path("/mnt/wokker-db-secure")
PGDATA=ROOT/"pgdata"
SOCKET=ROOT/"socket"
HBA=PGDATA/"pg_hba.conf"
IDENT=PGDATA/"pg_ident.conf"
APP_ROLES=("wokker_native_pilot_login","wokker_native_pilot_session")
ALL_ROLES=("wokker_native_pilot_auth_owner","wokker_native_pilot_session_owner")+APP_ROLES
ROLE_SQL=",".join("'"+r+"'" for r in ALL_ROLES)
APP_SQL=",".join("'"+r+"'" for r in APP_ROLES)
ACCOUNT="wokker-portal-owner"
UID=19001
MAP="wokker_owner_pilot"
UNSTAGE_BLOB="8df1317a0590efb50df171babf2be249c2dbddc6"
IMAGE_SOURCE="2d2d6c5a4d7ef06b6793c4bee82b42ef84df2747"
MARKER="NATIVE_OWNER_ROLLBACK_REVIEW_OK NO_DDL EXACT_OFF_STAGE"
HBA_PREFIX=("# WOKKER private owner peer only\nlocal postgres "+",".join(APP_ROLES)+" peer map="+MAP+"\nlocal all "+",".join(APP_ROLES)+" reject\nhost all "+",".join(APP_ROLES)+" 0.0.0.0/0 reject\nhost all "+",".join(APP_ROLES)+" ::/0 reject\n").encode()
ACL_BEFORE="user::rwx\ngroup::---\nother::---"
ACL_AFTER="user::rwx\nuser:19001:--x\ngroup::---\nmask::--x\nother::---"
ACL_XATTR="system.posix_acl_access"
ACL_UNDEFINED=0xffffffff
def acl_bytes(entries):
    return struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,uid) for tag,perm,uid in entries)
ACL_BASE_RAW=acl_bytes(((1,7,ACL_UNDEFINED),(4,0,ACL_UNDEFINED),(32,0,ACL_UNDEFINED)))
ACL_EXTENDED_RAW=acl_bytes(((1,7,ACL_UNDEFINED),(2,1,19001),(4,0,ACL_UNDEFINED),(16,1,ACL_UNDEFINED),(32,0,ACL_UNDEFINED)))
IDENT_SUFFIX=("\n# WOKKER private owner peer only\n"+"\n".join(MAP+" "+ACCOUNT+" "+r for r in APP_ROLES)+"\n").encode()

def need(value):
    if not value:
        raise ValueError("HOLD")
def sha(data):
    return hashlib.sha256(data).hexdigest()
def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":")).encode()
def hexpin(s):
    return isinstance(s,str) and bool(re.fullmatch(r"[a-f0-9]{64}",s))
def protected(path):
    path=Path(path)
    need(path.is_absolute() and path.resolve()==path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o600 and st.st_size<2_000_000)
        return f.read()
def rootdir(path):
    path=Path(path)
    st=path.lstat()
    need(path.is_absolute() and path.resolve()==path and stat.S_ISDIR(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o700)
    return path
def save(path,data):
    path=Path(path)
    rootdir(path.parent)
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
def cmd(argv,data=None,timeout=40):
    result=subprocess.run(argv,input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False,timeout=timeout,env={"PATH":"/usr/sbin:/usr/bin:/sbin:/bin","LANG":"C","PGPASSFILE":"/dev/null","PGCONNECT_TIMEOUT":"3"})
    need(result.returncode==0)
    return result.stdout.decode().strip()
def pg(sql,variables=None):
    a=["runuser","-u","postgres","--","psql","-X","-w","-qAt","-v","ON_ERROR_STOP=1","-h",str(SOCKET),"-p","55432","-U","postgres","-d","postgres"]
    for k,v in (variables or {}).items():
        a+=["-v",k+"="+str(v)]
    return cmd(a,sql.encode())
def config(path):
    need(path.resolve()==path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==pwd.getpwnam("postgres").pw_uid and not st.st_mode&0o022 and st.st_size<1_000_000)
        return f.read(),st
def atomic(path,expected,new,meta):
    current,st=config(path)
    need(current==expected and (st.st_uid,st.st_gid,stat.S_IMODE(st.st_mode))==(meta.st_uid,meta.st_gid,stat.S_IMODE(meta.st_mode)))
    fd,tmp=tempfile.mkstemp(prefix=".wokker-peer-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchown(f.fileno(),meta.st_uid,meta.st_gid); os.fchmod(f.fileno(),stat.S_IMODE(meta.st_mode))
            f.write(new); f.flush(); os.fsync(f.fileno())
        need(config(path)[0]==expected)
        os.replace(tmp,path)
        d=os.open(path.parent,os.O_DIRECTORY); os.fsync(d); os.close(d)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def account():
    def find(fn,arg):
        try:return fn(arg)
        except KeyError:return None
    a,b,c,d=find(pwd.getpwnam,ACCOUNT),find(pwd.getpwuid,UID),find(grp.getgrnam,ACCOUNT),find(grp.getgrgid,UID)
    if a is b is c is d is None:return "NEW_LOCKED_ACCOUNT"
    need(a==b and c==d and a is not None and c is not None)
    need(a.pw_uid==a.pw_gid==c.gr_gid==UID and a.pw_dir=="/nonexistent" and a.pw_shell=="/usr/sbin/nologin" and os.getgrouplist(ACCOUNT,UID)==[UID] and not c.gr_mem)
    need(cmd(["passwd","-S",ACCOUNT]).split()[1]=="L")
    return "EXISTING_LOCKED_ACCOUNT"
def verify_roles(active):
    condition="rolcanlogin AND rolconnlimit=2" if active else "NOT rolcanlogin AND rolconnlimit=0"
    q="SELECT count(*) FROM pg_authid WHERE rolname IN ("+ROLE_SQL+") AND NOT(rolsuper OR rolinherit OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls) AND rolpassword IS NULL AND (CASE WHEN rolname IN ("+APP_SQL+") THEN ("+condition+") ELSE NOT rolcanlogin AND rolconnlimit=0 END);"
    need(pg(q)=="4")
    need(pg("SELECT count(*) FROM pg_stat_activity WHERE usename IN ("+ROLE_SQL+");")=="0")
def stage(args):
    raw=protected(args.stage); a=json.loads(raw)
    need(a["format"]=="WOKKER_NATIVE_STAGE_APPLY_OUTCOME_V1" and a["activation"]=="HOLD" and a["apply_outcome"]=="EXACT_STAGE_APPLIED_OFF_FOUR_NOLOGIN_NO_HBA")
    ident=a["identity"]; need(ident["target_data_dir"]==str(PGDATA))
    vars=ident|{"applied_plan_pin":a["stage_plan_pin"],"applied_manifest_pin":a["applied_manifest_sha256"],"pre_base_metadata_pin":a["stage_pre_metadata_pin"]}|a["pins"]
    need(all(hexpin(vars[k]) for k in ("applied_plan_pin","applied_manifest_pin","pre_base_metadata_pin","post_acl","role_pin","membership_pin","users_trigger_pin","public_routine_pin")))
    sql=protected(args.unstage)
    need(hashlib.sha1(b"blob "+str(len(sql)).encode()+b"\0"+sql).hexdigest()==UNSTAGE_BLOB)
    need(MARKER in pg(sql.decode(),vars|{"mode":"review"}).splitlines())
    verify_roles(False)
    need(pg("SELECT current_setting('hba_file')||'|'||current_setting('ident_file');")==str(HBA)+"|"+str(IDENT))
    need(pg("SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL; SELECT count(*) FROM pg_ident_file_mappings WHERE error IS NOT NULL;")=="0\n0")
    return raw,a
def image(args):
    raw=protected(args.overlay); a=json.loads(raw)
    need(a["format"]=="PRIVATE_OWNER_OVERLAY_BUILD_ONLY_V1" and a["source_revision"]==IMAGE_SOURCE and a["runtime_started"] is False and a["activation"]=="HOLD" and a["public_ingress"] is False and a["containers_unchanged"] is True)
    iid=a["local_config_id"]; need(re.fullmatch(r"sha256:[a-f0-9]{64}",iid))
    need(cmd(["docker","image","inspect","--format","{{.Id}}",iid])==iid)
    return raw,iid
def read_acl_fd(fd):
    st=os.fstat(fd)
    try: raw=os.getxattr(fd,ACL_XATTR)
    except OSError as exc:
        need(exc.errno==errno.ENODATA)
        raw=None
    mode=stat.S_IMODE(st.st_mode)
    if raw is None and mode==0o700:return ACL_BEFORE
    if raw==ACL_EXTENDED_RAW and mode==0o710:return ACL_AFTER
    raise ValueError("HOLD unexpected socket ACL")
def socket_acl():
    d=SOCKET.lstat(); f=(SOCKET/".s.PGSQL.55432").lstat()
    need(SOCKET.resolve()==SOCKET and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(f.st_mode))
    pguid=pwd.getpwnam("postgres").pw_uid
    need(d.st_uid==f.st_uid==pguid and stat.S_IMODE(f.st_mode)==0o777)
    fd=os.open(SOCKET,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        actual=os.fstat(fd)
        need((actual.st_dev,actual.st_ino,actual.st_uid,actual.st_gid)==(d.st_dev,d.st_ino,d.st_uid,d.st_gid))
        acl=read_acl_fd(fd)
    finally:os.close(fd)
    return acl,{"dir_device":d.st_dev,"dir_inode":d.st_ino,"dir_uid":d.st_uid,"dir_gid":d.st_gid,
                "socket_device":f.st_dev,"socket_inode":f.st_ino,"socket_uid":f.st_uid,"socket_gid":f.st_gid}
def set_acl(expected,new,identity):
    acl,ids=socket_acl();need(acl==expected and ids==identity)
    need(new in (ACL_BEFORE,ACL_AFTER))
    fd=os.open(SOCKET,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        actual=os.fstat(fd)
        need((actual.st_dev,actual.st_ino,actual.st_uid,actual.st_gid)==(identity["dir_device"],identity["dir_inode"],identity["dir_uid"],identity["dir_gid"]))
        need(read_acl_fd(fd)==expected)
        # Exact Linux POSIX ACL xattr v2; kernel checks encoding/permission,
        # computes the mode mask, and drops the xattr for the minimal base ACL.
        os.setxattr(fd,ACL_XATTR,ACL_EXTENDED_RAW if new==ACL_AFTER else ACL_BASE_RAW)
        need(read_acl_fd(fd)==new)
    finally:os.close(fd)
    need(socket_acl()==(new,identity))
def restore_acl(identity):
    acl,ids=socket_acl(); need(ids==identity)
    if acl!=ACL_BEFORE:set_acl(ACL_AFTER,ACL_BEFORE,identity)
def recover(args,hb,ib):
    previous=rootdir(args.previous_attempt)
    need({x.name for x in previous.iterdir()}=={"approval.json","hba.before","ident.before","pending.json"})
    appr_raw=protected(previous/"approval.json"); pending_raw=protected(previous/"pending.json")
    prior_raw=protected(args.prior_review); prior=json.loads(prior_raw)
    approval=json.loads(appr_raw); pending=json.loads(pending_raw)
    pin=prior["plan_pin"]; plan=prior["plan"]
    need(hexpin(pin) and pin==sha(canonical(plan)) and plan["format"]=="PRIVATE_OWNER_PEER_REVIEW_V1")
    need(approval["scope"]=="PRIVATE_PEER_TWO_LOGIN_NO_PUBLIC" and approval["plan_pin"]==pin and approval["review_sha256"]==sha(prior_raw))
    need(pending=={"plan_pin":pin,"status":"PENDING"})
    need(protected(previous/"hba.before")==hb and sha(hb)==plan["hba_before"])
    need(protected(previous/"ident.before")==ib and sha(ib)==plan["ident_before"])
    need(account()=="EXISTING_LOCKED_ACCOUNT")
    return sha(canonical({"prior_review":sha(prior_raw),"approval":sha(appr_raw),"pending":sha(pending_raw)}))
def collect(args):
    sr,a=stage(args); im,iid=image(args); hb,hs=config(HBA); ib,its=config(IDENT)
    need(not any(x.encode() in hb+ib for x in APP_ROLES+(MAP,ACCOUNT)))
    old_acl,socket_identity=socket_acl();need(old_acl==ACL_BEFORE)
    recover_pin=recover(args,hb,ib)
    plan={"format":"PRIVATE_OWNER_PEER_REVIEW_V2","stage_receipt_sha256":sha(sr),"overlay_receipt_sha256":sha(im),"stage_plan_pin":a["stage_plan_pin"],"stage_applied_manifest_pin":a["applied_manifest_sha256"],"image_id":iid,"identity":a["identity"],"uid":UID,"gid":UID,"account":account(),"hba_before":sha(hb),"hba_after":sha(HBA_PREFIX+hb),"ident_before":sha(ib),"ident_after":sha(ib+IDENT_SUFFIX),"public_ingress":False,"previous_recovery_pin":recover_pin,"socket_acl_before":sha(ACL_BEFORE.encode()),"socket_acl_after":sha(ACL_AFTER.encode()),"socket_identity":socket_identity}
    return plan,(hb,hs,ib,its,socket_identity)
def reload():
    need(pg("SELECT pg_reload_conf();")=="t")
def verify_map():
    q="SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL; SELECT count(*) FROM pg_ident_file_mappings WHERE error IS NOT NULL;"
    need(pg(q)=="0\n0")
    q="SELECT type||'|'||array_to_string(database,',')||'|'||array_to_string(user_name,',')||'|'||auth_method||'|'||coalesce(array_to_string(options,','),'') FROM pg_hba_file_rules ORDER BY rule_number LIMIT 4;"
    roles=",".join(APP_ROLES)
    need(pg(q).splitlines()==["local|postgres|"+roles+"|peer|map="+MAP,"local|all|"+roles+"|reject|","host|all|"+roles+"|reject|","host|all|"+roles+"|reject|"])
    need(pg("SELECT sys_name||'|'||pg_username FROM pg_ident_file_mappings WHERE map_name='"+MAP+"' ORDER BY map_number;").splitlines()==[ACCOUNT+"|"+r for r in APP_ROLES])
def alter(active):
    mode="LOGIN CONNECTION LIMIT 2" if active else "NOLOGIN CONNECTION LIMIT 0"
    pg("BEGIN;"+"".join("ALTER ROLE "+r+" "+mode+";" for r in APP_ROLES)+"COMMIT;")
def proof(iid):
    code="import psycopg2\nfor r in "+repr(APP_ROLES)+":\n with psycopg2.connect(host='"+str(SOCKET)+"',port=55432,dbname='postgres',user=r,passfile='/dev/null',connect_timeout=3) as c:\n  with c.cursor() as q:\n   q.execute('SELECT current_user,session_user,current_database(),inet_server_addr() IS NULL,inet_client_addr() IS NULL')\n   assert q.fetchone()==(r,r,'postgres',True,True)\n c.close()\nprint('PRIVATE_PEER_TWO_ROLE_LOGIN_OK')"
    need(cmd(["docker","run","--rm","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true","--user",str(UID)+":"+str(UID),"--pids-limit","32","--memory","128m","--cpus","0.5","-v",str(SOCKET)+":"+str(SOCKET)+":ro","--entrypoint","python",iid,"-I","-B","-c",code])=="PRIVATE_PEER_TWO_ROLE_LOGIN_OK")
def rollback(hb,hs,ib,its,socket_identity):
    ok=True
    for action in (lambda:alter(False),lambda:restore(HBA,hb,HBA_PREFIX+hb,hs),lambda:restore(IDENT,ib,ib+IDENT_SUFFIX,its),reload,lambda:verify_roles(False),lambda:restore_acl(socket_identity)):
        try:action()
        except BaseException:ok=False
    return ok
def restore(path,old,new,meta):
    now=config(path)[0]
    if now!=old:atomic(path,new,old,meta)
def review(args):
    plan,_=collect(args); pin=sha(canonical(plan))
    save(args.output,canonical({"plan":plan,"plan_pin":pin}))
    print("PRIVATE_PEER_REVIEW_OK_NO_CHANGES",pin)
def apply(args):
    out=rootdir(args.output)
    raw=protected(args.review); rev=json.loads(raw); plan,meta=collect(args)
    pin=sha(canonical(plan)); need(rev=={"plan":plan,"plan_pin":pin} and args.approved_plan==pin)
    need(args.approval_ref and len(args.approval_ref)<200 and args.freeze_confirmed)
    approval={"scope":"PRIVATE_PEER_TWO_LOGIN_NO_PUBLIC","plan_pin":pin,"review_sha256":sha(raw),"approval_ref":args.approval_ref}
    save(out/"approval.json",canonical(approval))
    hb,hs,ib,its,socket_identity=meta
    save(out/"hba.before",hb); save(out/"ident.before",ib); save(out/"socket-dir.acl.before",(ACL_BEFORE+"\n").encode())
    save(out/"pending.json",canonical({"plan_pin":pin,"status":"PENDING"}))
    phase="socket_acl"
    try:
        set_acl(ACL_BEFORE,ACL_AFTER,socket_identity)
        phase="account"
        if plan["account"]=="NEW_LOCKED_ACCOUNT":
            cmd(["groupadd","--gid",str(UID),ACCOUNT])
            cmd(["useradd","--uid",str(UID),"--gid",str(UID),"--no-create-home","--home-dir","/nonexistent","--shell","/usr/sbin/nologin",ACCOUNT])
        need(account()=="EXISTING_LOCKED_ACCOUNT")
        phase="hba_config"
        atomic(IDENT,ib,ib+IDENT_SUFFIX,its); atomic(HBA,hb,HBA_PREFIX+hb,hs)
        phase="reload_map"
        reload(); verify_map()
        phase="role_activation"
        verify_roles(False); alter(True)
        phase="container_peer_proof"
        proof(plan["image_id"]); verify_roles(True)
        phase="receipt"
        outcome={"format":"PRIVATE_OWNER_PEER_APPLIED_V1","plan":plan,"plan_pin":pin,"review_sha256":sha(raw),"approval_sha256":sha(canonical(approval)),"result":"TWO_PEER_ROLES_VERIFIED_NO_PUBLIC"}
        save(out/"peer-applied.json",canonical(outcome))
    except BaseException:
        print("HOLD_PEER_ROLLED_BACK" if rollback(hb,hs,ib,its,socket_identity) else "HOLD_PEER_ROLLBACK_UNCERTAIN",phase)
        return 2
    print("PRIVATE_PEER_APPLIED_TWO_LOGIN_PROVEN_NO_APP_NO_PUBLIC")
    return 0
def runtime(args):
    raw=protected(args.peer); a=json.loads(raw); plan=a["plan"]
    need(a["format"]=="PRIVATE_OWNER_PEER_APPLIED_V1" and a["result"]=="TWO_PEER_ROLES_VERIFIED_NO_PUBLIC" and a["plan_pin"]==sha(canonical(plan)))
    need(args.approved_plan==a["plan_pin"] and args.approval_ref and len(args.approval_ref)<200)
    owner=json.loads(protected(args.owner))
    need(owner.get("format")=="HISTORICAL_OWNER_CHAIN_READONLY_V1" and owner.get("aggregate_target_outcome")=="OWNER_AGGREGATE_MATCH_ONLY" and type(owner["owner_uid"]) is int and owner["owner_uid"]>0)
    need(pg("SELECT count(*) FROM central_pilot.owner_binding WHERE active AND user_id="+str(owner["owner_uid"])+" AND plan_pin=\x27"+plan["stage_plan_pin"]+"\x27;")=="1")
    verify_roles(True); verify_map(); need(socket_acl()==(ACL_AFTER,plan["socket_identity"])); proof(plan["image_id"])
    need(sha(config(HBA)[0])==plan["hba_after"] and sha(config(IDENT)[0])==plan["ident_after"])
    st=(SOCKET/".s.PGSQL.55432").lstat(); need(stat.S_ISSOCK(st.st_mode))
    out=rootdir(args.output)
    path=Path("/run/wokker-portal-owner-pilot")
    path.mkdir(mode=0o700); os.chown(path,UID,UID)
    rdir=out/"runtime-receipt"; rdir.mkdir(mode=0o750); os.chown(rdir,0,UID)
    now=datetime.now(timezone.utc)
    receipt={"format":"WOKKER_OWNER_PRIVATE_RUNTIME_V1","mode":"PRIVATE_OWNER_SMOKE_ONLY","runtime_uid":UID,"runtime_gid":UID,"owner_uid":owner["owner_uid"],"session_secret":secrets.token_hex(32),"stage_plan_pin":plan["stage_plan_pin"],"stage_applied_manifest_pin":plan["stage_applied_manifest_pin"],"runtime_approval_pin":sha(canonical({"peer":sha(raw),"ref":args.approval_ref})),"hba_peer_review_pin":a["plan_pin"],"source_receipt_pin":plan["overlay_receipt_sha256"],"target_system_id":str(plan["identity"]["target_system_id"]),"target_db_oid":int(plan["identity"]["target_db_oid"]),"pg_socket_device":st.st_dev,"pg_socket_inode":st.st_ino,"created_at":now.isoformat(),"expires_at":(now+timedelta(minutes=20)).isoformat(),"public_ingress":False,"module_writes":False}
    fd=os.open(rdir/"runtime.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o440)
    with os.fdopen(fd,"wb") as f:
        os.fchown(f.fileno(),0,UID); os.fchmod(f.fileno(),0o440); f.write(canonical(receipt)); f.flush(); os.fsync(f.fileno())
    print("PRIVATE_RUNTIME_RECEIPT_READY_NO_APP_NO_PUBLIC")
def main():
    need(os.geteuid()==0)
    p=argparse.ArgumentParser(); p.add_argument("mode",choices=("review","apply","runtime"))
    for name in ("stage","unstage","overlay","review","output","peer","owner","approved-plan","approval-ref","previous-attempt","prior-review"):
        p.add_argument("--"+name)
    p.add_argument("--freeze-confirmed",action="store_true")
    args=p.parse_args()
    try:
        return {"review":review,"apply":apply,"runtime":runtime}[args.mode](args) or 0
    except Exception:
        print("HOLD_PRIVATE_PEER_STAGE"); return 2
if __name__=="__main__":
    raise SystemExit(main())
