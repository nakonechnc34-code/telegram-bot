"""Prepare only immutable #1141 Schedule reader Docker context; never activate."""
import argparse
import pathlib
import subprocess

PIN = "1dcbed1988b2705103eae4b5e581ea693e484721"
BLOBS = {
    "deploy/attendance_schedule_read_off/Dockerfile": "8ba1c481e43bfb709ea8bbcad39c477de896e607",
    "deploy/attendance_schedule_read_off/channel.py": "3c7a4e1fb2bf2b9c516a60a6aac1788318170d9f",
    "deploy/attendance_schedule_read_off/contract.py": "bdc61bc1c7604f80ef6483ae7fc04ab3e6e7e189",
    "deploy/attendance_schedule_read_off/worker.py": "2888fc8bedf9de3eeb5e502db25929bf0bb83ce0",
    "deploy/attendance_schedule_read_off/schedule_read.py": "58c0eb7faacc521508acc6ee580ea5c379aa77c9",
    "deploy/attendance_schedule_read_off/sources.json": "c3e88c450a4404b625db2d2d6b6588ab051ef840",
    "utils/schedule_calculations.py": "0f1079c0934d0d0546493fbb212f880f9e6c4021",
    "utils/schedule_directory_hours.py": "11355f73fa56c9fc3dcf745281af778b1e2ce40c",
    "utils/schedule_workspace.py": "0ed05077a21eb8e4857666ac676f72552f58b2fe",
}

def prepare(repo, out):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args])
    if git("rev-parse", "--verify", PIN + "^{commit}").decode().strip() != PIN:
        raise ValueError("HOLD source commit")
    if out.exists() or out.is_symlink() or not out.parent.is_dir():
        raise ValueError("HOLD destination must be a new directory")
    payload = {}
    for path, digest in BLOBS.items():
        listing = git("ls-tree", PIN, "--", path).decode().strip()
        meta, name = listing.split("\t")
        mode, kind, actual = meta.split()
        if name != path or mode not in ("100644", "100755") or kind != "blob" or actual != digest:
            raise ValueError("HOLD source blob " + path)
        payload[path] = git("cat-file", "blob", digest)
    # No filesystem writes until all source identities have been proven.
    out.mkdir(mode=0o700, exist_ok=False)
    for path, data in payload.items():
        dest = out / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as f:
            f.write(data)
    print("SCHEDULE_SOURCE_CONTEXT_OK", PIN, len(payload))

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=pathlib.Path)
    parser.add_argument("--out", required=True, type=pathlib.Path)
    args = parser.parse_args()
    prepare(args.repo, args.out)
