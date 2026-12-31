"""Ephemeral OFF publisher and read-only loopback mTLS origin. No real credentials."""
from contextlib import contextmanager
import fcntl
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import shutil
import signal
import socket
import ssl
import struct
import time

from delivery import canonical, need, sha
from rehearse import issuer, publish

HERE = Path(__file__).resolve().parent


def credentials(keys, reader):
    def generate(name, usage):
        key, csr = keys / (name + ".key"), keys / (name + ".csr")
        issuer.openssl("req", "-new", "-nodes", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                       "-subj", "/CN=" + name, "-keyout", key, "-out", csr)
        ext = keys / "extensions"
        ext.write_text("basicConstraints=critical,CA:FALSE\nextendedKeyUsage=" + usage + "\n")
        issuer.openssl("x509", "-req", "-in", csr, "-CA", keys / "ca.crt", "-CAkey", keys / "ca.key",
                       "-CAcreateserial", "-days", "1", "-extfile", ext, "-out", keys / (name + ".crt"))

    issuer.openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                   "-nodes", "-days", "1", "-subj", "/CN=off-only",
                   "-addext", "basicConstraints=critical,CA:TRUE", "-keyout", keys / "ca.key",
                   "-out", keys / "ca.crt")
    generate("origin", "serverAuth\nsubjectAltName=IP:127.0.0.1")
    generate("reader", "clientAuth")
    reader.mkdir()
    reader.chmod(0o711)
    for name in ("ca.crt", "reader.crt", "reader.key"):
        path = reader / name
        shutil.copyfile(keys / name, path)
        os.chown(path, 0, 65533)
        path.chmod(0o440)
    issuer.atomic(reader / "client.py", (HERE / "client.py").read_bytes())


def packet(inbox, *records):
    return canonical({name: [(inbox / (name + ".json")).read_text(),
                             (inbox / (name + ".sig")).read_bytes().hex()] for name in records})


class Publisher:
    def __init__(self, fixture, policy, head):
        self.f, self.policy, self.head = fixture, policy, head
        # The #974 producer notifier can read its own spool. The mTLS client cannot.
        os.chown(fixture.inbox, 0, issuer.UID)
        fixture.inbox.chmod(0o750)
        self.root = fixture.root / "origin"
        self.root.mkdir()
        os.chown(self.root, 0, 65532)
        self.root.chmod(0o750)
        self.digest = policy.candidate.artifact_sha256
        self.revoked = set()
        self.generation = 0

    @contextmanager
    def sealed(self):
        fd = os.memfd_create("orders-off", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        with os.fdopen(fd, "w+b") as blob:
            with (self.f.inbox / "artifact.bin").open("rb") as src:
                shutil.copyfileobj(src, blob, 1024**2)
            blob.flush()
            fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW
                        | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
            blob.seek(0)
            need(hashlib.file_digest(blob, "sha256").hexdigest() == self.digest, "SEAL")
            yield blob

    def offer(self, sequence, *, head=None):
        publish(self.f, self.policy, sequence)
        digest = sha((self.f.inbox / "build.json").read_bytes())
        self.f.sign("provenance", canonical({"schema": "orders-off/v1", "head": head or self.head,
                                            "build": digest}), "builder")
        issuer.atomic(self.root / "offer", packet(self.f.inbox, "build", "approval", "provenance"))
        self.revoke()

    def revoke(self, *sequences):
        issuer.atomic(self.root / "revocations", self.snapshot(*sequences))

    def snapshot(self, *sequences):
        self.generation += 1
        self.revoked.update(f"orders-off-{i}" for i in sequences)
        now = int(time.time())
        self.f.rev(self.generation, self.revoked, issued=now - 1, expires=now + 115)
        return packet(self.f.inbox, "revocations")

    def fault(self, mode):
        issuer.atomic(self.root / "fault", mode.encode())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        origin = self.server.origin
        paths = {"/orders/offer": "offer", "/orders/revocations": "revocations",
                 "/orders/sha256/" + origin.digest: origin.digest}
        if self.path not in paths:
            self.send_error(404)
            return
        name = paths[self.path]
        mode = (origin.root / "fault").read_text()
        if name == origin.digest:
            self.server.blob.seek(0)
            self.send_file(self.server.blob, mode)
        else:
            with (origin.root / name).open("rb") as src:
                self.send_file(src, "offline" if name == "revocations" and mode == "offline" else "")

    def send_file(self, src, mode):
        self.send_response(200)
        self.send_header("Content-Length", str(os.fstat(src.fileno()).st_size))
        self.end_headers()
        if mode in ("disconnect", "corrupt"):
            self.wfile.write(bytes([src.read(1)[0] ^ (mode == "corrupt")]))
            if mode == "disconnect":
                return
        if mode != "offline":
            shutil.copyfileobj(src, self.wfile, 1024**2)


@contextmanager
def serve(origin, blob):
    need({n for _, n in socket.if_nameindex()} == {"lo"}, "OFFLINE_ONLY")
    # unshare --net starts with lo down. No external interface or route.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        flags = fcntl.ioctl(sock, 0x8913, struct.pack("16sH22x", b"lo", 0))
        if not flags[16] & 1:
            fcntl.ioctl(sock, 0x8914, struct.pack("16sH22x", b"lo", 1))
    keys, reader = origin.f.keys, origin.f.root / "reader"
    credentials(keys, reader)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(keys / "ca.crt")
    ctx.load_cert_chain(keys / "origin.crt", keys / "origin.key")
    origin.fault("")
    with HTTPServer(("127.0.0.1", 0), Handler, bind_and_activate=False) as server:
        server.server_name = "localhost"
        # Avoid reverse DNS in the disconnected namespace.
        socket.socket.bind(server.socket, server.server_address)
        server.server_activate()
        server.origin = origin
        server.blob = blob
        endpoint = reader / "endpoint.json"
        issuer.atomic(endpoint, canonical({"port": server.socket.getsockname()[1]}), 0o440)
        os.chown(endpoint, 0, 65533)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        pid = os.fork()
        if pid == 0:
            try:
                # Do not keep portal session pipes open in the origin.
                for fd in os.listdir("/proc/self/fd"):
                    if int(fd) > 2 and int(fd) not in (server.fileno(), blob.fileno()):
                        os.closerange(int(fd), int(fd) + 1)
                os.setgroups([])
                os.setgid(65532)
                os.setuid(65532)
                server.serve_forever()
            finally:
                os._exit(1)
        blob.close()  # only the origin process retains the sealed descriptor
        try:
            anonymous = http.client.HTTPSConnection("127.0.0.1", server.socket.getsockname()[1],
                    context=ssl.create_default_context(cafile=keys / "ca.crt"), timeout=5)
            try:
                anonymous.request("GET", "/orders/offer")
                anonymous.getresponse()
                raise AssertionError("anonymous reader")
            except (ssl.SSLError, ConnectionResetError):
                print("MTLS_ANONYMOUS_DENIED", flush=True)
            finally:
                anonymous.close()
            yield reader
        finally:
            os.kill(pid, signal.SIGTERM)
            os.waitpid(pid, 0)
