"""Native PTY synthetic hidden input and actual atomic UID-only file semantics."""
from pathlib import Path
import os
import pty
import select
import stat
import tempfile
import sys
import hashlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import credential_provision_fixture as f
from utils import iiko_shared_admission as admission
from scripts import check_iiko_sales_access as access

assert os.geteuid()==0
os.environ[f.FIXTURE_FLAG]="1"
fp=admission.credential_fingerprint(f.FIX_VALUES,f.FIX_BIND)
cp=admission.company_key_fingerprint(f.FIX_VALUES["apiKey"],f.FIX_BIND)

def directory(d):
    p=Path(d);os.chown(p,0,f.UID);p.chmod(0o750);return p

with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    p=directory(d)
    wrong=dict(f.FIX_VALUES,apiKey="fixture-wrong")
    try:f.fixture_write(p,wrong,fp,cp)
    except ValueError:pass
    else:raise AssertionError("incorrect credential match")
    assert not list(p.iterdir())
    pid,master=pty.fork()
    if pid==0:
        try:f.owner_fixture(p,fp,cp);os._exit(0)
        except BaseException:os._exit(78)
    received=b""
    try:
        for field,_ in access.CREDENTIALS:
            prompt=(field+" (hidden): ").encode()
            for _ in range(100):
                if prompt in received:break
                if select.select([master],[],[],.1)[0]:received+=os.read(master,4096)
            else:raise AssertionError("missing hidden fixture prompt")
            os.write(master,f.FIX_VALUES[field].encode()+b"\n")
        for _ in range(100):
            if b"SYNTHETIC_CREDENTIAL_MATCH_ATOMIC_0400_OK" in received:break
            if select.select([master],[],[],.1)[0]:
                try:received+=os.read(master,4096)
                except OSError:break
        assert b"SYNTHETIC_CREDENTIAL_MATCH_ATOMIC_0400_OK" in received
        assert all(v.encode() not in received for v in f.FIX_VALUES.values())
    finally:
        os.close(master);_,status=os.waitpid(pid,0)
        assert os.waitstatus_to_exitcode(status)==0
    file=p/"credentials.json";before=file.stat()
    assert before.st_uid==f.UID and before.st_gid==f.UID and stat.S_IMODE(before.st_mode)==0o400 and before.st_nlink==1
    pin=hashlib.sha256(file.read_bytes()).hexdigest()
    for uid,allowed in ((f.UID,True),(65534,False)):
        pid=os.fork()
        if pid==0:
            try:
                os.setgroups([]);os.setgid(uid);os.setuid(uid)
                with file.open("rb") as src:src.read(1)
                os._exit(0 if allowed else 1)
            except PermissionError:os._exit(1 if allowed else 0)
        _,status=os.waitpid(pid,0);assert os.waitstatus_to_exitcode(status)==0
    try:f.fixture_write(p,dict(f.FIX_VALUES),fp,cp)
    except FileExistsError:pass
    else:raise AssertionError("overwrite accepted")
    assert file.stat().st_ino==before.st_ino and hashlib.sha256(file.read_bytes()).hexdigest()==pin
    assert {q.name for q in p.iterdir()}=={"credentials.json"}

with tempfile.TemporaryDirectory(dir="/dev/shm") as d,tempfile.TemporaryDirectory() as o:
    p=directory(d);victim=Path(o)/"fixture";victim.write_bytes(b"untouched")
    (p/"credentials.json").symlink_to(victim)
    try:f.fixture_write(p,dict(f.FIX_VALUES),fp,cp)
    except FileExistsError:pass
    else:raise AssertionError("symlink accepted")
    assert victim.read_bytes()==b"untouched" and (p/"credentials.json").is_symlink()
print("SYNTHETIC_NATIVE_HIDDEN_ONCE_HMAC_UID0400_ATOMIC_NO_OVERWRITE_OK")
