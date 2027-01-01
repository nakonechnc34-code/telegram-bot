from http.server import BaseHTTPRequestHandler
from socketserver import UnixStreamServer
import json,sys
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def answer(self):
        if self.command=="POST":self.rfile.read(int(self.headers.get("Content-Length","0")))
        result=dict(path=self.path,host=self.headers.get("Host"),bearer=self.headers.get("Authorization")=="Bearer fixture",
                    origin_present="Origin" in self.headers,peer=self.headers.get("X-Wokker-Verified-Client-IP"),
                    forwarded=any(x in self.headers for x in ("Forwarded","X-Forwarded-For","X-Real-IP")))
        raw=json.dumps(result).encode();self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
    do_GET=do_POST=answer
with UnixStreamServer(sys.argv[1],Handler) as server:server.serve_forever()
