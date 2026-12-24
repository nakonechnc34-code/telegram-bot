"""One-shot unprivileged user namespace check; no browser, network or credentials."""
import ctypes
import errno
import os
from pathlib import Path
import signal
import sys

# Linux syscall ABI for the two architectures supported by this probe.
# Unknown architectures are deliberately refused, not guessed.
CLONE_NR = {"x86_64": 56, "aarch64": 220}
CLONE_NEWUSER = 0x10000000
IDENTITY = 10001
STATUS_FILE = Path("/proc/self/status")
USERNS = "/proc/self/ns/user"

ROOT_OR_CAPABILITIES = 11
UNSUPPORTED = 12
DENIED = 13
LIMIT = 14
UNVERIFIED = 15
OTHER = 16


def failure(errno_value):
    if errno_value in (errno.EPERM, errno.EACCES):
        return DENIED
    if errno_value in (errno.EINVAL, errno.ENOSYS):
        return UNSUPPORTED
    if errno_value in (errno.EUSERS, errno.ENOSPC, errno.EAGAIN, errno.ENOMEM):
        return LIMIT
    return OTHER


def valid_identity(status, uid, gid, groups):
    try:
        # All slots, including saved ID and filesystem ID, must be non-root.
        return (uid == gid == IDENTITY
                and all(group == IDENTITY for group in groups)
                and [int(v) for v in status["Uid"].split()] == [uid] * 4
                and [int(v) for v in status["Gid"].split()] == [gid] * 4
                and all(int(status[key], 16) == 0
                        for key in ("CapEff", "CapPrm", "CapInh", "CapAmb")))
    except (KeyError, ValueError, TypeError):
        return False


def status_fields():
    return dict(line.split(":", 1) for line in STATUS_FILE.read_text().splitlines() if ":" in line)


def clone_userns(nr):
    # The same initial syscall as pinned Firefox CanCreateUserNamespace().
    # No UID/GID mapping, mount, network, PID namespace, or host privileges.
    # This freshly launched Python interpreter has no additional threads.
    libc = ctypes.CDLL(None, use_errno=True)
    syscall = libc.syscall
    syscall.restype = ctypes.c_long
    ctypes.set_errno(0)
    pid = syscall(ctypes.c_long(nr), ctypes.c_ulong(CLONE_NEWUSER | signal.SIGCHLD),
                  ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p())
    return pid, ctypes.get_errno()


def wait_result(pid, waitpid=os.waitpid):
    try:
        waited, status = waitpid(pid, 0)
    except OSError:
        return UNVERIFIED
    if waited != pid or not os.WIFEXITED(status):
        return UNVERIFIED
    return 0 if os.WEXITSTATUS(status) == 0 else UNVERIFIED


def probe():
    if sys.platform != "linux":
        return UNSUPPORTED
    nr = CLONE_NR.get(os.uname().machine)
    if nr is None:
        return UNSUPPORTED
    if not valid_identity(status_fields(), os.getuid(), os.getgid(), os.getgroups()):
        return ROOT_OR_CAPABILITIES
    original = os.readlink(USERNS)
    pid, err = clone_userns(nr)
    if pid < 0:
        return failure(err)
    if pid == 0:
        # Verify the actual namespace identity, never print the inode.
        try:
            current = os.readlink(USERNS)
            valid = (original.startswith("user:[") and current.startswith("user:[")
                     and original.endswith("]") and current.endswith("]") and current != original)
        except OSError:
            valid = False
        os._exit(0 if valid else 1)
    return wait_result(pid)


if __name__ == "__main__":
    try:
        raise SystemExit(probe())
    except Exception:
        raise SystemExit(UNVERIFIED)
