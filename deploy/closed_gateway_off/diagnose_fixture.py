"""Exercise immutable original reviewer, no Docker daemon or application."""
import tempfile
from pathlib import Path
import subprocess as sp
import sys
import os
HERE=Path(__file__).resolve().parent
def run(src,root):
    return sp.run([sys.executable,"-I","-B",str(HERE/"diagnose.py"),str(src),"--review",str(root),*["a"*64]*5],
       text=True,capture_output=True,timeout=10,env={"PATH":os.environ["PATH"]})
def main():
    with tempfile.TemporaryDirectory(prefix="synthetic-gateway-diagnostic-") as d:
        base=Path(d);src=base/"review.py";src.write_bytes((HERE/"review.py").read_bytes());src.chmod(0o600)
        # Real unchanged source main and missing manifest produce original HOLD.
        r=run(src,base)
        assert r.returncode==78 and "GATEWAY_RECEIPT_REVIEW_HOLD_NO_START" in r.stdout
        assert "SOURCE_MANIFEST:FileNotFoundError" in r.stdout and str(base) not in r.stdout and not r.stderr
        # Wrong public manifest bytes cause same original HOLD / exact phase.
        (base/"manifest.json").write_text("fixture");(base/"manifest.json").chmod(0o600)
        r=run(src,base)
        assert r.returncode==78 and "FILE_SHA_PIN:ValueError" in r.stdout and "SOURCE_MANIFEST:ValueError" in r.stdout
        assert "fixture" not in r.stdout and str(base) not in r.stdout and not r.stderr
        # No execution if any byte of original review changed.
        src.write_text("raise RuntimeError('not executed')")
        r=run(src,base)
        assert r.returncode==78 and r.stdout=="GATEWAY_DIAGNOSTIC_SOURCE_PIN_HOLD\n" and not r.stderr
    print("GATEWAY_DIAGNOSTIC_ORIGINAL_PIN_AND_SAFE_PHASES_OK")
if __name__=="__main__":main()
