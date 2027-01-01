"""Exact eleven-file source and inert no-RUN Dockerfile; no Docker/DB."""
import importlib.util
from pathlib import Path
import tempfile
root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("overlay",root/"deploy/closed_portal_owner_off/build_private_owner_sales_overlay.py")
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
with tempfile.TemporaryDirectory() as d:
    files=p.source(root,p.environment(Path(d)))
assert len(files)==11
assert {k:p.git_blob(v) for k,v in files.items()}==p.PINS
import os,stat
with tempfile.TemporaryDirectory() as d:
    ctx=Path(d)/'context';ctx.mkdir(mode=0o700)
    old=os.umask(0o077)
    try:p.stage_context(ctx,files)
    finally:os.umask(old)
    assert all(stat.S_IMODE((ctx/k).stat().st_mode)==0o644 for k in files)
    assert all(stat.S_IMODE(f.stat().st_mode)==0o755 for f in ctx.rglob('*') if f.is_dir())
df=p.dockerfile(p.BASE_TAG)
assert b"RUN " not in df and ("FROM "+p.BASE_TAG).encode() in df
assert b"launcher.py" in df and b"private_sales_owner_runtime.py" not in df
assert b"COPY routes/" in df and b"COPY utils/" in df and b"EXPOSE" not in df and b"VOLUME" not in df
for wrong in ("base:tag",p.BASE_TAG+"\nRUN unexpected"):
    try:p.dockerfile(wrong)
    except p.Hold:pass
    else:raise AssertionError("Unexpected base tag")
assert p.NEW_TAG!=p.BASE_TAG
print("PRIVATE_OWNER_SALES_OVERLAY_EXACT_SOURCE_INERT_BUILD_PLAN_OK")
