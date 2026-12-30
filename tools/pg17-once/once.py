"""Single-use Linux sender. No application imports, server or automatic retry."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import resource
import signal
import socket
import ssl
import stat
import subprocess as sp
import sys
import time

CONFIG = Path("/config")
STATE = Path("/state")
ENV = {"PATH": "/usr/lib/postgresql/17/bin:/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent"}
# Exact CA bytes and session pooler from #898/#907.
CA = "700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7"
HOST = r"aws-[0-9]+-[a-z]+-[a-z]+-[0-9]+\.pooler\.supabase\.com"
USER = r"postgres\.[a-z0-9]{20}"
SCHEMAS = ("public", "wokker_push_policy", "wokker_push_runtime", "wokker_stoplists_plan",
           "wokker_vendor_reviews", "wokker_yandex_acl", "wokker_yandex_collector",
           "wokker_yandex_health", "wokker_yandex_ratings")
DUMP = ["pg_dump", "-w", "-Fc", "--strict-names", "--lock-wait-timeout=5s",
        *("--schema=" + name for name in SCHEMAS)]
PSQL = ["psql", "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1"]
LIMIT = 8 * 1024**3  # #905 receiver, never the synthetic #909 public edge
ARTIFACT = "pg17-age"
HEX = r"[a-f0-9]{64}"


def require(ok):
    if not ok:
        raise ValueError()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii")


def pairs(items):
    result = dict(items)
    require(len(items) == len(result))
    return result


def private(path, limit=65536):
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.getuid()
            and not st.st_mode & 0o077 and 0 < st.st_size <= limit)
    return path


def read(path):
    return private(path).read_bytes()


def plan(path, fields):
    obj = json.loads(read(path), object_pairs_hook=pairs)
    require(type(obj) is dict and set(obj) == set(fields.split()))
    require(re.fullmatch(r"[a-f0-9]{32}", obj["run_id"]))
    return obj


def sync_state():
    fd = os.open(STATE, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def record(name, data):
    with (STATE / name).open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    sync_state()


def output(args, env=ENV):
    return sp.check_output(args, stdin=sp.DEVNULL, stderr=sp.DEVNULL, env=env, timeout=120)


def catalog(env):
    data = output([*PSQL, "-v", "scope=" + ",".join(SCHEMAS),
                   "-f", str(Path(__file__).with_name("catalog.sql"))], env)
    require(re.fullmatch(rb"[0-9a-f]{64}\n(-?[0-9]+\|[tf]\n)*", data))
    return sha(data)


def pipeline(first, second, first_env, second_env, source, dest, *, drain=False):
    # Explicit pipe, no shell, no tempfile or captured dump. Check BOTH exits.
    with sp.Popen(first, env=first_env, stdin=source, stdout=sp.PIPE, stderr=sp.DEVNULL) as left:
        try:
            with sp.Popen(second, env=second_env, stdin=left.stdout, stdout=dest,
                          stderr=sp.DEVNULL) as right:
                try:
                    if not drain:
                        left.stdout.close()
                    require(right.wait() == 0)
                    if drain:  # pg_restore --list returns early. Authenticate through age EOF.
                        while left.stdout.read(65536):
                            pass
                    require(left.wait() == 0)
                finally:
                    if right.poll() is None:
                        right.kill()
        finally:
            if left.poll() is None:
                left.kill()


def check_archive(stream, meta):
    require(type(meta["size"]) is int and 0 < meta["size"] <= LIMIT)
    require(os.fstat(stream.fileno()).st_size == meta["size"])
    require(hashlib.file_digest(stream, "sha256").hexdigest() == meta["sha256"])
    stream.seek(0)


def source(export):
    cfg = plan(CONFIG / "source.json", "run_id host user expires")
    require(re.fullmatch(HOST, cfg["host"]) and re.fullmatch(USER, cfg["user"]))
    require(type(cfg["expires"]) is int and 0 < cfg["expires"] - time.time() <= 3600)
    signal.alarm(max(1, int(cfg["expires"] - time.time())))
    require(read(STATE / "armed").strip() == cfg["run_id"].encode())
    require(not (STATE / "export.attempted").exists())
    ca = CONFIG / "source.crt"
    require(sha(read(ca)) == CA)
    env = dict(ENV, PGHOST=cfg["host"], PGPORT="5432", PGDATABASE="postgres",
               PGUSER=cfg["user"], PGPASSFILE=str(private(CONFIG / "pgpass")),
               PGSSLMODE="verify-full", PGSSLROOTCERT=str(ca), PGSSLMINPROTOCOLVERSION="TLSv1.2",
               PGGSSENCMODE="disable", PGSSLCERTMODE="disable", PGCONNECT_TIMEOUT="10",
               PGOPTIONS="-c default_transaction_read_only=on")
    require(output(["pg_dump", "--version"]).startswith(b"pg_dump (PostgreSQL) 17."))
    binding = sha(canonical(cfg)).encode()
    if not export:
        query = ("SELECT current_database()='postgres' AND current_user='postgres' "
                 "AND current_setting('server_version_num')::int/10000=17 "
                 "AND current_setting('transaction_read_only')='on'")
        require(output([*PSQL, "-c", query], env) == b"t\n")
        sp.run([*DUMP, "--schema-only"], env=env, check=True, timeout=300,
               stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        record("schema.ok", binding)
        print("SCHEMA_OK")
        return

    require(read(STATE / "schema.ok") == binding)
    recipient = CONFIG / "recipient"
    require(re.fullmatch(rb"age1[023456789acdefghjklmnpqrstuvwxyz]{58}\n?", read(recipient)))
    encrypt = ["age", "-R", str(recipient)]
    # Reject an invalid recipient checksum before starting the data read.
    sp.run(encrypt, env=ENV, check=True, timeout=10,
           stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    record("export.attempted", binding)
    before = catalog(env)
    partial = STATE / "archive.partial"
    with partial.open("xb") as out:
        pipeline(DUMP, encrypt, env, ENV, sp.DEVNULL, out)
        os.fsync(out.fileno())
    require(catalog(env) == before)
    with private(partial, LIMIT).open("rb") as stream:
        require(stream.read(22) == b"age-encryption.org/v1\n")
        stream.seek(0)
        size = os.fstat(stream.fileno()).st_size
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    os.link(partial, STATE / "archive.age")
    partial.unlink()
    sync_state()
    meta = dict(run_id=cfg["run_id"], size=size, sha256=digest, catalog=before)
    record("manifest.json", canonical(meta))
    print("AGE_OK", size, digest)


def destination(ip):
    addr = ipaddress.IPv4Address(ip)
    require(str(addr) == ip and not (addr.is_multicast or addr.is_reserved
            or addr.is_loopback or addr.is_unspecified or addr.is_link_local))
    return ip, 443


def send(stream, cfg, expected):
    # #909/#911 TLS 1.3, IP SAN, exact CA (PEM), leaf pins (DER), #905 wire format.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ctx.maximum_version = ssl.TLSVersion.TLSv1_3
    ctx.hostname_checks_common_name = False
    ca = read(CONFIG / "ca.pem")
    require(sha(ca) == cfg["ca_sha256"])
    ctx.load_verify_locations(cadata=ca.decode("ascii"))
    cert = CONFIG / "writer.pem"
    require(sha(ssl.PEM_cert_to_DER_cert(read(cert).decode("ascii"))) == cfg["writer_sha256"])
    ctx.load_cert_chain(cert, private(CONFIG / "writer.key"), password=lambda: b"")
    endpoint = destination(cfg["server_ip"])
    deadline = cfg["expires"] - time.time()
    require(0 < deadline <= 3600)
    require(deadline >= 1)
    signal.alarm(int(deadline))
    record("upload.attempted", canonical(expected))
    with socket.create_connection(endpoint, timeout=5) as raw:
        with ctx.wrap_socket(raw, server_hostname=cfg["server_ip"]) as conn:
            require(sha(conn.getpeercert(binary_form=True)) == cfg["server_sha256"])
            request = (f"PUT /transfer/{cfg['run_id']}/archive/{ARTIFACT} HTTP/1.1\r\n"
                       "Host: localhost\r\nConnection: close\r\n"
                       f"Content-Length: {cfg['size']}\r\nContent-Type: application/octet-stream\r\n\r\n")
            conn.sendall(request.encode("ascii"))
            while chunk := stream.read(65536):
                conn.sendall(chunk)
            receipt = canonical(expected)
            response = (f"HTTP/1.1 201 Created\r\nContent-Length: {len(receipt)}\r\n"
                        "Content-Type: application/json\r\nConnection: close\r\n"
                        "Cache-Control: no-store\r\n\r\n").encode("ascii") + receipt
            with conn.makefile("rb") as reader:
                require(reader.read(len(response) + 1) == response)
            require(time.time() < cfg["expires"])
            record("receipt.json", receipt)


def upload():
    cfg = plan(CONFIG / "client.json", "run_id server_ip expires size sha256 ca_sha256 "
               "server_sha256 writer_sha256 reader_sha256")
    pins = {cfg[k + "_sha256"] for k in ("ca", "server", "writer", "reader")}
    require(len(pins) == 4 and all(re.fullmatch(HEX, pin) for pin in pins))
    require(type(cfg["expires"]) is int and type(cfg["size"]) is int)
    require(re.fullmatch(HEX, cfg["sha256"]))
    meta = plan(STATE / "manifest.json", "run_id size sha256 catalog")
    expected = {key: cfg[key] for key in ("run_id", "size", "sha256")}
    require(all(meta[k] == v for k, v in expected.items()))
    with private(STATE / "archive.age", LIMIT).open("rb") as stream:
        check_archive(stream, expected)
        send(stream, cfg, dict(expected, artifact=ARTIFACT))
    print("UPLOAD_OK", cfg["size"], cfg["sha256"])


def timeout(*_):
    raise TimeoutError()


def main(args):
    if not args:
        print("OFF")
        return
    st = STATE.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and stat.S_IMODE(st.st_mode) == 0o700)
    if args == ["probe"]:
        source(False)
    elif args == ["export-approved"]:
        source(True)
    elif args == ["upload-approved"]:
        upload()
    else:
        raise ValueError()


def cli(action):
    os.umask(0o077)
    signal.signal(signal.SIGTERM, timeout)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(3600)
    try:
        require(os.getuid() != 0)
        action(sys.argv[1:])
    except Exception:
        print("HOLD")
        sys.exit(1)


if __name__ == "__main__":
    cli(main)
