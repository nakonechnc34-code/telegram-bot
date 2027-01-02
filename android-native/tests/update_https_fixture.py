"""Disposable loopback HTTPS fixture for the isolated Android updater job."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from pathlib import Path
import ssl
import sys

apk, cert, key, mode = map(Path, sys.argv[1:])
archive = apk.read_bytes()
digest = hashlib.sha256(archive).hexdigest()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        bearer = self.headers.get("Authorization", "")
        if not re.fullmatch(r"Bearer wn1\.[0-9]{10}\.[A-Za-z0-9_-]{43}", bearer):
            self.send_error(401)
            return
        if self.path == '/api/wokker/native/v1/updates/latest':
            current = mode.read_text().strip()
            data = json.dumps({
                'packageName': 'ru.wokker.nativepilot', 'versionCode': 1 if current == 'stale' else 2,
                'size': len(archive), 'sha256': '0' * 64 if current == 'bad-digest' else digest,
            }).encode()
        elif self.path == '/api/wokker/native/v1/updates/apk/2':
            data = archive
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

with ThreadingHTTPServer(('127.0.0.1', 39148), Handler) as server:
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(cert, key)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    server.serve_forever()
