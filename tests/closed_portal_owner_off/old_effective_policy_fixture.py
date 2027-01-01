"""Root-local synthetic receipt negatives; no provider, actual Git or DB."""
import importlib.util
import os
from pathlib import Path
import tempfile
import json

root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("policy",root/"deploy/closed_portal_owner_off/attest_old_effective_policy.py")
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
assert os.geteuid()==0
def hold(f):
    try:f()
    except (ValueError,OSError):return
    raise AssertionError("Expected HOLD")
hold(lambda:p.receipt(False))
hold(lambda:p.receipt(True,"\n"))
r=p.receipt(True,"synthetic-only")
assert len(r["source_blob_pins"])==11 and len(r["raw_presence"])==6
assert all(x=="ABSENT_VERIFIED_ALL_PAGES" for x in r["raw_presence"].values())
assert r["normalized_effective"]=={k:0 for k in p.NAMES}
assert r["raw_explicit_zero_claim"] is False and r["actual_live_process_snapshot"] is False
assert r["fresh_owner_authority"] is False and r["approval_for_new_native_role_plan"] is False and r["activation"]=="HOLD"
with tempfile.TemporaryDirectory() as d:
    path=Path(d)/"receipt.json";p.save(path,r)
    assert path.stat().st_mode&0o777==0o600
    assert json.loads(path.read_text())==r
    hold(lambda:p.save(path,r))
    bad=Path(d)/"open";bad.mkdir(mode=0o755)
    hold(lambda:p.save(bad/"x.json",r))
    link=Path(d)/"symlink";link.symlink_to(path)
    hold(lambda:p.save(link,r))
print("OLD_EFFECTIVE_POLICY_ABSENCE_NORMALIZATION_PRIVATE_RECEIPT_NEGATIVES_OK")
