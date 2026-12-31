"""Two completed AUTH claims, observed HTTP400, no TREE. Read-only evidence.
No provider, no grant/reset, no credential bundle read, default OFF.
"""
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import stat
import sys
from datetime import datetime,timezone
from uuid import UUID,uuid4

OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
OP_COMMIT="738b463d6aa94d9f88f01880b22b56e176be9a27"
TARGET="iiko-auth400-evidence"
STAGE=".iiko-auth400-stage-"
UID=10011
AUTH="/api/v2/access_token"
PROOF_FILES=("manifest.json","fingerprint.json","cutover.json","authority.json","provider.json","gate.json","consent.json",
             "continuation.json","prior-review.json","prior-safe-diagnostic.json","continuation-consent.json","stored-use.json")
EVIDENCE_FILES=("owner-continuation.json","private-prior-proof.json","card.json","card-proof.json","ca-proof.json","dns-proof.json")
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(s):u=UUID(s);need(str(u)==s and u.int!=0);return s
def decode(raw):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(raw,object_pairs_hook=pairs)
def encoded(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def canonical(p):p=Path(p);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def module(p,h):
    p=canonical(p);s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==pin(h))
    spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def dircheck(p,owner):
    p=canonical(p);s=p.stat()
    need(p.parent==Path("/dev/shm") and stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==owner and stat.S_IMODE(s.st_mode)==0o700)
    return p

def read_two_auth(stack,oid,arm,fp,prior_digest):
    need(type(oid) is int and oid>0)
    account,revision=uid(arm["account"]),uid(arm["revision"]);fingerprint=pin(fp["credential_fingerprint"]);pin(prior_digest)
    sql=f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL search_path=pg_catalog;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL DateStyle='ISO, YMD';
SELECT current_database()='wokker_iiko_qualification' AND current_user='postgres'
 AND inet_server_addr() IS NULL AND current_setting('listen_addresses')=''
 AND current_setting('server_version_num')='170012'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_oid'
 AND current_setting('transaction_read_only')='on' AS qualified \\gset
\\if :qualified
 SELECT jsonb_build_object(
 'same', (SELECT count(*)=1 AND bool_and(account='{account}'::uuid AND revision='{revision}'::uuid
   AND credential_fingerprint='{fingerprint}' AND active AND owner_verified AND shared_verified
   AND owner IS NULL AND request IS NULL AND lease_until IS NULL AND NOT held
   AND account_seconds=2 AND bucket_seconds=600 AND lease_seconds=60 AND ledger_limit=1000)
   FROM wokker_iiko_admission.account),
 'exact', (SELECT count(*)=2 AND bool_and(account='{account}'::uuid AND lane='sales'
   AND method='{AUTH}' AND state='complete' AND NOT limited_recorded) FROM wokker_iiko_admission.attempt),
 'prior', (SELECT count(*)=1 FROM wokker_iiko_admission.attempt a
   WHERE encode(sha256(convert_to(to_jsonb(a)::text,'UTF8')),'hex')='{prior_digest}'),
 'new', (SELECT CASE WHEN count(*)=1 THEN max(encode(sha256(convert_to(to_jsonb(a)::text,'UTF8')),'hex')) ELSE NULL END
   FROM wokker_iiko_admission.attempt a WHERE encode(sha256(convert_to(to_jsonb(a)::text,'UTF8')),'hex')<>'{prior_digest}'),
 'snapshot', encode(sha256(convert_to(jsonb_build_object(
   'account',(SELECT jsonb_agg(to_jsonb(a) ORDER BY account) FROM wokker_iiko_admission.account a),
   'methods',(SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m),
   'attempts',(SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t)
 )::text,'UTF8')),'hex'),
 'account_not_before_utc',(SELECT not_before::text FROM wokker_iiko_admission.account),
 'observed_at_utc',(SELECT observed_at::text FROM wokker_iiko_admission.account),
 'auth_not_before_utc',(SELECT not_before::text FROM wokker_iiko_admission.method WHERE bucket='auth'),
 'four_buckets',(SELECT count(*)=4 AND count(DISTINCT bucket)=4 AND bool_and(
   account='{account}'::uuid AND bucket IN ('auth','dictionary','metadata','olap'))
   FROM wokker_iiko_admission.method)
 );
\\endif
ROLLBACK;
"""
    value=decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql",
                  "-d","wokker_iiko_qualification","-v","expected_oid="+str(oid),inp=sql.encode(),timeout=20))
    need(set(value)=={"same","exact","prior","new","snapshot","account_not_before_utc","observed_at_utc","auth_not_before_utc","four_buckets"}
         and all(value[k] is True for k in ("same","exact","prior","four_buckets"))
         and pin(value["new"])!=prior_digest and pin(value["snapshot"]))
    for k in ("account_not_before_utc","observed_at_utc","auth_not_before_utc"):
        t=datetime.fromisoformat(value[k]);need(t.tzinfo is not None and t.utcoffset().total_seconds()==0)
    return value

def new_proof(op,newproof,evidence,phase_raw,oldarm,fp,oldpin):
    proof,e=dircheck(newproof,UID),dircheck(evidence,0)
    need(proof.with_name(proof.name+"-evidence")==e)
    raw={n:op.private(proof/n,UID) for n in PROOF_FILES}
    ev={n:op.private(e/n,0) for n in EVIDENCE_FILES}
    c=decode(raw["continuation.json"]);phase=decode(phase_raw)
    need(set(phase)=={"version","operator_commit","continuation_sha256","observed_at","phase","tree_claim_observed","gate_stopped_observed","no_retry"}
         and phase["version"]==1 and phase["operator_commit"]==OP_COMMIT and phase["continuation_sha256"]==sha(raw["continuation.json"])
         and phase["phase"]=="AUTH_CLAIM_COMMITTED AUTH_HTTP_400" and phase["tree_claim_observed"] is False
         and phase["gate_stopped_observed"] is True and phase["no_retry"] is True)
    t=datetime.fromisoformat(phase["observed_at"]);need(t.tzinfo is not None and t.utcoffset().total_seconds()==0 and t<=datetime.now(timezone.utc))
    need(c["version"]==1 and c["mode"]=="one_prior_auth_complete_two_new_reads")
    for k,n in (("base","manifest.json"),("prior","prior-review.json"),("diagnostic","prior-safe-diagnostic.json"),("consent","continuation-consent.json")):
        need(c[k]==dict(path="/qualification/"+n,sha256=sha(raw[n])))
    a=decode(raw["manifest.json"]);p=decode(raw["prior-review.json"]);prior=decode(ev["private-prior-proof.json"])
    need(all(a[k]==oldarm[k] for k in ("account","revision","card","binding")) and decode(raw["fingerprint.json"])==fp
         and p["diagnostic_sha256"]==c["diagnostic"]["sha256"]==prior["original_diagnostic_sha256"]
         and p["prior_attempt_sha256"]==prior["prior_attempt_sha256"] and p["initial_snapshot_sha256"]==prior["initial_snapshot_sha256"]
         and prior["prior_arm_sha256"]==oldpin and p["evidence_sha256"]==sha(ev["private-prior-proof.json"])
         and all(p[k]==fp[k] for k in fp))
    for k in ("cutover","authority","provider","gate","consent"):
        need(a[k]==dict(path="/qualification/"+k+".json",sha256=sha(raw[k+".json"])))
    use=decode(raw["stored-use.json"]);need(use["continuation_sha256"]==sha(raw["continuation.json"]))
    stage=canonical(proof/"stage");s=stage.stat();lock=(stage/"single-use.lock").lstat()
    need(stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o700
         and {x.name for x in stage.iterdir()}=={"single-use.lock"} and stat.S_ISREG(lock.st_mode)
         and lock.st_uid==lock.st_gid==UID and stat.S_IMODE(lock.st_mode)==0o600 and lock.st_size==0 and lock.st_nlink==1)
    return raw,ev,phase,pin(prior["prior_attempt_sha256"]),pin(prior["initial_snapshot_sha256"])

def archive(v,op,c,luks,raw,ev,phase_raw,report):
    parent=v.vault_fd(c["vault"],luks);stage=None
    try:
        need(TARGET not in os.listdir(parent) and not any(n.startswith(STAGE) for n in os.listdir(parent)))
        stage=STAGE+uuid4().hex;os.mkdir(stage,0o700,dir_fd=parent)
        d=Path(c["vault"])/stage
        files={**{"proof-"+n:b for n,b in raw.items()},**{"evidence-"+n:b for n,b in ev.items()},
               "observed-phase.json":phase_raw,"two-auth-diagnostic.json":encoded(report)}
        index=encoded(dict(version=1,classification="HOLD_AUTH_HTTP_400_NO_TREE",files={n:sha(b) for n,b in files.items()},
                           contains_no_binding_or_credentials=True))
        for n,b in files.items():op.put(d/n,b,0,0o400)
        op.put(d/"index.json",index,0,0o400)
        fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
        lib=ctypes.CDLL(None,use_errno=True);f=lib.renameat2
        f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];f.restype=ctypes.c_int
        need(f(parent,stage.encode(),parent,TARGET.encode(),1)==0)
        stage=None;os.fsync(parent)
        print("POST400_TWO_AUTH_PRIOR_IMMUTABLE_EVIDENCE_ARCHIVED_OFF "+sha(index),flush=True)
    finally:
        if stage is not None:
            d=Path(c["vault"])/stage
            for n in d.iterdir():n.unlink()
            d.rmdir();os.fsync(parent)
        os.close(parent)

def execute(operator,refresh,cfg,cfgpin,src,oldproof,oldpin,oldfp,newproof,evidence,phasefile,phasepin,luks):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    op=module(operator,OP_SHA);src=op.sources(src);r=op.module(refresh,op.REFRESH_SHA);c=r.config(cfg,cfgpin)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    oldarm,fp,_=v.read_proof(oldproof,pin(oldpin),pin(oldfp));rec=op.old_records(Path(oldproof),oldarm)
    op.storage(v,c,luks,oldpin,oldfp) # metadata only; no credential bundle read
    phase_raw=op.private(phasefile,0,pin(phasepin))
    raw,ev,phase,prior,initial=new_proof(op,newproof,evidence,phase_raw,oldarm,fp,oldpin)
    m,ids,docker,eng,stack=op.installed(r,c)
    cid=None;started=False;report=None
    try:
        started=True
        stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
        fresh=dict(c);fresh.pop("ledger_cid",None)
        _,_,cid,_,_=r.setup_gate(fresh)
        a=read_two_auth(stack,rec["gate"]["database_oid"],oldarm,fp,prior)
        b=read_two_auth(stack,rec["gate"]["database_oid"],oldarm,fp,prior);need(a==b and a["snapshot"]!=initial)
        report=dict(classification="AUTH_HTTP_400_OBSERVED_TWO_COMPLETE_AUTH_NO_TREE_HOLD",old_prior_sha256=prior,
             new_attempt_sha256=a["new"],initial_snapshot_sha256=initial,current_snapshot_sha256=a["snapshot"],
             account_not_before_utc=a["account_not_before_utc"],observed_at_utc=a["observed_at_utc"],auth_not_before_utc=a["auth_not_before_utc"],
             prior_unchanged=True,complete_auth_count=2,tree_count=0,held=False,reserved=False,provider_body_available=False,
             provider_correlation_id_available=False,phase_receipt_sha256=sha(phase_raw),readonly=True)
    finally:
        if started:
            cid=cid or stack("ps","-q","ledger").decode().strip()
            if cid:
                row,=decode(docker("inspect",cid))
                need(row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                stack("stop","--timeout","30","ledger")
                need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
            need(not eng("ps","-aq"))
            print("POST400_DEDICATED_GATE_STOPPED_NO_WRITE_NO_PROVIDER",flush=True)
    need(report is not None)
    archive(v,op,c,luks,raw,ev,phase_raw,report)

if __name__=="__main__":
    if len(sys.argv)==1:print("POST400_DIAGNOSTIC_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:
            need(len(sys.argv)==15 and sys.argv[1]=="--diagnose")
            execute(*sys.argv[2:])
        except BaseException:print("POST400_DIAGNOSTIC_HOLD_NO_RETRY_RETAIN_EVIDENCE",flush=True);raise SystemExit(78) from None
