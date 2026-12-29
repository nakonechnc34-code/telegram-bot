"""Actual loopback TLS and CMS encryption; never contact an external service."""
import json
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest

from encrypted_transfer_fixture import Run, digest, server_context, client_context


def cmd(*args, cwd):
    return subprocess.run(["openssl", *args], cwd=cwd, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def fp(cert):
    return digest(ssl.PEM_cert_to_DER_cert(cert.read_text()))


class Transfer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name)
        p = cls.base
        # Separate recipient encryption credential, never loaded by source.
        recipient = p / "recipient"
        recipient.mkdir()
        cmd("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=fixture-recipient", "-keyout", "recipient.key",
            "-out", "recipient.pem", cwd=recipient)
        source = p / "source"
        source.mkdir()
        (source / "recipient.pem").write_bytes((recipient / "recipient.pem").read_bytes())
        cls.plaintext = b"synthetic archive; not WOKKER data\n" * 100
        (source / "synthetic.txt").write_bytes(cls.plaintext)
        cmd("cms", "-encrypt", "-binary", "-aes-256-gcm", "-in", "synthetic.txt",
            "-outform", "DER", "-out", "archive.enc", "recipient.pem", cwd=source)
        cls.ciphertext = (source / "archive.enc").read_bytes()
        assert {f.name for f in source.iterdir()} == {
            "recipient.pem", "synthetic.txt", "archive.enc"}
        assert cls.plaintext not in cls.ciphertext

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=self.base)
        self.root = Path(self.temp.name) / "run"
        self.tls = Path(self.temp.name) / "tls"
        self.tls.mkdir()
        p = self.tls
        cmd("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=fixture-ca", "-keyout", "ca.key", "-out", "ca.pem", cwd=p)
        for name, usage in (("server", "serverAuth"), ("writer", "clientAuth"),
                            ("reader", "clientAuth"), ("other", "clientAuth")):
            cmd("req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj",
                "/CN="+name, "-keyout", name+".key", "-out", name+".csr", cwd=p)
            ext = "basicConstraints=critical,CA:FALSE\nextendedKeyUsage="+usage+"\n"
            if name == "server":
                ext += "subjectAltName=DNS:localhost\n"
            (p / "extensions").write_text(ext)
            cmd("x509", "-req", "-in", name+".csr", "-CA", "ca.pem",
                "-CAkey", "ca.key", "-CAcreateserial", "-days", "1",
                "-extfile", "extensions", "-out", name+".pem", cwd=p)
        self.run = Run(self.root, "test-run",
                       {"archive": (len(self.ciphertext), digest(self.ciphertext))},
                       fp(self.tls / "writer.pem"), fp(self.tls / "reader.pem"))
        self.stop = threading.Event()
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(2)
        self.port = self.sock.getsockname()[1]
        ctx = server_context(self.tls / "ca.pem", self.tls / "server.pem",
                             self.tls / "server.key")
        self.server_errors = []
        def serve():
            try:
                self.run.serve(self.sock, ctx, self.stop)
            except BaseException as exc:
                self.server_errors.append(exc)
        self.thread = threading.Thread(target=serve)
        self.thread.start()

    def tearDown(self):
        self.stop.set()
        self.thread.join(4)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.server_errors, [])
        self.temp.cleanup()

    def request(self, role="writer", method="PUT", path="/fixture/test-run/archive",
                body=None, length=None, hostname="localhost", expected_pin=None,
                extra=b""):
        body = self.ciphertext if body is None and method == "PUT" else (body or b"")
        p = self.tls
        ctx = client_context(p / "ca.pem", p / (role+".pem") if role else None,
                             p / (role+".key") if role else None)
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as raw:
            with ctx.wrap_socket(raw, server_hostname=hostname) as conn:
                # Explicit immutable leaf pin plus CA and hostname validation.
                if digest(conn.getpeercert(binary_form=True)) != (
                    expected_pin or fp(p / "server.pem")
                ):
                    raise ssl.SSLError("leaf pin mismatch")
                header = f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n".encode()
                if method == "PUT":
                    header += (f"Content-Length: {len(body) if length is None else length}\r\n"
                               "Content-Type: application/octet-stream\r\n").encode()
                conn.sendall(header + extra + b"\r\n" + body)
                received = bytearray()
                while True:
                    try:
                        data = conn.recv(65536)
                    except ConnectionResetError:
                        if received:
                            break
                        raise
                    if not data:
                        break
                    received += data
        if not received:
            return 0, b""
        head, data = received.split(b"\r\n\r\n", 1)
        return int(head.split(b" ")[1]), bytes(data)

    def test_roundtrip_write_once_read_only(self):
        self.assertEqual(self.request("reader", "GET")[0], 404)
        status, receipt = self.request()
        self.assertEqual(status, 201)
        manifest = json.loads(receipt)
        self.assertEqual(manifest, {"run":"test-run","artifact":"archive",
                         "size":len(self.ciphertext),"sha256":digest(self.ciphertext)})
        final = self.root / "archive.committed"
        self.assertEqual((final / "manifest.json").read_bytes(), receipt)
        self.assertEqual(self.request()[0], 409)
        self.assertEqual(self.request("writer", "GET")[0], 403)
        self.assertEqual(self.request("reader")[0], 403)
        status, ciphertext = self.request("reader", "GET")
        self.assertEqual((status, ciphertext), (200, self.ciphertext))
        self.assertEqual(digest(ciphertext), manifest["sha256"])
        target = self.base / "recipient"
        (target / "download.enc").write_bytes(ciphertext)
        clear = cmd("cms", "-decrypt", "-binary", "-inform", "DER", "-in",
                    "download.enc", "-recip", "recipient.pem", "-inkey",
                    "recipient.key", cwd=target)
        self.assertEqual(clear, self.plaintext)

    def test_unknown_roles_paths_and_headers(self):
        self.assertEqual(self.request("other")[0], 403)
        for path in ("/fixture/test-run/unknown", "/fixture/test-run/../archive",
                     "/fixture/test-run/%61rchive", "/fixture/old-run/archive",
                     "/fixture/test-run/archive?x=1"):
            self.assertEqual(self.request(path=path)[0], 404)
        self.assertEqual(self.request(extra=b"Transfer-Encoding: chunked\r\n")[0], 400)
        self.assertEqual(self.request(extra=b"Content-Length: 1\r\n")[0], 400)
        self.assertEqual(self.request(length=1)[0], 400)
        self.assertFalse((self.root / "archive.attempted").exists())

    def test_tls_rejects_missing_cert_wrong_hostname_and_pin(self):
        with self.assertRaises((OSError, ssl.SSLError)):
            self.request(role=None)
        with self.assertRaises(ssl.SSLError):
            self.request(hostname="wrong.example")
        with self.assertRaises(ssl.SSLError):
            self.request(expected_pin="0"*64)
        self.assertFalse((self.root / "archive.attempted").exists())

    def test_digest_mismatch_aborts(self):
        status, _ = self.request(body=b"x"*len(self.ciphertext))
        self.assertEqual(status, 0)
        self.thread.join(3)
        self.assertTrue((self.root / "archive.attempted").is_file())
        self.assertTrue((self.root / "aborted").is_file())
        self.assertFalse((self.root / "archive.committed").exists())
        self.assertFalse(self.thread.is_alive())

    def test_truncated_request_aborts(self):
        p = self.tls
        ctx = client_context(p / "ca.pem", p / "writer.pem", p / "writer.key")
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as raw:
            with ctx.wrap_socket(raw, server_hostname="localhost") as conn:
                conn.sendall(("PUT /fixture/test-run/archive HTTP/1.1\r\n"
                              "Host: localhost\r\nConnection: close\r\n"
                              f"Content-Length: {len(self.ciphertext)}\r\n"
                              "Content-Type: application/octet-stream\r\n\r\nx").encode())
        self.thread.join(3)
        self.assertTrue((self.root / "aborted").exists())
        self.assertFalse((self.root / "archive.committed").exists())

    def test_plan_reject_and_no_restart(self):
        p = self.base
        with self.assertRaises(FileExistsError):
            Run(self.root, "test-run", self.run.artifacts, self.run.writer, self.run.reader)
        for plan in ({"../evil": (1, "a"*64)}, {"x": (0, "a"*64)},
                     {"x": (1, "bad")}, {"x": (3*1024*1024, "a"*64),
                                         "y": (3*1024*1024, "b"*64)}):
            with self.assertRaises(ValueError):
                Run(self.root.parent / "other", "test-run", plan,
                    self.run.writer, self.run.reader)

    def test_unknown_completion_is_not_replayed(self):
        original = self.run.response
        def lose_receipt(conn, status, *args, **kwargs):
            if status == 201:
                raise OSError("synthetic transport loss after durable commit")
            return original(conn, status, *args, **kwargs)
        self.run.response = lose_receipt
        self.assertEqual(self.request()[0], 0)
        self.thread.join(3)
        final = self.root / "archive.committed"
        self.assertTrue((self.root / "aborted").exists())
        self.assertTrue((self.root / "archive.attempted").exists())
        self.assertEqual(digest((final / "archive.enc").read_bytes()), digest(self.ciphertext))
        self.assertTrue((final / "manifest.json").is_file())
        self.assertFalse(self.thread.is_alive())

    def test_corrupt_manifest_is_not_downloaded(self):
        self.assertEqual(self.request()[0], 201)
        (self.root / "archive.committed" / "manifest.json").write_bytes(b"corrupt")
        self.assertEqual(self.request("reader", "GET")[0], 0)
        self.thread.join(3)
        self.assertTrue((self.root / "aborted").exists())
        self.assertFalse(self.thread.is_alive())

    def test_expired_run(self):
        self.run.deadline = time.monotonic() - 1
        self.thread.join(3)
        self.assertFalse(self.thread.is_alive())
        self.assertFalse((self.root / "archive.attempted").exists())


if __name__ == "__main__":
    unittest.main()
