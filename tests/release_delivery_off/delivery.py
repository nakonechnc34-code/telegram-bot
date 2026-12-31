"""Synthetic pull-only signed delivery contract. No remote transport or deployment adapter."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import tempfile

REPO="nakonechnc34-code/telegram-bot"
ENVIRONMENT="synthetic-off"
MODULE="orders"
PROFILE="SYNTHETIC_ORDERS_READ_ONLY"
MAX_ARTIFACT=1024**3
KEYS=("builder","approver","revoker")
HEX40=re.compile(r"[a-f0-9]{40}")
HEX64=re.compile(r"[a-f0-9]{64}")
ID=re.compile(r"[a-z0-9-]{8,80}")

class Hold(ValueError):pass

def need(ok,why):
    if not ok:raise Hold(why)

def sha(data):return hashlib.sha256(data).hexdigest()

def canonical(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def parse(raw):
    def pairs(items):
        result={}
        for k,v in items:
            need(k not in result,"DUPLICATE_FIELD");result[k]=v
        return result
    try:
        value=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(Hold("NONFINITE")))
        need(type(value) is dict and canonical(value)==raw,"NONCANONICAL")
        return value
    except (UnicodeError,TypeError,ValueError,RecursionError) as e:
        if isinstance(e,Hold):raise
        raise Hold("MALFORMED") from None

def exact(value,fields):
    need(type(value) is dict and set(value)==set(fields),"FIELDS")

def hex40(s):return type(s) is str and bool(HEX40.fullmatch(s))
def hex64(s):return type(s) is str and bool(HEX64.fullmatch(s))
def identity(s):return type(s) is str and bool(ID.fullmatch(s))
def integer(n,lo=0,hi=2**63-1):return type(n) is int and lo<=n<=hi

def timeframe(data,now,ttl):
    need(integer(data["issued_at"]) and integer(data["expires_at"]) and
         data["issued_at"]<=now<data["expires_at"] and
         0<data["expires_at"]-data["issued_at"]<=ttl,"EXPIRED_OR_FUTURE")

def dirfd(path,*,private=False):
    path=Path(path)
    need(path.is_absolute() and path.resolve()==path,"DIRECTORY_PATH")
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    info=os.fstat(fd)
    if private:
        need(info.st_uid==os.geteuid() and info.st_mode&0o077==0,"STATE_MODE")
    else:
        need(info.st_uid==0 and info.st_mode&0o022==0,"TRUST_OR_INBOX_MODE")
    return fd

def source(directory,name,limit):
    # Fixed basename chosen by code, never a path from the signed manifest.
    need(type(name) is str and "/" not in name and name not in ("",".",".."),"FILENAME")
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=directory)
    info=os.fstat(fd)
    if not (stat.S_ISREG(info.st_mode) and info.st_nlink==1 and 0<info.st_size<=limit
            and info.st_uid==0 and info.st_mode&0o022==0):
        os.close(fd);raise Hold("DELIVERY_FILE")
    return os.fdopen(fd,"rb"),info

def unchanged(stream,before):
    after=os.fstat(stream.fileno())
    need((after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns)==
         (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns),"DELIVERY_CHANGED")

def read(directory,name,limit):
    with_source,info=source(directory,name,limit)
    with with_source as stream:
        raw=stream.read(limit+1)
        need(len(raw)==info.st_size,"DELIVERY_LENGTH");unchanged(stream,info)
        return raw

def fsync_dir(path):
    fd=os.open(path,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def verify(key,raw,sig,state):
    need(len(sig)==64,"SIGNATURE_SIZE")
    with tempfile.TemporaryDirectory(prefix="verify-",dir=state) as d:
        path=Path(d)
        for name,value in (("pub",key),("claim",raw),("sig",sig)):
            (path/name).write_bytes(value)
        result=sp.run(["/usr/bin/openssl","pkeyutl","-verify","-pubin","-inkey",str(path/"pub"),"-rawin",
                       "-in",str(path/"claim"),"-sigfile",str(path/"sig")],
            env={"PATH":"/usr/bin:/bin","LC_ALL":"C"},stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=8)
        need(result.returncode==0,"SIGNATURE")

@dataclass(frozen=True)
class Verified:
    approval_id:str
    sequence:int
    base_sha:str
    base_config_id:str
    base_artifact_sha256:str
    source_sha:str
    config_id:str
    artifact_sha256:str
    artifact_size:int
    build_digest:str
    approval_digest:str
    expires_at:int

class Pull:
    def __init__(self,inbox,trust,state,target,pins):
        need(identity(target) and type(pins) is dict and set(pins)==set(KEYS)
             and all(hex64(p) for p in pins.values()) and len(set(pins.values()))==3,"TRUST_PINS")
        self.state=Path(state);self.target=target;self.pins=pins
        fd=dirfd(self.state,private=True);os.close(fd)
        self.inbox=dirfd(inbox)
        try:
            t=dirfd(trust)
            try:self.keys={k:read(t,k+".pub",4096) for k in KEYS}
            finally:os.close(t)
            need(all(sha(self.keys[k])==pins[k] for k in KEYS),"KEY_PIN")
        except BaseException:
            os.close(self.inbox);raise
    def close(self):os.close(self.inbox)
    def signed(self,name,key):
        raw=read(self.inbox,name+".json",64*1024)
        sig=read(self.inbox,name+".sig",64)
        verify(self.keys[key],raw,sig,self.state)
        return parse(raw),sha(raw)
    def revocation(self,now,journal):
        r,digest=self.signed("revocations","revoker")
        exact(r,("schema","target","generation","issued_at","expires_at","approval_ids","artifact_hashes","key_hashes"))
        need(r["schema"]=="revocations/v1" and r["target"]==self.target and integer(r["generation"],1),"REVOCATION_SCOPE")
        timeframe(r,now,120)
        for key,predicate in (("approval_ids",identity),("artifact_hashes",hex64),("key_hashes",hex64)):
            values=r[key]
            need(type(values) is list and len(values)<=512 and all(predicate(v) for v in values)
                 and values==sorted(set(values)),"REVOCATION_LIST")
        # Persist latest signed generation even when subsequent release is denied.
        journal.observe_revocations(r["generation"],digest,now,{k:r[k] for k in ("approval_ids","artifact_hashes","key_hashes")})
        need(not set(r["key_hashes"]).intersection(self.pins.values()),"KEY_REVOKED")
        return r
    def claims(self,now,journal):
        rev=self.revocation(now,journal)
        journal.check_current_revocation(rev)
        b,bhash=self.signed("build","builder")
        exact(b,("schema","repository","environment","module","source_sha","config_id","artifact_sha256",
                 "artifact_size","profile","profile_checks_sha256"))
        need(b["schema"]=="build/v1" and b["repository"]==REPO and b["environment"]==ENVIRONMENT
             and b["module"]==MODULE and b["profile"]==PROFILE and hex40(b["source_sha"])
             and hex64(b["config_id"]) and hex64(b["artifact_sha256"])
             and integer(b["artifact_size"],1,MAX_ARTIFACT) and hex64(b["profile_checks_sha256"]),"BUILD_SCOPE")
        a,ahash=self.signed("approval","approver")
        exact(a,("schema","repository","environment","target","module","action","approval_id","sequence",
                 "base_sha","base_config_id","base_artifact_sha256","source_sha","config_id","artifact_sha256","build_digest","issued_at","expires_at"))
        need(a["schema"]=="approval/v1" and a["repository"]==REPO and a["environment"]==ENVIRONMENT
             and a["target"]==self.target and a["module"]==MODULE and a["action"]=="activate"
             and identity(a["approval_id"]) and integer(a["sequence"],1) and hex40(a["base_sha"])
             and hex64(a["base_config_id"]) and hex64(a["base_artifact_sha256"])
             and a["base_sha"]!=b["source_sha"] and a["source_sha"]==b["source_sha"]
             and a["config_id"]==b["config_id"] and a["artifact_sha256"]==b["artifact_sha256"]
             and a["build_digest"]==bhash,"APPROVAL_BINDING")
        timeframe(a,now,300)
        need(a["approval_id"] not in rev["approval_ids"] and b["artifact_sha256"] not in rev["artifact_hashes"],"APPROVAL_REVOKED")
        return Verified(a["approval_id"],a["sequence"],a["base_sha"],a["base_config_id"],a["base_artifact_sha256"],
                        b["source_sha"],b["config_id"],
                        b["artifact_sha256"],b["artifact_size"],bhash,ahash,a["expires_at"])
    def stage(self,claim):
        # Stream exact same opened regular FD into private state; never execute,
        # extract, trust a provider filename, or use a mutable inbox file.
        artifact=self.state/("artifact-"+claim.artifact_sha256)
        fd,tmp=tempfile.mkstemp(prefix="artifact-stage-",dir=self.state)
        tmp=Path(tmp)
        try:
            with os.fdopen(fd,"wb") as out:
                stream,info=source(self.inbox,"artifact.bin",MAX_ARTIFACT)
                with stream:
                    need(info.st_size==claim.artifact_size,"ARTIFACT_SIZE")
                    h=hashlib.sha256();total=0
                    while chunk:=stream.read(1024**2):
                        total+=len(chunk);need(total<=claim.artifact_size,"ARTIFACT_SIZE")
                        h.update(chunk);out.write(chunk)
                    unchanged(stream,info)
                    need(total==claim.artifact_size and h.hexdigest()==claim.artifact_sha256,"ARTIFACT_DIGEST")
                out.flush();os.fsync(out.fileno())
            os.replace(tmp,artifact);fsync_dir(self.state)
            self.check_staged(claim)
        finally:
            tmp.unlink(missing_ok=True)
        return artifact
    def check_staged(self,claim):
        path=self.state/("artifact-"+claim.artifact_sha256)
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
        with os.fdopen(fd,"rb") as stream:
            info=os.fstat(stream.fileno())
            need(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1
                 and info.st_mode&0o077==0 and info.st_size==claim.artifact_size,"STAGED_FILE")
            need(hashlib.file_digest(stream,"sha256").hexdigest()==claim.artifact_sha256,"STAGED_DIGEST")
            unchanged(stream,info)
        return path
