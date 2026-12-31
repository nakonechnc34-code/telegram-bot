"""Synthetic only: check fast operator guards and exact collector command."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
import tempfile
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import refresh_identity_operator as r

now=datetime.now(timezone.utc)
t=now.isoformat()
assert r.fresh_times(t,t,t)
for bad in ((now-timedelta(minutes=6)).isoformat(), (now+timedelta(minutes=1)).isoformat()):
    try:r.fresh_times(t,t,bad)
    except ValueError:pass
    else:raise AssertionError("invalid owner proof")
try:r.refresh({},t,"1"*64,t,"2"*64,t,"3"*64,"not-approved")
except ValueError:pass
else:raise AssertionError("unapproved refresh")
class Fixture:
    SOCKET="fixture-socket"
calls=[]
def stub(args,**kw):
    calls.append((args,kw));return type("Result",(),{"returncode":0})()
with tempfile.TemporaryDirectory() as d:
    c=dict(work=d,bridge=d,proof=d)
    with patch.object(r,"setup_gate",return_value=(Fixture,{"collector":"sha256:"+"a"*64},"fixture",None,None)),patch.object(r.sp,"run",stub):
        assert r.collector(c,"--preflight","1"*64)==0
        assert r.collector(c,"--armed","1"*64,Path(d)/"egress")==0
for args,kw in calls:
    assert args[args.index("--network")+1]=="none"
    assert "--privileged" not in args and "--read-only" in args
    assert "--log-driver" in args and args[args.index("--log-driver")+1]=="none"
    assert "--publish" not in args and "docker.sock,dst" not in " ".join(args)
assert not any("dst=/egress" in a for a in calls[0][0])
assert any("dst=/egress,readonly" in a for a in calls[1][0])
print("REFRESH_TTL_ATTESTATION_AND_PINNED_COLLECTOR_ARGV_OK")
