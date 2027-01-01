"""Source-only exact Caddy delta and read-only anonymous shadow probe.

No public listener/route change. Do not invoke probes against live socket.
"""
from pathlib import Path
from hashlib import sha256
import argparse
import os
import re
import stat
import subprocess as sp

OLD_SHA="ad0464b63ba8066f8d10d6764c67f72ace41e1f9b21523afe93587e091f8f52e"
LIVE=b"unix//run/wokker-employee-public/portal.sock"
SHADOW=Path("/run/wokker-employee-control-shadow/portal.sock")
GETS=(b"/portal-pilot/control",b"/portal-pilot/control.js",b"/portal-pilot/control.css")
POSTS=(b"/api/portal/control/registry",b"/api/portal/control/report")
PORTAL_UID=19002
HOST="wokkeruser.ru"

def need(ok):
    if not ok:raise RuntimeError("HOLD_CONTROL_SHADOW")

def candidate(raw):
    need(type(raw)is bytes and sha256(raw).hexdigest()==OLD_SHA)
    g=b"/sales /sales/mobile /api/portal/closed/sales/revenue-preview"
    p=b"/api/portal/launch /api/portal/sales/home-preview"
    need(raw.count(g)==raw.count(p)==1 and raw.count(LIVE)==1 and all(x not in raw for x in GETS+POSTS))
    return raw.replace(g,g+b" "+b" ".join(GETS)).replace(p,p+b" "+b" ".join(POSTS))

def shadow(raw,port):
    need(type(port)is int and 1024<=port<=65535)
    result=candidate(raw);old=b"wokkeruser.ru {"
    need(result.count(old)==result.count(LIVE)==1 and b"bind " not in result)
    result=result.replace(old,("http://"+HOST+":"+str(port)+" {\n    bind 127.0.0.1").encode()).replace(LIVE,("unix/"+str(SHADOW)).encode())
    need(LIVE not in result)
    return result

def request(path,method,port,uid,gid,direct):
    cmd=["curl","--noproxy","*","--silent","--show-error","--max-time","8","--http1.1","--include",
         "-H","Host: "+HOST]
    # Exactly two read-only POSTs, never login/logout/auth, no cookies.
    if method=="POST":
        need(path in tuple(x.decode() for x in POSTS))
        cmd+=["-H","Origin: https://"+HOST,"-H","Content-Type: application/json","--data","{}"]
    if direct:
        cmd=["setpriv","--reuid="+str(uid),"--regid="+str(gid),"--clear-groups"]+cmd+[
            "--unix-socket",str(SHADOW),"-H","X-Wokker-Verified-Client-IP: 127.0.0.1","http://"+HOST+path]
    else:
        cmd+=["--resolve",HOST+":"+str(port)+":127.0.0.1","http://"+HOST+":"+str(port)+path]
    r=sp.run(cmd,stdout=sp.PIPE,stderr=sp.PIPE,timeout=12,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    need(r.returncode==0 and len(r.stdout)<=1000000)
    head,_=r.stdout.split(b"\r\n\r\n",1)
    status=re.match(rb"HTTP/1\.[01] ([1-5][0-9]{2})(?: |\r|$)",head)
    need(status is not None and b"\r\nset-cookie:" not in head.lower() and b"\r\nlocation:" not in head.lower())
    return int(status.group(1))

def probe(port,uid,gid):
    need(os.geteuid()==0 and 1024<=port<=65535 and uid>0 and gid>0)
    s=SHADOW.lstat()
    need(SHADOW.resolve()==SHADOW and stat.S_ISSOCK(s.st_mode) and s.st_uid==PORTAL_UID and stat.S_IMODE(s.st_mode)==0o660)
    # Exact shadow only: caller has separately verified loopback Caddy binary,
    # config, port, UID, socket ACL and no live proxy change.
    expected=[(x.decode(),"GET",401) for x in GETS]+[(x.decode(),"POST",401) for x in POSTS]
    expected += [(p,"GET",401) for p in ("/api/portal/session","/api/portal/workspace",
         "/api/portal/mobile/workspace","/sales","/sales/mobile","/api/portal/closed/sales/revenue-preview")]
    expected += [(p,"GET",404) for p in ("/control","/control/mobile","/control/reports","/api/control/checks/complete","/api/portal/control/photo")]
    for direct in (True,False):
        for p,m,status in expected:need(request(p,m,port,uid,gid,direct)==status)
    print("CONTROL_SHADOW_ANONYMOUS_DIRECT_AND_LOOPBACK_OK",flush=True)

if __name__=="__main__":
    a=argparse.ArgumentParser()
    a.add_argument("--probe",nargs=3,type=int)
    v=a.parse_args()
    if v.probe:probe(*v.probe)
    else:
        print("HOLD_CONTROL_SHADOW_PROBE_UNARMED")
        raise SystemExit(78)
