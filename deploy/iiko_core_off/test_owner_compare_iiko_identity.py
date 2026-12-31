"""Fixture-only readonly per-file binds, native hidden owner comparison."""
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

UID=10011
VALUES=dict(appId="fixture-app",clientSecret="fixture-client",apiKey="fixture-key")
BIND="2a"*32
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C"}
HERE=Path(__file__).resolve().parents[1]
def enc(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def put(p,b,owner,mode):
    p.write_bytes(b);os.chown(p,owner,owner);p.chmod(mode);return sha(b)
def command(*a):sp.run([str(x) for x in a],check=True,stdout=sp.PIPE,stderr=sp.PIPE)
def args(mode,pin):
    return ["setpriv","--reuid=10011","--regid=10011","--clear-groups",sys.executable,"-I","-B",str(script),mode,pin]
def run(mode,pin,values,consent=True,expected=False):
    pid,master=pty.fork()
    if pid==0:os.execve("/usr/bin/setpriv",args(mode,pin),ENV)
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
        until(b"Type COMPARE ONLY:")
        os.write(master,b"COMPARE ONLY\n" if consent else b"NO\n")
        if consent:
            for field,value in values.items():
                until((field+" (independent original; hidden): ").encode())
                os.write(master,value.encode()+b"\n")
            until(b"OWNER_COMPARISON_ONLY_NO_PROVIDER_NO_DATABASE")
        else:until(b"OWNER_CREDENTIAL_COMPARE_HOLD_NO_PROVIDER_NO_DATABASE")
        while select.select([master],[],[],.1)[0]:
            try:data+=os.read(master,65536)
            except OSError:break
        assert all(v.encode() not in data for v in VALUES.values()) and BIND.encode() not in data
        assert b"clientSecret (independent original; hidden)" not in data
    finally:
        _,status=os.waitpid(pid,0);os.close(master)
    return os.waitstatus_to_exitcode(status),data
assert os.geteuid()==0
with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    p=Path(d);p.chmod(0o755)
    script=p/"owner_compare_iiko_identity.py";shutil.copyfile(HERE/script.name,script);script.chmod(0o444)
    cred=p/"credentials.json";fp=p/"fingerprint.json"
    put(cred,enc(dict(binding=BIND,credentials=VALUES)),UID,0o400)
    f=dict(binding_sha256=sha(BIND.encode()),
           credential_fingerprint=hmac.new(BIND.encode(),enc(VALUES),hashlib.sha256).hexdigest(),
           company_fingerprint=hmac.new(BIND.encode(),b"iiko-company-key-v1\0"+VALUES["apiKey"].encode(),hashlib.sha256).hexdigest())
    pin=put(fp,enc(f),UID,0o600)
    command("mkdir","-p","/vault","/proof")
    command("mount","-t","tmpfs","tmpfs","/vault");command("mount","-t","tmpfs","tmpfs","/proof")
    for src,dst in ((cred,"/vault/credentials.json"),(fp,"/proof/fingerprint.json")):
        Path(dst).touch();command("mount","--bind",src,dst);command("mount","-o","remount,bind,ro",dst)
    command("mount","-t","tmpfs","tmpfs","/run")
    if Path("/var/lib/postgresql/data").exists():command("mount","-t","tmpfs","tmpfs","/var/lib/postgresql")
    before=cred.read_bytes(),fp.read_bytes()
    rc,data=run("--both",pin,dict(appId="  "+VALUES["appId"]+"  ",apiKey="not-original"),True)
    assert rc==0 and b"APP_ID_MATCH API_KEY_MISMATCH" in data and b"not-original" not in data
    rc,data=run("--api-key",pin,dict(apiKey=VALUES["apiKey"]),True)
    assert rc==0 and b"API_KEY_MATCH" in data
    rc,data=run("--app-id",pin,{},False);assert rc==78
    p2=sp.run(args("--both","f"*64),env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.STDOUT,timeout=10)
    assert p2.returncode==78 and p2.stdout==b"OWNER_CREDENTIAL_COMPARE_HOLD_NO_PROVIDER_NO_DATABASE\n"
    assert (cred.read_bytes(),fp.read_bytes())==before
    print("OWNER_APPID_APIKEY_COMPARISON_LEGACY_STRIP_NO_SECRET_PROMPT_NO_WRITE_OK")
