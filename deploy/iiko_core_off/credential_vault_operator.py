"""Owner-only one-time credential vault provision. Default OFF; no DB/provider.
Requires a real, independently pinned LUKS2 ext4 mount and closed network ns.
"""
import ctypes
from datetime import datetime, timezone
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
from uuid import UUID,uuid4

UID=10011
TARGET="iiko-credential-vault"
STAGE_PREFIX=".iiko-credential-stage-"
FIELDS=("appId","clientSecret","apiKey")
ANSWER="SAVE EXISTING IIKO KEY"
PROMPT=("This stores the three EXISTING authorized iiko app credentials and binding on the mounted "
        "encrypted LUKS2 disk for the dedicated collector only. Online privileged root can still "
        "read them. No provider request, grant, deployment or authorization to use them follows. "
        "Owner: enter SAVE EXISTING IIKO KEY to approve this one-time persistent storage: ")

def need(ok):
    if not ok: raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(v):u=UUID(v);need(str(u)==v and u.int!=0);return v
def mode(s):return stat.S_IMODE(s.st_mode)
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def encoded(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def canonical(v):
    p=Path(v)
    need(p.is_absolute() and p!=Path("/") and p.resolve()==p and re.fullmatch(r"/[A-Za-z0-9_.\-/]+",str(p)))
    return p
def exact(obj,keys):
    need(type(obj) is dict and set(obj)==set(keys.split()))

def file(dirfd,name,owner,limit,expected=None):
    need(re.fullmatch(r"[a-z.]+",name))
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=dirfd)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==owner and s.st_gid==owner and s.st_nlink==1
             and mode(s) in (0o400,0o600) and 0<s.st_size<=limit
             and s.st_dev==os.fstat(dirfd).st_dev)
        b=f.read(limit+1)
    need(0<len(b)<=limit and (expected is None or hmac.compare_digest(sha(b),pin(expected))))
    return b

def mount_record(p,fs):
    dev=p.stat().st_dev
    number=f"{os.major(dev)}:{os.minor(dev)}"
    matches=[]; same_dev=[]
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        left,right=line.split(" - ",1)
        fields=left.split();rest=right.split()
        if fields[2]==number:same_dev.append(fields)
        if fields[4]==str(p):
            matches.append((fields,rest))
    need(len(matches)==1 and (fs!="ext4" or len(same_dev)==1))
    fields,rest=matches[0]
    need(fields[2]==number and fields[3]=="/" and "rw" in fields[5].split(",") and rest[0]==fs)
    return number

def vault_fd(v,expected_uuid):
    p=canonical(v)
    need(re.fullmatch("[a-f0-9]{32}",expected_uuid) is not None)
    for d in (p,*p.parents):
        st=d.stat()
        need(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and not mode(st)&0o022)
    dev=mount_record(p,"ext4")
    dm=(Path("/sys/dev/block")/dev/"dm/uuid").read_text().strip()
    need(re.fullmatch(r"CRYPT-LUKS2-"+expected_uuid+r"-[A-Za-z0-9_.+\-]+",dm) is not None)
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    need(os.fstat(fd).st_dev==p.stat().st_dev and os.fstat(fd).st_ino==p.stat().st_ino)
    return fd

def clean(fd):
    need(TARGET not in os.listdir(fd) and not any(n.startswith(STAGE_PREFIX) for n in os.listdir(fd)))

def environment():
    need(os.geteuid()==0 and os.getegid()==0 and {name for _,name in socket.if_nameindex()}=={"lo"}
         and len(Path("/proc/swaps").read_text().splitlines())==1 and sys.flags.isolated and sys.flags.dont_write_bytecode)
    need(not(set(os.environ)-{"PATH","LANG","LC_ALL","TERM"}))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    need(resource.getrlimit(resource.RLIMIT_CORE)==(0,0))
    # Linux process may not be dumped/ptraced by non-privileged same-user
    # processes. Online privileged host root is still explicitly trusted.
    libc=ctypes.CDLL(None,use_errno=True)
    need(libc.prctl(4,0,0,0,0)==0 and libc.prctl(3,0,0,0,0)==0)
    os.umask(0o077)

def read_proof(directory,arm_sha,fp_sha):
    p=canonical(directory)
    st=p.stat()
    need(p.parent==Path("/dev/shm") and stat.S_ISDIR(st.st_mode) and st.st_uid==UID
         and st.st_gid==UID and mode(st)==0o700 and st.st_dev==Path("/dev/shm").stat().st_dev)
    mount_record(Path("/dev/shm"),"tmpfs")
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        need(os.fstat(fd).st_dev==st.st_dev and os.fstat(fd).st_ino==st.st_ino)
        arm=decode(file(fd,"manifest.json",UID,65536,arm_sha))
        exact(arm,"version mode account revision card expires_at cutover authority provider gate consent binding state_dir")
        need(arm["version"]==1 and arm["mode"]=="single_point_identity_only")
        uid(arm["account"]);uid(arm["revision"])
        exact(arm["authority"],"path sha256")
        need(arm["authority"]["path"]=="/qualification/authority.json")
        authority=decode(file(fd,"authority.json",UID,65536,arm["authority"]["sha256"]))
        need(authority["account"]==arm["account"] and authority["revision"]==arm["revision"]
             and all(authority[k] is True for k in ("company_owner","app_authorized","identity_scope_verified")))
        fp=decode(file(fd,"fingerprint.json",UID,4096,fp_sha))
        exact(fp,"credential_fingerprint company_fingerprint binding_sha256")
        need(all(pin(v)==authority[k] for k,v in fp.items()))
        exact(arm["binding"],"path sha256")
        need(arm["binding"]=={"path":"/qualification/binding","sha256":fp["binding_sha256"]})
        binding=file(fd,"binding",UID,128,fp["binding_sha256"]).decode("ascii")
        need(re.fullmatch("[a-f0-9]{64}",binding) is not None)
        return arm,fp,binding
    finally:os.close(fd)

def valid(values):
    return type(values) is dict and set(values)==set(FIELDS) and all(type(v) is str and v.isascii()
        and 1<=len(v)<=4096 and all(33<=ord(c)<127 for c in v) for v in values.values())

def verify(values,fp,binding):
    need(valid(values))
    # Exact original #920 credential_fingerprint and company_key_fingerprint
    # canonical HMAC formulas (for the same existing binding, no new grant).
    key=binding.encode()
    cred=hmac.new(key,encoded(values),hashlib.sha256).hexdigest()
    company=hmac.new(key,b"iiko-company-key-v1\0"+values["apiKey"].encode(),hashlib.sha256).hexdigest()
    need(hmac.compare_digest(cred,fp["credential_fingerprint"])
         and hmac.compare_digest(company,fp["company_fingerprint"]))

def owner():
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.tcgetpgrp(tty.fileno())==os.getpgrp() and os.isatty(tty.fileno()) and os.isatty(out.fileno()))
        out.write(PROMPT);out.flush()
        need(tty.readline(128).strip()==ANSWER)
        with warnings.catch_warnings():
            warnings.simplefilter("error",getpass.GetPassWarning)
            values={name:getpass.getpass(name+" (hidden): ",stream=sys.stderr) for name in FIELDS}
    need(valid(values))
    return values,datetime.now(timezone.utc).isoformat()

def write(fd,name,raw,owner,permissions):
    f=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
    with os.fdopen(f,"wb") as w:
        w.write(raw);w.flush();os.fsync(w.fileno())
        os.fchown(w.fileno(),owner,owner);os.fchmod(w.fileno(),permissions);os.fsync(w.fileno())

def publish_no_replace(parent,values,binding,receipt):
    clean(parent)
    stage=STAGE_PREFIX+uuid4().hex
    os.mkdir(stage,0o700,dir_fd=parent)
    sfd=os.open(stage,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent)
    pfd=None
    try:
        os.mkdir("publish",0o700,dir_fd=sfd)
        pfd=os.open("publish",os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=sfd)
        write(pfd,"credentials.json",encoded({"binding":binding,"credentials":values}),UID,0o400)
        write(pfd,"receipt.json",encoded(receipt),0,0o600)
        os.fchown(pfd,0,UID);os.fchmod(pfd,0o750);os.fsync(pfd);os.fsync(sfd)
        # Entire directory is invisible to collector during preparation.
        # Linux renameat2(RENAME_NOREPLACE) is atomic and refuses *any*
        # preexisting target, including an empty directory or symlink.
        lib=ctypes.CDLL(None,use_errno=True)
        rename=lib.renameat2
        rename.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
        rename.restype=ctypes.c_int
        need(rename(sfd,b"publish",parent,TARGET.encode(),1)==0)
        os.fsync(parent)
    finally:
        if pfd is not None:os.close(pfd)
        # Once published, inner path is absent. On an ordinary prepublish
        # failure clear only our own protected staging; never touch target.
        if "publish" in os.listdir(sfd):
            inner=os.open("publish",os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=sfd)
            try:
                for n in os.listdir(inner):os.unlink(n,dir_fd=inner)
                os.fsync(inner)
            finally:os.close(inner)
            os.rmdir("publish",dir_fd=sfd)
        os.fsync(sfd);os.close(sfd)
        os.rmdir(stage,dir_fd=parent);os.fsync(parent)

def run(command,vault,expected_uuid,proof,arm_pin,fp_pin):
    environment()
    fd=vault_fd(vault,expected_uuid)
    try:
        clean(fd)
        old,fp,binding=read_proof(proof,pin(arm_pin),pin(fp_pin))
        if command=="--check":
            print("CREDENTIAL_VAULT_LUKS2_MATCHED_PRIOR_OFF_NO_PROVIDER_NO_DATABASE",flush=True);return
        need(command=="--provision")
        values,when=owner()
        try:
            # Recheck the independently pinned original material and
            # protected device after owner entry, before any file is written.
            need(read_proof(proof,arm_pin,fp_pin)==(old,fp,binding))
            other=vault_fd(vault,expected_uuid)
            try:need((os.fstat(other).st_dev,os.fstat(other).st_ino)==(os.fstat(fd).st_dev,os.fstat(fd).st_ino))
            finally:os.close(other)
            verify(values,fp,binding)
            receipt=dict(version=1,approved_at=when,action="owner_one_time_encrypted_credential_storage_only",
                         prior_arm_sha256=arm_pin,prior_fingerprint_sha256=fp_pin,prompt_sha256=sha(PROMPT.encode()),
                         explicit_owner_storage_consent=True,provider_calls=0,grants_created=0)
            publish_no_replace(fd,values,binding,receipt)
        finally:values.clear()
        print("CREDENTIAL_VAULT_OWNER_MATCH_ATOMIC_0400_OK_OFF_NO_PROVIDER_NO_DATABASE",flush=True)
    finally:os.close(fd)

if __name__=="__main__":
    if len(sys.argv)==1:print("CREDENTIAL_VAULT_OFF_NO_PROVIDER_NO_DATABASE");raise SystemExit(0)
    try:
        need(len(sys.argv)==7 and sys.argv[1] in ("--check","--provision"))
        run(*sys.argv[1:])
    except BaseException:
        # Never surface an exception, path, input value, trace or digest.
        print("CREDENTIAL_VAULT_HOLD_RETAIN_PROTECTED_STATE_NO_PROVIDER",flush=True)
        raise SystemExit(78) from None
