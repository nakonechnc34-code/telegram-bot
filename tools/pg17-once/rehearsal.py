"""Only in the network-none lab, never copied to either image."""
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess as sp
import sys
import threading
import time

sys.path[:0] = ["/opt/once", "/tmp"]
import once
import receiver
import verify

os.umask(0o077)
cfg = once.CONFIG = Path("/tmp/config")
state = once.STATE = Path("/tmp/state")
loop = "127.0.0.1"


def invoke():
    once.HOST = "127[.]0[.]0[.]1|localhost"
    once.USER = "postgres"
    once.CA = once.sha(Path("source.pem").read_bytes())
    once.destination = lambda ip: (loop, int(Path("port").read_text()))
    sensitive = [Path(name).read_bytes().strip() for name in ("password", "canary", "config/identity")]

    def audit(event, args):
        if event == "subprocess.Popen":
            assert not any(token in repr(args).encode() for token in sensitive)
            if args[0] == "pg_dump" and "--version" not in args[1]:
                with open("calls", "a") as out:
                    print("schema" if "--schema-only" in args[1] else "data", file=out)

    sys.addaudithook(audit)
    if sys.argv[1] == "verify-approved":
        original = once.catalog

        def restored(env):
            result = once.output([*once.PSQL, "-c",
                                  "SELECT label FROM public.control_checks WHERE id=2;"
                                  "SELECT to_regnamespace('auth') IS NULL;"
                                  "SELECT last_value,is_called FROM public.fixture_loose_seq"], env)
            assert result == sensitive[1] + b"\nt\n93|f\n"
            return original(env)

        once.catalog = restored
        once.cli(verify.verify)
    else:
        once.cli(once.main)


def run(mode, status="HOLD"):
    p = sp.run(["python3", "-I", "-B", "rehearsal.py", mode], capture_output=True,
               env=dict(once.ENV, PGSSLMODE="disable", PGHOST="ignored.invalid"), timeout=60)
    expected = status
    if status in ("AGE_OK", "UPLOAD_OK", "RESTORE_OK"):
        body = (state / "archive.age").read_bytes()
        expected += f" {len(body)} {once.sha(body)}"
    assert p.returncode == int(status == "HOLD") and p.stdout == (expected + "\n").encode() and not p.stderr, mode


def cert(name, ext):
    Path("ext").write_text("basicConstraints=CA:FALSE\n" + ext + "\n")
    once.output(["openssl", "req", "-new", "-nodes", "-newkey", "ec",
                 "-pkeyopt", "ec_paramgen_curve:prime256v1", "-subj", "/CN=" + name,
                 "-keyout", name + ".key", "-out", "csr"])
    once.output(["openssl", "x509", "-req", "-in", "csr", "-CA", "source.pem",
                 "-CAkey", "ca.key", "-days", "1", "-extfile", "ext", "-out", name + ".pem"])


def setup():
    cfg.mkdir()
    state.mkdir()
    once.output(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "1",
                 "-subj", "/CN=fixture", "-keyout", "ca.key", "-out", "source.pem"])
    shutil.copyfile("source.pem", "ca.pem")
    for name in ("server", "writer", "reader"):
        cert(name, "extendedKeyUsage=serverAuth\nsubjectAltName=IP:" + loop
             if name == "server" else "extendedKeyUsage=clientAuth")
    for src, dst in (("source.pem", "source.crt"), ("source.pem", "ca.pem"),
                     ("writer.pem", "writer.pem"), ("writer.key", "writer.key")):
        shutil.copyfile(src, cfg / dst)
    once.output(["age-keygen", "-o", "config/identity"])
    (cfg / "recipient").write_bytes(once.output(["age-keygen", "-y", "config/identity"]))
    (state / "armed").write_text(run_id)
    (cfg / "source.json").write_text(json.dumps(dict(run_id=run_id, host=loop,
                                                    user="postgres", expires=expires)))


def export():
    password = secrets.token_hex(24)
    Path("password").write_text(password)
    Path("canary").write_text(secrets.token_hex(32))
    env = dict(once.ENV, PGHOST="/tmp", PGUSER="postgres", PGDATA="/tmp/pg", PGDATABASE="postgres")
    once.output(["initdb", "-U", "postgres", "--auth-local=trust", "--auth-host=scram-sha-256",
                 "--pwfile=password", "--encoding=UTF8", "--locale=C.UTF-8",
                 "--locale-provider=icu", "--icu-locale=en-US"], env)
    Path("pg/pg_hba.conf").write_text("local all all trust\nhostssl all all 127.0.0.1/32 scram-sha-256\n")
    opts = ("-k /tmp -h 127.0.0.1 -c ssl=on -c ssl_cert_file=/tmp/server.pem "
            "-c ssl_key_file=/tmp/server.key")
    once.output(["pg_ctl", "-l", os.devnull, "-o", opts, "-w", "start"], env)
    try:
        once.output([*once.PSQL, "-f", "fixture.sql"], env)
        sp.run(once.PSQL, env=env, input=b"INSERT INTO public.control_checks(label) VALUES ('"
               + Path("canary").read_bytes() + b"'); SELECT setval('fixture_loose_seq',93,false);",
               check=True, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        prefix = "127.0.0.1:5432:postgres:postgres:"
        (cfg / "pgpass").write_text(prefix + secrets.token_hex(32))
        run("probe")
        (cfg / "pgpass").write_text(prefix + password)
        (cfg / "source.crt").write_bytes(Path("server.pem").read_bytes())
        run("probe")
        shutil.copyfile("source.pem", cfg / "source.crt")
        # Trusted CA but the certificate has only the IP SAN, not localhost.
        source = cfg / "source.json"
        valid = source.read_bytes()
        source.write_bytes(valid.replace(loop.encode(), b"localhost"))
        (cfg / "pgpass").write_text("localhost:5432:postgres:postgres:" + password)
        run("probe")
        source.write_bytes(valid)
        (cfg / "pgpass").write_text(prefix + password)
        run("export-approved")
        assert not (state / "schema.ok").exists()
        run("probe", "SCHEMA_OK")
        assert sorted(p.name for p in state.iterdir()) == ["armed", "schema.ok"]
        run("export-approved", "AGE_OK")
        run("export-approved")
        assert Path("calls").read_text() == "schema\ndata\n"
        print("PASS пароль, CA, запрет до probe, schema-only, age, рестарт, чистые логи")
    finally:
        once.output(["pg_ctl", "-m", "immediate", "-w", "stop"], env)


def transfer(meta, scenario):
    pins = {k + "_sha256": once.sha(ssl.PEM_cert_to_DER_cert(Path(k + ".pem").read_text()))
            for k in ("server", "writer", "reader")}
    artifact = dict(size=meta["size"], sha256=meta["sha256"])
    client = dict(**pins, **artifact, ca_sha256=once.sha(Path("source.pem").read_bytes()),
                  run_id=run_id, server_ip=loop, expires=expires)
    plan = dict(client, artifacts={once.ARTIFACT: artifact})
    if scenario == "pin":
        client["server_sha256"] = "0" * 64
    (cfg / "client.json").write_bytes(once.canonical(client))
    spool = Path(scenario)
    spool.mkdir()
    server = receiver.Receiver(Path("."), plan, once.canonical(plan), spool, meta["size"])
    if scenario == "lost":
        server.response = lambda *args: None  # socket closes after durable commit
    with socket.socket() as listener:
        listener.bind((loop, 0))
        listener.listen(1)
        listener.settimeout(8)
        Path("port").write_text(str(listener.getsockname()[1]))

        def serve():
            server.connection(listener.accept()[0])

        thread = threading.Thread(target=serve)
        thread.start()
        run("upload-approved", "UPLOAD_OK" if scenario == "success" else "HOLD")
        thread.join()
        assert (state / "upload.attempted").exists()
        run("upload-approved")
        listener.settimeout(0.1)
        try:
            listener.accept()
            raise AssertionError("unexpected retry")
        except socket.timeout:
            pass
    if scenario == "pin":
        assert not (server.root / (once.ARTIFACT + ".attempted")).exists()
        return
    committed = server.root / (once.ARTIFACT + ".committed")
    assert (committed / "archive.enc").read_bytes() == (state / "archive.age").read_bytes()
    if scenario == "lost":
        assert not (state / "receipt.json").exists()
    else:
        assert (state / "receipt.json").read_bytes() == (committed / "manifest.json").read_bytes()
    return committed


def test():
    setup()
    export()
    manifest = (state / "manifest.json").read_bytes()
    meta = json.loads(manifest)
    assert Path("canary").read_bytes() not in (state / "archive.age").read_bytes()
    # Independent copy for a failed synthetic session, no resetting attempt markers.
    for scenario in ("pin", "lost"):
        shutil.copytree(state, "clean")
        transfer(meta, scenario)
        state.rename("uncertain-" + scenario)
        Path("clean").rename(state)
    committed = transfer(meta, "success")
    print("PASS mTLS #905, обрыв до квитанции, запрет повтора, SHA256 и размер")
    shutil.copyfile(committed / "archive.enc", state / "archive.age")
    (cfg / "manifest.json").write_bytes(manifest)
    run("verify-approved", "RESTORE_OK")
    (cfg / "manifest.json").write_bytes(once.canonical(dict(meta, catalog="0" * 64)))
    run("verify-approved")
    (cfg / "manifest.json").write_bytes(manifest)
    body = bytearray((state / "archive.age").read_bytes())
    body[-1] ^= 1
    (state / "archive.age").write_bytes(body)
    run("verify-approved")
    (cfg / "manifest.json").write_bytes(once.canonical(dict(meta, sha256=once.sha(body))))
    run("verify-approved")
    print("PASS восстановление, данные, каталог/ACL/RLS/sequence, повреждение SHA256 и age")


if len(sys.argv) > 1:
    invoke()
else:
    run_id = secrets.token_hex(16)
    expires = int(time.time()) + 600
    test()
