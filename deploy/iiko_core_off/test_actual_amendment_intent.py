"""Fixture-only atomic durable intent precedes amendment, no overwrite."""
from pathlib import Path
import json
import os
import stat
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import actual_alternative_authority_amendment as a
import vault_continuation_operator as o
assert os.geteuid()==0
with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    p=Path(d);fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        data=dict(fixture=True,prior_sha256="1"*64,second_sha256="2"*64,commit_sql_sha256="3"*64,provider_calls=0)
        target,h=a.intent_publish(o,fd,p,data)
        assert target.name==a.TARGET and stat.S_IMODE(target.stat().st_mode)==0o700
        f=target/"intent.json";assert stat.S_IMODE(f.stat().st_mode)==0o400 and a.sha(f.read_bytes())==h and json.loads(f.read_bytes())==data
        before=f.stat().st_ino
        try:a.intent_publish(o,fd,p,data)
        except ValueError:pass
        else:raise AssertionError("intent replay accepted")
        assert f.stat().st_ino==before and a.sha(f.read_bytes())==h
        assert {x.name for x in p.iterdir()}=={a.TARGET}
        print("ACTUAL_AMENDMENT_DURABLE_INTENT_NO_OVERWRITE_OK")
    finally:os.close(fd)
