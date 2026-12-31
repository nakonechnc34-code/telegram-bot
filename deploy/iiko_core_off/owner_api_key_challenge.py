"""One-time owner cross-host API-key challenge, same pinned RO vault."""
import hashlib
import hmac
import os
from pathlib import Path
import re
import stat
import sys
import types

SOURCE="/verified/owner_compare_iiko_identity.py"
SOURCE_SHA="1ec6d9d52d739e047a714bcaeeee45cf139a93207a8d6af610bf1f0000be38a2"
DOMAIN=b"wokker-api-key-compare-v1\0"
def need(ok):
    if not ok:raise ValueError("HOLD")
def source():
    p=Path(SOURCE);need(p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=65536)
        data=f.read(65537)
    need(0<len(data)<=65536 and hashlib.sha256(data).hexdigest()==SOURCE_SHA)
    m=types.ModuleType("verified_compare");m.__file__=str(p);exec(compile(data,str(p),"exec"),m.__dict__)
    m.readonly_file(p);return m
def response(key,nonce):
    need(type(key) is str and len(key)==32 and key.isascii() and all(33<=ord(c)<127 for c in key))
    need(re.fullmatch("[a-f0-9]{64}",nonce))
    return hmac.new(key.encode("ascii"),DOMAIN+bytes.fromhex(nonce),hashlib.sha256).hexdigest()
def compare(nonce,proof,fp):
    need(re.fullmatch("[a-f0-9]{64}",nonce) and re.fullmatch("[a-f0-9]{64}",proof))
    m=source();m.environment();values=m.vault(fp)
    try:matched=hmac.compare_digest(response(values["apiKey"],nonce),proof)
    finally:values.clear()
    print("API_KEY_CHALLENGE_MATCH" if matched else "API_KEY_CHALLENGE_MISMATCH",flush=True)
def main(args):
    if not args:print("API_KEY_CHALLENGE_OFF_NO_PROVIDER_NO_DATABASE");return 0
    try:
        need(len(args)==4 and args[0]=="--compare");compare(*args[1:]);return 0
    except BaseException:print("API_KEY_CHALLENGE_HOLD_NO_PROVIDER_NO_DATABASE",flush=True);return 78
if __name__=="__main__":sys.exit(main(sys.argv[1:]))
