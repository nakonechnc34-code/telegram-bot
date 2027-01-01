"""One native private owner login smoke through the exact Unix socket.

No external network, provider, business DB write or data output; login
password and session cookie are in memory only. No retries. Finally logout.
"""
import getpass
import http.client
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import resource
import socket
import stat
import sys
from urllib.parse import urlencode

HOST="wokkeruser.ru"
ORIGIN="https://"+HOST
PATH=Path("/run/wokker-portal-owner-pilot/portal.sock")
COOKIE="__Host-wokker_portal"
UID=19001
def need(ok):
    if not ok:raise ValueError("HOLD")
def inspect_socket():
    st=PATH.lstat();need(PATH.resolve()==PATH and stat.S_ISSOCK(st.st_mode) and st.st_uid==UID and st.st_gid==UID and stat.S_IMODE(st.st_mode)==0o600)
    return st.st_dev,st.st_ino
class UnixHTTP(http.client.HTTPConnection):
    def __init__(self,identity):super().__init__(HOST,timeout=10);self.identity=identity
    def connect(self):
        need(inspect_socket()==self.identity)
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.sock.settimeout(self.timeout);self.sock.connect(str(PATH))
        need(inspect_socket()==self.identity)
def request(identity,method,path,body=None,cookie=None,ctype=None):
    need(path.startswith("/") and not path.startswith("//") and not any(x in path for x in ("\r","\n")))
    headers={"Host":HOST,"Origin":ORIGIN,"Accept":"application/json,text/html","Connection":"close"}
    if cookie:headers["Cookie"]=COOKIE+"="+cookie
    if ctype:headers["Content-Type"]=ctype
    conn=UnixHTTP(identity)
    try:
        conn.request(method,path,body=body,headers=headers)
        r=conn.getresponse();raw=r.read(1000001);need(len(raw)<=1000000)
        return r.status,{k.lower():v for k,v in r.getheaders()},raw
    finally:conn.close()
def check_preview(raw):
    d=json.loads(raw)
    need(d["metrics_qualified"] is d["publication_allowed"] is False and d["checks"] is d["discounts"] is d["channels"] is None)
    days=d["days"];need(type(days)is list and len(days)==2 and len({x["day"] for x in days})==2)
    keys=None;present=unknown=0
    for day in days:
        pts=day["points"];need(type(pts)is list and len(pts)==14 and len({x["key"] for x in pts})==14)
        k={x["key"] for x in pts};need(keys is None or keys==k);keys=k
        p=u=0
        for x in pts:
            if x["coverage"]=="UNKNOWN_NO_ROWS":need(x["turnover"] is None);u+=1
            else:need(x["coverage"]=="PRESENT" and type(x["turnover"])is str and re.fullmatch(r"-?[0-9]+\.[0-9]{2}",x["turnover"]));p+=1
        need(p==day["present"] and u==day["unknown"] and (u==0 or day["turnover"] is None))
        present+=p;unknown+=u
    need((len(keys),present,unknown)==(14,22,6))
    return len(keys),present,unknown
def smoke(send,credentials):
    for path in ("/api/portal/session","/sales","/sales/mobile","/api/portal/closed/sales/revenue-preview"):
        need(send("GET",path)[0]==401)
    login,password=credentials()
    raw=json.dumps({"login":login,"password":password}).encode()
    login=password=None
    status,headers,answer=send("POST","/api/portal/login",raw,None,"application/json")
    raw=None
    need(status==200 and json.loads(answer).get("ok") is True)
    parsed=SimpleCookie();parsed.load(headers.get("set-cookie",""))
    if COOKIE not in parsed:
        print("PRIVATE_OWNER_SALES_SESSION_REVOCATION_HOLD",flush=True);need(False)
    item=parsed[COOKIE];cookie=item.value
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}",cookie):
        print("PRIVATE_OWNER_SALES_SESSION_REVOCATION_HOLD",flush=True);need(False)
    success=False;cleanup=False
    try:
        need(item["secure"] and item["httponly"] and item["path"]=="/" and not item["domain"])
        s,_,v=send("GET","/api/portal/session",cookie=cookie);need(s==200 and json.loads(v).get("ok") is True)
        s,_,w=send("GET","/api/portal/workspace",cookie=cookie);v=json.loads(w)
        need(s==200 and v.get("workdesk_role")=="owner" and v.get("connected_modules")=={"sales":"/sales"})
        form=urlencode({"destination":"/sales"}).encode()
        s,h,_=send("POST","/api/portal/launch",form,cookie,"application/x-www-form-urlencoded");need(s==303 and h.get("location")=="/sales/mobile")
        s,h,_=send("GET","/sales",cookie=cookie);need(s==303 and h.get("location")=="/sales/mobile")
        s,_,html=send("GET","/sales/mobile",cookie=cookie);need(s==200 and "Закрытая проверка".encode() in html and "Нет подтверждённых данных".encode() in html)
        s,_,raw=send("GET","/api/portal/closed/sales/revenue-preview",cookie=cookie);need(s==200);counts=check_preview(raw)
        s,_,_=send("POST","/api/portal/closed/sales/history",b"{}",cookie,"application/json");need(s==503)
        s,_,_=send("POST","/api/portal/launch",urlencode({"destination":"/admin"}).encode(),cookie,"application/x-www-form-urlencoded");need(s==404)
        success=True
    finally:
        try:
            cleanup=send("POST","/api/portal/logout",b"{}",cookie,"application/json")[0]==200
            cleanup=cleanup and send("GET","/api/portal/session",cookie=cookie)[0]==401 and send("GET","/api/portal/closed/sales/revenue-preview",cookie=cookie)[0]==401
        finally:cookie=None
        if not cleanup:print("PRIVATE_OWNER_SALES_SESSION_REVOCATION_HOLD",flush=True)
    need(success and cleanup)
    return counts
def main(argv):
    need(argv==["--one-native-login"] and os.geteuid()==0 and all(os.isatty(x) for x in (0,1,2)))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    identity=inspect_socket()
    def credentials():
        login=getpass.getpass("Логин суперадмина (скрыт): ")
        password=getpass.getpass("Пароль суперадмина (скрыт): ")
        need(0<len(login)<=200 and 0<len(password)<=512);return login,password
    def send(method,path,body=None,cookie=None,ctype=None):return request(identity,method,path,body,cookie,ctype)
    points,present,unknown=smoke(send,credentials)
    print("PRIVATE_OWNER_SALES_COMBINED_NATIVE_SMOKE_PASS",points,present,unknown,"ONE_LOGIN_LOGOUT_REVOKED_NO_PUBLIC_NO_BUSINESS_WRITES")
if __name__=="__main__":
    try:main(sys.argv[1:])
    except Exception:print("PRIVATE_OWNER_SALES_COMBINED_NATIVE_SMOKE_HOLD_NO_RETRY");sys.exit(78)
