"""Mounted only in disposable tests. The original qualification sees only loopback TLS."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time

sys.path[:0] = ["/opt/core", "/fixture"]
os.environ["QUAL_FIXTURE_SOCKET"] = "/run/postgresql"
import test_qualification as q
from contract import UnixStore, load

ACCOUNT = "cccccccc-1111-4444-8888-111111111111"
REVISION = "dddddddd-1111-4444-8888-222222222222"


def query(sql, args=()):
    # Only the restricted peer, including inspection of counts and database OID.
    conn = q.psycopg2.connect(host=q.SOCKET, dbname=q.DB, user=q.admission.ROLE, passfile="/dev/null")
    try:
        conn.set_session(readonly=True)
        with conn, conn.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall()
    finally:
        conn.close()


def check(mode, root):
    assert os.getuid() == 10011 and sys.version_info[:3] == (3, 11, 18)
    assert q.psycopg2.__version__.split()[0] == "2.9.13"
    assert {line.split(":")[0].strip() for line in open("/proc/net/dev") if ":" in line} == {"lo"}
    assert not os.access(q.SOCKET, os.W_OK) and not Path("/var/run/docker.sock").exists()
    assert not Path("/var/lib/postgresql/data").exists()
    q.query = query
    case = q.Qualification("test_complete_real_gate_and_tls")
    case.root, case.state = root, root / "stage"
    case.state.mkdir(mode=0o700)
    case.cert, case.key = root / "cert.pem", root / "key.pem"
    sp.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=api-ru.iiko.services", "-addext", "subjectAltName=DNS:api-ru.iiko.services",
            "-keyout", case.key, "-out", case.cert], check=True, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    case.account, case.revision = ACCOUNT, REVISION
    case.card = q.iiko_sales.RestaurantCard("fixture_a", "Fixture Point", "A1")
    case.now = datetime.now(timezone.utc)
    case.expiry = case.now + timedelta(minutes=4)
    case.fp = q.admission.credential_fingerprint(q.VALUES, q.BIND)
    case.company_fp = q.admission.company_key_fingerprint(q.VALUES["apiKey"], q.BIND)
    if mode == "seed":
        print(case.fp)
        return
    if mode == "complete":
        case.test_complete_real_gate_and_tls()
        print("EXACT_977_TLS_SIX_COMPLETE_NO_PUBLICATION")
        return
    store = UnixStore(load(*case.arm()))
    if mode == "replay":
        with store.batch():
            store.locked()
            assert len(case.attempts()) == 6
            with case.assertRaisesRegex(ValueError, "qualification_hold"):
                store.preflight()
        print("NONEMPTY_LEDGER_DENIED")
        return
    store.preflight()
    if mode == "hold":
        with store.batch():
            store.locked()
            time.sleep(120)
        raise AssertionError("lock test timeout")
    assert mode == "contend"
    with case.assertRaisesRegex(ValueError, "qualification_hold"):
        with store.batch():
            raise AssertionError("second collector admitted")
    assert not case.attempts()
    print("SECOND_BATCH_DENIED_ZERO_ATTEMPTS")


if __name__ == "__main__":
    if not sys.flags.isolated or not __debug__ or len(sys.argv) != 2:
        raise SystemExit("OFF")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
        check(sys.argv[1], Path(d))
