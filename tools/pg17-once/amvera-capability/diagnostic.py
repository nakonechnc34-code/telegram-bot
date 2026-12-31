"""Credential-free diagnostics only. Never contacts a DB or exports data."""
import ctypes
import hashlib
import secrets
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

def mount_fs(path):
    allowed = {"tmpfs","ramfs","overlay","ext4","xfs","btrfs","nfs","nfs4","ceph","fuse","9p"}
    with open("/proc/self/mountinfo", encoding="ascii") as f:
        for line in f:
            before, after = line.split(" - ", 1)
            if before.split()[4] == path:
                fs = after.split()[0]
                return fs if fs in allowed else "other"
    return "absent"

def numeric_identity(prefix):
    print(f"{prefix}_UIDS=" + ",".join(map(str, os.getresuid())), flush=True)
    print(f"{prefix}_GIDS=" + ",".join(map(str, os.getresgid())), flush=True)
    groups = os.getgroups()
    print(f"{prefix}_SUPPLEMENTARY_COUNT={len(groups)}", flush=True)
    emit(f"{prefix}_HAS_ROOT_GROUP", 0 in (*os.getresgid(), *groups))
    emit(f"{prefix}_DYNAMIC_NONROOT_IDENTITY", dynamic_identity())

def dynamic_identity():
    u, e, su = os.getresuid()
    g, eg, sg = os.getresgid()
    return u > 0 and u == e == su and g > 0 and g == eg == sg and all(x == g for x in os.getgroups())

def dynamic_mode(s):
    return stat.S_ISDIR(s.st_mode) and s.st_uid == os.geteuid() and s.st_gid == os.getegid() and stat.S_IMODE(s.st_mode) == 0o700

def private_shm_dynamic():
    flags = os.ST_NOSUID | os.ST_NODEV | os.ST_NOEXEC
    if not dynamic_identity() or not exact_mount("/dev/shm", ("tmpfs",)) or not mount_flags("/dev/shm", flags):
        return False
    with tempfile.TemporaryDirectory(prefix="wokker-capability-v2-", dir="/dev/shm") as d:
        if not dynamic_mode(os.lstat(d)):
            return False
        path = os.path.join(d, "nonsecret-marker")
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
        try:
            os.write(fd, b"synthetic-only")
        finally:
            os.close(fd)
        s = os.lstat(path)
        return s.st_uid == os.geteuid() and s.st_gid == os.getegid() and s.st_nlink == 1 and stat.S_IMODE(s.st_mode) == 0o600

def app_immutable():
    path = os.path.abspath(__file__)
    digest_path = os.path.join(os.path.dirname(path), "diagnostic.sha256")
    names = [path, digest_path]
    while path != "/":
        path = os.path.dirname(path)
        names.append(path)
    for n in names:
        s = os.lstat(n)
        if stat.S_ISLNK(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o022 or os.access(n, os.W_OK):
            return False
    with open(__file__, "rb") as f:
        actual = hashlib.sha256(f.read()).hexdigest()
    with open(digest_path, encoding="ascii") as f:
        expected = f.read().split()[0]
    print("APP_SHA256=" + actual, flush=True)
    return expected == actual

def state_parent_protected():
    s = os.lstat("/state")
    return stat.S_ISDIR(s.st_mode) and (not (s.st_mode & 0o022) or bool(s.st_mode & stat.S_ISVTX))

def state_marker():
    # Versioned synthetic marker only in explicitly supplied exact state mount.
    # No dump, arm or config files are accessed. Marker intentionally persists.
    if not dynamic_identity() or not exact_mount("/state") or mount_fs("/state") in {"tmpfs","ramfs","overlay","absent"}:
        return False
    if not state_parent_protected():
        print("STATE_MARKER_PARENT_UNSAFE", flush=True)
        return False
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    root = os.open("/state", flags)
    d = None
    try:
        try:
            os.mkdir("wokker-capability-v2-marker", mode=0o700, dir_fd=root)
            new = True
        except FileExistsError:
            new = False
        d = os.open("wokker-capability-v2-marker", flags, dir_fd=root)
        if not dynamic_mode(os.fstat(d)):
            return False
        if new:
            fd = os.open("synthetic-nonce", os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY | os.O_CLOEXEC, 0o600, dir_fd=d)
            try:
                payload = secrets.token_hex(16).encode("ascii")
                if os.write(fd, payload) != len(payload):
                    return False
                os.fsync(fd)
            finally:
                os.close(fd)
            os.fsync(d)
            os.fsync(root)
        else:
            fd = os.open("synthetic-nonce", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=d)
            try:
                s = os.fstat(fd)
                if not stat.S_ISREG(s.st_mode) or s.st_uid != os.geteuid() or s.st_gid != os.getegid() or s.st_nlink != 1 or stat.S_IMODE(s.st_mode) != 0o600 or s.st_size != 32:
                    return False
                payload = os.read(fd, 33)
            finally:
                os.close(fd)
        if len(payload) != 32 or not all(c in b"0123456789abcdef" for c in payload):
            return False
        print("STATE_MARKER_PHASE=" + ("new" if new else "existing"), flush=True)
        print("STATE_MARKER_SHA256=" + hashlib.sha256(payload).hexdigest(), flush=True)
        return True
    finally:
        if d is not None:
            os.close(d)
        os.close(root)

def candidate():
    # Isolated child tests privilege drop; never changes parent or mount settings.
    if os.geteuid() == 0:
        os.setgroups([])
        os.setresgid(UID, UID, UID)
        os.setresuid(UID, UID, UID)
    hard = probe(hardened)
    emit("CANDIDATE_UID_GID", probe(identity))
    numeric_identity("CANDIDATE")
    emit("CANDIDATE_ZERO_CAPS", probe(no_caps))
    emit("CANDIDATE_HARDENED", hard)
    emit("CANDIDATE_SHM_PRIVATE_MARKER", probe(private_shm))
    emit("CANDIDATE_NO_SWAP", probe(no_swap))
    emit("CANDIDATE_APP_FILE_NONWRITABLE", probe(lambda: not os.access(__file__, os.W_OK)))
    emit("CANDIDATE_SHM_DYNAMIC_PRIVATE", probe(private_shm_dynamic))
    emit("CANDIDATE_APP_IMMUTABLE_HASH", probe(app_immutable))
    emit("CANDIDATE_STATE_PARENT_PROTECTED", probe(state_parent_protected))
    emit("CANDIDATE_STATE_MARKER", probe(state_marker))

def main():
    if len(sys.argv) != 1:
        print("HOLD_NOT_A_PROBE_OR_EXPORT", flush=True)
        return 2
    if any(k in os.environ for k in KNOWN_SECRETS):
        print("HOLD_SECRET_PRESENT", flush=True)
        return 2
    os.umask(0o077)
    emit("INITIAL_UID_GID", probe(identity))
    numeric_identity("INITIAL")
    emit("INITIAL_ZERO_CAPS", probe(no_caps))
    emit("HARDENED", probe(hardened))
    emit("ROOT_READONLY", probe(lambda: mount_flags("/", os.ST_RDONLY)))
    emit("HOST_SWAP_ABSENT", probe(no_swap))
    emit("EXPECTED_TMPFS_MOUNT", probe(lambda: exact_mount("/run/wokker-probe", ("tmpfs",))))
    emit("EXPECTED_TMP_PRIVATE_MODE", probe(lambda: mode("/run/wokker-probe")))
    emit("EXPECTED_TMP_FLAGS", probe(lambda: mount_flags("/run/wokker-probe", os.ST_NOSUID | os.ST_NODEV | os.ST_NOEXEC)))
    emit("EXPECTED_TMP_NAMES_ABSENT", probe(lambda: mode("/run/wokker-probe") and clean_tmp()))
    emit("SHM_TMPFS_MOUNT", probe(lambda: exact_mount("/dev/shm", ("tmpfs",))))
    print("SHM_MOUNT_FS=" + mount_fs("/dev/shm"), flush=True)
    emit("SHM_NOSUID", probe(lambda: mount_flags("/dev/shm", os.ST_NOSUID)))
    emit("SHM_NODEV", probe(lambda: mount_flags("/dev/shm", os.ST_NODEV)))
    emit("SHM_NOEXEC", probe(lambda: mount_flags("/dev/shm", os.ST_NOEXEC)))
    emit("SHM_WRITABLE_AS_INITIAL", probe(lambda: os.access("/dev/shm", os.W_OK)))
    print("STATE_MOUNT_FS=" + mount_fs("/state"), flush=True)
    emit("STATE_EXACT_MOUNT", probe(lambda: exact_mount("/state")))
    emit("STATE_WRITABLE_AS_INITIAL", probe(lambda: os.access("/state", os.W_OK)))
    emit("STATE_EXACT_DURABLE_FS_CANDIDATE", probe(lambda: exact_mount("/state", ("ext4","xfs","btrfs"))))
    emit("STATE_PRIVATE_MODE", probe(lambda: mode("/state")))
    emit("CONFIG_PRIVATE_MODE", probe(lambda: mode("/config")))
    emit("CONFIG_READONLY", probe(lambda: mount_flags("/config", os.ST_RDONLY)))
    emit("CONFIG_FILE_METADATA", probe(lambda: all(config_file(x) for x in ("source.json", "source.crt"))))
    # No guard state reads/writes. Only a separate synthetic marker under exact /state mount.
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
