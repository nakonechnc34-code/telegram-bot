"""Fixture central entry only: no real portal or auth, no DB/provider access."""
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import ssl
import stat
import threading
from uuid import uuid4
INSTANCE=uuid4().hex
SOCKET=Path("/ipc/sales/reader.sock")
HOST="portal-fixture.wokker.test:8443"
def read_sales():
    d=SOCKET.parent.lstat(); s=SOCKET.lstat()
    if not stat.S_ISDIR(d.st_mode) or (d.st_uid,d.st_gid)!=(10002,11002) or stat.S_IMODE(d.st_mode)!=0o2750 or not stat.S_ISSOCK(s.st_mode) or (s.st_uid,s.st_gid)!=(10002,11002) or stat.S_IMODE(s.st_mode)!=0o660:
        raise RuntimeError("private socket refused")
    class Conn(http.client.HTTPConnection):
        def connect(self): self.sock=socket.socket(socket.AF_UNIX); self.sock.settimeout(4); self.sock.connect(str(SOCKET))
    c=Conn("fixture-internal",timeout=4)
    try:
        c.request("POST","/read",body=b"")
        r=c.getresponse(); data=r.read(262145)
        if r.status!=200 or len(data)>262144: raise RuntimeError()
        obj=json.loads(data)
        if set(obj)!={"instance","sales"} or obj["sales"].get("state")!="qualified": raise RuntimeError()
        return obj
    finally: c.close()
def main():
    if os.getenv("IW_SYNTHETIC_COMPOSE")!="1" or (os.getuid(),os.getgid())!=(10003,10003) or any(os.getenv(k) for k in ("DATABASE_URL","IIKO_CLOUD_API_KEY","TELEGRAM_BOT_TOKEN")):
        raise RuntimeError("fixture refused")
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_): pass
        def do_GET(self):
            if self.headers.get("Host")!=HOST or "Authorization" in self.headers or "X-Fixture-Lane" in self.headers:
                self.reply({"error":"forbidden"},403); return
            if self.path=="/readyz": self.reply({"instance":INSTANCE}); return
            if self.path not in ("/fixture/home","/fixture/sales"):
                self.reply({"error":"not_found"},404); return
            # Deliberately only a test session marker; not production authentication.
            if self.headers.get("Cookie")!="fixture_session=synthetic-only":
                self.reply({"error":"login_required"},401); return
            if self.path=="/fixture/home": self.reply({"portal_instance":INSTANCE}); return
            try: self.reply({"portal_instance":INSTANCE,**read_sales()})
            except Exception: self.reply({"error":"sales_unavailable"},503)
        def do_POST(self): self.reply({"error":"method"},405)
        def reply(self,obj,status=200):
            data=json.dumps(obj,ensure_ascii=False).encode()
            self.send_response(status); self.send_header("Content-Type","application/json"); self.send_header("Cache-Control","no-store"); self.send_header("Content-Length",str(len(data))); self.end_headers(); self.wfile.write(data)
    server=ThreadingHTTPServer(("0.0.0.0",8443),Handler)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain("/edge/server.crt","/edge/server.key")
    server.socket=ctx.wrap_socket(server.socket,server_side=True)
    stop=threading.Event()
    def halt(*_): stop.set()
    signal.signal(signal.SIGTERM,halt); signal.signal(signal.SIGINT,halt)
    server.timeout=.25
    try:
        while not stop.is_set(): server.handle_request()
    finally: server.server_close()
if __name__=="__main__": main()
