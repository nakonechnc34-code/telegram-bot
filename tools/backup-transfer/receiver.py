#!/usr/bin/env python3
"""Default-OFF, loopback-only encrypted-archive receiver candidate (Linux).

No WOKKER imports, public bind, database access, decryption or deployment code.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import signal
import socket
import ssl
import stat
import time

ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}\Z")
RUN_ID = re.compile(r"[0-9a-f]{32}\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")
MAX_BYTES = 8 * 1024**3
RESERVE = 32 * 1024**2
MAX_SECONDS = 3600
MAX_HEADER = 8192
CHUNK = 65536
KEYS = {"version", "enabled", "run_id", "expires", "port", "uid", "gid",
        "max_bytes", "ca_sha256", "server_sha256", "writer_sha256",
        "reader_sha256", "artifacts"}
STATUS = {200:"OK",201:"Created",400:"Bad Request",403:"Forbidden",
          404:"Not Found",409:"Conflict",410:"Gone",422:"Invalid Archive",
          507:"Insufficient Storage"}


class Stop(Exception):
    pass


class Reject(Exception):
    def __init__(self, status):
        self.status = status


def sha(data):
    return hashlib.sha256(data).hexdigest()


def strict_json(data):
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError("duplicate key")
            result[k] = v
        return result
    return json.loads(data, object_pairs_hook=pairs)


def private_root(path):
    if not path.is_absolute() or path != Path(os.path.normpath(path)):
        raise Stop("invalid configuration path")
    for p in (path, *path.parents):
        st = p.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
            raise Stop("untrusted configuration ancestor")


def protected_file(path, gid, bound, read=True):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_gid != gid or \
                stat.S_IMODE(st.st_mode) != 0o440 or st.st_nlink != 1 or \
                not 0 < st.st_size <= bound:
            raise Stop("untrusted protected file")
        return stream.read(bound + 1) if read else None


def load_plan(directory):
    private_root(directory)
    uid, gid = os.geteuid(), os.getegid()
    if uid == 0 or gid == 0 or set(os.getgroups()) - {gid}:
        raise Stop("dedicated unprivileged identity required")
    st = directory.lstat()
    if st.st_gid != gid or stat.S_IMODE(st.st_mode) != 0o750:
        raise Stop("invalid root directory ownership")
    body = protected_file(directory / "plan.json", gid, 16384)
    plan = strict_json(body)
    if type(plan) is not dict or set(plan) != KEYS or \
            type(plan["version"]) is not int or plan["version"] != 1 or \
            plan["enabled"] is not True:
        raise Stop("invalid or disabled plan")
    for k in ("uid","gid","expires","port","max_bytes"):
        if type(plan[k]) is not int:
            raise Stop("invalid integer")
    if (plan["uid"], plan["gid"]) != (uid, gid) or \
            not 0 <= plan["port"] <= 65535 or \
            0 < plan["port"] < 1024 or \
            not 0 < plan["max_bytes"] <= MAX_BYTES or \
            not 0 < plan["expires"] - time.time() <= MAX_SECONDS:
        raise Stop("invalid plan limits")
    if not isinstance(plan["run_id"], str) or not RUN_ID.fullmatch(plan["run_id"]):
        raise Stop("invalid run ID")
    pins = [plan[k] for k in ("ca_sha256","server_sha256","writer_sha256","reader_sha256")]
    if not all(isinstance(p, str) and SHA.fullmatch(p) for p in pins) or len(set(pins)) != 4:
        raise Stop("distinct exact certificate pins required")
    records = plan["artifacts"]
    if type(records) is not dict or not 1 <= len(records) <= 8:
        raise Stop("invalid artifact plan")
    total = 0
    for name, rec in records.items():
        if not ID.fullmatch(name) or type(rec) is not dict or set(rec) != {"size","sha256"} or \
                type(rec["size"]) is not int or not 0 < rec["size"] <= plan["max_bytes"] or \
                not isinstance(rec["sha256"], str) or not SHA.fullmatch(rec["sha256"]):
            raise Stop("invalid artifact")
        total += rec["size"]
    if total > plan["max_bytes"]:
        raise Stop("aggregate limit")
    ca = protected_file(directory / "ca.pem", gid, 65536)
    leaf = protected_file(directory / "server.pem", gid, 65536)
    protected_file(directory / "server.key", gid, 65536, read=False)
    if sha(ca) != plan["ca_sha256"] or sha(ssl.PEM_cert_to_DER_cert(leaf.decode("ascii"))) != plan["server_sha256"]:
        raise Stop("server identity mismatch")
    spool = directory / "spool"
    st = spool.lstat()
    if not stat.S_ISDIR(st.st_mode) or (st.st_uid, st.st_gid) != (uid, gid) or \
            stat.S_IMODE(st.st_mode) != 0o700 or any(spool.iterdir()):
        raise Stop("fresh private spool required")
    return plan, body, spool, total


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def exclusive(path, body):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(body)
        stream.flush()
        os.fsync(stream.fileno())


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("ascii")


def capacity(path, need):
    st = os.statvfs(path)
    if st.f_bavail * st.f_frsize < need + RESERVE:
        raise Reject(507)


class Receiver:
    def __init__(self, directory, plan, plan_body, spool, total):
        self.plan = plan
        self.deadline = time.monotonic() + (plan["expires"] - time.time())
        self.halt = False
        self.aborted = False
        capacity(spool, total)
        self.root = spool / plan["run_id"]
        self.root.mkdir(mode=0o700)
        exclusive(self.root / "plan-sha256", sha(plan_body).encode("ascii") + b"\n")
        sync_directory(self.root)
        sync_directory(spool)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ctx.maximum_version = ssl.TLSVersion.TLSv1_3
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.num_tickets = 0
        ctx.options |= ssl.OP_NO_RENEGOTIATION
        ctx.load_verify_locations(cafile=str(directory / "ca.pem"))
        ctx.load_cert_chain(str(directory / "server.pem"), str(directory / "server.key"))
        self.context = ctx

    def remaining(self):
        value = min(self.deadline - time.monotonic(), self.plan["expires"] - time.time())
        if self.halt or self.aborted or value <= 0:
            raise Reject(410)
        return value

    def receive(self, conn, n):
        conn.settimeout(min(15, self.remaining()))
        return conn.recv(n)

    def send(self, conn, data):
        conn.settimeout(min(15, self.remaining()))
        conn.sendall(data)

    def header(self, conn):
        raw = bytearray()
        while not raw.endswith(b"\r\n\r\n"):
            if len(raw) >= MAX_HEADER:
                raise Reject(400)
            b = self.receive(conn, 1)
            if not b:
                raise Reject(400)
            raw += b
        try:
            request, *lines = raw[:-4].decode("ascii").split("\r\n")
            method, path, version = request.split(" ")
            headers = {}
            for line in lines:
                k, v = line.split(": ",1)
                k = k.lower()
                if k in headers or k not in {"host","connection","content-length","content-type"} or \
                        any(ord(c) < 32 or ord(c) > 126 for c in v):
                    raise ValueError()
                headers[k] = v
        except ValueError:
            raise Reject(400) from None
        if version != "HTTP/1.1" or headers.get("host") != "localhost" or \
                headers.get("connection") != "close":
            raise Reject(400)
        return method, path, headers

    def response_header(self, conn, status, size, content_type):
        self.send(conn, (f"HTTP/1.1 {status} {STATUS[status]}\r\n"
                         f"Content-Length: {size}\r\nContent-Type: {content_type}\r\n"
                         "Connection: close\r\nCache-Control: no-store\r\n\r\n").encode("ascii"))

    def response(self, conn, status, body=b""):
        self.response_header(conn, status, len(body), "application/json")
        if body:
            self.send(conn, body)

    def abort(self):
        self.aborted = True
        try:
            exclusive(self.root / "aborted", b"manual reconciliation only\n")
            sync_directory(self.root)
        except OSError:
            # The durable attempt marker and nonempty spool still forbid reopen.
            pass

    def manifest(self, artifact):
        return canonical({"run_id": self.plan["run_id"], "artifact": artifact,
                          **self.plan["artifacts"][artifact]})

    def upload(self, conn, artifact, headers):
        size = self.plan["artifacts"][artifact]["size"]
        expected = self.plan["artifacts"][artifact]["sha256"]
        if headers.get("content-length") != str(size) or \
                headers.get("content-type") != "application/octet-stream":
            raise Reject(400)
        capacity(self.root, size)
        attempt = self.root / (artifact + ".attempted")
        try:
            exclusive(attempt, b"one attempt\n")
        except FileExistsError:
            raise Reject(409) from None
        except OSError:
            self.abort()
            raise
        stage = self.root / (artifact + ".partial")
        final = self.root / (artifact + ".committed")
        try:
            sync_directory(self.root)
            stage.mkdir(mode=0o700)
            h = hashlib.sha256()
            remaining = size
            fd = os.open(stage / "archive.enc",
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                while remaining:
                    data = self.receive(conn, min(CHUNK, remaining))
                    if not data:
                        raise Reject(422)
                    stream.write(data)
                    h.update(data)
                    remaining -= len(data)
                stream.flush()
                os.fsync(stream.fileno())
            if h.hexdigest() != expected:
                raise Reject(422)
            self.remaining()
            receipt = self.manifest(artifact)
            exclusive(stage / "manifest.json", receipt)
            sync_directory(stage)
            if final.exists():
                raise Reject(409)
            os.rename(stage, final)  # Only this serial process owns fresh spool.
            sync_directory(self.root)
            self.response(conn, 201, receipt)
        except BaseException:
            self.abort()
            raise

    def open_private(self, path, size):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != self.plan["uid"] or \
                    info.st_gid != self.plan["gid"] or stat.S_IMODE(info.st_mode) != 0o600 or \
                    info.st_nlink != 1 or info.st_size != size:
                raise Stop("private artifact invalid")
            return os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise

    def download(self, conn, artifact, headers, receipt_only):
        if set(headers) != {"host","connection"}:
            raise Reject(400)
        final = self.root / (artifact + ".committed")
        if not final.exists():
            raise Reject(404)
        manifest = self.manifest(artifact)
        size = self.plan["artifacts"][artifact]["size"]
        expected = self.plan["artifacts"][artifact]["sha256"]
        try:
            st = final.lstat()
            if not stat.S_ISDIR(st.st_mode) or (st.st_uid, st.st_gid) != (
                    self.plan["uid"], self.plan["gid"]) or stat.S_IMODE(st.st_mode) != 0o700:
                raise Stop("private artifact directory invalid")
            with self.open_private(final / "manifest.json", len(manifest)) as f:
                if f.read() != manifest:
                    raise Stop("receipt mismatch")
            with self.open_private(final / "archive.enc", size) as stream:
                h = hashlib.sha256()
                remaining = size
                while remaining:
                    self.remaining()
                    chunk = stream.read(min(CHUNK, remaining))
                    if not chunk:
                        raise Stop("short archive")
                    h.update(chunk)
                    remaining -= len(chunk)
                if h.hexdigest() != expected or stream.read(1):
                    raise Stop("archive mismatch")
                if receipt_only:
                    self.response(conn, 200, manifest)
                    return
                stream.seek(0)
                self.response_header(conn, 200, size, "application/octet-stream")
                remaining = size
                while remaining:
                    self.remaining()
                    chunk = stream.read(min(CHUNK, remaining))
                    if not chunk:
                        raise Stop("short archive")
                    self.send(conn, chunk)
                    remaining -= len(chunk)
        except (OSError, Stop, Reject):
            self.abort()
            raise

    def connection(self, raw):
        with raw:
            raw.settimeout(min(5, self.remaining()))
            try:
                with self.context.wrap_socket(raw, server_side=True) as conn:
                    fingerprint = sha(conn.getpeercert(binary_form=True))
                    try:
                        method, path, headers = self.header(conn)
                        prefix = "/transfer/" + self.plan["run_id"] + "/"
                        if not path.startswith(prefix):
                            raise Reject(404)
                        parts = path[len(prefix):].split("/")
                        if len(parts) != 2 or parts[1] not in self.plan["artifacts"]:
                            raise Reject(404)
                        kind, artifact = parts
                        if method == "PUT" and kind == "archive" and fingerprint == self.plan["writer_sha256"]:
                            self.upload(conn, artifact, headers)
                        elif method == "GET" and kind in ("archive","receipt") and fingerprint == self.plan["reader_sha256"]:
                            self.download(conn, artifact, headers, kind == "receipt")
                        else:
                            raise Reject(403)
                    except Reject as exc:
                        if not self.aborted:
                            self.response(conn, exc.status)
            except (OSError, Stop, Reject):
                pass

    def serve(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", self.plan["port"]))
            listener.listen(2)
            print(json.dumps({"state":"ready","port":listener.getsockname()[1]}), flush=True)
            while not self.halt and not self.aborted:
                try:
                    listener.settimeout(min(.25, self.remaining()))
                    raw, peer = listener.accept()
                except socket.timeout:
                    continue
                except Reject:
                    break
                if peer[0] != "127.0.0.1":
                    raw.close()
                    continue
                try:
                    self.connection(raw)
                except Reject:
                    raw.close()
        return 2 if self.aborted else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--enable-temporary-transfer", action="store_true")
    parser.add_argument("--config-dir", type=Path)
    args = parser.parse_args()
    if not args.enable_temporary_transfer:
        print("OFF")
        return 0
    if args.config_dir is None:
        print("HOLD")
        return 2
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0,0))
    try:
        plan, raw, spool, total = load_plan(args.config_dir)
        receiver = Receiver(args.config_dir, plan, raw, spool, total)
        def stop(*_):
            receiver.halt = True
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        return receiver.serve()
    except (OSError, ValueError, TypeError, KeyError, Stop, Reject):
        print("HOLD", flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
