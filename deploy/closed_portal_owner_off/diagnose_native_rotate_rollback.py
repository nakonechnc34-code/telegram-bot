#!/usr/bin/env python3
"""One native rotate execution with forced rollback; no password or HTTP."""
import asyncio
from contextlib import closing
import os
from pathlib import Path
import re
import resource
import sys
import traceback

def need(ok):
    if not ok:raise RuntimeError("HOLD")
class RollbackOnly:
    """Native code uses connection context manager, not explicit commit.
    This wrapper never exposes commit and rolls back on normal/error exit."""
    def __init__(self,inner):self._inner=inner
    def __enter__(self):return self
    def __exit__(self,kind,value,tb):
        self._inner.rollback()
        return False
    def cursor(self,*a,**kw):return self._inner.cursor(*a,**kw)
    def close(self):self._inner.close()
async def probe():
    need(os.getuid()==os.geteuid()==19001 and os.getgid()==os.getegid()==19001)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    sys.path.insert(0,"/app/deploy/closed_portal_owner_off")
    import private_owner_runtime as owner
    import launcher as p
    v,_=owner.parse(owner.read_receipt("/run/wokker-owner-receipt/runtime.json",19001),19001,19001,os.getgroups())
    owner.verify_pg_socket(v)
    p.prepare(v["session_secret"])
    from routes import portal_session as central
    l=p.checked_factory(owner.LOGIN,owner.PGSOCKET,55432,"postgres")
    ss=p.checked_factory(owner.SESSION,owner.PGSOCKET,55432,"postgres")
    def zero():
        with closing(ss()) as c,c,c.cursor() as q:
            q.execute("SELECT count(*) FROM central_pilot.web_sessions");need(q.fetchone()==(0,))
    zero()
    owner.verify_role_acl(l,owner.LOGIN,v["owner_uid"],v["target_db_oid"])
    owner.verify_role_acl(ss,owner.SESSION,v["owner_uid"],v["target_db_oid"])
    # The login role already has exactly this owner-view access. Values stay
    # only in process memory, never printed, no verifier computation attempt.
    with closing(l()) as c,c,c.cursor() as q:
        q.execute("SELECT user_id,login FROM central_pilot.auth_owner")
        rows=q.fetchall();need(len(rows)==1 and rows[0][0]==v["owner_uid"])
        login=rows[0][1].lower()
    backend=p.owner_backend(lambda:RollbackOnly(l()),ss,v["owner_uid"])
    user=await central._run(backend.login_user,login)
    need(user is not None and user["user_id"]==v["owner_uid"]
         and type(user["password_hash"]) is str and user["password_hash"].startswith("pbkdf2_sha256$"))
    print("PRIVATE_NATIVE_REAL_LOGIN_LOOKUP_OK_NO_PASSWORD",flush=True)
    try:
        # Exact rotate code and real role/peer/factory/thread execution. An
        # ephemeral token is generated internally; wrapper rolls back before
        # returning it. No credential supplied, no HTTP, no persistent session.
        result=await central._run(backend.rotate,user["user_id"],user["password_hash"],None,central._portal_secret(),False)
        need(type(result) is str and bool(re.fullmatch(r"[A-Za-z0-9_-]{43}",result)))
        del result
    finally:
        zero()
    print("PRIVATE_NATIVE_REAL_ROTATE_ROLLBACK_OK_SESSIONS_ZERO",flush=True)
def main():
    try:asyncio.run(probe());return 0
    except Exception as exc:
        state=getattr(exc,"pgcode",None)
        print("PRIVATE_NATIVE_ROTATE_ROLLBACK_HOLD",type(exc).__name__,state if isinstance(state,str) and re.fullmatch(r"[0-9A-Z]{5}",state) else "NO_SQLSTATE")
        for frame in traceback.extract_tb(exc.__traceback__):
            print(Path(frame.filename).name,frame.name,frame.lineno)
        return 78
if __name__=="__main__":raise SystemExit(main())
