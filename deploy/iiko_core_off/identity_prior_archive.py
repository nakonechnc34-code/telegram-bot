"""Persist exact historical proof, NOT another copy of binding or credentials.
Offline root-only LUKS2 archive and isolated recovery of binding from vault.
"""
import ctypes
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import socket
import stat
import sys
from uuid import uuid4

UID=10011
TARGET="iiko-prior-evidence"
STAGE=".iiko-prior-stage-"
VAULT_SCRIPT_SHA="06d8bfe9502229ef3bb8d1e67afaaee4f6679b9c1be14dee2c58cc6d166168d0"
NAMES=("manifest.json","fingerprint.json","cutover.json","authority.json","provider.json","gate.json","consent.json")
DIAG="prior-diagnostic.json"
VAULT_FILE="/vault/credentials.json"
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def encoded(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def canonical(v):
    p=Path(v);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def mode(s):return stat.S_IMODE(s.st_mode)
def read(p,owner,expected=None,maxsize=65536):
    p=canonical(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid==m.st_gid==owner and m.st_nlink==1 and mode(m) in (0o400,0o600)
             and 0<m.st_size<=maxsize)
        b=f.read(maxsize+1)
    need(0<len(b)<=maxsize and (expected is None or sha(b)==pin(expected)));return b
def put(p,b,owner,permissions):
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as w:
        w.write(b);w.flush();os.fsync(w.fileno());os.fchown(w.fileno(),owner,owner);os.fchmod(w.fileno(),permissions);os.fsync(w.fileno())
def environment(identity):
    need(os.geteuid()==os.getegid()==identity and sys.flags.isolated and sys.flags.dont_write_bytecode
         and {n for _,n in socket.if_nameindex()}=={"lo"} and len(Path("/proc/swaps").read_text().splitlines())==1)
    need(not(set(os.environ)-{"PATH","LANG","LC_ALL","TERM"}))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    lib=ctypes.CDLL(None,use_errno=True);need(lib.prctl(4,0,0,0,0)==0)
    os.umask(0o077)
def vault_module(p):
    p=canonical(p);m=p.lstat()
    need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and not m.st_mode&0o022 and m.st_nlink==1 and sha(p.read_bytes())==VAULT_SCRIPT_SHA)
    spec=importlib.util.spec_from_file_location("verified_credential_vault",p);v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v);return v
def receipt(v,vault,armpin,fppin):
    directory=canonical(Path(vault)/v.TARGET);s=directory.stat()
    need(s.st_uid==0 and s.st_gid==UID and mode(s)==0o750 and directory.stat().st_dev==Path(vault).stat().st_dev
         and set(x.name for x in directory.iterdir())=={"credentials.json","receipt.json"})
    d=directory/"credentials.json";s=d.lstat()
    need(d.resolve()==d and stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==UID and mode(s)==0o400 and s.st_nlink==1)
    raw=read(directory/"receipt.json",0);r=decode(raw)
    need(r["action"]=="owner_one_time_encrypted_credential_storage_only" and r["prior_arm_sha256"]==armpin
         and r["prior_fingerprint_sha256"]==fppin and r["explicit_owner_storage_consent"] is True)
    return sha(raw)
def directory(p,owner):
    p=canonical(p);s=p.stat()
    need(stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==owner and mode(s)==0o700)
    return p
def verify_doc(arm,fp,raw):
    need(arm["version"]==1 and arm["mode"]=="single_point_identity_only"
         and arm["binding"]==dict(path="/qualification/binding",sha256=fp["binding_sha256"]))
    need(set(fp)=={"binding_sha256","credential_fingerprint","company_fingerprint"})
    for k,v in fp.items():pin(v)
    for k in ("cutover","authority","provider","gate","consent"):
        need(arm[k]==dict(path="/qualification/"+k+".json",sha256=sha(raw[k+".json"])))
        value=decode(raw[k+".json"])
        need(value["account"]==arm["account"] and value["revision"]==arm["revision"])
    auth=decode(raw["authority.json"])
    need(all(auth[k]==fp[k] for k in fp) and all(auth[k] is True for k in ("app_authorized","company_owner","identity_scope_verified")))
    consent=decode(raw["consent.json"]);need(all(consent[k+"_sha"]==arm[k]["sha256"] for k in ("cutover","authority","provider","gate")))
    d=decode(raw[DIAG])
    need(d["classification"]=="AUTH_CLASSIFIED_COMPLETE_NO_TREE_CLAIM_HOLD" and d["account_count"]==1
         and d["attempt_count"]==1 and d["method_count"]==4 and len(d["accounts"])==1
         and d["attempts"]==[dict(method="/api/v2/access_token",state="complete",limited_recorded=False,sales_lane=True,current_reservation=False)])
def rename_no_replace(parent,old,new):
    lib=ctypes.CDLL(None,use_errno=True)
    f=lib.renameat2;f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];f.restype=ctypes.c_int
    need(f(parent,old.encode(),parent,new.encode(),1)==0)
def retain(vpath,vault,luks,proof,armpin,fppin,diagpath,diagpin):
    environment(0);v=vault_module(vpath);parent=v.vault_fd(vault,luks)
    stage=None
    try:
        need(TARGET not in os.listdir(parent) and not any(n.startswith(STAGE) for n in os.listdir(parent)))
        proof=directory(proof,UID)
        arm,fp,_=v.read_proof(proof,pin(armpin),pin(fppin))
        raw={n:read(proof/n,UID) for n in NAMES}
        need(sha(raw["manifest.json"])==armpin and sha(raw["fingerprint.json"])==fppin)
        raw[DIAG]=read(diagpath,0,diagpin);verify_doc(arm,fp,raw)
        storepin=receipt(v,vault,armpin,fppin)
        index=encoded(dict(version=1,prior_arm_sha256=armpin,prior_fingerprint_sha256=fppin,diagnostic_sha256=diagpin,
            credential_storage_receipt_sha256=storepin,files={n:sha(b) for n,b in raw.items()},contains_no_binding_or_credentials=True))
        stage=STAGE+uuid4().hex;os.mkdir(stage,0o700,dir_fd=parent)
        d=Path(vault)/stage
        for n,b in raw.items():put(d/n,b,0,0o400)
        put(d/"index.json",index,0,0o400)
        fd=os.open(d,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
        rename_no_replace(parent,stage,TARGET);stage=None;os.fsync(parent)
        print("PRIOR_EVIDENCE_ENCRYPTED_PRESERVED_NO_DUPLICATE_BINDING "+sha(index),flush=True)
    finally:
        if stage is not None:
            p=Path(vault)/stage
            for n in p.iterdir():n.unlink()
            p.rmdir();os.fsync(parent)
        os.close(parent)
def restore(vpath,vault,luks,indexpin,newproof,newdiag):
    environment(0);v=vault_module(vpath);parent=v.vault_fd(vault,luks)
    try:
        archive=directory(Path(vault)/TARGET,0)
        need(set(p.name for p in archive.iterdir())==set(NAMES)|{DIAG,"index.json"})
        index=decode(read(archive/"index.json",0,indexpin))
        need(index["version"]==1 and index["contains_no_binding_or_credentials"] is True and set(index["files"])==set(NAMES)|{DIAG})
        raw={n:read(archive/n,0,h) for n,h in index["files"].items()}
        arm=decode(raw["manifest.json"]);fp=decode(raw["fingerprint.json"]);verify_doc(arm,fp,raw)
        need(index["prior_arm_sha256"]==sha(raw["manifest.json"]) and index["prior_fingerprint_sha256"]==sha(raw["fingerprint.json"])
             and index["diagnostic_sha256"]==sha(raw[DIAG])
             and receipt(v,vault,index["prior_arm_sha256"],index["prior_fingerprint_sha256"])==index["credential_storage_receipt_sha256"])
        newproof,newdiag=canonical(newproof),canonical(newdiag)
        need(newproof!=newdiag and newproof.parent==newdiag.parent==Path("/dev/shm")
             and not newproof.exists() and not newdiag.exists() and not newproof.is_symlink() and not newdiag.is_symlink())
        v.mount_record(Path("/dev/shm"),"tmpfs")
        newproof.mkdir(mode=0o700);os.chown(newproof,UID,UID)
        for n in NAMES:put(newproof/n,raw[n],UID,0o600)
        put(newdiag,raw[DIAG],0,0o600)
        print("PRIOR_EVIDENCE_RESTORED_PENDING_ISOLATED_BINDING_NO_PROVIDER",flush=True)
    finally:os.close(parent)
def extract(armpin,fppin):
    environment(UID)
    need(not Path("/var/run/docker.sock").exists() and not Path("/var/lib/postgresql/data").exists())
    proof=directory("/qualification",UID)
    need(set(p.name for p in proof.iterdir())==set(NAMES))
    rows=[l.split(" - ",1) for l in Path("/proc/self/mountinfo").read_text().splitlines()]
    local=[(a.split(),b.split()) for a,b in rows if a.split()[4]==str(proof)]
    need(len(local)==1 and local[0][1][0]=="tmpfs" and "rw" in local[0][0][5].split(","))
    arm=decode(read(proof/"manifest.json",UID,armpin));fp=decode(read(proof/"fingerprint.json",UID,fppin))
    need(arm["authority"]["path"]=="/qualification/authority.json"
         and arm["binding"]==dict(path="/qualification/binding",sha256=fp["binding_sha256"]))
    auth=decode(read(proof/"authority.json",UID,arm["authority"]["sha256"]))
    need(all(auth[k]==fp[k] for k in ("binding_sha256","credential_fingerprint","company_fingerprint")))
    p=Path(VAULT_FILE)
    rows=[l.split(" - ",1)[0].split() for l in Path("/proc/self/mountinfo").read_text().splitlines()]
    matches=[f for f in rows if f[4]==str(p)]
    need(len(matches)==1 and "ro" in matches[0][5].split(",") and os.statvfs(p).f_flag&os.ST_RDONLY
         and mode(p.lstat())==0o400)
    d=decode(read(p,UID,maxsize=16384));need(set(d)=={"binding","credentials"})
    values,binding=d["credentials"],d["binding"]
    need(type(binding) is str and re.fullmatch("[a-f0-9]{64}",binding) and sha(binding.encode())==fp["binding_sha256"]
         and type(values) is dict and set(values)=={"appId","clientSecret","apiKey"} and all(
             type(x) is str and x.isascii() and 1<=len(x)<=4096 and all(33<=ord(c)<127 for c in x) for x in values.values()))
    try:
        key=binding.encode()
        need(hmac.compare_digest(hmac.new(key,encoded(values),hashlib.sha256).hexdigest(),fp["credential_fingerprint"])
             and hmac.compare_digest(hmac.new(key,b"iiko-company-key-v1\0"+values["apiKey"].encode(),hashlib.sha256).hexdigest(),fp["company_fingerprint"]))
        put(proof/"binding",key,UID,0o600)
        print("ORIGINAL_BINDING_RECOVERED_IN_PRIVATE_TMPFS_NO_PROVIDER",flush=True)
    finally:values.clear()
if __name__=="__main__":
    if len(sys.argv)==1:print("PRIOR_EVIDENCE_ARCHIVE_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:
            if len(sys.argv)==10 and sys.argv[1]=="--retain":retain(*sys.argv[2:])
            elif len(sys.argv)==8 and sys.argv[1]=="--restore-proof":restore(*sys.argv[2:])
            elif len(sys.argv)==4 and sys.argv[1]=="--extract-binding":extract(*sys.argv[2:])
            else:raise ValueError("HOLD")
        except BaseException:print("PRIOR_EVIDENCE_HOLD_NO_PROVIDER_NO_DATABASE",flush=True);raise SystemExit(78) from None
