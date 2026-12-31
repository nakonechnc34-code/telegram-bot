"""Offline interop gate. No server, DB driver, fixture seeding or release switch."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
# Source objects from the conflict-free union of #948 (60b65f76...) and #945
# (a005ec1c...). Tree pins cover the full owned subtree rather than one test.
PINS = {
    "app.py": "e5ce9878b8555146fbcda2c8ae644cfaaca24a53",
    "config.py": "5346cc8352154d1ceaededa95de95af77817abd2",
    "db.py": "ead9cac90ac5aa7fd89351277f57a0f36d6dffdc",
    "database": "15f7c909f7a2522197214d122ea402276d4e8428",
    "deploy/vps13": "4411a2e32e945a1d63d95e488ba7c3be2bb3452f",
    "frontend": "1ef9700d4976c1cfa08271a9faeda1d2eb604a89",
    "middleware": "b93cdf467c62450ca777268b4e250efb3d9e81d0",
    "requirements.txt": "34fdd123dc1d9cde4f9f4dc0d63d27f959edcf66",
    "routes": "5db293f70cda4da8086db5f7fdd4f6736b40636c",
    "scripts": "0721b201e8ae0c69000cbe1e30019f407aed2af6",
    "tests/portal_stack": "f66d65cb8a187e28ed081f35d711902244f38b85",
    "tests/sales_portal_lab": "6d2de509ee99fe204251eb74caa508646f7b6711",
    "utils": "3569dcade38d806d7d7ee2660ece615bf130c328",
}


def pinned(output):
    rows = {}
    for line in output.splitlines():
        kind, path = line.split("\t")
        mode, obj, sha = kind.split()
        if path in rows or (mode, obj) not in {("040000", "tree"), ("100644", "blob")}:
            return False
        rows[path] = sha
    return rows == PINS


def gate(args):
    if not args:
        print("OFF")
        return 0
    if args != ["--verify-off"]:
        print("HOLD: no staging or deployment command")
        return 78
    try:
        # Local object inspection only. No hooks, lazy fetch or process env credentials.
        proc = subprocess.run(
            ["/usr/bin/git", "--no-replace-objects", "-C", str(ROOT), "ls-tree",
             "HEAD", "--", *PINS], check=True, capture_output=True, text=True,
            env={"PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
                 "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_NO_LAZY_FETCH": "1",
                 "GIT_TERMINAL_PROMPT": "0"}, timeout=10)
        ok = pinned(proc.stdout)
    except (ValueError, OSError, subprocess.SubprocessError):
        ok = False
    print("PINNED_SOURCE_OK; STAGING_HOLD" if ok else "HOLD: source mismatch")
    return 0 if ok else 78


if __name__ == "__main__":
    sys.exit(gate(sys.argv[1:]))
