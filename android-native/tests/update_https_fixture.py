"""Disposable loopback HTTPS fixture for the isolated Android updater job."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import ssl
import sys

apk, cert, key, mode = map(Path, sys.argv[1:])
archive = apk.read_bytes()
digest = hashlib.sha256(archive).hexdigest()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/updates/android/latest.json':
            current = mode.read_text().strip()
            data = json.dumps({
                'packageName': 'ru.wokker.nativepilot', 'versionCode': 1 if current == 'stale' else 2,
                'size': len(archive), 'sha256': '0' * 64 if current == 'bad-digest' else digest,
            }).encode()
        elif self.path == '/updates/android/wokker-2.apk':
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
    tls.load_cert_chain(cert, key)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    server.serve_forever()
