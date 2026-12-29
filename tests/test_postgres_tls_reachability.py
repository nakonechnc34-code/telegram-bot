"""Synthetic localhost only; never accesses a provider."""
import hashlib
import importlib.util
import pathlib
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("reachability", ROOT / "scripts/postgres-tls-reachability.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
HOST = "fixture.invalid"


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = pathlib.Path(cls.tmp.name)
        for name in ("trusted", "untrusted"):
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=" + HOST, "-addext", "subjectAltName=DNS:" + HOST,
                 "-keyout", str(cls.base / (name + ".key")),
                 "-out", str(cls.base / (name + ".crt"))],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
            )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def context(self, name):
        ca = (self.base / (name + ".crt")).read_bytes()
        return probe.tls_context(ca, hashlib.sha256(ca).hexdigest())

    def fixture(self, *, host=HOST, trust="trusted", response=b"S", expected=None):
        seen = []
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        # Avoid post-handshake ticket writes racing the deliberate immediate
        # no-auth disconnect; the assertion still requires clean zero payload.
        server.num_tickets = 0
        server.load_cert_chain(self.base / "trusted.crt", self.base / "trusted.key")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(4)
            def serve():
                try:
                    raw, _ = listener.accept()
                    with raw:
                        raw.settimeout(4)
                        request = b""
                        while len(request) < 8:
                            more = raw.recv(8 - len(request))
                            if not more:
                                break
                            request += more
                        seen.append(request)
                        raw.sendall(response)
                        if response != b"S":
                            seen.append(raw.recv(1))
                            return
                        with server.wrap_socket(raw, server_side=True) as tls:
                            seen.append(tls.recv(1))
                except ssl.SSLError:
                    seen.append("TLS_REJECTED")
            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            try:
                if expected:
                    with self.assertRaises(expected):
                        probe.handshake(listener.getsockname(), host, self.context(trust), time.monotonic() + 4)
                else:
                    probe.handshake(listener.getsockname(), host, self.context(trust), time.monotonic() + 4)
            finally:
                thread.join(5)
            self.assertFalse(thread.is_alive())
        self.assertEqual(seen[0], bytes.fromhex("0000000804d2162f"))
        if expected and response == b"S":
            self.assertEqual(seen[1:], ["TLS_REJECTED"])
        else:
            self.assertEqual(seen[1:], [b""])  # No StartupMessage or any payload.

    def test_exact_official_ca_pin(self):
        ca = (ROOT / "certs/supabase-prod-ca-2021.crt").read_bytes()
        self.assertEqual(hashlib.sha256(ca).hexdigest(), probe.CA_SHA256)
        ctx = probe.tls_context(ca)
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        with self.assertRaisesRegex(probe.Hold, "CA_MISMATCH"):
            probe.tls_context(ca + b"x")

    def test_success_only_sslrequest_and_tls(self):
        self.fixture()

    def test_wrong_hostname_fails(self):
        self.fixture(host="wrong.invalid", expected=ssl.SSLCertVerificationError)

    def test_wrong_ca_fails(self):
        self.fixture(trust="untrusted", expected=ssl.SSLCertVerificationError)

    def test_plaintext_refusal_no_payload(self):
        self.fixture(response=b"N", expected=probe.Hold)

    def test_insecure_context_never_connects(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        with mock.patch.object(socket, "socket") as make_socket:
            with self.assertRaisesRegex(probe.Hold, "UNVERIFIED_CONTEXT"):
                probe.handshake(("127.0.0.1", 5432), HOST, ctx, time.monotonic() + 3)
            make_socket.assert_not_called()

    def test_scope_and_host_rejected_before_connection(self):
        with mock.patch.object(probe, "resolve_one") as resolve:
            self.assertEqual(probe.run([]), 2)
            self.assertEqual(probe.run(["--no-auth-tls-only", "127.0.0.1", "--ca", "missing"]), 2)
            self.assertEqual(probe.run(["--no-auth-tls-only", "fixture.pooler.supabase.com.evil.invalid", "--ca", "missing"]), 2)
            resolve.assert_not_called()

    def test_private_dns_rejected(self):
        with mock.patch.object(socket, "getaddrinfo", return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 5432)),
        ]):
            with self.assertRaisesRegex(probe.Hold, "DNS_ADDRESS_UNSAFE"):
                probe.resolve_one("fixture.pooler.supabase.com")


if __name__ == "__main__":
    unittest.main()
