"""Synthetic-only encrypted backup transfer protocol rehearsal.

Not imported by WOKKER and deliberately has no public listener or deploy mode.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import time

ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
LIMIT = 4 * 1024 * 1024
HEADER_LIMIT = 8192


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def exclusive(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


class Rejected(Exception):
    def __init__(self, status):
        self.status = status


class Run:
    """One private fixture root, one serial server, no resume after restart."""
    def __init__(self, root, run_id, artifacts, writer, reader, seconds=30):
        if not ID.fullmatch(run_id) or not 1 <= seconds <= 60:
            raise ValueError("invalid run")
        if not artifacts or len(artifacts) > 8:
            raise ValueError("invalid plan")
        if not all(ID.fullmatch(k) and type(n) is int and 0 < n <= LIMIT
                   and DIGEST.fullmatch(h) for k, (n, h) in artifacts.items()):
            raise ValueError("invalid artifact")
        if sum(n for n, _ in artifacts.values()) > LIMIT:
            raise ValueError("aggregate quota")
        if writer == reader or not all(DIGEST.fullmatch(x) for x in (writer, reader)):
            raise ValueError("distinct role certificates required")
        self.root, self.run_id = Path(root), run_id
        self.artifacts = dict(artifacts)
        self.writer, self.reader = writer, reader
        self.deadline = time.monotonic() + seconds
        self.root.mkdir(mode=0o700)  # Existing root is never reopened or removed.
        self.aborted = False
        exclusive(self.root / "plan.json", json.dumps({
            "run": run_id, "artifacts": self.artifacts,
            "writer": writer, "reader": reader,
        }, sort_keys=True).encode())
        sync_dir(self.root)
        sync_dir(self.root.parent)

    def remaining(self):
        left = self.deadline - time.monotonic()
        if left <= 0 or self.aborted:
            raise Rejected(410)
        return left

    def recv(self, conn, n):
        conn.settimeout(min(2, self.remaining()))
        return conn.recv(n)

    def header(self, conn):
        raw = bytearray()
        while not raw.endswith(b"\r\n\r\n"):
            if len(raw) >= HEADER_LIMIT:
                raise Rejected(400)
            piece = self.recv(conn, 1)
            if not piece:
                raise Rejected(400)
            raw += piece
        try:
            lines = raw[:-4].decode("ascii").split("\r\n")
            method, path, version = lines.pop(0).split(" ")
            headers = {}
            for line in lines:
                key, value = line.split(": ", 1)
                key = key.lower()
                if key in headers or key not in {
                    "host", "content-length", "content-type", "connection"
                } or any(ord(c) < 32 or ord(c) > 126 for c in value):
                    raise ValueError()
                headers[key] = value
        except ValueError:
            raise Rejected(400) from None
        if version != "HTTP/1.1" or headers.get("host") != "localhost" or \
                headers.get("connection") != "close":
            raise Rejected(400)
        return method, path, headers

    def response(self, conn, status, body=b"", content_type="application/json"):
        conn.settimeout(min(2, self.remaining()))
        conn.sendall(("%s %d %s\r\nContent-Length: %d\r\n"
                      "Content-Type: %s\r\nConnection: close\r\n"
                      "Cache-Control: no-store\r\n\r\n" %
                      ("HTTP/1.1", status, {
                          200: "OK", 201: "Created", 400: "Bad Request",
                          403: "Forbidden", 404: "Not Found", 409: "Conflict",
                          410: "Gone", 422: "Unprocessable Content",
                      }[status], len(body), content_type)).encode("ascii") + body)

    def abort(self):
        self.aborted = True
        exclusive(self.root / "aborted", b"manual reconciliation required\n")
        sync_dir(self.root)

    def upload(self, conn, artifact, headers):
        size, declared = self.artifacts[artifact]
        if headers.get("content-type") != "application/octet-stream" or \
                headers.get("content-length") != str(size):
            raise Rejected(400)
        attempt = self.root / (artifact + ".attempted")
        try:
            exclusive(attempt, b"one attempt\n")
        except FileExistsError:
            raise Rejected(409) from None
        sync_dir(self.root)
        stage = self.root / (artifact + ".partial")
        final = self.root / (artifact + ".committed")
        try:
            stage.mkdir(mode=0o700)
            h = hashlib.sha256()
            remaining = size
            fd = os.open(stage / "archive.enc",
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                while remaining:
                    chunk = self.recv(conn, min(65536, remaining))
                    if not chunk:
                        raise Rejected(422)
                    stream.write(chunk)
                    h.update(chunk)
                    remaining -= len(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            if h.hexdigest() != declared:
                raise Rejected(422)
            self.remaining()
            receipt = json.dumps({
                "run": self.run_id, "artifact": artifact,
                "size": size, "sha256": declared,
            }, sort_keys=True, separators=(",", ":")).encode()
            exclusive(stage / "manifest.json", receipt)
            sync_dir(stage)
            if final.exists():
                raise Rejected(409)
            os.rename(stage, final)  # Serial exclusive owner; same filesystem.
            sync_dir(self.root)
            self.response(conn, 201, receipt)
        except BaseException:
            # Partial data may remain for operator diagnosis. Never retry,
            # overwrite, or infer success from a failed response.
            self.abort()
            raise

    def download(self, conn, artifact, headers):
        if set(headers) != {"host", "connection"}:
            raise Rejected(400)
        size, declared = self.artifacts[artifact]
        final = self.root / (artifact + ".committed")
        if not final.is_dir():
            raise Rejected(404)
        try:
            def read_fixed(path, bound):
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(fd, "rb") as stream:
                    info = os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_size > bound or \
                            info.st_uid != os.geteuid() or info.st_mode & 0o077:
                        raise ValueError("invalid private fixture file")
                    return stream.read(bound + 1)
            manifest = json.loads(read_fixed(final / "manifest.json", 1024))
            data = read_fixed(final / "archive.enc", size)
            if manifest != {"run": self.run_id, "artifact": artifact,
                            "size": size, "sha256": declared} or \
                    len(data) != size or digest(data) != declared:
                raise ValueError("receipt mismatch")
        except (OSError, ValueError):
            self.abort()
            raise Rejected(409) from None
        self.response(conn, 200, data, "application/octet-stream")

    def serve_connection(self, raw, context):
        with raw:
            raw.settimeout(min(2, self.remaining()))
            try:
                with context.wrap_socket(raw, server_side=True) as conn:
                    fingerprint = digest(conn.getpeercert(binary_form=True))
                    try:
                        method, path, headers = self.header(conn)
                        prefix = "/fixture/" + self.run_id + "/"
                        if not path.startswith(prefix) or path[len(prefix):] not in self.artifacts:
                            raise Rejected(404)
                        artifact = path[len(prefix):]
                        if method == "PUT" and fingerprint == self.writer:
                            self.upload(conn, artifact, headers)
                        elif method == "GET" and fingerprint == self.reader:
                            self.download(conn, artifact, headers)
                        else:
                            raise Rejected(403)
                    except Rejected as exc:
                        # If aborted, no further successful response allowed.
                        if not self.aborted:
                            self.response(conn, exc.status)
            except (OSError, ssl.SSLError, Rejected):
                pass

    def serve(self, listener, context, stop):
        if listener.getsockname()[0] != "127.0.0.1":
            raise ValueError("fixture requires loopback")
        with listener:
            while not stop.is_set() and not self.aborted:
                try:
                    listener.settimeout(min(.1, self.remaining()))
                    raw, peer = listener.accept()
                except socket.timeout:
                    continue
                except Rejected:
                    break
                if peer[0] != "127.0.0.1":
                    raw.close()
                    continue
                self.serve_connection(raw, context)


def server_context(ca, cert, key):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cafile=str(ca))
    ctx.load_cert_chain(str(cert), str(key))
    return ctx


def client_context(ca, cert, key):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_verify_locations(cafile=str(ca))
    if cert is not None:
        ctx.load_cert_chain(str(cert), str(key))
    return ctx
