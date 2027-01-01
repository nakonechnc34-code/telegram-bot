#!/usr/bin/env python3
"""Short-lived owner-only HTTPS browser pilot via exact verified Unix proxy."""
import argparse
import asyncio
from datetime import datetime,timedelta,timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
ROOT="/app/deploy/closed_portal_owner_off"
GUARD=Path("/run/public_proxy_guard_off.py")
GUARD_SHA="881cb072a772cf3fac4bea1fe6ccbbf232c9a492d19f8a0c276edd1c12d6d9c5"
CADDY_SHA="f185d71515c70ed5a89b41e36215082a2e5e5da9deac09a60a13724eb31c113b"
HTTP=Path("/run/wokker-portal-public/portal.sock")
ACL_XATTR="system.posix_acl_access"
UNDEF=0xffffffff
KEYS=set("format mode owner_uid runtime_uid runtime_gid proxy_uid private_runtime_receipt_sha256 runtime_source_sha256 guard_source_sha256 caddy_config_sha256 public_approval_pin created_at expires_at public_ingress sales_public module_writes".split())
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def acl(uid,owner,peer):
    need(type(uid) is int and 0<uid<2**32-1)
    return struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,n) for tag,perm,n in (
      (1,owner,UNDEF),(2,peer,uid),(4,0,UNDEF),(16,peer,UNDEF),(32,0,UNDEF)))
def build(p,backend,guard,uid):
    # No Sales mount, no module routes, same owner backend and native login.
    app=p.build_app(backend)
    app.middlewares.insert(0,guard.middleware(uid,global_max=20))
    return app
def parse_public(raw,private_raw,v,private_end,uid,gid):
    q=json.loads(raw)
    need(type(q) is dict and set(q)==KEYS and q["format"]=="WOKKER_OWNER_PUBLIC_BROWSER_PILOT_V1"
         and q["mode"]=="OWNER_LOGIN_ONLY_PUBLIC_HTTPS" and q["owner_uid"]==v["owner_uid"]
         and q["runtime_uid"]==uid==19001 and q["runtime_gid"]==gid==19001
         and type(q["proxy_uid"]) is int and 0<q["proxy_uid"]<2**32-1 and q["proxy_uid"]!=uid
         and q["private_runtime_receipt_sha256"]==sha(private_raw)
         and q["guard_source_sha256"]==GUARD_SHA and q["caddy_config_sha256"]==CADDY_SHA
         and q["runtime_source_sha256"]==sha(Path(__file__).read_bytes())
         and re.fullmatch(r"[a-f0-9]{64}",q["public_approval_pin"]) is not None
         and q["public_ingress"] is True and q["sales_public"] is q["module_writes"] is False)
    start=datetime.fromisoformat(q["created_at"]);end=datetime.fromisoformat(q["expires_at"])
    now=datetime.now(timezone.utc)
    need(start.utcoffset() is not None and end.utcoffset() is not None and start<=now<end<=min(private_end,start+timedelta(minutes=20)))
    return q,end
async def serve(app,proxy_uid,deadline):
    from aiohttp import web
    directory=HTTP.parent;d=directory.lstat()
    need(directory.resolve()==directory and stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==19001
         and stat.S_IMODE(d.st_mode)==0o710 and os.getxattr(directory,ACL_XATTR,follow_symlinks=False)==acl(proxy_uid,7,1)
         and not HTTP.exists() and not HTTP.is_symlink())
    os.umask(0o077)
    runner=web.AppRunner(app,access_log=None)
    await runner.setup();identity=None
    try:
        await web.UnixSite(runner,str(HTTP)).start()
        s=HTTP.lstat();need(stat.S_ISSOCK(s.st_mode) and s.st_uid==s.st_gid==19001)
        identity=(s.st_dev,s.st_ino)
        os.chmod(HTTP,0o600)
        os.setxattr(HTTP,ACL_XATTR,acl(proxy_uid,6,6),follow_symlinks=False)
        s=HTTP.lstat()
        need((s.st_dev,s.st_ino)==identity and stat.S_IMODE(s.st_mode)==0o660
             and os.getxattr(HTTP,ACL_XATTR,follow_symlinks=False)==acl(proxy_uid,6,6))
        print("PUBLIC_OWNER_LOGIN_ONLY_UNIX_PROXY_READY",flush=True)
        seconds=(deadline-datetime.now(timezone.utc)).total_seconds();need(seconds>0)
        try:await asyncio.wait_for(asyncio.Event().wait(),timeout=seconds)
        except asyncio.TimeoutError:print("PUBLIC_OWNER_BROWSER_PILOT_EXPIRED",flush=True)
    finally:
        await runner.cleanup()
        try:
            s=HTTP.lstat()
            if identity==(s.st_dev,s.st_ino) and stat.S_ISSOCK(s.st_mode) and s.st_uid==19001:HTTP.unlink()
        except FileNotFoundError:pass
def main():
    a=argparse.ArgumentParser()
    a.add_argument("--private-receipt",required=True);a.add_argument("--public-receipt",required=True)
    opt=a.parse_args()
    uid,gid=os.getuid(),os.getgid();need(uid==os.geteuid()==19001 and gid==os.getegid()==19001 and set(os.getgroups())<={gid})
    need(sha(GUARD.read_bytes())==GUARD_SHA)
    sys.path.insert(0,ROOT);sys.path.insert(0,"/run")
    import private_owner_runtime as owner
    import launcher as p
    import public_proxy_guard_off as guard
    raw=owner.read_receipt(opt.private_receipt,gid);v,private_end=owner.parse(raw,uid,gid,os.getgroups())
    public,end=parse_public(owner.read_receipt(opt.public_receipt,gid),raw,v,private_end,uid,gid)
    owner.verify_pg_socket(v)
    p.prepare(v["session_secret"])
    l=p.checked_factory(owner.LOGIN,owner.PGSOCKET,55432,"postgres")
    ss=p.checked_factory(owner.SESSION,owner.PGSOCKET,55432,"postgres")
    owner.verify_role_acl(l,owner.LOGIN,v["owner_uid"],v["target_db_oid"])
    owner.verify_role_acl(ss,owner.SESSION,v["owner_uid"],v["target_db_oid"])
    owner.verify_pg_socket(v)
    app=build(p,p.owner_backend(l,ss,v["owner_uid"]),guard,public["proxy_uid"])
    print("PUBLIC_OWNER_LOGIN_ONLY_ACL_PRECHECK_OK",flush=True)
    asyncio.run(serve(app,public["proxy_uid"],end));return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception:print("HOLD_PUBLIC_OWNER_BROWSER_PRECHECK");raise SystemExit(78) from None
