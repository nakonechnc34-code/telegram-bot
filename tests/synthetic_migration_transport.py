"""Synthetic migration transport only. No provider SDK, URL, credentials or runtime imports."""
import hashlib
import http.client
import http.server
import ssl
import threading
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import tarfile
import tempfile
import unittest

CHUNK = 64 * 1024  # scaled mock; real nonfinal S3 parts must be >=5 MiB
MAX_PARTS = 100
ENDPOINT = "https://synthetic-storage.invalid"
PIN = "1" * 64
PREFIX = "synthetic-run/"


class Reconcile(Exception):
    pass


class MockStore:
    """Disk-backed immutable multipart state machine, not AWS authentication proof."""
    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir()
        self.pending = {}
        self.objects = {}
        self.max_chunk = 0

    def _scope(self, endpoint, pin, role, key, required):
        if (endpoint != ENDPOINT or pin != PIN or role != required
                or not re.fullmatch(r"synthetic-run/[a-z0-9-]+\.age", key)):
            raise PermissionError("outside fixture scope")

    def start(self, endpoint, pin, role, key):
        self._scope(endpoint, pin, role, key, "write")
        if key in self.objects or key in self.pending:
            raise FileExistsError("immutable key")
        temp = Path(tempfile.mkdtemp(prefix="version-", dir=self.path))
        self.pending[key] = (temp, [])

    def part(self, endpoint, pin, role, key, number, content):
        self._scope(endpoint, pin, role, key, "write")
        temp, hashes = self.pending[key]
        if (number != len(hashes) + 1 or number > MAX_PARTS
                or not 1 <= len(content) <= CHUNK):
            raise ValueError("invalid bounded part")
        self.max_chunk = max(self.max_chunk, len(content))
        (temp / str(number)).write_bytes(content)
        hashes.append(hashlib.sha256(content).hexdigest())
        return hashes[-1]

    def abort(self, endpoint, pin, role, key):
        self._scope(endpoint, pin, role, key, "write")
        temp, _ = self.pending.pop(key)
        shutil.rmtree(temp)

    def complete(self, endpoint, pin, role, key, hashes, *, lost_ack=False):
        self._scope(endpoint, pin, role, key, "write")
        temp, observed = self.pending[key]
        if hashes != observed or not observed or key in self.objects:
            raise ValueError("invalid final state")
        self.objects[key] = self.pending.pop(key)
        if lost_ack:
            raise Reconcile("completion unknown; do not retry/abort")
        return {"version": temp.name, "parts": len(observed)}

    def download(self, endpoint, pin, role, key, version, sink):
        self._scope(endpoint, pin, role, key, "read")
        temp, hashes = self.objects[key]
        if version != temp.name:
            raise ValueError("wrong immutable version")
        digest = hashlib.sha256()
        total = 0
        for number, expected in enumerate(hashes, 1):
            # File size is bounded by part() before writing.
            payload = (temp / str(number)).read_bytes()
            if hashlib.sha256(payload).hexdigest() != expected:
                raise ValueError("corrupt part")
            sink.write(payload)
            total += len(payload)
            digest.update(payload)
        return total, digest.hexdigest()


def upload(store, stream, key, finish, *, lost_ack=False):
    """Complete only after producer AND encryption acknowledge successful EOF."""
    scope = (ENDPOINT, PIN, "write", key)
    store.start(*scope)
    digest, total, hashes = hashlib.sha256(), 0, []
    try:
        while True:
            payload = stream.read(CHUNK)
            if not payload:
                break
            if len(hashes) == MAX_PARTS:
                raise ValueError("fixture bound exceeded")
            digest.update(payload)
            total += len(payload)
            hashes.append(store.part(*scope, len(hashes) + 1, payload))
        finish()  # a failed upstream may have emitted a truncated ciphertext
    except Exception:
        store.abort(*scope)
        raise
    # After the complete request is issued, an ambiguous outcome is not safe to
    # retry or abort. Real implementation must also handle a timeout on part/abort.
    try:
        receipt = store.complete(*scope, hashes, lost_ack=lost_ack)
    except Exception as exc:
        raise Reconcile("completion requires independent reconciliation") from exc
    return receipt["version"], total, digest.hexdigest()


def run(*args, **kwargs):
    return sp.run(args, check=True, stdout=sp.PIPE, stderr=sp.PIPE, **kwargs).stdout


def encrypt_producer(store, key, recipient, producer):
    # producer and age stderr never emitted; this is a fixture with no live secrets.
    enc = sp.Popen(["age", "-r", recipient], stdin=producer.stdout, stdout=sp.PIPE,
                   stderr=sp.DEVNULL)
    producer.stdout.close()
    def finish():
        if enc.wait(timeout=30) != 0 or producer.wait(timeout=30) != 0:
            raise RuntimeError("producer/encryption failed")
    try:
        return upload(store, enc.stdout, key, finish)
    finally:
        enc.stdout.close()
        for process in (enc, producer):
            if process.poll() is None:
                process.kill()
            process.wait()


class TestTransport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = MockStore(self.root / "store")

    def test_scope_and_immutable_version(self):
        key = PREFIX + "scope.age"
        for endpoint, pin, role, name in [
            ("http://synthetic-storage.invalid", PIN, "write", key),
            (ENDPOINT + "/redirect", PIN, "write", key),
            (ENDPOINT, "2" * 64, "write", key),
            (ENDPOINT, PIN, "read", key),
            (ENDPOINT, PIN, "write", "../escape.age"),
        ]:
            with self.assertRaises(PermissionError):
                self.store.start(endpoint, pin, role, name)
        version, length, digest = upload(self.store, io.BytesIO(b"x" * (CHUNK * 2 + 3)), key, lambda: None)
        self.assertEqual(self.store.max_chunk, CHUNK)
        with self.assertRaises(FileExistsError):
            upload(self.store, io.BytesIO(b"x"), key, lambda: None)
        with self.assertRaises(PermissionError):
            self.store.download(ENDPOINT, PIN, "write", key, version, io.BytesIO())
        with self.assertRaises(ValueError):
            self.store.download(ENDPOINT, PIN, "read", key, "wrong", io.BytesIO())
        self.assertEqual(self.store.download(ENDPOINT, PIN, "read", key, version, io.BytesIO()), (length, digest))
        temp, _ = self.store.objects[key]
        (temp / "2").write_bytes(b"tamper")
        with self.assertRaises(ValueError):
            self.store.download(ENDPOINT, PIN, "read", key, version, io.BytesIO())

    def test_actual_local_tls_and_pin(self):
        # Loopback only. No DNS/provider request or credential is used.
        key, cert = self.root / "tls.key", self.root / "tls.crt"
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
            "-keyout", str(key), "-out", str(cert))
        class Handler(http.server.BaseHTTPRequestHandler):
            calls = 0
            def do_HEAD(self):
                type(self).calls += 1
                self.send_response(200)
                self.end_headers()
            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        context = ssl.create_default_context(cafile=str(cert))
        expected = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        def verify(host, ctx, pin):
            client = http.client.HTTPSConnection(host, server.server_port, context=ctx, timeout=3)
            try:
                client.connect()
                peer = hashlib.sha256(client.sock.getpeercert(binary_form=True)).hexdigest()
                if peer != pin:
                    raise ValueError("certificate pin mismatch")
                client.request("HEAD", "/fixture-only")
                self.assertEqual(client.getresponse().status, 200)
            finally:
                client.close()
        verify("localhost", context, expected)
        with self.assertRaises(ssl.SSLCertVerificationError):
            verify("127.0.0.1", context, expected)
        with self.assertRaises(ssl.SSLCertVerificationError):
            verify("localhost", ssl.create_default_context(), expected)
        with self.assertRaises(ValueError):
            verify("localhost", context, "0" * 64)
        self.assertEqual(Handler.calls, 1)

    def test_abort_and_unknown_completion(self):
        key = PREFIX + "aborted.age"
        def fail():
            raise RuntimeError("upstream failed")
        with self.assertRaises(RuntimeError):
            upload(self.store, io.BytesIO(b"partial"), key, fail)
        self.assertNotIn(key, self.store.objects)
        self.assertNotIn(key, self.store.pending)
        key = PREFIX + "unknown.age"
        with self.assertRaises(Reconcile):
            upload(self.store, io.BytesIO(b"ciphertext"), key, lambda: None, lost_ack=True)
        self.assertIn(key, self.store.objects)
        self.assertNotIn(key, self.store.pending)
        with self.assertRaises(FileExistsError):
            upload(self.store, io.BytesIO(b"ciphertext"), key, lambda: None)
        # Separate reader identifies immutable version; no duplicate is created.
        version = self.store.objects[key][0].name
        self.assertEqual(self.store.download(ENDPOINT, PIN, "read", key, version, io.BytesIO())[0], 10)

    def test_actual_age_pg17_and_archive(self):
        if os.environ.get("WOKKER_MIGRATION_TRANSPORT_SYNTHETIC") != "1":
            self.fail("explicit synthetic-only gate required")
        identity = self.root / "fixture.key"
        run("age-keygen", "-o", str(identity))
        recipient = run("age-keygen", "-y", str(identity)).decode().strip()
        names = []
        def cleanup():
            for name in names:
                sp.run(["docker", "rm", "-f", name], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        self.addCleanup(cleanup)
        for label in ("source", "target"):
            name = run("docker", "run", "-d", "--network", "none", "-e",
                       "POSTGRES_HOST_AUTH_METHOD=trust", "postgres:17").decode().strip()
            names.append(name)
            import time
            for _ in range(60):
                ready = sp.run(["docker", "exec", name, "pg_isready", "-U", "postgres"],
                               stdout=sp.DEVNULL, stderr=sp.DEVNULL)
                if ready.returncode == 0:
                    # Docker entrypoint transient server is socket-only. Require
                    # the final postgres PID 1 to avoid initialization races.
                    command = run("docker", "exec", name, "cat", "/proc/1/comm").strip()
                    if command == b"postgres":
                        break
                time.sleep(1)
            else:
                self.fail("disposable PG17 not ready")
        source, target = names
        sql = "CREATE TABLE synthetic(id int PRIMARY KEY, value text); INSERT INTO synthetic SELECT i,md5(i::text) FROM generate_series(1,10000)i;"
        run("docker", "exec", source, "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1", "-c", sql)
        dump = sp.Popen(["docker", "exec", source, "pg_dump", "-U", "postgres", "-Fc",
                         "--no-owner", "--no-acl", "postgres"], stdout=sp.PIPE, stderr=sp.DEVNULL)
        key = PREFIX + "db.age"
        version, size, digest = encrypt_producer(self.store, key, recipient, dump)
        self.assertGreater(size, CHUNK)
        restored_cipher = self.root / "restored-db.age"
        with restored_cipher.open("wb") as out:
            self.assertEqual(self.store.download(ENDPOINT, PIN, "read", key, version, out), (size, digest))
        dec = sp.Popen(["age", "-d", "-i", str(identity), str(restored_cipher)], stdout=sp.PIPE, stderr=sp.DEVNULL)
        try:
            run("docker", "exec", "-i", target, "pg_restore", "-U", "postgres", "-d", "postgres",
                "--exit-on-error", "--no-owner", "--no-acl", stdin=dec.stdout)
        finally:
            dec.stdout.close()
            self.assertEqual(dec.wait(timeout=30), 0)
        query = "SELECT count(*),md5(string_agg(value,',' ORDER BY id)) FROM synthetic"
        self.assertEqual(run("docker", "exec", source, "psql", "-U", "postgres", "-Atc", query),
                         run("docker", "exec", target, "psql", "-U", "postgres", "-Atc", query))
        # Deliberately tiny explicit fixture archive. The actual /data traversal,
        # fd/mount checks and restore safety are separate #880/#896 contracts.
        fixture_dir = self.root / "fixture-data"
        fixture_dir.mkdir()
        payload = b"synthetic-attachment"
        (fixture_dir / "attachment").write_bytes(payload)
        manifest = {"attachment": {"size": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}}
        (fixture_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        producer = sp.Popen(["tar", "-cf", "-", "-C", str(fixture_dir), "attachment", "manifest.json"],
                              stdout=sp.PIPE, stderr=sp.DEVNULL)
        key = PREFIX + "archive.age"
        version, size, digest = encrypt_producer(self.store, key, recipient, producer)
        archive_cipher = self.root / "restored-data.age"
        with archive_cipher.open("wb") as out:
            self.assertEqual(self.store.download(ENDPOINT, PIN, "read", key, version, out), (size, digest))
        with tarfile.open(fileobj=io.BytesIO(run("age", "-d", "-i", str(identity), str(archive_cipher))), mode="r:") as tar:
            self.assertEqual({x.name for x in tar.getmembers()}, {"attachment", "manifest.json"})
            self.assertTrue(all(x.isfile() for x in tar.getmembers()))
            recovered = tar.extractfile("attachment").read()
            verified = json.load(tar.extractfile("manifest.json"))
            self.assertEqual(verified["attachment"], {"size": len(recovered), "sha256": hashlib.sha256(recovered).hexdigest()})
            self.assertEqual(recovered, payload)


if __name__ == "__main__":
    unittest.main()
