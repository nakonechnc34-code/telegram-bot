"""Real loopback TLS and UNIX transport only; never contact iiko."""
import http.server
from pathlib import Path
import socket
import ssl
import subprocess as sp
import tempfile
import threading
import time
import unittest
from urllib.request import build_opener, ProxyHandler, HTTPSHandler, Request

import private_tls_bridge as bridge


class Destination(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        size = int(self.headers["Content-Length"])
        value = self.rfile.read(size)
        self.server.calls.append((self.headers["Host"], self.path, value))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_):
        pass


class Transport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(self.listener.close)
        self.address = str(self.path / "relay.sock")
        self.listener.bind(self.address)
        self.listener.listen(1)
        self.server = http.server.HTTPServer(("127.0.0.1", 0), Destination)
        self.addCleanup(self.server.server_close)
        self.server.calls = []
        self.original = socket.create_connection
        self.addCleanup(setattr, socket, "create_connection", self.original)

    def launch(self, hostname=bridge.HOST, allowed_uid=None, count=2):
        cert, key = self.path / "fixture.crt", self.path / "fixture.key"
        sp.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                "-subj", "/CN="+hostname, "-addext", "subjectAltName=DNS:"+hostname,
                "-keyout", str(key), "-out", str(cert)], check=True,
                stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_ctx.load_cert_chain(cert, key)
        self.server.socket = server_ctx.wrap_socket(self.server.socket, server_side=True)
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(self.server.shutdown)
        self.results = []
        def relay():
            try:
                self.results.append(bridge.run_tls_relay(self.listener, self.server.server_address,
                    time.monotonic()+15, bridge.os.getuid() if allowed_uid is None else allowed_uid, count))
            except Exception:
                self.results.append("HOLD")
            finally:
                self.listener.close()
        self.relay = threading.Thread(target=relay, daemon=True)
        self.relay.start()
        socket.create_connection = bridge.via_unix(self.address)
        return cert

    def request(self, cert, path="/test"):
        ctx = ssl.create_default_context(cafile=str(cert)) if cert else ssl.create_default_context()
        assert ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED
        with build_opener(ProxyHandler({}), HTTPSHandler(context=ctx)).open(
            Request(bridge.ORIGIN+path, data=b'{"synthetic":true}'), timeout=3) as response:
            return response.read()

    def test_two_real_tls_streams_and_third_denied(self):
        cert = self.launch()
        for path in bridge.IDENTITY_PATHS:
            self.assertEqual(self.request(cert, path), b"ok")
        self.relay.join(5)
        self.assertEqual(self.results, [2])
        with self.assertRaises(Exception):
            self.request(cert)
        self.assertEqual(self.server.calls, [(bridge.HOST,p,b'{"synthetic":true}') for p in bridge.IDENTITY_PATHS])

    def test_wrong_cert_hostname(self):
        cert = self.launch(hostname="fixture.invalid", count=1)
        with self.assertRaises(Exception):
            self.request(cert)
        self.relay.join(5)
        self.assertEqual(self.server.calls, [])

    def test_wrong_ca(self):
        self.launch(count=1)
        with self.assertRaises(Exception):
            self.request(None)
        self.relay.join(5)
        self.assertEqual(self.server.calls, [])

    def test_wrong_unix_peer_no_tcp(self):
        cert = self.launch(allowed_uid=bridge.os.getuid()+1, count=1)
        with self.assertRaises(Exception):
            self.request(cert)
        self.relay.join(5)
        self.assertEqual(self.results, ["HOLD"])
        self.assertEqual(self.server.calls, [])

    def test_no_arbitrary_destinations(self):
        connector = bridge.via_unix(self.address)
        for address, timeout, src in [
            (("fixture.invalid",443), 3, None), ((bridge.HOST,80),3,None),
            ((bridge.HOST,443),17,None), ((bridge.HOST,443),3,("127.0.0.1",0))]:
            with self.assertRaises(ValueError):
                connector(address, timeout, src)
        for ip in ("127.0.0.1","0.0.0.0","10.0.0.1","169.254.169.254","224.0.0.1","192.0.2.1"):
            with self.assertRaises(ValueError):
                bridge.safe_ip(ip)


if __name__ == "__main__":
    unittest.main()
