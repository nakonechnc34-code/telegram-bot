"""Credential-free diagnostics only. Never contacts a DB or exports data."""
import ctypes
import os
import resource
import stat
import sys
import tempfile

UID = 10004
KNOWN_SECRETS = ("WOKKER_PROBE_PASSWORD", "DATABASE_URL", "PGPASSWORD", "PGPASSFILE",
                 "PGSERVICE", "PGSERVICEFILE")

def emit(label, value):
    print(f"{label}={int(bool(value))}", flush=True)

def probe(fn):
    try:
        return bool(fn())
    except (OSError, ValueError, KeyError, TypeError):
        return False

def status():
    with open("/proc/self/status", encoding="ascii") as f:
        keys = {"CapEff", "CapPrm", "CapInh", "CapAmb", "NoNewPrivs"}
        return dict((k, v.strip()) for k, v in
                    (line.partition(":")[::2] for line in f) if k in keys)

def no_caps():
    s = status()
    return all(int(s[k], 16) == 0 for k in ("CapEff", "CapPrm", "CapInh", "CapAmb"))

def exact_mount(path, fs=()):
    with open("/proc/self/mountinfo", encoding="ascii") as f:
        for line in f:
            before, after = line.split(" - ", 1)
            if before.split()[4] == path:
                return not fs or after.split()[0] in fs
    return False

def mode(path, owner=UID):
    s = os.lstat(path)
    return stat.S_ISDIR(s.st_mode) and s.st_uid == owner and s.st_gid == owner and stat.S_IMODE(s.st_mode) == 0o700

def config_file(name):
    s = os.lstat("/config/" + name)
    return stat.S_ISREG(s.st_mode) and s.st_uid == UID and s.st_nlink == 1 and not (s.st_mode & 0o077) and 0 < s.st_size <= 65536

def clean_tmp():
    return all(not os.path.lexists("/run/wokker-probe/" + x) for x in ("pgpass", "source.json", "source.crt"))

def no_swap():
    with open("/proc/swaps", encoding="ascii") as f:
        lines = f.readlines()
    return len(lines) == 1 and lines[0].startswith("Filename")

def mount_flags(path, flags):
    return os.statvfs(path).f_flag & flags == flags

def private_shm():
    # A non-secret marker only. Abort unless /dev/shm is really an exact tmpfs mount.
    flags = os.ST_NOSUID | os.ST_NODEV | os.ST_NOEXEC
    if not exact_mount("/dev/shm", ("tmpfs",)) or not mount_flags("/dev/shm", flags):
        return False
    with tempfile.TemporaryDirectory(prefix="wokker-capability-", dir="/dev/shm") as d:
        if not mode(d):
            return False
        path = os.path.join(d, "nonsecret-marker")
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
        try:
            os.write(fd, b"synthetic-only")
        finally:
            os.close(fd)
        s = os.lstat(path)
        return s.st_uid == UID and stat.S_IMODE(s.st_mode) == 0o600

def hardened():
    libc = ctypes.CDLL(None, use_errno=True)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    return libc.prctl(4, 0, 0, 0, 0) == 0 and libc.prctl(38, 1, 0, 0, 0) == 0 and libc.prctl(3, 0, 0, 0, 0) == 0 and status()["NoNewPrivs"] == "1"

def identity():
    return os.getresuid() == (UID,)*3 and os.getresgid() == (UID,)*3 and all(g == UID for g in os.getgroups())

def candidate():
    # Isolated child tests privilege drop; never changes parent or mount settings.
    if os.geteuid() == 0:
        os.setgroups([])
        os.setresgid(UID, UID, UID)
        os.setresuid(UID, UID, UID)
    hard = probe(hardened)
    emit("CANDIDATE_UID_GID", probe(identity))
    emit("CANDIDATE_ZERO_CAPS", probe(no_caps))
    emit("CANDIDATE_HARDENED", hard)
    emit("CANDIDATE_SHM_PRIVATE_MARKER", probe(private_shm))
    emit("CANDIDATE_NO_SWAP", probe(no_swap))
    emit("CANDIDATE_APP_FILE_NONWRITABLE", probe(lambda: not os.access(__file__, os.W_OK)))

def main():
    if len(sys.argv) != 1:
        print("HOLD_NOT_A_PROBE_OR_EXPORT", flush=True)
        return 2
    if any(k in os.environ for k in KNOWN_SECRETS):
        print("HOLD_SECRET_PRESENT", flush=True)
        return 2
    os.umask(0o077)
    emit("INITIAL_UID_GID", probe(identity))
    emit("INITIAL_ZERO_CAPS", probe(no_caps))
    emit("HARDENED", probe(hardened))
    emit("ROOT_READONLY", probe(lambda: mount_flags("/", os.ST_RDONLY)))
    emit("HOST_SWAP_ABSENT", probe(no_swap))
    emit("EXPECTED_TMPFS_MOUNT", probe(lambda: exact_mount("/run/wokker-probe", ("tmpfs",))))
    emit("EXPECTED_TMP_PRIVATE_MODE", probe(lambda: mode("/run/wokker-probe")))
    emit("EXPECTED_TMP_FLAGS", probe(lambda: mount_flags("/run/wokker-probe", os.ST_NOSUID | os.ST_NODEV | os.ST_NOEXEC)))
    emit("EXPECTED_TMP_NAMES_ABSENT", probe(lambda: mode("/run/wokker-probe") and clean_tmp()))
    emit("SHM_TMPFS_MOUNT", probe(lambda: exact_mount("/dev/shm", ("tmpfs",))))
    emit("STATE_EXACT_DURABLE_FS_CANDIDATE", probe(lambda: exact_mount("/state", ("ext4","xfs","btrfs"))))
    emit("STATE_PRIVATE_MODE", probe(lambda: mode("/state")))
    emit("CONFIG_PRIVATE_MODE", probe(lambda: mode("/config")))
    emit("CONFIG_READONLY", probe(lambda: mount_flags("/config", os.ST_RDONLY)))
    emit("CONFIG_FILE_METADATA", probe(lambda: all(config_file(x) for x in ("source.json", "source.crt"))))
    # Never read armed or configuration contents; no state test or write.
    pid = os.fork()
    if pid == 0:
        try:
            candidate()
        except (OSError, ValueError, KeyError):
            print("CANDIDATE_DROP_FAILED", flush=True)
            os._exit(1)
        os._exit(0)
    _, result = os.waitpid(pid, 0)
    emit("CANDIDATE_CHILD_EXIT_OK", result == 0)
    print("DIAGNOSTIC_ONLY_HOLD_NO_DB_NO_EXPORT", flush=True)
    return 0

if __name__ == "__main__":
    sys.exit(main())
