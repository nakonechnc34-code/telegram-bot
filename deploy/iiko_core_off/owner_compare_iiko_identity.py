"""Owner-only comparison of independently sourced old values, no provider.
Default OFF. Never print, export, update, store or return credential values.
"""
import ctypes
import getpass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import resource
import socket
import stat
import sys
import warnings

UID=10011
VAULT="/vault/credentials.json"
FP="/proof/fingerprint.json"
FIELDS=("appId","clientSecret","apiKey")
LABEL={"appId":"APP_ID","apiKey":"API_KEY"}
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def decode(raw):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(raw,object_pairs_hook=pairs)
def encoded(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def canonical(p):p=Path(p);need(p.is_absolute() and p.resolve()==p);return p
def readonly_file(p):
    p=canonical(p)
    rows=[l.split(" - ",1)[0].split() for l in Path("/proc/self/mountinfo").read_text().splitlines()]
    match=[r for r in rows if r[4]==str(p)]
    need(len(match)==1 and "ro" in match[0][5].split(",") and os.statvfs(p).f_flag&os.ST_RDONLY)
def private(p,permissions,n):
    readonly_file(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid==m.st_gid==UID and m.st_nlink==1 and stat.S_IMODE(m.st_mode) in permissions and 0<m.st_size<=n)
        b=f.read(n+1)
    need(0<len(b)<=n);return b
def vault(fp_pin):
    need(re.fullmatch("[a-f0-9]{64}",fp_pin))
    raw=private(FP,(0o400,0o600),4096);need(sha(raw)==fp_pin)
    fp=decode(raw);need(set(fp)=={"binding_sha256","credential_fingerprint","company_fingerprint"})
    for val in fp.values():need(type(val) is str and re.fullmatch("[a-f0-9]{64}",val))
    raw=private(VAULT,(0o400,),16384);doc=decode(raw);del raw
    need(set(doc)=={"binding","credentials"})
    values,binding=doc["credentials"],doc["binding"]
    need(type(binding) is str and re.fullmatch("[a-f0-9]{64}",binding) and sha(binding.encode())==fp["binding_sha256"])
    need(type(values) is dict and set(values)==set(FIELDS) and all(type(x) is str and x.isascii()
         and 1<=len(x)<=4096 and all(33<=ord(c)<127 for c in x) for x in values.values()))
    key=binding.encode();del doc,binding
    need(hmac.compare_digest(hmac.new(key,encoded(values),hashlib.sha256).hexdigest(),fp["credential_fingerprint"])
         and hmac.compare_digest(hmac.new(key,b"iiko-company-key-v1\0"+values["apiKey"].encode(),hashlib.sha256).hexdigest(),fp["company_fingerprint"]))
    return values

def environment():
    need(os.geteuid()==os.getegid()==UID and {n for _,n in socket.if_nameindex()}=={"lo"}
         and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1
         and not Path("/var/run/docker.sock").exists() and not Path("/var/lib/postgresql/data").exists()
         and not Path("/run/postgresql/.s.PGSQL.5432").exists()
         and not(set(os.environ)-{"PATH","LANG","LC_ALL","TERM"}))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));need(ctypes.CDLL(None,use_errno=True).prctl(4,0,0,0,0)==0)
    os.umask(0o077)

def compare(mode,fp_pin):
    environment()
    fields={"--app-id":("appId",),"--api-key":("apiKey",),"--both":("appId","apiKey")}[mode]
    values=vault(fp_pin)
    try:
        need(all(os.isatty(n) for n in (0,1,2)))
        with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
            need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
            out.write("Compare existing appId/API key from independent verified developer/iikoWeb source only. Do not enter a client secret; no rotation. Type COMPARE ONLY: ");out.flush()
            need(tty.readline(128).strip()=="COMPARE ONLY")
            with warnings.catch_warnings():
                warnings.simplefilter("error",getpass.GetPassWarning)
                markers=[]
                for name in fields:
                    # Exact legacy environment normalization, never retain input.
                    supplied=getpass.getpass(name+" (independent original; hidden): ",stream=sys.stderr).strip()
                    need(0<len(supplied)<=4096)
                    same=hmac.compare_digest(supplied.encode("utf-8"),values[name].encode("ascii"))
                    del supplied
                    markers.append(LABEL[name]+("_MATCH" if same else "_MISMATCH"))
        print("OWNER_COMPARISON_ONLY_NO_PROVIDER_NO_DATABASE "+" ".join(markers),flush=True)
    finally:values.clear()
if __name__=="__main__":
    if len(sys.argv)==1:print("OWNER_CREDENTIAL_COMPARE_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:
            need(len(sys.argv)==3 and sys.argv[1] in ("--app-id","--api-key","--both"))
            compare(*sys.argv[1:])
        except BaseException:print("OWNER_CREDENTIAL_COMPARE_HOLD_NO_PROVIDER_NO_DATABASE",flush=True);raise SystemExit(78) from None
