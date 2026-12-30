"""Actual #917 Sales read process. Unix socket only; no provider imports or writer credentials."""
from datetime import datetime,timedelta
from http.server import BaseHTTPRequestHandler
import http.client
import json
import os
from pathlib import Path
import signal
import socket
import socketserver
import stat
import struct
import sys
import threading
from uuid import uuid4

from fixture_common import guard,connect,ACCOUNT,REVISION,RESTAURANT,MAPPING
from utils.modular_sales_kernel import Kernel,Scope,CLOCK

INSTANCE=uuid4().hex
SOCKET=Path("/ipc/sales/reader.sock")
PORTAL_UID=10003
UID,GID=10002,11002

def reader(): return connect("wokker_iiko_kernel_sales","synthetic_reader_only")
def calculation():
    day=datetime.now(CLOCK).date()
    k=Kernel(reader,scopes=[Scope(ACCOUNT,REVISION,RESTAURANT,MAPPING)],
             channel_mapping={"Synthetic cash":"Касса","Synthetic card":"Касса"},enabled=True,fixture_only=True)
    return k.read([RESTAURANT],[RESTAURANT],[day-timedelta(days=1),day])
def peer(handler):
    return struct.unpack("3i",handler.request.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
def check_dir():
    st=SOCKET.parent.lstat()
    if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode)!=0o2750 or (st.st_uid,st.st_gid)!=(UID,GID):
        raise RuntimeError("socket directory refused")
class Server(socketserver.ThreadingUnixStreamServer): daemon_threads=True
def serve():
    guard(UID,GID); check_dir(); calculation()
    if SOCKET.exists() or SOCKET.is_symlink(): raise RuntimeError("stale socket")
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_): pass
        def do_GET(self):
            if self.path!="/readyz" or peer(self) not in (UID,PORTAL_UID): self.send_error(403); return
            self.reply({"instance":INSTANCE})
        def do_POST(self):
            if self.path!="/read" or peer(self)!=PORTAL_UID or self.headers.get("Host")!="fixture-internal" or self.headers.get("Content-Length") not in (None,"0") or "Cookie" in self.headers or "Authorization" in self.headers:
                self.send_error(403); return
            try: self.reply({"instance":INSTANCE,"sales":calculation()})
            except Exception: self.send_error(503)
        def reply(self,obj):
            data=json.dumps(obj,ensure_ascii=False).encode()
            self.send_response(200); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(data))); self.end_headers(); self.wfile.write(data)
    os.umask(0o117)
    server=Server(str(SOCKET),Handler)
    st=SOCKET.lstat()
    if not stat.S_ISSOCK(st.st_mode) or stat.S_IMODE(st.st_mode)!=0o660 or (st.st_uid,st.st_gid)!=(UID,GID): raise RuntimeError("socket refused")
    inode=(st.st_dev,st.st_ino)
    stop=threading.Event()
    def halt(*_): stop.set()
    signal.signal(signal.SIGTERM,halt); signal.signal(signal.SIGINT,halt)
    server.timeout=.25
    try:
        while not stop.is_set(): server.handle_request()
    finally:
        server.server_close()
        st=SOCKET.lstat()
        if (st.st_dev,st.st_ino)==inode: SOCKET.unlink()
def probe(read=False):
    class Conn(http.client.HTTPConnection):
        def connect(self): self.sock=socket.socket(socket.AF_UNIX); self.sock.settimeout(5); self.sock.connect(str(SOCKET))
    c=Conn("fixture-internal",timeout=5); c.request("POST" if read else "GET","/read" if read else "/readyz",body=b"")
    r=c.getresponse(); r.read(); c.close()
    if r.status!=(403 if read else 200): raise RuntimeError("fixture probe")
if __name__=="__main__":
    if sys.argv[1:]==["serve"]: serve()
    elif sys.argv[1:]==["probe"]: probe()
    elif sys.argv[1:]==["self-denied"]: probe(True)
    else: raise RuntimeError("fixture only")
