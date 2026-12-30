"""Synthetic only. Replaces once.py in the test container, never in the upload."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

CONFIG = Path("/config")
STATE = Path("/state")
def read(path):
    st=path.lstat()
    assert stat.S_ISREG(st.st_mode) and not st.st_mode & 0o077 and st.st_uid == os.getuid()
    return path.read_bytes()
def plan(path, fields):
    cfg=json.loads(read(path))
    assert set(cfg)==set(fields.split())
    return cfg
def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii")
def sha(data):
    return hashlib.sha256(data).hexdigest()
def timeout(*_):
    raise TimeoutError()
def main(args):
    assert args == ["probe"]
    assert not any(k.startswith("WOKKER_PROBE") or "PASSWORD" in k for k in os.environ)
    assert ctypes.CDLL(None).prctl(3, 0, 0, 0, 0) == 0
    try:
        initial = Path("/proc/self/environ").read_bytes()
    except PermissionError:
        # Nondumpable changes procfs ownership; explicit execve env is also checked.
        initial = b""
    assert b"s:e\\\\cret" not in initial
    assert "s:e\\cret" not in " ".join(sys.argv)
    cfg=plan(CONFIG/"source.json","run_id host user expires")
    pgpass=read(CONFIG/"pgpass")
    assert pgpass.startswith((cfg["host"]+":5432:postgres:"+cfg["user"]+":").encode())
    assert stat.S_IMODE((CONFIG/"pgpass").stat().st_mode)==0o600
    if pgpass != (cfg["host"]+":5432:postgres:"+cfg["user"]+":s\\:e\\\\cret\n").encode():
        raise ValueError()
    with (STATE/"schema.ok").open("xb") as f:
        f.write(sha(canonical(cfg)).encode())
