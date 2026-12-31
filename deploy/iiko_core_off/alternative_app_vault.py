"""Owner-only alternate app pair, reusing existing company key identity.
OFF, separate encrypted pair only, no database/provider/grant/rotation.
"""
import ctypes
from datetime import datetime,timezone,timedelta
import getpass
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
import warnings
from uuid import UUID,uuid4

UID=10011
TARGET="iiko-alternative-app-vault"
STAGE=".iiko-alternative-stage-"
ORIGINAL_SCRIPT_SHA="06d8bfe9502229ef3bb8d1e67afaaee4f6679b9c1be14dee2c58cc6d166168d0"
ANSWER="SAVE ALTERNATIVE APP SECRET"
PROMPT=("This stores only the independently verified existing alternative application ID and its "
        "existing client secret on LUKS2. The already stored company API key and binding remain "
        "unchanged, are reused in memory, and are not duplicated. Online privileged root can "
        "access the mounted volume. No active grant, provider request, scheduler, or key rotation. "
        "Owner: type SAVE ALTERNATIVE APP SECRET: ")
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def app(v):u=UUID(v);need(str(u)==v and u.int!=0);return v
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def encoded(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def canonical(v):p=Path(v);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def mode(s):return stat.S_IMODE(s.st_mode)
def private(p,owner,permissions,limit=65536,expected=None):
    p=canonical(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid==m.st_gid==owner and m.st_nlink==1 and mode(m) in permissions and 0<m.st_size<=limit)
        data=f.read(limit+1)
    need(0<len(data)<=limit and (expected is None or sha(data)==pin(expected)));return data

def module(p):
    p=canonical(p);m=p.lstat()
    need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and not m.st_mode&0o022 and m.st_nlink==1 and sha(p.read_bytes())==ORIGINAL_SCRIPT_SHA)
    spec=importlib.util.spec_from_file_location("verified_original_vault",p);v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v);return v

def original(v,vault,archive_pin):
    """Validate exact post400 archive and original storage metadata before
    decrypting old bundle into this no-network process's memory."""
    root=canonical(vault);archive=canonical(root/"iiko-auth400-evidence");s=archive.stat()
    need(s.st_uid==s.st_gid==0 and mode(s)==0o700 and s.st_dev==root.stat().st_dev)
    idx=decode(private(archive/"index.json",0,(0o400,),expected=archive_pin))
    need(idx["version"]==1 and idx["classification"]=="HOLD_AUTH_HTTP_400_NO_TREE" and idx["contains_no_binding_or_credentials"] is True)
    need(set(x.name for x in archive.iterdir())==set(idx["files"])|{"index.json"} and len(idx["files"])<=32)
    raw={}
    for n,h in idx["files"].items():
        need(re.fullmatch(r"[a-z0-9.\-]+",n) and n not in ("binding","credentials.json","relay-order.json"))
        raw[n]=private(archive/n,0,(0o400,),expected=h)
    diag=decode(raw["two-auth-diagnostic.json"]);pm=decode(raw["evidence-private-prior-proof.json"])
    need(diag["classification"]=="AUTH_HTTP_400_OBSERVED_TWO_COMPLETE_AUTH_NO_TREE_HOLD" and diag["complete_auth_count"]==2
         and diag["tree_count"]==0 and diag["prior_unchanged"] is True and diag["held"] is False
         and diag["reserved"] is False and diag["readonly"] is True and diag["phase_receipt_sha256"]==sha(raw["observed-phase.json"])
         and diag["old_prior_sha256"]==pm["prior_attempt_sha256"])
    for k in ("old_prior_sha256","new_attempt_sha256","initial_snapshot_sha256","current_snapshot_sha256"):pin(diag[k])
    need(diag["old_prior_sha256"]!=diag["new_attempt_sha256"] and diag["initial_snapshot_sha256"]!=diag["current_snapshot_sha256"])
    fp=decode(raw["proof-fingerprint.json"])
    need(set(fp)=={"binding_sha256","credential_fingerprint","company_fingerprint"})
    for val in fp.values():pin(val)
    arm=decode(raw["proof-manifest.json"])
    app(arm["account"]);app(arm["revision"])
    storage=canonical(root/v.TARGET);s=storage.stat()
    need(s.st_uid==0 and s.st_gid==UID and mode(s)==0o750 and s.st_dev==root.stat().st_dev
         and {n.name for n in storage.iterdir()}=={"credentials.json","receipt.json"})
    receipt=private(storage/"receipt.json",0,(0o600,0o400));rr=decode(receipt)
    need(rr["prior_arm_sha256"]==pm["prior_arm_sha256"] and rr["prior_fingerprint_sha256"]==sha(raw["proof-fingerprint.json"])
         and rr["action"]=="owner_one_time_encrypted_credential_storage_only" and rr["explicit_owner_storage_consent"] is True)
    # Read only exact original sealed bundle inside this root, closed
    # network namespace. The owner's old app/secret/key are never output.
    bundle=decode(private(storage/"credentials.json",UID,(0o400,),16384))
    need(set(bundle)=={"binding","credentials"})
    values,binding=bundle["credentials"],bundle["binding"];del bundle
    need(type(binding) is str and re.fullmatch("[a-f0-9]{64}",binding) and sha(binding.encode())==fp["binding_sha256"])
    v.verify(values,fp,binding)
    return values,binding,fp,arm,diag,sha(receipt)

def portal_receipt(p,h,archive_pin):
    d=decode(private(p,0,(0o400,0o600),expected=h))
    need(set(d)=={"version","checked_at","app_id","app_type","observed_status","portal_identity_verified","owner_sales_scope_attested",
                  "owner_same_company_key_attested","owner_prior_app_working_attested","post400_index_sha256","evidence_sha256"})
    t=datetime.fromisoformat(d["checked_at"]);now=datetime.now(timezone.utc)
    need(t.tzinfo is not None and t.utcoffset()==timedelta(0) and timedelta(0)<=now-t<=timedelta(hours=1)
         and d["version"]==1 and d["app_type"]=="server-to-server"
         and type(d["observed_status"]) is str and 0<len(d["observed_status"])<=100 and d["observed_status"].isprintable()
         and all(d[k] is True for k in ("portal_identity_verified","owner_sales_scope_attested","owner_same_company_key_attested","owner_prior_app_working_attested"))
         and d["post400_index_sha256"]==archive_pin)
    pin(d["evidence_sha256"]);app(d["app_id"]);return d

def owner():
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
        out.write(PROMPT);out.flush();need(tty.readline(128).strip()==ANSWER)
        with warnings.catch_warnings():
            warnings.simplefilter("error",getpass.GetPassWarning)
            secret=getpass.getpass("Existing alternative clientSecret (hidden; no reset): ",stream=sys.stderr).strip()
    need(secret and secret.isascii() and len(secret)<=4096 and all(33<=ord(c)<127 for c in secret))
    return secret,datetime.now(timezone.utc).isoformat()

def publish(v,parent,pair,receipt):
    need(TARGET not in os.listdir(parent) and not any(n.startswith(STAGE) for n in os.listdir(parent)))
    outer=STAGE+uuid4().hex;os.mkdir(outer,0o700,dir_fd=parent)
    sfd=os.open(outer,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent);pfd=None
    try:
        os.mkdir("publish",0o700,dir_fd=sfd);pfd=os.open("publish",os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=sfd)
        v.write(pfd,"alternate-app.json",encoded(pair),UID,0o400)
        v.write(pfd,"receipt.json",encoded(receipt),0,0o600)
        os.fchown(pfd,0,UID);os.fchmod(pfd,0o750);os.fsync(pfd);os.fsync(sfd)
        lib=ctypes.CDLL(None,use_errno=True);f=lib.renameat2
        f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];f.restype=ctypes.c_int
        need(f(sfd,b"publish",parent,TARGET.encode(),1)==0);os.fsync(parent)
    finally:
        if pfd is not None:os.close(pfd)
        if "publish" in os.listdir(sfd):
            inner=os.open("publish",os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=sfd)
            try:
                for n in os.listdir(inner):os.unlink(n,dir_fd=inner)
                os.fsync(inner)
            finally:os.close(inner)
            os.rmdir("publish",dir_fd=sfd)
        os.fsync(sfd);os.close(sfd);os.rmdir(outer,dir_fd=parent);os.fsync(parent)

def execute(mode,vscript,vault,luks,archive_pin,portal,portal_pin):
    v=module(vscript);v.environment();parent=v.vault_fd(vault,luks);values=None
    try:
        need(TARGET not in os.listdir(parent) and not any(n.startswith(STAGE) for n in os.listdir(parent)))
        a=portal_receipt(portal,pin(portal_pin),pin(archive_pin))
        values,binding,fp,arm,diag,original_receipt=original(v,vault,archive_pin)
        need(a["app_id"]!=values["appId"])
        if mode=="--check":
            print("ALTERNATIVE_DISTINCT_APP_SAME_COMPANY_ARCHIVE_OFF_NO_PROVIDER_NO_DATABASE",flush=True);return
        need(mode=="--provision")
        secret,when=owner()
        # Portal and old locked storage/phase proofs remain unchanged.
        need(portal_receipt(portal,portal_pin,archive_pin)==a)
        other,b2,f2,a2,d2,r2=original(v,vault,archive_pin)
        try:need((values,binding,fp,arm,diag,original_receipt)==(other,b2,f2,a2,d2,r2))
        finally:other.clear()
        need(not hmac.compare_digest(secret,values["clientSecret"]))
        pair=dict(appId=a["app_id"],clientSecret=secret)
        new=dict(pair,apiKey=values["apiKey"])
        key=binding.encode()
        newfp=hmac.new(key,encoded(new),hashlib.sha256).hexdigest()
        company=hmac.new(key,b"iiko-company-key-v1\0"+new["apiKey"].encode(),hashlib.sha256).hexdigest()
        need(hmac.compare_digest(company,fp["company_fingerprint"]) and newfp!=fp["credential_fingerprint"])
        receipt=dict(version=1,approved_at=when,action="owner_one_time_alternative_app_pair_prepared_off",
             portal_receipt_sha256=portal_pin,post400_index_sha256=archive_pin,original_storage_receipt_sha256=original_receipt,
             account=arm["account"],original_revision=arm["revision"],original_credential_fingerprint=fp["credential_fingerprint"],
             alternative_credential_fingerprint=newfp,company_fingerprint=company,binding_sha256=fp["binding_sha256"],
             original_app_id_sha256=sha(values["appId"].encode()),alternative_app_id_sha256=sha(pair["appId"].encode()),
             prior_attempt_sha256=diag["old_prior_sha256"],second_attempt_sha256=diag["new_attempt_sha256"],
             current_snapshot_sha256=diag["current_snapshot_sha256"],same_company_key=True,owner_storage_consent=True,
             provider_calls=0,grants_created=0,grants_amended=0)
        try:publish(v,parent,pair,receipt)
        finally:new.clear();pair.clear();del secret
        print("ALTERNATIVE_OWNER_PAIR_ATOMIC_SAME_COMPANY_OFF_NO_GRANT_NO_PROVIDER",flush=True)
    finally:
        if values is not None:values.clear()
        os.close(parent)

if __name__=="__main__":
    if len(sys.argv)==1:print("ALTERNATIVE_APP_VAULT_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:
            need(len(sys.argv)==8 and sys.argv[1] in ("--check","--provision"))
            execute(*sys.argv[1:])
        except BaseException:print("ALTERNATIVE_APP_VAULT_HOLD_NO_PROVIDER_NO_DATABASE",flush=True);raise SystemExit(78) from None
