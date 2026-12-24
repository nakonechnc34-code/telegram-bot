"""Separate service lifecycle. Public desktop exists only in expiring setup mode."""
import grp
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess as sp
import tempfile
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from daemon import setup_deadline

UID=10001
GID=10001
STOP=False

def stopping(*_):
    global STOP
    STOP=True

def log(s):
    print("collector_supervisor="+s,flush=True)

def private_dir(path):
    if path.is_symlink():raise ValueError("private_directory")
    try:
        path.mkdir(mode=0o700)
        os.chown(path,UID,GID)
    except FileExistsError:pass
    if not path.is_dir() or path.stat().st_uid!=UID or path.stat().st_gid!=GID or path.stat().st_mode & 0o077:
        raise ValueError("private_directory")
    return path

def origin(value):
    if type(value) is not str or not re.fullmatch(r"https://[a-z0-9.-]{3,253}",value):
        raise ValueError("setup_https_origin_required")
    host=urlsplit(value).hostname
    if not host or ".." in host or host.startswith(".") or host.endswith("."):
        raise ValueError("setup_https_origin_required")
    return host

def nginx_config(directory,setup=False,site=None):
    """No public desktop by default; all setup files and websocket require auth."""
    location='location / { return 404; }'
    if setup:
        host=origin(site)
        auth='auth_basic "WOKKER one-time browser setup"; auth_basic_user_file '+str(directory/'htpasswd')+';'
        location=f'''
location / {{
    if ($host != "{host}") {{ return 403; }}
    {auth}
    root /usr/share/novnc;
    index vnc.html;
    try_files $uri $uri/ =404;
}}
location = /websockify {{
    if ($host != "{host}") {{ return 403; }}
    if ($http_origin != "{site}") {{ return 403; }}
    {auth}
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Authorization "";
    proxy_read_timeout 60s;
    proxy_pass http://127.0.0.1:6080;
}}
'''
    return f'''
user www-data;
worker_processes 1;
pid {directory}/nginx.pid;
error_log /dev/null emerg;
events {{ worker_connections 128; }}
http {{
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    access_log off;
    server_tokens off;
    server {{
        listen 8080;
        add_header Cache-Control "no-store" always;
        add_header X-Content-Type-Options nosniff always;
        add_header Referrer-Policy no-referrer always;
        add_header X-Frame-Options DENY always;
        location = /healthz {{ default_type text/plain; return 200 "ok"; }}
        {location}
    }}
}}
'''

def plain_env():
    return {"PATH":os.environ["PATH"],"HOME":"/home/collector","LANG":"C.UTF-8",
            "PLAYWRIGHT_BROWSERS_PATH":"/ms-playwright","DISPLAY":":99"}

def spawn(args,env,privileged=False,quiet=True):
    kw={} if privileged else {"user":UID,"group":GID,"extra_groups":[]}
    return sp.Popen(args,env=env,stdout=sp.DEVNULL if quiet else None,stderr=sp.DEVNULL,**kw)

def terminate(p):
    if p is None or p.poll() is not None:return
    p.terminate()
    try:p.wait(timeout=8)
    except sp.TimeoutExpired:p.kill();p.wait(timeout=5)

def idle():
    while not STOP:time.sleep(1)

def serve(directory,setup=False,site=None):
    config=directory/"nginx.conf"
    config.write_text(nginx_config(directory,setup,site),encoding="utf-8")
    return spawn(["nginx","-c",str(config),"-g","daemon off;"],plain_env(),privileged=True)

def main():
    signal.signal(signal.SIGTERM,stopping);signal.signal(signal.SIGINT,stopping)
    mode=os.getenv("COLLECTOR_MODE","disabled")
    if mode not in ("disabled","preflight","setup","run"):raise ValueError("invalid_mode")
    with tempfile.TemporaryDirectory(prefix="wokker-collector-",dir="/run") as tmp:
        directory=Path(tmp);directory.chmod(0o711)
        nginx=serve(directory)
        procs=[]
        try:
            if mode=="disabled":
                log("disabled");idle();return
            root=private_dir(Path("/data/vendor-collector"))
            profile=private_dir(root/"profile")
            env=plain_env()
            xdir=directory/"xauth"
            xdir.mkdir(mode=0o700);os.chown(xdir,UID,GID)
            authority=xdir/"Xauthority"
            authority.touch(mode=0o600);os.chown(authority,UID,GID)
            env["XAUTHORITY"]=str(authority)
            # X authorization kept private, no exposed TCP X server.
            sp.run(["xauth","-f",str(authority),"add",":99",".",secrets.token_hex(16)],
                env=env,user=UID,group=GID,extra_groups=[],stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True)
            xvfb=spawn(["Xvfb",":99","-screen","0","1280x900x24","-nolisten","tcp","-auth",str(authority)],env);procs.append(xvfb)
            for _ in range(30):
                if xvfb.poll() is not None:raise ValueError("xvfb_failed")
                r=sp.run(["xdpyinfo"],env=env,user=UID,group=GID,extra_groups=[],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
                if r.returncode==0:break
                time.sleep(0.2)
            else:raise ValueError("xvfb_failed")
            deadline=None
            if mode=="setup":
                deadline=setup_deadline(os.getenv("COLLECTOR_SETUP_UNTIL"),datetime.now(timezone.utc))
                site=os.getenv("COLLECTOR_SETUP_ORIGIN");origin(site)
                password=os.getenv("COLLECTOR_SETUP_PASSWORD","")
                if not re.fullmatch(r"[A-Za-z0-9_-]{24,128}",password):raise ValueError("strong_setup_password_required")
                auth=directory/"htpasswd"
                sp.run(["htpasswd","-B","-i","-c",str(auth),"setup"],input=password+"\n",text=True,
                    stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True)
                os.chown(auth,0,grp.getgrnam("www-data").gr_gid);auth.chmod(0o640)
                # Both raw VNC and its websocket bridge bind loopback only.
                vnc=spawn(["x11vnc","-display",":99","-localhost","-rfbport","5900","-forever","-nopw","-nosel"],env)
                bridge=spawn(["websockify","127.0.0.1:6080","127.0.0.1:5900"],env);procs.extend([vnc,bridge])
                terminate(nginx);nginx=serve(directory,True,site)
                env["COLLECTOR_SETUP_UNTIL"]=deadline.isoformat()
            env.update({"COLLECTOR_MODE":mode,"COLLECTOR_PROFILE":str(profile)})
            if mode=="run":
                for k in ("WOKKER_COLLECTOR_OPERATOR_APPROVED","WOKKER_COLLECTOR_SOURCE_ALLOWED",
                    "WOKKER_COLLECTOR_DISPATCH","WOKKER_COLLECTOR_MANIFEST","WOKKER_COLLECTOR_TOKEN"):
                    env[k]=os.getenv(k,"")
            worker=spawn(["python","/app/daemon.py"],env,quiet=False);procs.append(worker)
            while not STOP and worker.poll() is None and (deadline is None or datetime.now(timezone.utc)<deadline):
                if nginx.poll() is not None or any(x.poll() is not None for x in procs[:-1]):
                    log("component_stopped");break
                time.sleep(1)
            if mode=="setup":
                # Disable access before closing the authorized browser context.
                terminate(nginx)
                terminate(bridge);terminate(vnc)
                nginx=serve(directory)
                auth.unlink(missing_ok=True)
            terminate(worker)
            log("paused_after_worker_exit")
        except Exception:
            log("setup_or_worker_preflight_failed")
        finally:
            # If setup raised halfway through, remove public access first.
            terminate(nginx)
            for proc in reversed(procs):terminate(proc)
        if not STOP:
            nginx=serve(directory)
            try:idle()
            finally:terminate(nginx)

if __name__=="__main__":
    try:main()
    except Exception:log("supervisor_invalid_configuration")
