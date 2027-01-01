"""Synthetic-only new baseline parsing/attestation; no VPS or DB."""
import importlib.util
from pathlib import Path
root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("chain",root/"deploy/closed_portal_owner_off/review_requalified_owner.py")
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)
def hold(fn):
    try:fn()
    except c.p.Hold:return
    raise AssertionError("Expected HOLD")
keys=list(c.MAP)
vals=["a"*64,"b"*64,"c"*64,"d"*64,c.p.ROUTINES]
raw=("\n".join([c.REQUAL_OK]+[k+"|"+v for k,v in zip(keys,vals)]+[c.REQUAL_HOLD])+"\n").encode()
assert c.parse_new(raw)==dict(zip(c.MAP.values(),vals))
hold(lambda:c.parse_new(raw.replace(c.p.ROUTINES.encode(),b"f"*64)))
hold(lambda:c.parse_new(raw.replace(c.REQUAL_HOLD.encode(),c.REQUAL_OK.encode())))
hold(lambda:c.parse_new(raw.replace(keys[1].encode(),keys[0].encode())))
assert c.prior_attestation("approved fixture","completion fixture",True)["new_source_derived_review"] is True
hold(lambda:c.prior_attestation("approved fixture","completion fixture",False))
hold(lambda:c.prior_attestation("same","same",True))
print("REQUALIFIED_OWNER_CHAIN_NO_HISTORIC_SELF_PIN_NEGATIVES_OK")
