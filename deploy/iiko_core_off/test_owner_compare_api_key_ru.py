"""Actual readonly mounts, native UID10011 hidden TTY; entirely synthetic."""
from pathlib import Path
import hashlib
import hmac
import json
import os
import pty
import select
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import termios

UID=10011
VALUES=dict(appId="fixture-app",clientSecret="fixture-client",apiKey="ABCDefgh1234ijklQRSTuvwx5678YZab")
BIND="2a"*32
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C"}
HERE=Path(__file__).parent.resolve()
def enc(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def put(p,b,owner,mode):
    p.write_bytes(b);os.chown(p,owner,owner);p.chmod(mode);return sha(b)
def command(*a):sp.run([str(x) for x in a],check=True,stdout=sp.PIPE,stderr=sp.PIPE)
def args(pin):
    return ["setpriv","--reuid=10011","--regid=10011","--clear-groups",sys.executable,"-I","-B",str(script),"--api-key",pin]
def run(pin,value,expect=0):
    pid,master=pty.fork()
    if pid==0:os.execve("/usr/bin/setpriv",args(pin),ENV)
    data=b""
    def until(marker):
        nonlocal data
        for _ in range(100):
            if marker in data:return
            if select.select([master],[],[],.1)[0]:
                try:data+=os.read(master,65536)
                except OSError:break
        assert marker in data,"missing fixed comparison marker"
    try:
        until(b"API Key (hidden, Enter = compare; Ctrl+C = cancel):")
        assert "Ввод скрыт".encode() in data
        assert not termios.tcgetattr(master)[3]&termios.ECHO
        os.write(master,value.encode()+b"\n" if value is not None else b"\x03")
        until(b"OWNER_API_KEY_COMPARE_ONLY_NO_PROVIDER_NO_DATABASE" if expect==0 else b"OWNER_API_KEY_COMPARE_RU_HOLD_NO_PROVIDER_NO_DATABASE")
        while select.select([master],[],[],.1)[0]:
            try:data+=os.read(master,65536)
            except OSError:break
        assert all(v.encode() not in data for v in VALUES.values()) and BIND.encode() not in data
        if value and value.strip():assert value.strip().encode() not in data
        assert b"COMPARE ONLY:" not in data
    finally:
        _,status=os.waitpid(pid,0);os.close(master)
    assert os.waitstatus_to_exitcode(status)==expect
    return data
assert os.geteuid()==0
with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    p=Path(d);p.chmod(0o755)
    original=p/"owner_compare_iiko_identity.py";script=p/"owner_compare_api_key_ru.py"
    for f in (original,script):shutil.copyfile(HERE/f.name,f);f.chmod(0o444)
    cred=p/"credentials.json";fp=p/"fingerprint.json"
    put(cred,enc(dict(binding=BIND,credentials=VALUES)),UID,0o400)
    f=dict(binding_sha256=sha(BIND.encode()),
        credential_fingerprint=hmac.new(BIND.encode(),enc(VALUES),hashlib.sha256).hexdigest(),
        company_fingerprint=hmac.new(BIND.encode(),b"iiko-company-key-v1\0"+VALUES["apiKey"].encode(),hashlib.sha256).hexdigest())
    pin=put(fp,enc(f),UID,0o600)
    command("mkdir","-p","/vault","/proof","/verified")
    for folder in ("/vault","/proof","/verified"):command("mount","-t","tmpfs","tmpfs",folder)
    for src,dst in ((cred,"/vault/credentials.json"),(fp,"/proof/fingerprint.json"),(original,"/verified/owner_compare_iiko_identity.py")):
        Path(dst).touch();command("mount","--bind",src,dst);command("mount","-o","remount,bind,ro",dst)
    command("mount","-t","tmpfs","tmpfs","/run")
    if Path("/var/lib/postgresql/data").exists():command("mount","-t","tmpfs","tmpfs","/var/lib/postgresql")
    before=cred.read_bytes(),fp.read_bytes()
    matches=run(pin,"  "+VALUES["apiKey"]+"  ")
    assert b"API_KEY_MATCH STORED_32_PRINTABLE_ASCII=1 SUPPLIED_32_PRINTABLE_ASCII=1 TRIM_CHANGED=1 CASE_ONLY_MATCH=0 STORED_LEGACY_SHORT=0" in matches
    mismatch=run(pin,VALUES["apiKey"].swapcase())
    assert b"API_KEY_MISMATCH STORED_32_PRINTABLE_ASCII=1 SUPPLIED_32_PRINTABLE_ASCII=1 TRIM_CHANGED=0 CASE_ONLY_MATCH=1" in mismatch
    invalid=run(pin,"wrong-fixture-value")
    assert b"API_KEY_MISMATCH" in invalid and b"SUPPLIED_32_PRINTABLE_ASCII=0" in invalid and b"CASE_ONLY_MATCH=0" in invalid
    run(pin,None,78);run(pin,"",78)
    r=sp.run(args("f"*64),env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.STDOUT,timeout=10)
    assert r.returncode==78 and r.stdout==b"OWNER_API_KEY_COMPARE_RU_HOLD_NO_PROVIDER_NO_DATABASE\n"
    assert (cred.read_bytes(),fp.read_bytes())==before
    print("OWNER_API_KEY_RU_ONE_HIDDEN_RO_HMAC_CASE_TRIM_FLAGS_NO_WRITE_OK")
