"""Two-prior alternative identity request worker. OFF default.
Only exact existing amended account, two RO vault files, private relay.
"""
import json
import hmac
import logging
import os
from pathlib import Path
import socket
import stat
import sys
import urllib.error
from uuid import UUID

UID=10011
VAULT="/vault/credentials.json"
PAIR="/alternative/alternate-app.json"
BRIDGE="/egress/https.sock"
CAP=16_384
MACHINE={"INVALID_BODY_JSON_FORMAT","MODULE_ID_NOT_FOUND","ORGANIZATION_DENIED"}
def need(ok):
    if not ok:raise ValueError("HOLD")
def readonly(p):
    p=Path(p);need(p.resolve()==p and p.is_absolute())
    rows=[l.split(" - ",1)[0].split() for l in Path("/proc/self/mountinfo").read_text().splitlines()]
    match=[r for r in rows if r[4]==str(p)]
    need(len(match)==1 and "ro" in match[0][5].split(",") and os.statvfs(p).f_flag&os.ST_RDONLY)
def bundle_file(p,mount=True):
    from contract import absolute,decode
    p=absolute(str(p))
    if mount:readonly(p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid==m.st_gid==os.getuid() and stat.S_IMODE(m.st_mode)==0o400 and m.st_nlink==1 and 0<m.st_size<=16384)
        raw=f.read(16385)
    need(len(raw)<=16384);return decode(raw)
def valid(v):
    return type(v) is str and v.isascii() and 1<=len(v)<=4096 and all(33<=ord(c)<127 for c in v)
def combine(arm,original=VAULT,pair=PAIR,*,mount=True):
    from contract import private,digest,credentials_match,exact
    from utils import iiko_shared_admission as admission
    if mount:need(str(original)==VAULT and str(pair)==PAIR)
    original=bundle_file(original,mount)
    exact(original,"binding credentials")
    binding=original["binding"];values=original["credentials"];del original
    try:
        need(type(binding) is str and hmac.compare_digest(digest(binding.encode()),arm.binding_pin)
             and hmac.compare_digest(binding.encode(),private(arm.binding_path,arm.binding_pin,128))
             and type(values) is dict and set(values)=={"appId","clientSecret","apiKey"} and all(valid(v) for v in values.values()))
        oldfp,oldidhash,newidhash=arm.alternative_receipt
        need(hmac.compare_digest(admission.credential_fingerprint(values,binding),oldfp)
             and hmac.compare_digest(admission.company_key_fingerprint(values["apiKey"],binding),arm.company_fingerprint)
             and hmac.compare_digest(digest(values["appId"].encode()),oldidhash))
        alt=bundle_file(pair,mount);exact(alt,"appId clientSecret")
        need(all(valid(v) for v in alt.values()) and digest(alt["appId"].encode())==newidhash and alt["appId"]!=values["appId"])
        try:
            combined=dict(alt,apiKey=values["apiKey"])
            credentials_match(arm,combined)
            return combined
        finally:alt.clear()
    finally:values.clear()
def capture(error,label):
    """Bounded response JSON only. No raw body/headers/description saved.
    Error codes are allowlisted from official iiko docs. UUID is private."""
    from contract import decode
    status=error.code
    need(label in ("AUTH","TREE") and type(status) is int and 400<=status<=599)
    out=dict(version=1,method=label,http_status=status,machine_code="OTHER",correlation_id=None,capture="UNAVAILABLE")
    try:
        hs=error.headers
        if hs is None or hs.get_content_type()!="application/json" or hs.get("Content-Encoding","identity").lower()!="identity":
            out["capture"]="NOT_JSON_OR_ENCODING";return out
        lengths=hs.get_all("Content-Length") or []
        if lengths:
            if len(lengths)!=1 or not lengths[0].isdigit() or int(lengths[0])>CAP:
                out["capture"]="SIZE_OR_LENGTH_HOLD";return out
        raw=error.read(CAP+1)
        if len(raw)>CAP:
            out["capture"]="SIZE_OR_LENGTH_HOLD";return out
        doc=decode(raw);del raw
        if type(doc) is not dict:
            out["capture"]="INVALID_JSON_SHAPE";return out
        found={doc[k] for k in ("error","code","errorCode") if type(doc.get(k)) is str and doc[k] in MACHINE}
        if len(found)==1:out["machine_code"]=found.pop()
        elif len(found)>1:out["machine_code"]="AMBIGUOUS"
        value=doc.get("correlationId")
        if type(value) is str:
            try:
                u=UUID(value);out["correlation_id"]=str(u) if str(u)==value.lower() and u.int!=0 else None
            except ValueError:pass
        out["capture"]="PARSED_ALLOWLIST_ONLY"
    except BaseException:out["capture"]="UNAVAILABLE"
    return out
def store_error(state,error):
    need(error["method"] in ("AUTH","TREE"))
    p=state/(error["method"].lower()+"-error-metadata.json")
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as w:
        w.write(json.dumps(error,sort_keys=True,separators=(",",":")).encode());w.flush();os.fsync(w.fileno())

def run_scoped(arm,values,connect):
    import identity_only as identity,identity_phase_diagnostics as phase,qualifier,alternate_two_prior as two
    from contract import credentials_match
    from scripts import check_iiko_sales_access as access
    from utils import iiko_shared_admission as admission
    trace=phase.PhaseTrace()
    class Boundary(identity.IdentityBoundary):
        def open(self,request,*,timeout):
            try:return super().open(request,timeout=timeout)
            except urllib.error.HTTPError as error:
                try:
                    label="AUTH" if request.selector==two.AUTH else "TREE" if request.selector==two.TREE else None
                    record=capture(error,label);store_error(self.arm.state_dir,record)
                    trace.add(label+"_ERROR_METADATA_PRIVATE")
                except BaseException:trace.add("ERROR_METADATA_UNAVAILABLE")
                raise
    previous=socket.create_connection;socket.create_connection=connect
    try:
        with trace.observe():
            qualifier.check_env();qualifier.secure_local(arm);credentials_match(arm,values);arm.current()
            store=two.TwoPriorStore(arm)
            with store.batch():
                store.preflight();need(not any(arm.state_dir.iterdir()))
                fd=os.open(arm.state_dir/"single-use.lock",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
                boundary=Boundary(arm,store,values)
                try:
                    with qualifier.local_admission(boundary):
                        token=access.report_token(access.iiko_request(boundary,0,values,timeout=15))
                        tree=access.iiko_request(boundary,4,{},token,timeout=15)
                        need(not boundary.failed and boundary.calls==2)
                        dep=identity.match(tree,arm.card);del tree,token
                        result=two.stage(arm,dep,store.final())
                finally:admission._TOKENS.clear();boundary.values.clear()
    except BaseException:
        try:arm.current()
        except BaseException:trace.add("PROOF_INVALID_AT_DIAGNOSTIC_CHECK")
        if "TREE_GATE_RETURNED" in trace.markers:trace.add("POST_TREE_IDENTITY_PROOF_HOLD")
        if not trace.markers:trace.add("PRECLAIM_LOCAL_HOLD")
        raise phase.PhaseHold(trace.markers) from None
    finally:socket.create_connection=previous
    trace.add("IDENTITY_STAGE_COMPLETE_NOT_PUBLISHED")
    return result,tuple(trace.markers)
def client(mode,pin):
    need(os.getuid()==os.getgid()==UID and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and {n for _,n in socket.if_nameindex()}=={"lo"}
         and not Path("/var/run/docker.sock").exists() and not Path("/var/lib/postgresql/data").exists()
         and not os.access("/run/postgresql",os.W_OK))
    sys.path[:0]=[str(Path(__file__).resolve().parent),"/continuation","/bridge","/opt/core"]
    import alternate_two_prior as two,qualifier,identity_phase_diagnostics as phase
    from private_tls_bridge import via_unix
    logging.disable(logging.CRITICAL);qualifier.check_env()
    arm=two.load("/qualification/alternative-run.json",pin)
    qualifier.secure_local(arm);need(not any(arm.state_dir.iterdir()))
    two.TwoPriorStore(arm).preflight();values=combine(arm)
    try:
        if mode=="--preflight":
            print("ALTERNATE_TWO_PRIOR_VAULT_MATCH_GATE_OK_NO_PROVIDER",flush=True);return 0
        need(mode=="--armed")
        meta=Path(BRIDGE).lstat()
        need(stat.S_ISSOCK(meta.st_mode) and meta.st_uid==0 and meta.st_gid==UID and stat.S_IMODE(meta.st_mode)==0o660)
        arm.current()
        try:proof,markers=run_scoped(arm,values,via_unix(BRIDGE))
        except phase.PhaseHold as exc:
            print("ALTERNATE_PHASE "+" ".join(exc.markers),flush=True);return 78
        print("ALTERNATE_PHASE "+" ".join(markers),flush=True)
        print("ALTERNATE_TWO_NEW_MATCH_STAGED_NO_REPORT "+proof,flush=True)
        return 0
    finally:values.clear()
if __name__=="__main__":
    if len(sys.argv)==1:print("ALTERNATE_REQUEST_WORKER_OFF_NO_PROVIDER_NO_DATABASE");raise SystemExit(0)
    try:
        need(len(sys.argv)==3 and sys.argv[1] in ("--preflight","--armed"))
        raise SystemExit(client(*sys.argv[1:]))
    except SystemExit:raise
    except BaseException:print("ALTERNATE_LOCAL_PROOF_HOLD_NO_RETRY",flush=True);raise SystemExit(78) from None
