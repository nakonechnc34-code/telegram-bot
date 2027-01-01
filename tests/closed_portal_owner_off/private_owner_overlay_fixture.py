"""Exact source blobs and no startup Dockerfile; no Docker or DB operation."""
import importlib.util
from pathlib import Path
import tempfile
root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("overlay",root/"deploy/closed_portal_owner_off/build_private_owner_overlay.py")
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
with tempfile.TemporaryDirectory() as d:
    files=p.source(root,p.environment(Path(d)))
assert len(files)==8
assert {k:p.git_blob(v) for k,v in files.items()}==p.PINS
df=p.dockerfile("fixture/base:exact")
assert b"RUN " not in df and b"FROM fixture/base:exact" in df
assert b"launcher.py" in df and b"private_owner_runtime.py" not in df
try:p.dockerfile("base:tag\nRUN unexpected")
except p.Hold:pass
else:raise AssertionError("Unexpected tag injection")
print("PRIVATE_OWNER_OVERLAY_EXACT_SOURCE_INERT_BUILD_PLAN_OK")
