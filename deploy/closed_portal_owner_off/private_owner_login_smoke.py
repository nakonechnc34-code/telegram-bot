"""Approved local owner password smoke over exact private Unix HTTP only.

No public request, password in argv/env/chat, cookie/header output, retries
or database mutation beyond original native session issuance/logout.
"""
import argparse
from datetime import datetime,timezone
import getpass
import hashlib
import http.client
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys
import warnings

SOCKET=Path("/run/wokker-portal-owner-pilot/portal.sock")
HOST="wokkeruser.ru"
ORIGIN="https://"+HOST
COOKIE="__Host-wokker_portal"
class Hold(Exception):pass
def need(ok,status="HOLD_PRIVATE_OWNER_SMOKE_INPUT"):
    if not ok:raise Hold(status)
def sha(b):return hashlib.sha256(b).hexdigest()
def pairs(items):
    d={}
    for k,v in items:need(k not in d);d[k]=v
    return d
def read(path):
    p=Path(path);need(p.is_absolute() and p.resolve(strict=True)==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        v=os.fstat(f.fileno())
        need(stat.S_ISREG(v.st_mode) and v.st_uid==0 and stat.S_IMODE(v.st_mode)==0o600 and 0<v.st_size<=16384)
        b=f.read(16385);need(len(b)==v.st_size)
        return b

def login_identity(recovery,old_dir):
    raw=read(recovery);r=json.loads(raw,object_pairs_hook=pairs)
    need(r.get("format")=="HISTORICAL_OWNER_CHAIN_READONLY_V1" and r.get("aggregate_target_outcome")=="OWNER_AGGREGATE_MATCH_ONLY"
         and r.get("activation")=="HOLD")
    directory=Path(old_dir)
    need(directory.is_absolute() and directory.resolve(strict=True)==directory)
    st=directory.stat(follow_symlinks=False)
    need(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)&0o077==0)
    manifests=[]
    for name in ("manifest.json","manifest2.json"):
        try:b=read(directory/name)
        except FileNotFoundError:continue
        if sha(b)==r.get("manifest_sha256"):manifests.append(json.loads(b,object_pairs_hook=pairs))
    need(bool(manifests))
    m=manifests[0]
    need(m.get("version")=="closed-archive-owner-v1" and m["authority"]["principal"]==r["owner_uid"]
         and m["authority"]["owner_authority_receipt_sha256"]==r["owner_authority_receipt_sha256"])
    owners=[]
    for name in ("owner.json","owner2.json"):
        try:b=read(directory/name)
        except FileNotFoundError:continue
        if sha(b)==r["owner_authority_receipt_sha256"]:owners.append(json.loads(b,object_pairs_hook=pairs))
    need(bool(owners))
    owner=owners[0]
    keys=[k for k in owner if k.startswith("canonical_session_")]
    need(len(keys)==1 and owner[keys[0]] is True and owner["principal"]==r["owner_uid"])
    login=keys[0][len("canonical_session_"):]
    need(re.fullmatch(r"[a-zA-Z]{3}[0-9]{2}",login) is not None and sha(login.encode("utf-8"))==r["owner_login_pin"])
    return login.lower(),sha(raw)

def socket_identity():
    need(SOCKET.resolve(strict=True)==SOCKET)
    d=SOCKET.parent.stat(follow_symlinks=False);s=SOCKET.stat(follow_symlinks=False)
    need(stat.S_ISDIR(d.st_mode) and d.st_uid>0 and stat.S_IMODE(d.st_mode)==0o700
         and stat.S_ISSOCK(s.st_mode) and s.st_uid==d.st_uid and stat.S_IMODE(s.st_mode)==0o600)
    return (s.st_dev,s.st_ino)

class UnixHTTP(http.client.HTTPConnection):
    def __init__(self):
        super().__init__(HOST,timeout=10)
    def connect(self):
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(SOCKET))

def request(method,path,body=None,cookie=None):
    need(path in {"/api/portal/login","/api/portal/session","/api/portal/workspace","/api/portal/logout"})
    h={"Host":HOST,"Origin":ORIGIN,"Accept":"application/json","Connection":"close"}
    if body is not None:h["Content-Type"]="application/json"
    if cookie is not None:h["Cookie"]=COOKIE+"="+cookie
    conn=UnixHTTP()
    try:
        conn.request(method,path,body=body,headers=h)
        r=conn.getresponse();b=r.read(65537)
        need(len(b)<=65536,"HOLD_PRIVATE_RESPONSE_SIZE")
        return r.status,r.getheaders(),b
    finally:conn.close()

def jbody(b):
    return json.loads(b,object_pairs_hook=pairs)
def cookie_from(headers):
    c=SimpleCookie()
    values=[v for k,v in headers if k.lower()=="set-cookie"]
    need(len(values)==1,"HOLD_PRIVATE_SESSION_REVOKE_UNCERTAIN")
    c.load(values[0])
    need(set(c)=={COOKIE},"HOLD_PRIVATE_SESSION_REVOKE_UNCERTAIN")
    m=c[COOKIE]
    need(m["secure"] and m["httponly"] and m["samesite"].lower()=="lax" and m["path"]=="/"
         and not m["domain"] and re.fullmatch(r"[A-Za-z0-9_-]{43}",m.value) is not None,
         "HOLD_PRIVATE_SESSION_REVOKE_UNCERTAIN")
    return m.value

def smoke(login,password,ask=request,expect_sales=False):
    body=json.dumps({"login":login,"password":password},separators=(",",":")).encode()
    del password
    token=None
    try:
        status,headers,b=ask("POST","/api/portal/login",body=body)
    except Exception:raise Hold("HOLD_PRIVATE_LOGIN_OUTCOME_UNKNOWN_NO_RETRY") from None
    finally:del body
    if status in (401,403,429):raise Hold("HOLD_PRIVATE_LOGIN_HTTP_"+str(status)+"_NO_RETRY")
    need(status==200,"HOLD_PRIVATE_LOGIN_OUTCOME_UNKNOWN_NO_RETRY")
    token=cookie_from(headers)
    # From here, always attempt logout once even if a subsequent check fails.
    error=None
    try:
        need(jbody(b)=={"ok":True},"HOLD_PRIVATE_LOGIN_RESPONSE")
        code,_,b=ask("GET","/api/portal/session",cookie=token)
        need(code==200 and jbody(b)=={"ok":True},"HOLD_PRIVATE_SESSION_PROOF")
        code,_,b=ask("GET","/api/portal/workspace",cookie=token)
        need(code==200,"HOLD_PRIVATE_WORKSPACE")
        w=jbody(b)
        connected=w.get("connected_modules")
        need(type(connected) is dict and (set(connected)=={"sales"} and isinstance(connected["sales"],str)
             and connected["sales"].startswith("/") and not connected["sales"].startswith("//") if expect_sales else connected=={}),
             "HOLD_PRIVATE_WORKSPACE_SCOPE")
    except Exception:
        error="HOLD_PRIVATE_WORKSPACE_OR_SESSION_PROOF"
    try:
        code,_,b=ask("POST","/api/portal/logout",cookie=token)
        need(code==200 and jbody(b)=={"ok":True},"HOLD_PRIVATE_SESSION_REVOKE_UNCERTAIN")
        code,_,_=ask("GET","/api/portal/session",cookie=token)
        need(code==401,"HOLD_PRIVATE_SESSION_REVOKE_UNCERTAIN")
    except Exception:raise Hold("HOLD_PRIVATE_SESSION_REVOKE_UNCERTAIN") from None
    finally:del token
    if error:raise Hold(error)
    return True

def reserve(path):
    p=Path(path);need(p.is_absolute() and p.parent.resolve(strict=True)==p.parent)
    d=os.open(p.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        st=os.fstat(d);need(st.st_uid==0 and stat.S_IMODE(st.st_mode)&0o077==0)
        fd=os.open(p.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=d)
        return os.fdopen(fd,"w",encoding="utf-8")
    finally:os.close(d)
def write(f,r):
    f.seek(0);f.truncate();json.dump(r,f,sort_keys=True,separators=(",",":"));f.write("\n");f.flush();os.fsync(f.fileno())
def main():
    a=argparse.ArgumentParser(description="Explicit approved private owner login/logout smoke")
    a.add_argument("--owner-recovery",required=True)
    a.add_argument("--historical-dir",required=True)
    a.add_argument("--receipt",required=True)
    a.add_argument("--approved-private-smoke",action="store_true")
    a.add_argument("--expect-reviewed-sales-tile",action="store_true")
    v=a.parse_args()
    need(os.getuid()==os.geteuid()==0 and v.approved_private_smoke and sys.stdin.isatty())
    os.umask(0o077)
    login,rsha=login_identity(v.owner_recovery,v.historical_dir)
    identity=socket_identity()
    with reserve(v.receipt) as f:
        r=dict(format="WOKKER_PRIVATE_OWNER_LOGIN_SMOKE_V1",owner_recovery_sha256=rsha,
           socket_device=identity[0],socket_inode=identity[1],checked_at=datetime.now(timezone.utc).isoformat(),
           outcome="PENDING_NO_RETRY_WITHOUT_VERIFICATION",activation="HOLD")
        write(f,r)
        warnings.simplefilter("error",getpass.GetPassWarning)
        password=getpass.getpass("WOKKER owner password (existing account, hidden; one try): ")
        try:
            need(socket_identity()==identity,"HOLD_PRIVATE_SOCKET_CHANGED")
            smoke(login,password,expect_sales=v.expect_reviewed_sales_tile)
            need(socket_identity()==identity,"HOLD_PRIVATE_SOCKET_CHANGED")
            r["outcome"]="PRIVATE_OWNER_NATIVE_LOGIN_WORKSPACE_LOGOUT_REVOKE_OK"
            write(f,r)
        finally:del password
    print("PRIVATE_OWNER_NATIVE_LOGIN_WORKSPACE_LOGOUT_REVOKE_OK")
    print("HOLD_PUBLIC_OWNER_OR_EMPLOYEE_ROLLOUT_SEPARATE_APPROVAL")
    return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Hold as exc:print(str(exc));raise SystemExit(78)
    except Exception:print("HOLD_PRIVATE_OWNER_SMOKE_VERIFY_NO_RETRY");raise SystemExit(78)
