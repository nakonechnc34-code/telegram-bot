"""Optional one-shot raw TLS relay. Default OFF. No provider calls from tests.
The network-none collector retains #977 TLS and gate; only auth/tree are allowed.
"""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import ipaddress
import json
import os
from pathlib import Path
import re
import resource
import select
import socket
import stat
import struct
import sys
import time

HOST = "api-ru.iiko.services"
ORIGIN = "https://" + HOST
PATHS = ["/api/v2/access_token", "/api/inventory/v2/organizations/tree",
         "/api/reporting/v1/olap/columns/get"] + ["/api/reporting/v1/olap/get"] * 3
IDENTITY_PATHS = PATHS[:2]
UID = 10011
BRIDGE = "/egress/https.sock"
CAP = 4 * 1024 * 1024


def need(ok):
    if not ok:
        raise ValueError("HOLD")


def hex_digest(value):
    need(type(value) is str and re.fullmatch("[a-f0-9]{64}", value))
    return value


def private(path, pin, owner):
    path = Path(path)
    need(path.is_absolute() and path.resolve() == path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as file:
        meta = os.fstat(file.fileno())
        need(stat.S_ISREG(meta.st_mode) and meta.st_uid == owner and meta.st_nlink == 1
             and stat.S_IMODE(meta.st_mode) in (0o400, 0o600) and 0 < meta.st_size <= 16384)
        raw = file.read(16385)
    need(len(raw) <= 16384 and sha256(raw).hexdigest() == hex_digest(pin))
    def unique(items):
        result = dict(items)
        need(len(result) == len(items))
        return result
    return json.loads(raw, object_pairs_hook=unique)


def iso(value):
    date = datetime.fromisoformat(value)
    need(date.utcoffset() == timedelta(0))
    return date


def safe_ip(value):
    ip = ipaddress.IPv4Address(value)
    need(str(ip) == value and ip.is_global and not ip.is_multicast and not ip.is_reserved
         and not ip.is_loopback and not ip.is_link_local)
    return str(ip)


def host_order(order_path, pin, proof):
    # The independent reviewer pins order AND original #977 arm. The relay
    # never reads the binding, fingerprint or any actual credential.
    order = private(order_path, pin, 0)
    need(set(order) == {"version", "host", "port", "ipv4", "arm_sha256", "expires_at", "max_connections"}
         and order["version"] == 1 and order["host"] == HOST and order["port"] == 443
         and order["max_connections"] == 2)
    now = datetime.now(timezone.utc)
    expiry = iso(order["expires_at"])
    need(now < expiry <= now + timedelta(minutes=10))
    ip = safe_ip(order["ipv4"])
    proof = Path(proof)
    need(proof.parent == Path("/dev/shm") and proof.resolve() == proof
         and proof.stat().st_uid == UID and stat.S_IMODE(proof.stat().st_mode) == 0o700)
    arm = private(proof / "manifest.json", order["arm_sha256"], UID)
    need(arm["mode"] == "single_point_identity_only"
         and now < expiry <= iso(arm["expires_at"]))
    def receipt(key):
        ref = arm[key]
        path = Path(ref["path"])
        need(path.parent == Path("/qualification") and path.name not in ("binding", "fingerprint.json"))
        return private(proof / path.name, ref["sha256"], UID)
    provider, consent = receipt("provider"), receipt("consent")
    need(provider["origin"] == ORIGIN and provider["official_source_verified"] is True
         and provider["exact_paths"] == IDENTITY_PATHS and provider["max_calls"] == 2
         and provider["quota_policy_verified"] is True and provider["remaining_capacity_unknown"] is True)
    need(all(consent[key] is True for key in ("approved", "one_shot", "trusted_tty", "no_screen_recording", "two_call_residual_risk_accepted"))
         and all(consent[key+"_sha"] == arm[key]["sha256"] for key in ("cutover","authority","provider","gate")))
    for result in (provider, consent):
        need(now - timedelta(minutes=5) <= iso(result["checked_at"]) <= now < expiry <= iso(result["expires_at"])
             and result["account"] == arm["account"] and result["revision"] == arm["revision"])
    return ip, expiry


def peer_uid(conn):
    return struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]


def raw_stream(left, right, deadline):
    # Ciphertext only. No TLS termination, buffering to disk, logging or
    # payload parsing. A close/error/deadline is never retried.
    readers = {left: right, right: left}
    sizes = {left: 0, right: 0}
    while readers:
        slack = deadline - time.monotonic()
        need(slack > 0)
        ready, _, _ = select.select(list(readers), [], [], slack)
        need(bool(ready))
        for source in ready:
            dest = readers[source]
            chunk = source.recv(65536)
            if not chunk:
                del readers[source]
                try:
                    dest.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
                continue
            sizes[source] += len(chunk)
            need(sizes[source] <= CAP)
            slack = deadline - time.monotonic()
            need(slack > 0)
            dest.settimeout(slack)
            dest.sendall(chunk)


def run_tls_relay(listener, endpoint, deadline, allowed_uid, max_streams=2):
    # endpoint is a prevalidated pinned peer in the operator path; local
    # synthetic tests exercise this transport using an ephemeral loopback port.
    count = 0
    batch_deadline = deadline
    while count < max_streams:
        remaining = batch_deadline - time.monotonic()
        need(remaining > 0)
        listener.settimeout(remaining)
        client, _ = listener.accept()
        with client:
            need(peer_uid(client) == allowed_uid)
            if count == 0:
                batch_deadline = min(deadline, time.monotonic() + 70)
            count += 1
            single_deadline = min(batch_deadline, time.monotonic() + 16)
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as upstream:
                upstream.settimeout(single_deadline - time.monotonic())
                upstream.connect(endpoint)  # fixed numeric IP:443, never DNS here
                raw_stream(client, upstream, single_deadline)
    return count


def serve(order_path, pin, proof, directory):
    need(os.geteuid() == 0 and not os.environ.get("SSLKEYLOGFILE"))
    need(len(Path("/proc/swaps").read_text().splitlines()) == 1)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    ip, expiry = host_order(order_path, pin, proof)
    # This is the only DNS lookup in the host relay, before any provider TCP.
    records = socket.getaddrinfo(HOST, 443, socket.AF_INET, socket.SOCK_STREAM)
    need(ip in {r[4][0] for r in records})
    directory = Path(directory)
    need(directory.parent == Path("/dev/shm") and directory.resolve() == directory
         and directory.stat().st_uid == 0 and directory.stat().st_gid == UID
         and stat.S_IMODE(directory.stat().st_mode) == 0o750 and not any(directory.iterdir()))
    path = directory / "https.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        os.chown(path, 0, UID)
        os.chmod(path, 0o660)
        listener.listen(1)
        # Keep only the already bound UNIX listener. No root privileges are
        # needed for raw TLS to an unprivileged remote destination.
        os.setgroups([])
        os.setgid(65534)
        os.setuid(65534)
        need(os.geteuid() == 65534)
        print("PRIVATE_TLS_RELAY_READY", flush=True)
        deadline = time.monotonic() + (expiry - datetime.now(timezone.utc)).total_seconds()
        need(run_tls_relay(listener, (ip, 443), deadline, UID, 2) == 2)
        print("PRIVATE_TLS_RELAY_TWO_STREAMS_CLOSED", flush=True)


class UnixTLSStream(socket.socket):
    # http.client sets TCP_NODELAY immediately before native TLS wrapping.
    # An AF_UNIX stream needs no Nagle setting and Linux rejects TCP options.
    # Ignore exactly this one advisory option, not any other socket failure.
    def setsockopt(self, level, optname, value, *args):
        if self.family == socket.AF_UNIX and (level,optname,value)==(socket.IPPROTO_TCP,socket.TCP_NODELAY,1) and not args:
            return None
        return super().setsockopt(level,optname,value,*args)


def via_unix(path):
    def connect(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None, *, all_errors=False):
        need(address == (HOST, 443) and source_address is None
             and type(timeout) in (int, float) and 0 < timeout <= 16)
        conn = UnixTLSStream(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            conn.settimeout(timeout)
            conn.connect(path)
            return conn
        except BaseException:
            conn.close()
            raise
    return connect


def client(mode, manifest, pin):
    need(os.getuid() == UID and sys.flags.isolated and __debug__
         and {name for _, name in socket.if_nameindex()} == {"lo"})
    need(not Path("/var/run/docker.sock").exists() and not Path("/var/lib/postgresql/data").exists()
         and not os.access("/run/postgresql", os.W_OK))
    sys.path.insert(0, "/opt/core")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import identity_only
    arm = identity_only.preflight(manifest, pin)
    if mode == "--preflight":
        print("PRIVATE_QUALIFICATION_LOCAL_GATE_OK_NO_PROVIDER", flush=True)
        return 0
    meta = Path(BRIDGE).lstat()
    need(stat.S_ISSOCK(meta.st_mode) and meta.st_uid == 0 and meta.st_gid == UID
         and stat.S_IMODE(meta.st_mode) == 0o660)
    # Python HTTPSConnection uses socket.create_connection; original HTTPS
    # SNI, Host, peer certificate, CA, request payload and redirects all stay
    # unchanged. Reject every destination other than the exact original host.
    previous = socket.create_connection
    socket.create_connection = via_unix(BRIDGE)
    try:
        return identity_only.prompt_and_run(arm)
    finally:
        socket.create_connection = previous


def main():
    if len(sys.argv) == 1:
        print("PRIVATE_TLS_BRIDGE_OFF")
        return 0
    os.umask(0o077)
    try:
        if len(sys.argv) == 6 and sys.argv[1] == "--relay" and sys.flags.isolated and __debug__:
            serve(*sys.argv[2:])
            return 0
        if len(sys.argv) == 4 and sys.argv[1] in ("--preflight", "--armed"):
            return client(*sys.argv[1:])
    except BaseException:
        pass
    print("PRIVATE_TLS_BRIDGE_HOLD_NO_RETRY", flush=True)
    return 78


if __name__ == "__main__":
    raise SystemExit(main())
