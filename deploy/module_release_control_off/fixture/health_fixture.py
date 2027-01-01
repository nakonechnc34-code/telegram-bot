"""Synthetic no-data health fixture, container loopback only."""
import os
import sys
import json
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.request import urlopen

BODY=json.dumps(dict(module=os.environ["FIXTURE_MODULE"],release=os.environ["FIXTURE_RELEASE"])).encode()

if sys.argv[1:]==["--probe"]:
    try:
        with urlopen("http://127.0.0.1:8080/health",timeout=1) as response:
            raise SystemExit(0 if response.status==200 and response.read(1024)==BODY else 1)
    except Exception:raise SystemExit(1)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path!="/health":
            self.send_error(404);return
        self.send_response(200 if os.environ["FIXTURE_HEALTH"]=="ok" else 503)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(BODY)))
        self.end_headers();self.wfile.write(BODY)
    def log_message(self,*a):pass

HTTPServer(("127.0.0.1",8080),Handler).serve_forever()
