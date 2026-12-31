"""Cross-host exact fixture proof; pinned #996 read-only actual Linux mounts."""
from pathlib import Path
import hashlib
import hmac
import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
UID=10011
VALUES=dict(appId="fixture-app",clientSecret="fixture-client",apiKey="ABCDefgh1234ijklQRSTuvwx5678YZab")
BIND="2a"*32
NONCE="ab"*32
EXPECTED="e06a80715f21b972088e679456281a4c990079bd418c96ac70d1b55cb313990d"
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C"}
HERE=Path(__file__).parent.resolve()
def enc(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def put(p,b,owner,mode):
    p.write_bytes(b);os.chown(p,owner,owner);p.chmod(mode);return sha(b)
def command(*a):sp.run([str(x) for x in a],check=True,stdout=sp.PIPE,stderr=sp.PIPE)
assert os.geteuid()==0
with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    p=Path(d);p.chmod(0o755)
    original=p/"owner_compare_iiko_identity.py";script=p/"owner_api_key_challenge.py"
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
    def run(nonce,proof,fppin,rc,marker):
        x=sp.run(["setpriv","--reuid=10011","--regid=10011","--clear-groups",sys.executable,"-I","-B",str(script),"--compare",nonce,proof,fppin],
            env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.STDOUT,timeout=10)
        assert x.returncode==rc and x.stdout==marker.encode()+b"\n"
    run(NONCE,EXPECTED,pin,0,"API_KEY_CHALLENGE_MATCH")
    run("bc"*32,EXPECTED,pin,0,"API_KEY_CHALLENGE_MISMATCH")
    run(NONCE,"f"*64,pin,0,"API_KEY_CHALLENGE_MISMATCH")
    run(NONCE,EXPECTED,"f"*64,78,"API_KEY_CHALLENGE_HOLD_NO_PROVIDER_NO_DATABASE")
    assert (cred.read_bytes(),fp.read_bytes())==before
    print("API_KEY_CHALLENGE_FIXED_RESPONSE_RO_HMAC_NO_EXPECTED_DIGEST_NO_WRITE_OK")
