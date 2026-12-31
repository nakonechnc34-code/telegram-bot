"""Vault-backed scoped continuation, OFF by default. Existing ledger only.
Host operator must independently pin consent, existing grant and fresh proofs.
"""
import json
import logging
import os
from pathlib import Path
import socket
import stat
import sys
import hmac
from datetime import datetime,timezone

UID=10011
VAULT="/vault/credentials.json"
BRIDGE="/egress/https.sock"

def need(ok):
    if not ok:raise ValueError("HOLD")

def mount_is_readonly_file(p):
    rows=[]
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        left,_=line.split(" - ",1);f=left.split()
        if f[4]==str(p):rows.append(f)
    need(len(rows)==1 and "ro" in rows[0][5].split(","))
    need(os.statvfs(p).f_flag & os.ST_RDONLY)

def read_bundle(p,arm,*,require_mount=True):
    # The actual entrypoint is fixed to a single read-only bind mount.
    # Fixture can exercise this parser on a private disposable file.
    from contract import absolute,decode,digest,exact,credentials_match,private
    p=absolute(str(p));need(p==Path(VAULT) or not require_mount)
    if require_mount:mount_is_readonly_file(p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid==m.st_gid==os.getuid() and stat.S_IMODE(m.st_mode)==0o400
             and m.st_nlink==1 and 0<m.st_size<=16384)
        raw=f.read(16385)
    need(len(raw)<=16384)
    doc=decode(raw);del raw
    exact(doc,"binding credentials")
    need(type(doc["binding"]) is str and hmac.compare_digest(digest(doc["binding"].encode()),arm.binding_pin)
         and hmac.compare_digest(doc["binding"].encode(),private(arm.binding_path,arm.binding_pin,128)))
    values=doc["credentials"];del doc
    credentials_match(arm,values)
    return values

def stored_use(arm,path,pin):
    from contract import decode,exact,private,fresh,hexvalue
    receipt=decode(private(path,pin))
    exact(receipt,"checked_at expires_at account revision continuation_sha256 storage_receipt_sha256 owner_approved_stored_values_once no_retry no_new_grant no_reset")
    need(receipt["account"]==str(arm.scope.account) and receipt["revision"]==str(arm.scope.revision)
         and receipt["continuation_sha256"]==arm.pin
         and all(receipt[k] is True for k in ("owner_approved_stored_values_once","no_retry","no_new_grant","no_reset")))
    hexvalue(receipt["storage_receipt_sha256"])
    fresh(receipt,datetime.now(timezone.utc),arm.expires)

class StoredArm:
    def __init__(self,arm,path,pin):
        self.arm,self.use_path,self.use_pin=arm,path,pin
    def __getattr__(self,name):return getattr(self.arm,name)
    def current(self):
        self.arm.current()
        stored_use(self.arm,self.use_path,self.use_pin)

def run_scoped(arm,values,connect):
    """Reuse #992 immutable prior-row gate and #990 fixed phase diagnostics.
    No token from previous attempt; no retry; only two new request UUIDs.
    """
    import identity_continuation_fixture as continuation,identity_phase_diagnostics as phase
    import identity_only as identity,qualifier
    from contract import credentials_match
    from scripts import check_iiko_sales_access as access
    from utils import iiko_shared_admission as admission
    trace=phase.PhaseTrace()
    previous=socket.create_connection
    socket.create_connection=connect
    try:
        with trace.observe():
            qualifier.check_env();qualifier.secure_local(arm);credentials_match(arm,values);arm.current()
            store=continuation.ContinuationStore(arm)
            with store.batch():
                store.preflight()
                need(not any(arm.state_dir.iterdir()))
                fd=os.open(arm.state_dir/"single-use.lock",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
                boundary=identity.IdentityBoundary(arm,store,values)
                try:
                    with qualifier.local_admission(boundary):
                        token=access.report_token(access.iiko_request(boundary,0,values,timeout=15))
                        tree=access.iiko_request(boundary,4,{},token,timeout=15)
                        need(not boundary.failed and boundary.calls==2)
                        department=identity.match(tree,arm.card)
                        del tree,token
                        result=continuation.stage(arm,department,store.final())
                finally:
                    admission._TOKENS.clear();boundary.values.clear()
    except BaseException:
        try:arm.current()
        except BaseException:trace.add("PROOF_INVALID_AT_DIAGNOSTIC_CHECK")
        if "TREE_GATE_RETURNED" in trace.markers:trace.add("POST_TREE_IDENTITY_PROOF_HOLD")
        if not trace.markers:trace.add("PRECLAIM_LOCAL_HOLD")
        raise phase.PhaseHold(trace.markers) from None
    finally:socket.create_connection=previous
    trace.add("IDENTITY_STAGE_COMPLETE_NOT_PUBLISHED")
    return result,tuple(trace.markers)

def client(mode,contpin,usepin):
    need(os.getuid()==os.getgid()==UID and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and {n for _,n in socket.if_nameindex()}=={"lo"}
         and not Path("/var/run/docker.sock").exists() and not Path("/var/lib/postgresql/data").exists()
         and not os.access("/run/postgresql",os.W_OK))
    sys.path[:0]=[str(Path(__file__).resolve().parent),"/bridge","/opt/core"]
    import qualifier,identity_continuation_fixture as continuation,identity_phase_diagnostics as phase
    from private_tls_bridge import via_unix
    logging.disable(logging.CRITICAL)
    qualifier.check_env()
    arm=continuation.load("/qualification/continuation.json",contpin)
    arm=StoredArm(arm,"/qualification/stored-use.json",usepin)
    arm.current()
    qualifier.secure_local(arm)
    need(not any(arm.state_dir.iterdir()))
    continuation.ContinuationStore(arm).preflight()
    values=read_bundle(VAULT,arm)
    try:
        if mode=="--preflight":
            print("CONTINUATION_VAULT_MATCH_AND_ONE_PRIOR_GATE_OK_NO_PROVIDER",flush=True);return 0
        need(mode=="--armed")
        meta=Path(BRIDGE).lstat()
        need(stat.S_ISSOCK(meta.st_mode) and meta.st_uid==0 and meta.st_gid==UID and stat.S_IMODE(meta.st_mode)==0o660)
        arm.current()
        try:
            proof,markers=run_scoped(arm,values,via_unix(BRIDGE))
        except phase.PhaseHold as exc:
            print("CONTINUATION_PHASE "+" ".join(exc.markers),flush=True)
            return 78
        print("CONTINUATION_PHASE "+" ".join(markers),flush=True)
        print("CONTINUATION_VAULT_TWO_NEW_MATCH_STAGED_NO_REPORT "+proof,flush=True)
        return 0
    finally:values.clear()

if __name__=="__main__":
    if len(sys.argv)==1:print("IDENTITY_VAULT_CONTINUATION_OFF_NO_PROVIDER_NO_DATABASE");raise SystemExit(0)
    try:
        need(len(sys.argv)==4 and sys.argv[1] in ("--preflight","--armed"))
        raise SystemExit(client(*sys.argv[1:]))
    except SystemExit:raise
    except BaseException:
        print("CONTINUATION_LOCAL_PROOF_HOLD_NO_RETRY",flush=True);raise SystemExit(78) from None
