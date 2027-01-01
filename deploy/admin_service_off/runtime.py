"""OFF private UNIX Admin service runtime, no public listener or workers."""
import argparse,asyncio,hashlib,json,os,re,stat,struct,sys
from contextlib import closing
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path("/app");HERE=ROOT/"deploy/admin_service_off"
UID=10009;GID=11009
ROLE="wokker_native_admin_session"
PG=Path("/mnt/wokker-db-secure/socket")
HTTP=Path("/run/wokker-admin-private-v1/admin.sock")
ACL_XATTR="system.posix_acl_access"
def need(v):
    if not v:raise RuntimeError("HOLD Admin private")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def pairs(xs):
    d=dict(xs);need(len(d)==len(xs));return d
def acl(uid,owner,peer):
    need(type(uid)is int and 0<uid<2**32-1)
    return struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,n) for tag,perm,n in (
      (1,owner,0xffffffff),(2,peer,uid),(4,0,0xffffffff),(16,peer,0xffffffff),(32,0,0xffffffff)))
def read_receipt(path):
    p=Path(path);d=p.parent.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==GID and stat.S_IMODE(d.st_mode)==0o750)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_gid==GID and stat.S_IMODE(s.st_mode)==0o440 and s.st_nlink==1 and 0<s.st_size<16000)
        q=json.loads(f.read(),object_pairs_hook=pairs)
    need(type(q)is dict and set(q)==set("format mode uid gid proxy_uid session_secret manifest_sha256 launcher_sha256 runtime_sha256 target_db_oid db_socket_identity db_socket_acl_sha256 resolver_sha256 approval_sha256 created_at expires_at public_ingress business_writes provider_calls login_enabled management_enabled management_owner_user_id management_source_sha256".split())
      and q["format"]=="WOKKER_ADMIN_PRIVATE_IDENTITY_V1" and q["mode"]=="ORIGINAL_ADMIN_IDENTITY_ONLY"
      and q["uid"]==UID and q["gid"]==GID and type(q["proxy_uid"])is int and 0<q["proxy_uid"]<2**32-1 and q["proxy_uid"]!=UID
      and type(q["target_db_oid"])is int and q["target_db_oid"]>0
      and all(pin(q[k]) for k in ("session_secret","manifest_sha256","launcher_sha256","runtime_sha256","db_socket_acl_sha256","resolver_sha256","approval_sha256"))
      and q["public_ingress"] is q["business_writes"] is q["provider_calls"] is q["login_enabled"] is False)
    need(type(q['management_enabled'])is bool and type(q['management_source_sha256'])is dict)
    if q['management_enabled']:
        need(type(q['management_owner_user_id'])is int and q['management_owner_user_id']>0 and set(q['management_source_sha256'])=={'owner_management_status_donor.py','admin_management_status.py','admin-owner-management.js','admin_management_metrics_schema.py','management.html','management.css','management.js'})
        for name,value in q['management_source_sha256'].items():need(pin(value) and sha((HERE/name).read_bytes())==value)
        need(q['management_source_sha256']['owner_management_status_donor.py']=='177ddf14d87ce3a0c0d498d25cdc65a4cfe603984a9dcd7fc46be799e4ee1c1f')
    else:need(q['management_owner_user_id'] is None and q['management_source_sha256']=={})
    start=datetime.fromisoformat(q["created_at"]);end=datetime.fromisoformat(q["expires_at"]);now=datetime.now(timezone.utc)
    need(start.utcoffset()==end.utcoffset()==timedelta(0) and start<=now<end and timedelta(0)<end-start<=timedelta(hours=2))
    need(sha((HERE/"original_admin_manifest.json").read_bytes())==q["manifest_sha256"] and sha((HERE/"launcher.py").read_bytes())==q["launcher_sha256"] and sha(Path(__file__).read_bytes())==q["runtime_sha256"])
    return q
def verify_socket(q):
    d=PG.lstat();s=(PG/".s.PGSQL.55432").lstat()
    need(PG.resolve()==PG and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(s.st_mode) and stat.S_IMODE(d.st_mode)==0o710 and stat.S_IMODE(s.st_mode)==0o777)
    need(sha(os.getxattr(PG,ACL_XATTR,follow_symlinks=False))==q["db_socket_acl_sha256"])
    need(q["db_socket_identity"]=={"dir_device":d.st_dev,"dir_inode":d.st_ino,"dir_uid":d.st_uid,"dir_gid":d.st_gid,
       "socket_device":s.st_dev,"socket_inode":s.st_ino,"socket_uid":s.st_uid,"socket_gid":s.st_gid})
def verify_role(conn,q):
    need(conn.info.host==str(PG) and conn.info.port==55432)
    with conn.cursor() as c:
        c.execute("""SELECT current_user,session_user,current_database(),current_setting('server_version_num'),
          inet_server_addr() IS NULL AND inet_client_addr() IS NULL,
          (SELECT oid::bigint FROM pg_database WHERE datname=current_database()),current_setting('port'),
          NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit),
          NOT EXISTS(SELECT FROM pg_auth_members WHERE member=r.oid),
          NOT has_database_privilege(current_database(),'CREATE,TEMP'),
          NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND has_schema_privilege(n.oid,'CREATE')),
          NOT EXISTS(SELECT FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND t.relkind IN ('r','p','v','m','f') AND (has_table_privilege(t.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(t.oid,'SELECT,INSERT,UPDATE,REFERENCES'))),
          NOT EXISTS(SELECT FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND t.relkind='S' AND has_sequence_privilege(t.oid,'USAGE,SELECT,UPDATE'))
          FROM pg_roles r WHERE rolname=current_user""")
        need(c.fetchone()==(ROLE,ROLE,"postgres","170012",True,q["target_db_oid"],"55432",True,True,True,True,True,True))
        c.execute("""SELECT pg_get_functiondef(f.oid),f.prosecdef,
          has_function_privilege(f.oid,'EXECUTE'),(SELECT rolname FROM pg_roles WHERE oid=f.proowner)
          FROM pg_proc f WHERE f.oid='central_employee.resolve_session(text)'::regprocedure""")
        result=c.fetchone();need(result and result[1:]==(True,True,"wokker_native_employee_session_owner") and sha(result[0].encode())==q["resolver_sha256"])
        c.execute("""SELECT NOT EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
           WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND f.prosecdef
           AND has_schema_privilege(n.oid,'USAGE') AND has_function_privilege(f.oid,'EXECUTE')
           AND f.oid<>'central_employee.resolve_session(text)'::regprocedure)""")
        need(c.fetchone()==(True,))
def session_factory(q):
    import psycopg2
    def connect():
        need(datetime.now(timezone.utc)<datetime.fromisoformat(q["expires_at"]));verify_socket(q)
        c=psycopg2.connect(host=str(PG),port=55432,dbname="postgres",user=ROLE,connect_timeout=2,
          options="-c statement_timeout=3000 -c lock_timeout=1000",application_name="wokker-admin-private")
        try:
            verify_role(c,q);c.rollback();return c
        except BaseException:c.close();raise
    return connect
async def serve(app,proxy_uid):
    from aiohttp import web
    directory=HTTP.parent;d=directory.lstat()
    need(directory.resolve()==directory and stat.S_ISDIR(d.st_mode) and d.st_uid==UID and d.st_gid==GID
         and stat.S_IMODE(d.st_mode)==0o710 and os.getxattr(directory,ACL_XATTR,follow_symlinks=False)==acl(proxy_uid,7,1)
         and not os.path.lexists(HTTP))
    os.umask(0o077);runner=web.AppRunner(app,access_log=None)
    await runner.setup();identity=None
    try:
        await web.UnixSite(runner,str(HTTP)).start()
        s=HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and (s.st_uid,s.st_gid)==(UID,GID))
        identity=(s.st_dev,s.st_ino);os.chmod(HTTP,0o600);os.setxattr(HTTP,ACL_XATTR,acl(proxy_uid,6,6),follow_symlinks=False)
        s=HTTP.lstat();need((s.st_dev,s.st_ino)==identity and stat.S_IMODE(s.st_mode)==0o660 and os.getxattr(HTTP,ACL_XATTR,follow_symlinks=False)==acl(proxy_uid,6,6))
        print("ADMIN_PRIVATE_ORIGINAL_IDENTITY_UNIX_READY_NO_PUBLIC",flush=True)
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        try:
            s=HTTP.lstat()
            if identity==(s.st_dev,s.st_ino) and stat.S_ISSOCK(s.st_mode) and s.st_uid==UID:HTTP.unlink()
        except FileNotFoundError:pass
def main():
    if len(sys.argv)==1:print('ADMIN_PRIVATE_OFF',flush=True);return 78
    a=argparse.ArgumentParser();a.add_argument("--receipt",required=True);a.add_argument("--check-only",action="store_true");v=a.parse_args()
    need(os.getuid()==os.geteuid()==UID and os.getgid()==os.getegid()==GID and set(os.getgroups())<={GID})
    sys.path[:0]=[str(HERE),str(ROOT/"deploy/closed_portal_owner_off"),str(ROOT)]
    import launcher
    q=read_receipt(v.receipt);launcher.verify_manifest(ROOT,HERE/"original_admin_manifest.json");verify_socket(q)
    import private_employee_launcher as shared
    shared.prepare(q["session_secret"])
    from utils.native_employee_pilot import NativeEmployeePilot
    ss=session_factory(q)
    def denied(*a,**kw):raise RuntimeError("HOLD Admin login/business access")
    with closing(ss()) as c:verify_role(c,q)
    management=None
    if q['management_enabled']:
        from admin_management_status import AdminManagementMount
        management=AdminManagementMount(q['management_owner_user_id'],enabled=True)
    app=launcher.build_private(NativeEmployeePilot(denied,ss),q["proxy_uid"],ROOT,HERE/"original_admin_manifest.json",management_mount=management)
    print("ADMIN_PRIVATE_ORIGINAL_IDENTITY_PRECHECK_OK_NO_PUBLIC_NO_BUSINESS_WRITES",flush=True)
    if v.check_only:return 0
    asyncio.run(serve(app,q["proxy_uid"]));return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception:print("HOLD_ADMIN_PRIVATE_ORIGINAL_IDENTITY",flush=True);raise SystemExit(78) from None
