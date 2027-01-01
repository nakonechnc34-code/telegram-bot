"""Exact public pinned source-copy proof, only disposable hosted CI."""
import importlib.util
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[2]
P = ROOT / "deploy/vps13_off_stage/entry.py"
spec = importlib.util.spec_from_file_location("night_stage", P)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
if __name__ == "__main__":
    mod.need(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
             "HOLD_CI_ONLY")
    os.umask(0o077)
    raw = (P.parent / "manifest.json").read_bytes()
    manifest = mod.validate_manifest(raw)
    # Intentionally synthetic inventory. No host Docker/PG inspection or
    # startup; actual public pinned source files only.
    before = {"identity": {"fixture": True}, "docker": {"containers": [], "images": [], "volumes": [], "networks": []},
              "known_images_presence_only": {}}
    with tempfile.TemporaryDirectory(prefix="wokker-off-source-ci-") as d:
        target = Path(d) / "new"
        plan = mod.plan_for(raw, P.read_bytes(), before)
        receipt = mod.stage_sources(target, manifest, raw, P.read_bytes(), before, plan,
                                    check=lambda: before)
        mod.need(receipt["docker_unchanged"] is True and receipt["activation"] == "HOLD", "HOLD_CI_RECEIPT")
        for f in receipt["copied"]:
            path = target / f["component"] / f["commit"] / f["path"]
            mod.need(mod.digest(path.read_bytes()) == f["sha256"], "HOLD_CI_COPY")
        print("WOKKER_PINNED_PUBLIC_SOURCE_BUNDLE_CI_OK", len(receipt["copied"]), "FILES NO_DOCKER_NO_DB", flush=True)
