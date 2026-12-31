"""Synthetic-only credential store rehearsal; no live provisioning entrypoint."""
if __name__=="__main__":
    print("CREDENTIAL_PROVISION_FIXTURE_OFF_NO_REAL_SECRET")
    raise SystemExit(0)

import hmac
import json
import os
from pathlib import Path
import stat
from uuid import uuid4

import qualifier
from utils import iiko_shared_admission as admission

UID=10011
FIXTURE_FLAG="IDENTITY_CREDENTIAL_SYNTHETIC"
FIX_BIND="fixture-binding-not-a-real-secret"*2
FIX_VALUES={"appId":"fixture-app","clientSecret":"fixture-secret","apiKey":"fixture-key"}


def need(ok):
    if not ok:raise ValueError("fixture_hold")


def fixture_write(directory,values,expected_fp,expected_company):
    # This function refuses real inputs/paths. It demonstrates atomic ownership
    # and access semantics in disposable tmpfs, not a live secret store.
    need(os.geteuid()==0 and os.environ.get(FIXTURE_FLAG)=="1"
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    directory=Path(directory)
    need(directory.parent==Path("/dev/shm") and directory.resolve()==directory and directory.is_dir()
         and directory.stat().st_uid==0 and directory.stat().st_gid==UID and stat.S_IMODE(directory.stat().st_mode)==0o750)
    need(any(l.split()[1:3]==["/dev/shm","tmpfs"] for l in Path("/proc/mounts").read_text().splitlines()))
    need(hmac.compare_digest(admission.credential_fingerprint(values,FIX_BIND),expected_fp)
         and hmac.compare_digest(admission.company_key_fingerprint(values["apiKey"],FIX_BIND),expected_company))
    need(values==FIX_VALUES) # absolutely no real material in this fixture
    raw=json.dumps(values,sort_keys=True,separators=(",",":")).encode()
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    staging=".fixture-"+uuid4().hex
    # Root-only staging subdirectory: collector cannot even traverse it
    # during the interval between fchown/fchmod and atomic publication.
    os.mkdir(staging,mode=0o700,dir_fd=fd)
    sf=os.open(staging,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
    try:
        t=os.open("bundle",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=sf)
        with os.fdopen(t,"wb") as file:
            file.write(raw);file.flush();os.fsync(file.fileno())
            os.fchown(file.fileno(),UID,UID);os.fchmod(file.fileno(),0o400);os.fsync(file.fileno())
        os.fsync(sf)
        # Atomic no-overwrite publication; existing file/symlink rejects.
        os.link("bundle","credentials.json",src_dir_fd=sf,dst_dir_fd=fd,follow_symlinks=False)
        os.fsync(fd)
    finally:
        try:os.unlink("bundle",dir_fd=sf)
        except FileNotFoundError:pass
        os.fsync(sf);os.close(sf)
        os.rmdir(staging,dir_fd=fd)
        os.fsync(fd);os.close(fd)



def owner_fixture(directory,expected_fp,expected_company):
    need(os.geteuid()==0 and os.environ.get(FIXTURE_FLAG)=="1")
    values=qualifier.read_owner()
    try:fixture_write(directory,values,expected_fp,expected_company)
    finally:values.clear()
    print("SYNTHETIC_CREDENTIAL_MATCH_ATOMIC_0400_OK",flush=True)
