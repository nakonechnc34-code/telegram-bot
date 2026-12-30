"""Offline Linux /data archive. Only upload-approved uses the network."""
from contextlib import contextmanager
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import time
import unicodedata

sys.path.insert(0, "/opt/files")
import once  # exact #931 module, used only for guards, state and mTLS
from once import CONFIG, STATE, canonical, private, read, require, sha

once.ARTIFACT = "files-age"

SOURCE = Path("/data")
TARGET = Path("/target")
MAGIC = b"WOKKER-FILES-1\n"
MAX_MANIFEST = 16 << 20
MAX_BODY = once.LIMIT - (64 << 20)  # space for framing, manifest and age chunks
CHUNK = 1 << 20
DIR = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
DOCUMENTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv"}
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent"}


def directory(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o700)


def paths(items):
    require(type(items) is list and 0 < len(items) <= 50000)
    seen = set()
    for path in items:
        require(type(path) is str and path == unicodedata.normalize("NFC", path))
        require(len(path.encode()) <= 1024 and not any(
            x in "\\:" or unicodedata.category(x).startswith("C") for x in path))
        parts = path.split("/")
        require(2 <= len(parts) <= 32 and all(
            part and not part.startswith(".") and part == part.strip()
            and not part.endswith(".") and len(part.encode()) <= 255 for part in parts))
        ext = Path(path).suffix.lower()
        require((parts[0] == "uploads" and ext in DOCUMENTS)
                or (parts[:3] == ["data", "uploads", "sales"] and ext in {".xlsx", ".csv"}))
        require(path.casefold() not in seen)
        seen.add(path.casefold())
    return sorted(items)


def mount(fd):
    with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as info:
        return next(int(line.split()[1]) for line in info if line.startswith("mnt_id:"))


@contextmanager
def source():
    fd = os.open(SOURCE, DIR)
    try:
        # #896. Require the exact read-only mount, not an image directory.
        with open("/proc/self/mountinfo", encoding="utf-8") as entries:
            require(any(fields[4] == "/data" and int(fields[0]) == mount(fd)
                        and "ro" in fields[5].split(",") for fields in map(str.split, entries)))
        yield fd
    finally:
        os.close(fd)


def fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def opened(root, name, create=False):
    """Names have already passed paths(). Anchor every lookup at the previous fd."""
    parts = name.split("/")
    parent = os.dup(root)
    base = mount(root)
    try:
        for part in parts[:-1]:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=parent)
                    os.fsync(parent)
                except FileExistsError:
                    pass
            child = os.open(part, DIR, dir_fd=parent)
            os.close(parent)
            parent = child
            require(mount(parent) == base)
        if create:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        else:
            before = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
            require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1)
            flags = os.O_RDONLY | os.O_NONBLOCK
        fd = os.open(parts[-1], flags | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        with os.fdopen(fd, "wb" if create else "rb") as stream:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and mount(fd) == base)
            if create:
                yield stream, info
                stream.flush()
                os.fsync(fd)
                os.fsync(parent)
            else:
                require(fingerprint(info) == fingerprint(before))
                yield stream, info
                require(fingerprint(info) == fingerprint(os.fstat(fd)))
    finally:
        os.close(parent)


def copy_hash(src, size, dst=None):
    digest = hashlib.sha256()
    while size:
        block = src.read(min(size, CHUNK))
        require(block)
        digest.update(block)
        if dst is not None:
            require(dst.write(block) == len(block))
        size -= len(block)
    return digest.hexdigest()


def inventory(root, selected):
    records, versions = [], []
    total = 0
    for name in selected:
        with opened(root, name) as (src, info):
            total += info.st_size
            require(total <= MAX_BODY)
            records.append(dict(path=name, size=info.st_size, sha256=copy_hash(src, info.st_size)))
            versions.append(fingerprint(info))
    return records, versions


@contextmanager
def age(args, **pipes):
    with sp.Popen(["age", *args], env=ENV, stderr=sp.DEVNULL, **pipes) as child:
        try:
            yield child
            require(child.wait() == 0)
        finally:
            if child.poll() is None:
                child.kill()


def pack():
    directory(STATE)
    selection = private(CONFIG / "selection.json", MAX_MANIFEST)
    plan = json.loads(selection.read_bytes(), object_pairs_hook=once.pairs)
    require(set(plan) == {"run_id", "expires", "paths"})
    run = plan["run_id"]
    require(re.fullmatch(r"[a-f0-9]{32}", run) and read(STATE / "armed").strip() == run.encode())
    require(type(plan["expires"]) is int and 0 < plan["expires"] - time.time() <= 3600)
    selected = paths(plan["paths"])
    recipient = CONFIG / "recipient"
    require(re.fullmatch(rb"age1[023456789acdefghjklmnpqrstuvwxyz]{58}\n?", read(recipient)))
    require(not any(p.name != "armed" for p in STATE.iterdir()))
    once.record("pack.attempted", run.encode())
    partial = STATE / "archive.partial"
    with source() as root:
        records, versions = inventory(root, selected)
        manifest = canonical(dict(run_id=run, files=records))
        require(len(manifest) <= MAX_MANIFEST)
        with partial.open("xb") as out:
            with age(["-R", str(recipient)], stdin=sp.PIPE, stdout=out) as proc:
                with proc.stdin as pipe:
                    pipe.write(MAGIC + len(manifest).to_bytes(4, "big") + manifest)
                    for item, version in zip(records, versions, strict=True):
                        with opened(root, item["path"]) as (src, info):
                            require(fingerprint(info) == version)
                            require(copy_hash(src, item["size"], pipe) == item["sha256"])
            os.fsync(out.fileno())
        # Detect replacement of a path or ancestor while a previous fd was open.
        for item, version in zip(records, versions, strict=True):
            with opened(root, item["path"]) as (_, info):
                require(fingerprint(info) == version)
    with private(partial, once.LIMIT).open("rb") as stream:
        require(stream.read(22) == b"age-encryption.org/v1\n")
        stream.seek(0)
        meta = dict(run_id=run, size=os.fstat(stream.fileno()).st_size,
                    sha256=hashlib.file_digest(stream, "sha256").hexdigest(), catalog=sha(manifest))
    os.link(partial, STATE / "archive.age")
    partial.unlink()
    once.sync_state()
    once.record("manifest.json", canonical(meta))
    print("FILES_OK", len(records), meta["size"], meta["sha256"])


def extract(stream, reference, root):
    require(stream.read(len(MAGIC)) == MAGIC)
    length = int.from_bytes(stream.read(4), "big")
    require(0 < length <= MAX_MANIFEST)
    raw = stream.read(length)
    require(len(raw) == length and sha(raw) == reference["catalog"])
    doc = json.loads(raw, object_pairs_hook=once.pairs)
    require(raw == canonical(doc) and set(doc) == {"run_id", "files"} and doc["run_id"] == reference["run_id"])
    records = doc["files"]
    require(type(records) is list and 0 < len(records) <= 50000)
    names = [entry["path"] for entry in records]
    require(paths(names) == names)
    total = 0
    for entry in records:
        require(set(entry) == {"path", "size", "sha256"} and re.fullmatch(once.HEX, entry["sha256"]))
        require(type(entry["size"]) is int and entry["size"] >= 0)
        total += entry["size"]
        require(total <= MAX_BODY)
    for entry in records:
        with opened(root, entry["path"], create=True) as (out, _):
            require(copy_hash(stream, entry["size"], out) == entry["sha256"])
    require(not stream.read(1))
    return records


def publish(stage, final):
    # An ordinary rename can replace an empty directory. Fail closed without RENAME_NOREPLACE.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    parent = os.open(TARGET, DIR)
    try:
        require(rename(parent, os.fsencode(stage.name), parent, os.fsencode(final.name), 1) == 0)
        os.fsync(parent)
    finally:
        os.close(parent)


def restore():
    directory(TARGET)
    meta = once.plan(CONFIG / "manifest.json", "run_id size sha256 catalog")
    identity = private(CONFIG / "identity")
    final = TARGET / ("restored-" + meta["run_id"])
    require(not os.path.lexists(final))
    with private(STATE / "archive.age", once.LIMIT).open("rb") as encrypted:
        once.check_archive(encrypted, meta)
        stage = Path(tempfile.mkdtemp(dir=TARGET, prefix=".partial-"))
        created = stage.lstat()
        try:
            fd = os.open(stage, DIR)
            try:
                with age(["-d", "-i", str(identity)], stdin=encrypted, stdout=sp.PIPE) as proc:
                    records = extract(proc.stdout, meta, fd)
                verified, _ = inventory(fd, [item["path"] for item in records])
                require(verified == records)
                os.fsync(fd)
            finally:
                os.close(fd)
            require(os.path.samestat(created, stage.lstat()))
            publish(stage, final)
        except BaseException:
            if stage.exists() and os.path.samestat(created, stage.lstat()):
                shutil.rmtree(stage)
            raise
    print("RESTORED_OK", len(records), meta["size"], meta["sha256"])


def main(args):
    if not args:
        print("OFF")
    elif args == ["upload-approved"]:
        directory(STATE)
        meta = once.plan(STATE / "manifest.json", "run_id size sha256 catalog")
        require(read(STATE / "pack.attempted") == meta["run_id"].encode())
        once.upload()
    else:
        require({p.name for p in Path("/sys/class/net").iterdir()} == {"lo"})
        if args == ["pack-approved"]:
            pack()
        elif args == ["restore-approved"]:
            restore()
        else:
            raise ValueError()


if __name__ == "__main__":
    once.cli(main)
