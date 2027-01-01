"""Synthetic Caddy transport proof, no actual portal or credentials."""
from http.server import BaseHTTPRequestHandler
import json
import os
import socketserver
import sys
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def reply(self):
        size=int(self.headers.get("Content-Length","0"))
        if size:self.rfile.read(size)
        body=json.dumps({"path":self.path,"host":self.headers.get("Host"),
          "origin":self.headers.get("Origin"),"client_ip":self.headers.get("X-Wokker-Verified-Client-IP"),
          "forwarded_present":any(self.headers.get(k) is not None for k in ("Forwarded","X-Forwarded-For","X-Forwarded-Proto","X-Forwarded-Host","X-Real-IP")),
          "body_size":size}).encode()
        self.send_response(200);self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
    do_GET=do_POST=reply
with socketserver.UnixStreamServer(sys.argv[1],Handler) as server:
    os.chmod(sys.argv[1],0o666)
    server.serve_forever()
