"""One fixed synthetic probe. No Vendor, application, or database access."""
import argparse
import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import os
import re
import ssl
import time
from pathlib import Path

BODY = b'{"state":"ready","fixture":"wokker-reverse-tls-v1"}'
PATH = "/transport-preflight"
PORT = 8443

def ip(value):
    return str(ipaddress.IPv4Address(value))

def context(server, ca, cert, key):
    ctx = (ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER) if server
           else ssl.create_default_context(cafile=str(ca)))
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    if server:
        ctx.load_verify_locations(cafile=str(ca))
        ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_cert_chain(str(cert), str(key))
    return ctx

class Server(HTTPServer):
    allow_reuse_address = False
    def __init__(self, address, ctx, public_ip, fingerprint):
        self.ctx, self.public_ip, self.fingerprint = ctx, public_ip, fingerprint
        super().__init__(address, Handler)
        self.timeout = 0.5
        self.completed = False
    def get_request(self):
        conn, addr = super().get_request()
        conn.settimeout(4)
        try:
            tls = self.ctx.wrap_socket(conn, server_side=True)
            actual = hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()
            if not hmac.compare_digest(actual, self.fingerprint):
                tls.close()
                raise OSError("wrong_client_certificate")
            return tls, addr
        except (OSError, ssl.SSLError):
            conn.close()
            raise
    def handle_error(self, *args):
        pass

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_GET(self):
        allowed_host = self.server.public_ip + ":" + str(self.server.server_port)
        if self.headers.get_all("Host") != [allowed_host]:
            self.send_response(403)
            self.end_headers()
            return
        if self.path != PATH:
            self.send_response(404)
            self.end_headers()
            return
        if self.headers.get("Transfer-Encoding") is not None or self.headers.get("Content-Length") not in (None, "0"):
            self.send_response(400)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length", str(len(BODY)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(BODY)
        self.server.completed = True

def serve(bind_ip, public_ip, port, ca, cert, key, fingerprint, duration=300):
    if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
        raise ValueError("invalid_fingerprint")
    deadline = time.monotonic() + min(300, duration)
    with Server((ip(bind_ip), port), context(True, ca, cert, key), ip(public_ip), fingerprint) as server:
        print("SYNTHETIC_LISTENER_READY", flush=True)
        while time.monotonic() < deadline and not server.completed:
            server.handle_request()
        return server.completed

def probe(public_ip, port, ca, cert, key):
    ctx = context(False, ca, cert, key)
    with_connection = http.client.HTTPSConnection(ip(public_ip), port, context=ctx, timeout=8)
    try:
        with_connection.request("GET", PATH, headers={"Accept":"application/json"})
        response = with_connection.getresponse()
        return response.status == 200 and response.getheader("Content-Type") == "application/json" and response.read(len(BODY)+1) == BODY
    finally:
        with_connection.close()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("serve","probe"):
        p=modes.add_parser(mode)
        p.add_argument("--public-ip", required=True, type=ip)
        p.add_argument("--port", type=int, default=PORT, choices=[PORT])
        for name in ("ca","cert","key"):
            p.add_argument("--"+name, required=True, type=Path)
        if mode=="serve":
            p.add_argument("--bind-ip", required=True, type=ip)
            p.add_argument("--client-fingerprint-file", required=True, type=Path)
    a=parser.parse_args()
    try:
        if a.mode=="serve":
            ok=serve(a.bind_ip,a.public_ip,a.port,a.ca,a.cert,a.key,a.client_fingerprint_file.read_text().strip())
        else:
            ok=probe(a.public_ip,a.port,a.ca,a.cert,a.key)
    except (ValueError,OSError,ssl.SSLError,http.client.HTTPException):
        ok=False
    print(json.dumps({"synthetic_probe":"passed" if ok else "failed","vendor_read":False,"telegram_sent":False}), flush=True)
    return 0 if ok else 2

if __name__=="__main__":
    raise SystemExit(main())
