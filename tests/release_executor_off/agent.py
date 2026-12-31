"""Unprivileged OFF notifier. Its only output is an untrusted approval hash."""
import os
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from worker import confined
from delivery import Pull, dirfd, read, parse, need, ENVIRONMENT


def main():
    if not sys.flags.isolated or not __debug__ or sys.argv[1:] != ["--synthetic"]:
        raise SystemExit("OFF")
    confined()
    root = HERE.parent
    need(not os.access("/var/run/docker.sock", os.W_OK)
         and not os.access(root / "private", os.X_OK)
         and not os.access(root / "signing", os.X_OK), "PRIVILEGE_BOUNDARY")
    trust = root / "trust"
    fd = dirfd(trust)
    try:
        policy = parse(read(fd, "policy.json", 4096))
    finally:
        os.close(fd)
    need(policy["environment"] == ENVIRONMENT, "SCOPE")
    with tempfile.TemporaryDirectory() as state:
        pull = Pull(root / "inbox", trust, state, policy["target"], policy["pins"])
        try:
            _, digest = pull.signed("approval", "approver")
            print(digest)
        finally:
            pull.close()


if __name__ == "__main__":
    main()
