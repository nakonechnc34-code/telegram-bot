"""Synthetic-only integration of actual owner operator on disposable LUKS2."""
from pathlib import Path
import hashlib
import hmac
import json
import os
import pty
import select
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4

SCRIPT=Path(__file__).with_name("credential_vault_operator.py")
MOUNT=Path(sys.argv[1]);DM_UUID=sys.argv[2]
UID=10011
VALUES={"appId":"fixture-app-value","clientSecret":"fixture-client-value","apiKey":"fixture-key-value"}
BIND="2a"*32
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C"}
def enc(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def sha(v):return hashlib.sha256(v).hexdigest()
def mode(s):return stat.S_IMODE(s.st_mode)
def cmd(operation,proof,arm,fp,dev=DM_UUID,mount=MOUNT):
    return [sys.executable,"-I","-B",str(SCRIPT),operation,str(mount),dev,str(proof),arm,fp]
def execute(a):
    p=subprocess.run(a,env=ENV,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=10)
    return p.returncode,p.stdout
def put(p,b):
    p.write_bytes(b);os.chown(p,UID,UID);p.chmod(0o600);return sha(b)
def assert_off():
    assert not (MOUNT/"iiko-credential-vault").exists()
    assert not any(p.name.startswith(".iiko-credential-stage-") for p in MOUNT.iterdir())

def owner(args,values=None,consent=True):
    pid,fd=pty.fork()
    if pid==0:os.execve(args[0],args,ENV)
    data=b""
    def until(marker):
        nonlocal data
        for _ in range(100):
            if marker in data:return
            if select.select([fd],[],[],.1)[0]:
                try:data+=os.read(fd,65536)
                except OSError:break
        assert marker in data,"missing fixed operator marker"
    try:
        until(b"SAVE EXISTING IIKO KEY to approve")
        os.write(fd,b"SAVE EXISTING IIKO KEY\n" if consent else b"NO\n")
        if consent:
            for field in ("appId","clientSecret","apiKey"):
                until((field+" (hidden): ").encode())
                os.write(fd,values[field].encode()+b"\n")
        until(b"OK_OFF_NO_PROVIDER_NO_DATABASE" if consent and values==VALUES else b"HOLD_RETAIN_PROTECTED_STATE_NO_PROVIDER")
        assert all(v.encode() not in data for v in VALUES.values())
        if consent:assert all(v.encode() not in data for v in values.values())
    finally:
        _,status=os.waitpid(pid,0);os.close(fd)
    return os.waitstatus_to_exitcode(status),data

def as_uid(uid,path,allow):
    p=os.fork()
    if p==0:
        try:
            os.setgroups([]);os.setgid(uid);os.setuid(uid)
            with path.open("rb") as f:f.read(1)
            os._exit(0 if allow else 1)
        except PermissionError:os._exit(1 if allow else 0)
    _,status=os.waitpid(p,0);assert os.waitstatus_to_exitcode(status)==0

assert execute([sys.executable,"-I","-B",str(SCRIPT)])==(0,b"CREDENTIAL_VAULT_OFF_NO_PROVIDER_NO_DATABASE\n")
with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    p=Path(d);os.chown(p,UID,UID);p.chmod(0o700)
    account,revision=str(uuid4()),str(uuid4())
    fp=dict(credential_fingerprint=hmac.new(BIND.encode(),enc(VALUES),hashlib.sha256).hexdigest(),
            company_fingerprint=hmac.new(BIND.encode(),b"iiko-company-key-v1\0"+VALUES["apiKey"].encode(),hashlib.sha256).hexdigest(),
            binding_sha256=put(p/"binding",BIND.encode()))
    fp_pin=put(p/"fingerprint.json",enc(fp))
    authority=dict(account=account,revision=revision,company_owner=True,app_authorized=True,identity_scope_verified=True,**fp)
    auth_pin=put(p/"authority.json",enc(authority))
    arm=dict(version=1,mode="single_point_identity_only",account=account,revision=revision,card={},expires_at="expired",
         cutover={},authority=dict(path="/qualification/authority.json",sha256=auth_pin),provider={},gate={},consent={},
         binding=dict(path="/qualification/binding",sha256=fp["binding_sha256"]),state_dir="/fixture")
    arm_pin=put(p/"manifest.json",enc(arm))
    check=cmd("--check",p,arm_pin,fp_pin)
    admin=cmd("--provision",p,arm_pin,fp_pin)
    ok=b"CREDENTIAL_VAULT_LUKS2_MATCHED_PRIOR_OFF_NO_PROVIDER_NO_DATABASE"
    hold=b"CREDENTIAL_VAULT_HOLD_RETAIN_PROTECTED_STATE_NO_PROVIDER\n"
    assert execute(check)==(0,ok+b"\n")
    assert execute(cmd("--check",p,arm_pin,fp_pin,dev="3b"*16))==(78,hold)
    assert execute(cmd("--check",p,arm_pin,fp_pin,mount=Path("/dev/shm")))==(78,hold)
    assert execute(cmd("--check",p,"f"*64,fp_pin))==(78,hold)
    assert execute(cmd("--check",p,arm_pin,"f"*64))==(78,hold)
    put(p/"binding",b"1c"*32)
    assert execute(check)==(78,hold)
    put(p/"binding",BIND.encode())
    assert execute(admin)==(78,hold)
    assert_off()
    assert owner(admin,consent=False)[0]==78
    assert_off()
    wrong=dict(VALUES,apiKey="fixture-wrong-value")
    assert owner(admin,wrong)[0]==78
    assert_off()
    print("OFF_LUKS2_DEVICE_PROOF_HMAC_AND_NATIVE_REFUSAL_OK",flush=True)
    target=MOUNT/"iiko-credential-vault"
    target.symlink_to(p)
    assert execute(check)==(78,hold) and target.is_symlink()
    target.unlink()
    target.mkdir()
    assert execute(check)==(78,hold) and not list(target.iterdir())
    target.rmdir()
    residue=MOUNT/".iiko-credential-stage-interrupted";residue.mkdir()
    assert execute(check)==(78,hold) and residue.is_dir()
    residue.rmdir()
    assert_off()
    assert owner(admin,VALUES)[0]==0
    f=target/"credentials.json";r=target/"receipt.json"
    assert target.stat().st_uid==0 and target.stat().st_gid==UID and mode(target.stat())==0o750
    assert f.stat().st_uid==f.stat().st_gid==UID and mode(f.stat())==0o400 and f.stat().st_nlink==1
    assert r.stat().st_uid==r.stat().st_gid==0 and mode(r.stat())==0o600 and r.stat().st_nlink==1
    assert f.stat().st_dev==MOUNT.stat().st_dev
    assert json.loads(f.read_bytes())==dict(binding=BIND,credentials=VALUES)
    receipt=json.loads(r.read_bytes())
    assert receipt["prior_arm_sha256"]==arm_pin and receipt["prior_fingerprint_sha256"]==fp_pin and receipt["provider_calls"]==receipt["grants_created"]==0 and receipt["explicit_owner_storage_consent"] is True
    assert all(v.encode() not in r.read_bytes() for v in VALUES.values()) and BIND.encode() not in r.read_bytes()
    as_uid(UID,f,True);as_uid(65534,f,False);as_uid(UID,r,False)
    before=f.stat();original=f.read_bytes()
    assert execute(admin)==(78,hold) and f.stat().st_ino==before.st_ino and f.read_bytes()==original
    assert sorted(x.name for x in target.iterdir())==["credentials.json","receipt.json"]
    assert not any(q.name.startswith(".iiko-credential-stage-") for q in MOUNT.iterdir())
print("LUKS2_OWNER_ONE_TIME_HIDDEN_ATOMIC_BINDING_UID0400_NO_OVERWRITE_OK")
