"""Source parking only. No imports from the payload, subprocesses, sockets or Docker."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

LOCK_SHA = "e30ca08978f057645b21e4bd24b78d9aef5588888a20049a885130e65df9910b"
MAX_BYTES = 8 * 1024 * 1024
MAGIC = b"WOKKER_MODULE_READ_SOURCE_STAGE_OFF_v1\n" + LOCK_SHA.encode("ascii") + b"\n"


def require(ok, label):
    if not ok:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_regular(path, limit):
    # Reject pipes/symlinks and never follow a replaced input after validating it.
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= limit, "regular input of allowed size required")
        data = stream.read(limit + 1)
        require(len(data) == st.st_size, "input changed in size")
        return data


def lock():
    raw = read_regular(Path(__file__).with_name("sources.lock.json"), 256 * 1024)
    require(digest(raw) == LOCK_SHA, "lock digest differs")
    schema = json.loads(raw)
    require(schema["state"] == "SOURCE_ONLY_OFF" and schema["activation"] is False, "wrong kit")
    return schema


def verify(data, expected):
    require(re.fullmatch(r"[a-f0-9]{64}", expected), "supply trusted digest from the exact successful build")
    require(digest(data) == expected, "bundle digest differs")
    require(data.startswith(MAGIC), "format/version differs")
    schema = lock()
    sources = schema["sources"]
    pos = len(MAGIC)
    for row in sources:
        end = pos + row["bytes"]
        require(end <= len(data) and digest(memoryview(data)[pos:end]) == row["sha256"],
                "source mismatch: " + row["path"])
        pos = end
    require(pos == len(data), "unexpected trailing data")
    return {"status": "MODULE_READ_SOURCE_VERIFIED_OFF", "bundle_sha256": expected,
            "lock_sha256": LOCK_SHA, "source_files": len(sources), "bytes": len(data),
            "module_fixture_revision": schema["refs"]["pr971"], "runtime_images": 0,
            "containers_created": 0, "containers_started": 0, "database_accessed": False,
            "auth_changed": False, "ingress_enabled": False}


def save_file(dirfd, name, data):
    fd = os.open(name, os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW | os.O_WRONLY, 0o400, dir_fd=dirfd)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def park(dest, data, receipt):
    # Parent is operator-owned and private. Never replace/merge into an existing directory.
    dest = Path(dest)
    require(dest.name == "build-module-read" and dest.is_absolute(), "use absolute new build-module-read directory")
    parent = dest.parent
    require(parent == parent.resolve(strict=True), "parent must be canonical, not a symlink")
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    pfd = os.open(parent, flags)
    try:
        p = os.fstat(pfd)
        require(p.st_uid == os.geteuid() and stat.S_IMODE(p.st_mode) == 0o700, "parent must be owner-only mode 0700")
        os.mkdir(dest.name, 0o700, dir_fd=pfd)
        dfd = os.open(dest.name, flags, dir_fd=pfd)
        try:
            save_file(dfd, "module-read-source.bundle", data)
            os.fsync(dfd)
            # If interrupted before this write, directory is NOT accepted; do not activate or overwrite it.
            save_file(dfd, "receipt.json", (json.dumps(receipt, sort_keys=True) + "\n").encode())
            os.fsync(dfd)
        finally:
            os.close(dfd)
        os.fsync(pfd)
    finally:
        os.close(pfd)


def main(argv):
    require(len(argv) in (4,5), "verify BUNDLE SHA256 | park BUNDLE SHA256 /absolute/private-parent/build-module-read")
    mode, bundle, expected = argv[1:4]
    require((mode == "verify" and len(argv) == 4) or (mode == "park" and len(argv) == 5), "wrong arguments")
    data = read_regular(bundle, MAX_BYTES)
    receipt = verify(data, expected)
    if mode == "park":
        receipt["status"] = "MODULE_READ_SOURCE_STAGED_OFF"
        park(argv[4], data, receipt)
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    try:
        main(sys.argv)
    except (OSError, ValueError, KeyError) as err:
        print("HOLD:", err, file=sys.stderr)
        raise SystemExit(2)
