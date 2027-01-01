#!/usr/bin/env python3
"""Durable existing employee entry only; no Sales/business module mount."""
import argparse,asyncio,hashlib,json,os,re,stat,struct,sys
from datetime import datetime,timedelta,timezone
from pathlib import Path
from contextlib import closing
ROOT="/app/deploy/closed_portal_owner_off"
GUARD=Path("/run/public_proxy_guard_off.py")
GUARD_SHA="881cb072a772cf3fac4bea1fe6ccbbf232c9a492d19f8a0c276edd1c12d6d9c5"
CADDY_SHA="8dd844fdec575c7dcff90cd0a65edb2f08bfb2a67eef78ebf09bbdb52163cdec"
PG=Path("/mnt/wokker-db-secure/socket")
HTTP=Path("/run/wokker-employee-public/portal.sock")
UID=19002
ACL_XATTR="system.posix_acl_access"
LOGIN="wokker_native_employee_login";SESSION="wokker_native_employee_session"
FILES={"routes/portal_session.py":"45e59e61e0b6f602169043449d5d042b2612b739",
       "utils/native_employee_pilot.py":"13f17b4e361abbac2cc028a33fb6d2c17f01b1a3","routes/portal_holiday.py":"0b5ed3fd070385ecbe5e545128a8d1802e006daf",
       }
OVERLAYS={"deploy/closed_portal_owner_off/private_employee_launcher.py":"54afea3a0754ebe3fa1f04baee28820f4b6648fa51de8ba79bc1e393b70e96e8","routes/portal_pilot.py":"e1b661a5e6bb59252441abeec6a9833ff882ae57581c91f2c427a50ba857a328","frontend/portal-pilot.js":"45e44df018fba1022719caccdfa423667d47f5910afdac0f69c4c5912e8dfb48","frontend/portal-mobile.js":"aa57b8d742f710203307c4e42022abc1107987f44ae3829ec834bdbd6a525f63"}
KEYS=set("format mode runtime_uid runtime_gid proxy_uid session_secret peer_receipt_sha256 image_receipt_sha256 runtime_source_sha256 guard_source_sha256 caddy_config_sha256 public_approval_pin release_plan_pin target_db_oid socket_identity created_at public_ingress sales_public module_writes".split())
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):return isinstance(v,str) and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def acl(uid,owner,peer):
    need(type(uid) is int and 0<uid<2**32-1)
    return struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,n) for tag,perm,n in (
      (1,owner,0xffffffff),(2,peer,uid),(4,0,0xffffffff),(16,peer,0xffffffff),(32,0,0xffffffff)))
def read_receipt(path):
    q=Path(path);s=q.parent.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o750)
    fd=os.open(q,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o440 and s.st_nlink==1 and 0<s.st_size<16000)
        return f.read()
def parse(raw):
    q=json.loads(raw);need(type(q)is dict and set(q)==KEYS and q["format"]=="WOKKER_EMPLOYEE_PUBLIC_DURABLE_V1"
      and q["mode"]=="EXISTING_EMPLOYEE_ENTRY_DURABLE" and q["runtime_uid"]==q["runtime_gid"]==UID
      and type(q["proxy_uid"])is int and 0<q["proxy_uid"]<2**32-1 and q["proxy_uid"]!=UID
      and all(pin(q[k]) for k in ("session_secret","peer_receipt_sha256","image_receipt_sha256","public_approval_pin","release_plan_pin"))
      and q["runtime_source_sha256"]==sha(Path(__file__).read_bytes()) and q["guard_source_sha256"]==GUARD_SHA and q["caddy_config_sha256"]==CADDY_SHA
      and q["public_ingress"] is True and q["sales_public"] is q["module_writes"] is False
      and type(q["target_db_oid"])is int and q["target_db_oid"]>0)
    start=datetime.fromisoformat(q["created_at"]);now=datetime.now(timezone.utc)
    need(start.utcoffset() is not None and start<=now)
    return q
def verify_socket(v):
    d=PG.lstat();s=(PG/".s.PGSQL.55432").lstat()
    need(PG.resolve()==PG and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(s.st_mode)
      and stat.S_IMODE(d.st_mode)==0o710 and stat.S_IMODE(s.st_mode)==0o777
      and os.getxattr(PG,ACL_XATTR,follow_symlinks=False)==acl(UID,7,1)
      and v["socket_identity"]=={"dir_device":d.st_dev,"dir_inode":d.st_ino,"dir_uid":d.st_uid,"dir_gid":d.st_gid,
       "socket_device":s.st_dev,"socket_inode":s.st_ino,"socket_uid":s.st_uid,"socket_gid":s.st_gid})
def verify_role(factory,role,db_oid):
    with closing(factory()) as c,c,c.cursor() as q:
        q.execute("SELECT (SELECT oid::bigint FROM pg_database WHERE datname=current_database())=%s,NOT has_schema_privilege('central_employee','CREATE'),NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND c.relkind IN ('r','p','v','m','f') AND (has_table_privilege(c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))",(db_oid,))
        need(q.fetchone()==(True,True,True))
        for sig,allowed in (("login_lookup(text)",LOGIN),("rotate_session(bigint,text,text,text)",LOGIN),("resolve_session(text)",SESSION),("logout_session(text)",SESSION),("revoke_changed_staff()",None)):
            q.execute("SELECT has_function_privilege(%s,'EXECUTE')",("central_employee."+sig,))
            need(q.fetchone()==(role==allowed,))
def build(launch,backend,guard,proxy_uid):
    app=launch.build(backend);app.middlewares.insert(0,guard.middleware(proxy_uid,global_max=20));return app
async def serve(app,proxy_uid):
    from aiohttp import web
    directory=HTTP.parent;d=directory.lstat()
    need(directory.resolve()==directory and stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==UID
         and stat.S_IMODE(d.st_mode)==0o710 and os.getxattr(directory,ACL_XATTR,follow_symlinks=False)==acl(proxy_uid,7,1)
         and not HTTP.exists() and not HTTP.is_symlink())
    os.umask(0o077);runner=web.AppRunner(app,access_log=None)
    await runner.setup();identity=None
    try:
        await web.UnixSite(runner,str(HTTP)).start()
        s=HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==UID)
        identity=(s.st_dev,s.st_ino);os.chmod(HTTP,0o600);os.setxattr(HTTP,ACL_XATTR,acl(proxy_uid,6,6),follow_symlinks=False)
        s=HTTP.lstat();need((s.st_dev,s.st_ino)==identity and stat.S_IMODE(s.st_mode)==0o660 and os.getxattr(HTTP,ACL_XATTR,follow_symlinks=False)==acl(proxy_uid,6,6))
        print("PUBLIC_EMPLOYEE_DURABLE_ENTRY_ONLY_UNIX_PROXY_READY",flush=True)
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        try:
            s=HTTP.lstat()
            if identity==(s.st_dev,s.st_ino) and stat.S_ISSOCK(s.st_mode) and s.st_uid==UID:HTTP.unlink()
        except FileNotFoundError:pass
def main():
    a=argparse.ArgumentParser();a.add_argument("--receipt",required=True);v=a.parse_args()
    need(os.getuid()==os.geteuid()==os.getgid()==os.getegid()==UID and set(os.getgroups())<={UID})
    need(sha(GUARD.read_bytes())==GUARD_SHA)
    for path,pin0 in FILES.items():
        b=(Path("/app")/path).read_bytes();need(hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()==pin0)
    need(all(sha((Path("/app")/path).read_bytes())==pin0 for path,pin0 in OVERLAYS.items()))
    sys.path.insert(0,ROOT);sys.path.insert(0,"/run")
    import private_employee_launcher as launch
    import launcher as inherited
    import public_proxy_guard_off as guard
    q=parse(read_receipt(v.receipt));verify_socket(q)
    launch.prepare(q["session_secret"])
    from utils.native_employee_pilot import NativeEmployeePilot
    l=inherited.checked_factory(LOGIN,str(PG),55432,"postgres");ss=inherited.checked_factory(SESSION,str(PG),55432,"postgres")
    verify_role(l,LOGIN,q["target_db_oid"]);verify_role(ss,SESSION,q["target_db_oid"]);verify_socket(q)
    app=build(launch,NativeEmployeePilot(l,ss),guard,q["proxy_uid"])
    print("PUBLIC_EMPLOYEE_DURABLE_ENTRY_ONLY_ACL_PRECHECK_OK",flush=True)
    asyncio.run(serve(app,q["proxy_uid"]));return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception:print("HOLD_PUBLIC_EMPLOYEE_DURABLE_PRECHECK");raise SystemExit(78) from None
