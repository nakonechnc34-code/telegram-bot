"""Small synthetic archives only. No plaintext dump, cookies or role passwords on disk."""
from base64 import b64encode, b64decode
import json
import secrets
import subprocess as sp
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

DB = "wokker_iiko_kernel_fixture"
AAD = b"wokker-debian13-pg17-synthetic-v1"
LIMIT = 64 * 1024**2
FINGERPRINT = """
SET timezone='UTC';
SELECT current_setting('server_version_num')::int/10000,
       (SELECT count(*) FROM restaurants),
       (SELECT count(*) FROM sales_records),
       (SELECT sum(total_amount) FROM sales_records),
       (SELECT count(*) FROM wokker_iiko_kernel_lab.snapshot),
       (SELECT count(*) FROM iiko_shared_fixture_attempt),
       has_table_privilege('wokker_iiko_kernel_sales','sales_records','SELECT'),
       NOT has_table_privilege('wokker_iiko_kernel_sales','web_sessions','SELECT'),
       NOT has_table_privilege('wokker_iiko_kernel_writer','users','SELECT'),
       NOT has_table_privilege('portal_fixture','sales_records','UPDATE');
""" + "".join(f"""
SELECT encode(sha256(convert_to(string_agg(to_jsonb(t)::text,E'\\n'
       ORDER BY to_jsonb(t)::text COLLATE "C"),'UTF8')),'hex') FROM {table} t;
""" for table in ("users", "restaurants", "sales_records", "sales_imports", "fixture_pin",
                  "wokker_iiko_kernel_lab.snapshot", "wokker_iiko_kernel_lab.publication",
                  "iiko_shared_fixture_attempt"))


def source(kit, *args):
    return kit.execute("db", "sh", "-ec",
                       'export PGPASSWORD="$(cat /keys/admin)"; exec "$@"', "db", *args)


def query(kit, sql):
    return source(kit, "psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-U", "fixture_admin", "-d", DB, "-c", sql)


def archive(kit):
    if query(kit, "SELECT pg_database_size(current_database())::bigint < 134217728").strip() != b"t":
        raise RuntimeError("only small synthetic databases")
    roles = source(kit, "pg_dumpall", "-U", "fixture_admin", "--roles-only", "--no-role-passwords")
    dump = source(kit, "pg_dump", "-U", "fixture_admin", "-Fc", "-d", DB, "--exclude-table-data=public.web_sessions")
    expected = query(kit, FINGERPRINT)
    if not expected.startswith(b"17|20|") or not expected.splitlines()[0].endswith(b"|t|t|t|t"):
        raise RuntimeError("unexpected source or ACL")
    data = json.dumps([b64encode(v).decode() for v in (roles, dump, expected)]).encode()
    if len(data) > LIMIT:
        raise RuntimeError("archive too large")
    key = kit.home/"recovery.key"
    if not key.exists():
        with key.open("xb") as f:
            f.write(AESGCM.generate_key(bit_length=256))
    nonce = secrets.token_bytes(12)
    path = kit.home/"synthetic.aes"
    tmp = kit.home/"synthetic.tmp"
    tmp.write_bytes(nonce + AESGCM(key.read_bytes()).encrypt(nonce, data, AAD))
    tmp.replace(path)
    print("ENCRYPTED_BYTES", path.stat().st_size, flush=True)


def restore(kit, run):
    key = AESGCM((kit.home/"recovery.key").read_bytes())
    blob = (kit.home/"synthetic.aes").read_bytes()
    if not 28 < len(blob) <= LIMIT + 28:
        raise ValueError("archive size")
    try:
        key.decrypt(blob[:12], blob[12:-1] + bytes([blob[-1] ^ 1]), AAD)
    except InvalidTag:
        print("TAMPER_REJECTED", flush=True)
    else:
        raise RuntimeError("unexpected authentication success")
    roles, dump, expected = [b64decode(item, validate=True) for item in
                             json.loads(key.decrypt(blob[:12], blob[12:], AAD))]
    # A new empty cluster, no source volumes, no TCP and no shared DB identity.
    verifier = run(*kit.docker, "run", "-d", "--network", "none", "--memory", "1g", "--cpus", "0.5",
                   "--pids-limit", "64", "--tmpfs", "/var/lib/postgresql/data:size=512m",
                   "-e", "POSTGRES_INITDB_ARGS=--auth-local=peer --data-checksums",
                   "-e", "POSTGRES_PASSWORD_FILE=/dev/shm/pass",
                   "--entrypoint", "sh", kit.config["images"]["db"], "-ec",
                   "umask 077; head -c 32 /dev/urandom | base64 > /dev/shm/pass; chown postgres /dev/shm/pass; "
                   "exec docker-entrypoint.sh postgres -c listen_addresses=").decode().strip()

    def pg(*args, **kw):
        return run(*kit.docker, "exec", "-i", "-u", "postgres", verifier, *args, **kw)

    try:
        for _ in range(90):
            try:
                pg("sh", "-ec", 'test "$(head -1 "$PGDATA/postmaster.pid")" = 1 && pg_isready -q',
                   stderr=sp.DEVNULL)
                break
            except sp.CalledProcessError:
                time.sleep(1)
        else:
            raise TimeoutError("verifier not ready")
        pg("psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-d", "postgres", input=roles)
        pg("pg_restore", "-C", "-e", "-d", "postgres", input=dump)
        sql = "SELECT count(*) FROM web_sessions;" + FINGERPRINT
        actual = pg("psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-d", DB, "-c", sql)
        if actual != b"0\n" + expected:
            raise RuntimeError("restore data or grants mismatch")
        print("RESTORE_OK no sessions, 8 digests, PG17/ACL", expected.splitlines()[0].decode(), flush=True)
    finally:
        run(*kit.docker, "rm", "-fv", verifier)
