"""Offline fixture checks before Docker (no application imports)."""
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('stage',HERE/'stage_images.py')
stage=importlib.util.module_from_spec(spec);spec.loader.exec_module(stage)

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        parent=Path(d);parent.chmod(0o700)
        state=parent/"stage"
        source=Path(sys.argv[1])
        files=stage.files_from_archive(HERE/"read-source.tar.gz")
        assert len(files)==280
        for role in stage.ROLES:
            assert f"overlays/{role}/{role}_peer.py" in files
            tree=ast.parse(files[f"overlays/{role}/{role}_peer.py"])
            assert any(n.name=="serve" for n in ast.walk(tree) if isinstance(n,ast.AsyncFunctionDef))
        ctx=stage.context(state,source)
        profile=json.loads((state/"compose.OFF.json").read_bytes())
        assert len(profile["services"])==3
        for role,svc in profile["services"].items():
            assert svc["network_mode"]=="none" and svc["pull_policy"]=="never" and svc["read_only"]
            assert not {"ports","volumes","environment","env_file","build","networks","depends_on"} & svc.keys()
            assert svc["entrypoint"][-1]=="/opt/reader-off/guard.py"
            assert (ctx/(role+".Dockerfile")).read_text().count("ENTRYPOINT")==1
        assert not (state/"receipt.json").exists(), "no build receipt before actual image inspection"
        try:stage.context(state,source)
        except FileExistsError:pass
        else:raise AssertionError("existing stage dir replaced")
    print("THREE_READER_CONTEXT_AND_SCOPE_OFF_OK")
