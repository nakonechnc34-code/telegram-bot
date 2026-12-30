"""Only the precise #931 schema probe; called after C bootstrap erased the environment."""
import ctypes
import os
from pathlib import Path
import resource
import signal
import stat
import sys
import importlib.util

LIVE = Path("/config")
TMP = Path("/run/wokker-probe")
STATE = Path("/state")
ENV = {"PATH": "/usr/lib/postgresql/17/bin:/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent"}

def main():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0) != 0:
        raise ValueError()
    # No other environment, even Python's implicit LC_CTYPE coercion.
    if any(k not in {*ENV, "LC_CTYPE"} or (k in ENV and v != ENV[k])
           for k, v in os.environ.items()):
        raise ValueError()
    if os.getuid() != 10004 or len(sys.argv) != 4:
        raise ValueError()
    st = LIVE.lstat()
    if (not stat.S_ISDIR(st.st_mode) or st.st_uid != 10004
            or stat.S_IMODE(st.st_mode) != 0o700
            or not os.statvfs(LIVE).f_flag & os.ST_RDONLY):
        raise ValueError()
    spec = importlib.util.spec_from_file_location("once", "/opt/probe/once.py")
    once = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(once)
    run, host, user = sys.argv[1:]
    cfg = once.plan(LIVE / "source.json", "run_id host user expires")
    if (cfg["run_id"], cfg["host"], cfg["user"]) != (run, host, user):
        raise ValueError()
    if once.read(STATE / "probe.attempted") != run.encode():
        raise ValueError()
    # Copy only the nonsecret immutable plan and pinned CA. Never read pgpass in Python.
    for name in ("source.json", "source.crt"):
        with (TMP / name).open("xb") as out:
            out.write(once.read(LIVE / name))
    once.CONFIG = TMP
    once.STATE = STATE
    signal.signal(signal.SIGTERM, once.timeout)
    signal.signal(signal.SIGALRM, once.timeout)
    signal.alarm(3600)
    once.main(["probe"])  # no caller-controlled mode, export or upload
    if once.read(STATE / "schema.ok") != once.sha(once.canonical(cfg)).encode():
        raise ValueError()

if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception:
        sys.exit(1)
