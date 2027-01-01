"""Synthetic-only source extraction, immutable wheel/compose guard checks."""
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import stage as s

def must_hold(fn):
    try:fn()
    except (ValueError,AssertionError):return
    raise AssertionError("Expected HOLD")
def main(rev):
    assert os.geteuid()==0
    with tempfile.TemporaryDirectory() as d:
        parent=Path(d);parent.chmod(0o700);dest=parent/"source"
        s.source_stage(rev,dest);sourcepin=s.sha((dest/"source-receipt.json").read_bytes())
        files=s.source_check(rev,dest,sourcepin)
        assert all(not x.endswith(".sql") and ".env" not in x.split("/") for x in files)
        assert "app/app.py" in files and "app/utils/native_owner_pilot.py" in files
        assert not any(n.startswith(("app/database/","app/migrations/","app/uploads/")) for n in files)
        (dest/"app/app.py").write_bytes(b"synthetic tamper")
        must_hold(lambda:s.source_check(rev,dest,sourcepin))
        print("PORTAL_SOURCE_EXACT_AND_TAMPER_HOLD_OK")
        w=parent/"fixture-wheels";w.mkdir(mode=0o700);rows=[]
        for x in json.loads((s.HERE/"versions.json").read_bytes())["packages"]:
            n=x["name"].replace("-","_")+"-"+x["version"]+"-py3-none-any.whl"
            # Not real wheels, just metadata/integrity unit-test bytes.
            b=("SYNTHETIC-"+n).encode();(w/n).write_bytes(b)
            rows.append(dict(x,filename=n,sha256=s.sha(b),size=len(b)))
        m=parent/"fixture-review.json";m.write_bytes(s.enc(dict(format="reviewed-offline-cp311-linux-x86_64-wheels-v1",
            source_commit=s.APP_SOURCE,independent_wheel_review_sha256="b"*64,wheels=rows)));m.chmod(0o600)
        pin=s.sha(m.read_bytes());_,got,_=s.wheels(w,m,pin);assert len(got)==len(rows)
        f=w/rows[0]["filename"];f.write_bytes(b"tamper");must_hold(lambda:s.wheels(w,m,pin))
        f.write_bytes(("SYNTHETIC-"+f.name).encode());must_hold(lambda:s.wheels(w,m,"0"*64))
        tag="wokker-portal-staged-off:"+rev[:12];p=s.compose_profile(tag);s.compose_check(p,tag);p["services"]["portal"]["ports"]=["443:443"]
        must_hold(lambda:s.compose_check(p,tag))
        for args,expected in ((["--off"],0),([],78),(["app.py"],78)):
            p=sp.run([sys.executable,"-I","-B",str(s.HERE/"guard.py"),*args],capture_output=True,env=s.ENV)
            assert p.returncode==expected
        print("PORTAL_WHEEL_METADATA_TAMPER_AND_PUBLIC_PORT_HOLD_OFF_GUARD_OK")
if __name__=="__main__":main(sys.argv[1])
