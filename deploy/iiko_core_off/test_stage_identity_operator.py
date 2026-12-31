"""Synthetic pins/config/gate parser checks, no Docker or network action."""
from pathlib import Path
import tempfile
import json
import shutil
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import stage_identity_operator as prep
source=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as d:
    p=Path(d);p.chmod(0o755)
    for name in prep.PINS:
        dest=p/name;shutil.copyfile(source/name,dest);dest.chmod(0o444)
    prep.source(p,False)
    (p/"identity_only.py").chmod(0o644)
    try: prep.source(p,False)
    except ValueError:pass
    else:raise AssertionError("writable input accepted")
prep.gate_values(b"170012|t|t|5|0|0|0|0", b"1|2|999")
for g,s in ((b"170011|t|t|5|0|0|0|0",b"1|2|999"),(b"170012|t|t|5|0|0|1|0",b"1|2|999"),
            (b"170012|t|t|5|0|0|0|0",b"1|2|0")):
    try:prep.gate_values(g,s)
    except ValueError:pass
    else:raise AssertionError("nonempty/invalid gate accepted")
print("PINNED_OPERATOR_STAGE_INPUT_CHECKS_OK_NO_NETWORK_NO_DB")
