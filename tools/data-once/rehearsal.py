"""No external endpoints, credentials, database or production mount."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import stat
import subprocess as sp
import sys
import threading
import time

PHOTO = "uploads/фото/пример.jpg"
PDF = "uploads/report.pdf"
INVOICE = "uploads/invoices/Накладная №1.xlsx"
SELECTED = [PHOTO, PDF, INVOICE, "uploads/zero.png", "data/uploads/sales/fixture.csv"]


def seed(work):
    os.umask(0o022)
    root = Path(work) / "source"
    for name in SELECTED:
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"" if name.endswith(".png") else secrets.token_bytes(280000))
    (root / "uploads/omitted.pdf").write_bytes(b"UNSELECTED_ONLY")
    (root / "marker.attempt").touch()
    (root / "uploads/link.jpg").symlink_to(root / PHOTO)
    (root / "uploads/sub").symlink_to("invoices", target_is_directory=True)
    (root / "uploads/bad.pdf").touch()
    os.link(root / "uploads/bad.pdf", root / "uploads/alias.pdf")
    os.mkfifo(root / "uploads/pipe.jpg")


if sys.argv[1:2] == ["--seed"]:
    seed(sys.argv[2])
    sys.exit()

sys.path[:0] = ["/opt/files", "/tmp"]
import files
import receiver
from files import CONFIG, SOURCE, STATE, TARGET, canonical, once, sha

os.umask(0o077)
RUN = secrets.token_hex(16)
EXPIRES = int(time.time()) + 600
ARCHIVE = STATE / "archive.age"
REFERENCE = CONFIG / "manifest.json"
FINAL = TARGET / ("restored-" + RUN)
CMD = ["python3", "-I", "-B", "/opt/files/files.py"]


def call(args, expected="HOLD", cmd=CMD):
    result = sp.run(cmd + args, env=files.ENV, capture_output=True, timeout=30)
    assert result.returncode == int(expected == "HOLD")
    # Exact output allowlist: no names, keys, payloads, errors or diagnostic paths.
    assert result.stdout == (expected + "\n").encode() and not result.stderr


@contextmanager
def rejected():
    try:
        yield
    except (ValueError, OSError):
        return
    raise AssertionError("unsafe input accepted")


def package():
    call([], "OFF")
    call(["pack-approved"])
    with files.source() as root:
        for name in ("uploads/link.jpg", "uploads/sub/Накладная №1.xlsx",
                     "uploads/bad.pdf", "uploads/pipe.jpg", "uploads/missing.pdf"):
            with rejected():
                files.inventory(root, [name])
    for name in ("../x.pdf", "uploads/../x.pdf", "/uploads/a.jpg", "uploads/.secret.pdf",
                 "uploads/x\\y.jpg", "uploads/a\nb.jpg", "uploads/x.pem", "marker.attempt"):
        with rejected():
            files.paths([name])
    for names in ([PHOTO, PHOTO], [PHOTO, PHOTO.upper().replace("UPLOADS", "uploads")]):
        with rejected():
            files.paths(names)
    print("PASS границы /data, ссылки, FIFO, пути и дубликаты")

    once.output(["age-keygen", "-o", str(CONFIG / "identity")])
    (CONFIG / "recipient").write_bytes(once.output(["age-keygen", "-y", str(CONFIG / "identity")]))
    (CONFIG / "selection.json").write_bytes(canonical(dict(run_id=RUN, expires=EXPIRES, paths=SELECTED)))
    (STATE / "armed").write_text(RUN)
    result = sp.run(CMD + ["pack-approved"], env=files.ENV, capture_output=True, timeout=30)
    assert result.returncode == 0 and not result.stderr
    body = ARCHIVE.read_bytes()
    assert result.stdout == f"FILES_OK {len(SELECTED)} {len(body)} {sha(body)}\n".encode()
    assert body.startswith(b"age-encryption.org/v1\n") and b"uploads" not in body
    assert (SOURCE / PHOTO).read_bytes()[:64] not in body
    meta = json.loads((STATE / "manifest.json").read_bytes())
    records = [dict(path=n, size=(SOURCE / n).stat().st_size, sha256=sha((SOURCE / n).read_bytes()))
               for n in sorted(SELECTED)]
    assert meta == dict(run_id=RUN, size=len(body), sha256=sha(body),
                        catalog=sha(canonical(dict(run_id=RUN, files=records))))
    call(["pack-approved"])
    assert ARCHIVE.read_bytes() == body and not (STATE / "archive.partial").exists()
    print("PASS один age, независимый SHA256 путей/размеров/данных, повтор, чистые логи")
    return meta


def transfer(meta):
    # Exercise only the files-age integration against the unchanged #909 receiver.
    once.output(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "1",
                 "-subj", "/CN=fixture", "-keyout", "ca.key", "-out", "ca.pem"])
    pins = dict(ca_sha256=sha(Path("ca.pem").read_bytes()))
    for role in ("server", "writer", "reader"):
        usage = "serverAuth\nsubjectAltName=IP:127.0.0.1" if role == "server" else "clientAuth"
        Path("ext").write_text("basicConstraints=CA:FALSE\nextendedKeyUsage=" + usage + "\n")
        once.output(["openssl", "req", "-new", "-nodes", "-newkey", "ec",
                     "-pkeyopt", "ec_paramgen_curve:prime256v1", "-subj", "/CN=" + role,
                     "-keyout", role + ".key", "-out", "csr"])
        once.output(["openssl", "x509", "-req", "-in", "csr", "-CA", "ca.pem", "-CAkey", "ca.key",
                     "-days", "1", "-extfile", "ext", "-out", role + ".pem"])
        pins[role + "_sha256"] = sha(ssl.PEM_cert_to_DER_cert(Path(role + ".pem").read_text()))
    for name in ("ca.pem", "writer.key", "writer.pem"):
        (CONFIG / name).write_bytes(Path(name).read_bytes())
    obj = dict(size=meta["size"], sha256=meta["sha256"])
    client = dict(**pins, **obj, run_id=RUN, expires=EXPIRES, server_ip="127.0.0.1")
    (CONFIG / "client.json").write_bytes(canonical(client))
    plan = dict(client, artifacts={"files-age": obj})
    spool = Path("spool")
    spool.mkdir()
    peer = receiver.Receiver(Path("."), plan, canonical(plan), spool, obj["size"])
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(10)
        th = threading.Thread(target=lambda: peer.connection(listener.accept()[0]))
        th.start()
        program = ("import sys; sys.path.insert(0,'/opt/files'); import files; "
                   f"files.once.destination=lambda ip:(ip,{listener.getsockname()[1]}); "
                   "files.once.cli(files.main)")
        call(["upload-approved"], f"UPLOAD_OK {meta['size']} {meta['sha256']}",
             ["python3", "-I", "-B", "-c", program])
        th.join()
    committed = peer.root / "files-age.committed"
    assert (committed / "manifest.json").read_bytes() == (STATE / "receipt.json").read_bytes()
    received = (committed / "archive.enc").read_bytes()
    assert received == ARCHIVE.read_bytes()
    print("PASS mTLS files-age, размер, SHA256 и квитанция №905")
    return received


def failures(meta, body):
    def invalid(payload, reference):
        ARCHIVE.write_bytes(payload)
        REFERENCE.write_bytes(canonical(reference))
        call(["restore-approved"])
        assert not list(TARGET.iterdir())

    damaged = body[:-1] + bytes([body[-1] ^ 1])
    invalid(damaged, meta)
    invalid(damaged, dict(meta, sha256=sha(damaged)))
    invalid(body, dict(meta, catalog="0" * 64))
    # Even with matching external digests, reject unsafe paths and inconsistent frames.
    good = dict(path=PDF, size=1, sha256=sha(b"x"))
    for entries, content in (([dict(good, path="uploads/../../bad.pdf")], b"x"),
                             ([good, good], b"xx"), ([dict(good, size=2)], b"x"),
                             ([good], b"y"), ([good], b"x!")):
        raw = canonical(dict(run_id=RUN, files=entries))
        frame = files.MAGIC + len(raw).to_bytes(4, "big") + raw + content
        payload = sp.check_output(["age", "-R", str(CONFIG / "recipient")], input=frame, stderr=sp.DEVNULL)
        invalid(payload, dict(meta, size=len(payload), sha256=sha(payload), catalog=sha(raw)))
    assert not Path("/bad.pdf").exists()
    print("PASS отказ при повреждении age, подмене пути, размера, хеша, лишних байтах")


def restore(meta, body):
    ARCHIVE.write_bytes(body)
    REFERENCE.write_bytes(canonical(meta))
    marker = TARGET / "existing"
    marker.write_bytes(secrets.token_bytes(32))
    original = marker.read_bytes()
    FINAL.symlink_to(marker)
    call(["restore-approved"])
    assert FINAL.is_symlink() and marker.read_bytes() == original
    FINAL.unlink()
    # Simulate another publisher winning immediately before renameat2.
    empty = TARGET / "empty"
    empty.mkdir()
    FINAL.mkdir()
    with rejected():
        files.publish(empty, FINAL)
    assert empty.is_dir() and FINAL.is_dir()
    FINAL.rmdir()
    call(["restore-approved"], f"RESTORED_OK {len(SELECTED)} {len(body)} {sha(body)}")
    assert sorted(str(p.relative_to(FINAL)) for p in FINAL.rglob("*") if p.is_file()) == sorted(SELECTED)
    for name in SELECTED:
        restored = FINAL / name
        assert restored.read_bytes() == (SOURCE / name).read_bytes()
        assert stat.S_IMODE(restored.stat().st_mode) == 0o600
    (FINAL / PDF).write_bytes(original)
    call(["restore-approved"])
    assert (FINAL / PDF).read_bytes() == marker.read_bytes() == original
    print("PASS побайтовое восстановление, Unicode, пустой файл, атомарность, запрет перезаписи")


meta = package()
body = transfer(meta)
failures(meta, body)
restore(meta, body)
