"""Build the inert packet on the preparation machine only, from an exact, pre-filled file cache."""
import json
import os
from pathlib import Path
import sys
import importlib.util

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("stage", HERE / "stage.py")
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)


def pack(cache, output):
    rows = stage.lock()["sources"]
    parts = [stage.MAGIC]
    for row in rows:
        path = cache / row["revision"] / row["path"]
        if path.resolve(strict=True) != path:
            raise ValueError("noncanonical source path")
        data = stage.read_regular(path, row["bytes"])
        if len(data) != row["bytes"] or stage.digest(data) != row["sha256"]:
            raise ValueError("source mismatch " + row["path"])
        parts.append(data)
    packed = b"".join(parts)
    expected = stage.digest(packed)
    stage.verify(packed, expected)
    with output.open("xb") as dst:
        dst.write(packed)
    return expected


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: pack.py CACHE NEW_BUNDLE")
    print(pack(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2])))
