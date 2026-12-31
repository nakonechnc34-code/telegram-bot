"""Synthetic only: native TTY, old-proof preservation, actual PG17 grant."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import os
import pty
import select
import subprocess as sp
import sys
import tempfile
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parent))
import owner_identity_one_shot as o

# Actual native PTY confirmation, not input from environment or pipe.
def tty_case(answer,valid):
    pid,fd=pty.fork()
    if pid==0:
        try:
            now,raw=o.owner_consent("1"*64)
            doc=json.loads(raw)
            assert doc["checked_at"]==now and doc["answer"]==o.ANSWER
            os._exit(0)
        except BaseException:os._exit(78)
    received=b""
    for _ in range(100):
        if b"YES TWO CALLS" in received:break
        if select.select([fd],[],[],.1)[0]:received+=os.read(fd,4096)
    else:raise AssertionError("no actual TTY prompt")
    os.write(fd,answer.encode()+b"\n")
    _,status=os.waitpid(pid,0);os.close(fd)
    assert os.waitstatus_to_exitcode(status)==(0 if valid else 78)
tty_case("NO",False);tty_case(o.ANSWER,True)
print("NATIVE_OWNER_CONFIRMATION_EXACT_RESPONSE_OK")

now=datetime.now(timezone.utc)
with tempfile.TemporaryDirectory(dir="/dev/shm") as d, tempfile.TemporaryDirectory(dir="/dev/shm") as temp:
    p=Path(d);os.chown(p,o.UID,o.UID);p.chmod(0o700)
    stage=p/"stage";stage.mkdir(mode=0o700);os.chown(stage,o.UID,o.UID)
    bind=o.put(p/"binding",b"a"*64,o.UID)
    fp=dict(credential_fingerprint="b"*64,company_fingerprint="c"*64,binding_sha256=bind)
    o.put(p/"fingerprint.json",fp,o.UID)
    o.put(p/"provider-ca.pem",b"fixture PEM",0,0o444)
    a,rev=str(uuid4()),str(uuid4());expiry=(now-timedelta(minutes=1)).isoformat()
    common=dict(account=a,revision=rev,checked_at=(now-timedelta(minutes=11)).isoformat(),expires_at=expiry)
    recs=dict(cutover=dict(common),authority=dict(common,**fp),provider=dict(common,max_calls=2,
        exact_paths=["/api/v2/access_token","/api/inventory/v2/organizations/tree"]),gate=dict(common,database_oid=5))
    refs={}
    for k,obj in recs.items():refs[k]=dict(path="/qualification/"+k+".json",sha256=o.put(p/(k+".json"),obj,o.UID))
    recs["consent"]=dict(common,**{k+"_sha":ref["sha256"] for k,ref in refs.items()})
    refs["consent"]=dict(path="/qualification/consent.json",sha256=o.put(p/"consent.json",recs["consent"],o.UID))
    m=dict(account=a,revision=rev,mode="single_point_identity_only",expires_at=expiry,**refs,binding=dict(path="/qualification/binding",sha256=bind))
    arm=o.put(p/"manifest.json",m,o.UID)
    order=o.put(p/"relay-order.json",dict(arm_sha256=arm,max_connections=2,host="api-ru.iiko.services",port=443,expires_at=expiry),0,0o400)
    grant=o.put(p/"grant-review-only.sql",o.expected_grant(m,recs,fp),0,0o400)
    before=o.proof_snapshot(p);o.verify_manifest(p,arm,order,grant,True)
    new=Path(temp)/"new";o.copy_binding(p,new)
    assert o.proof_snapshot(p)==before and (new/"binding").stat().st_ino!=(p/"binding").stat().st_ino
    assert (new/"fingerprint.json").read_bytes()==(p/"fingerprint.json").read_bytes()
    try:o.verify_manifest(p,arm,order,"0"*64,True)
    except ValueError:pass
    else:raise AssertionError("wrong externally retained pin accepted")
print("OLD_PROOF_PRESERVED_BINDING_COPY_NO_NETWORK_OK")

name=sys.argv[1]
def db(sql,ok=True):
    if isinstance(sql,str):sql=sql.encode()
    result=sp.run(["docker","exec","-i",name,"psql","-XAtq","-U","postgres","-d","wokker_iiko_qualification","-v","ON_ERROR_STOP=1"],input=sql,capture_output=True)
    assert (result.returncode==0)==ok,(result.returncode,result.stderr.decode())
    return result.stdout
oid=int(db("SELECT oid::int8 FROM pg_database WHERE datname=current_database()").strip())
a,rev=str(uuid4()),str(uuid4())
m=dict(account=a,revision=rev,expires_at=(now+timedelta(minutes=4)).isoformat())
rec=dict(gate=dict(database_oid=oid));fp=dict(credential_fingerprint="d"*64)
counts="SELECT (SELECT count(*) FROM wokker_iiko_admission.account),(SELECT count(*) FROM wokker_iiko_admission.method),(SELECT count(*) FROM wokker_iiko_admission.attempt)"
assert db(counts).strip()==b"0|0|0"
db(o.expected_grant(m,dict(gate=dict(database_oid=oid+1)),fp),False)
assert db(counts).strip()==b"0|0|0"
db(o.expected_grant(dict(m,expires_at=(now-timedelta(seconds=1)).isoformat()),rec,fp),False)
assert db(counts).strip()==b"0|0|0"
grant=o.expected_grant(m,rec,fp)
assert db(grant).strip()==b""
assert db(counts).strip()==b"1|4|0"
db(grant,False)
assert db(counts).strip()==b"1|4|0"
print("PG17_FIXED_ATOMIC_GRANT_ONCE_WRONG_OID_EXPIRED_REPLAY_DENIED")
