"""Fixture-only metadata link and atomic write (LUKS2 guard is exact #993)."""
from pathlib import Path
from datetime import datetime,timezone
import json
import os
import shutil
import stat
import sys
import tempfile
from types import SimpleNamespace
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vault_continuation_operator as o
import post400_identity_diagnostic as d
assert os.geteuid()==0
UID=10011
p=Path("/dev/shm")/("wokker-cont-fixture-"+uuid4().hex)
e=p.with_name(p.name+"-evidence")
p.mkdir(mode=0o700);os.chown(p,UID,UID);e.mkdir(mode=0o700)
try:
    account,revision=str(uuid4()),str(uuid4())
    fp=dict(binding_sha256="b"*64,credential_fingerprint="c"*64,company_fingerprint="d"*64)
    old=dict(account=account,revision=revision,card={"fixture":True},binding={"path":"/qualification/binding","sha256":fp["binding_sha256"]})
    common=dict(account=account,revision=revision)
    refs={}
    for k in ("cutover","authority","provider","gate","consent"):
        refs[k]=dict(path="/qualification/"+k+".json",sha256=o.put(p/(k+".json"),dict(common,fixture=True),UID))
    base=dict(old,**refs)
    basepin=o.put(p/"manifest.json",base,UID)
    o.put(p/"fingerprint.json",fp,UID)
    o.put(p/"binding",b"fixture-binding-must-not-be-archived",UID)
    prior_diag=o.put(p/"prior-safe-diagnostic.json",dict(classification="AUTH_CLASSIFIED_COMPLETE_NO_TREE_CLAIM_HOLD"),UID)
    oldpin="e"*64;prior_sha="f"*64;initial="a"*64
    meta=dict(prior_arm_sha256=oldpin,original_diagnostic_sha256=prior_diag,prior_attempt_sha256=prior_sha,initial_snapshot_sha256=initial)
    metapin=o.put(e/"private-prior-proof.json",meta)
    prior=dict(common,**fp,diagnostic_sha256=prior_diag,prior_attempt_sha256=prior_sha,initial_snapshot_sha256=initial,evidence_sha256=metapin)
    priorpin=o.put(p/"prior-review.json",prior,UID)
    cspin=o.put(p/"continuation-consent.json",dict(common,fixture=True),UID)
    cp=o.put(p/"continuation.json",dict(version=1,mode="one_prior_auth_complete_two_new_reads",
            base=dict(path="/qualification/manifest.json",sha256=basepin),prior=dict(path="/qualification/prior-review.json",sha256=priorpin),
            diagnostic=dict(path="/qualification/prior-safe-diagnostic.json",sha256=prior_diag),
            consent=dict(path="/qualification/continuation-consent.json",sha256=cspin)),UID)
    o.put(p/"stored-use.json",dict(continuation_sha256=cp),UID)
    for k in d.EVIDENCE_FILES:
        if k!="private-prior-proof.json":o.put(e/k,dict(fixture=True))
    stage=p/"stage";stage.mkdir(mode=0o700);os.chown(stage,UID,UID);o.put(stage/"single-use.lock",b"",UID)
    phase=dict(version=1,operator_commit=d.OP_COMMIT,continuation_sha256=cp,observed_at=datetime.now(timezone.utc).isoformat(),
        phase="AUTH_CLAIM_COMMITTED AUTH_HTTP_400",tree_claim_observed=False,gate_stopped_observed=True,no_retry=True)
    raw,ev,seen,oldhash,initialhash=d.new_proof(o,p,e,d.encoded(phase),old,fp,oldpin)
    assert oldhash==prior_sha and initialhash==initial and seen==phase and "binding" not in raw
    wrong=dict(phase,phase="AUTH_CLAIM_COMMITTED AUTH_HTTP_500")
    try:d.new_proof(o,p,e,d.encoded(wrong),old,fp,oldpin)
    except ValueError:pass
    else:raise AssertionError("incorrect observed phase accepted")
    o.put(stage/"identity-continuation.json",b"unexpected",UID)
    try:d.new_proof(o,p,e,d.encoded(phase),old,fp,oldpin)
    except ValueError:pass
    else:raise AssertionError("unexpected published candidate accepted")
    (stage/"identity-continuation.json").unlink()
    with tempfile.TemporaryDirectory(dir="/dev/shm") as mount:
        fake=SimpleNamespace(vault_fd=lambda root,luks:os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW))
        report=dict(classification="fixture-only",old_prior_sha256=prior_sha)
        d.archive(fake,o,dict(vault=mount),"fixture",raw,ev,d.encoded(phase),report)
        target=Path(mount)/d.TARGET
        assert target.stat().st_uid==0 and stat.S_IMODE(target.stat().st_mode)==0o700
        assert all(x.stat().st_uid==0 and stat.S_IMODE(x.stat().st_mode)==0o400 and b"fixture-binding-must-not-be-archived" not in x.read_bytes() for x in target.iterdir())
        index=json.loads((target/"index.json").read_bytes());assert index["contains_no_binding_or_credentials"] is True
        assert set(index["files"])=={x.name for x in target.iterdir()}-{"index.json"}
        try:d.archive(fake,o,dict(vault=mount),"fixture",raw,ev,d.encoded(phase),report)
        except ValueError:pass
        else:raise AssertionError("archive overwrite accepted")
    print("POST400_PHASE_BOUND_ATOMIC_ARCHIVE_EXCLUDES_BINDING_AND_CANDIDATE_OK")
finally:
    shutil.rmtree(p,ignore_errors=True);shutil.rmtree(e,ignore_errors=True)
