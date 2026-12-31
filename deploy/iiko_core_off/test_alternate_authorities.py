"""Exact unmocked #994 storage and #1000 authorities on disposable LUKS2."""
from datetime import datetime,timezone
from pathlib import Path
import os
import sys
import tempfile
from uuid import uuid4

HERE=Path(__file__).parent.resolve()
sys.path.insert(0,str(HERE))
import alternate_request_operator as n
UID=10011
vault=Path(sys.argv[1]);luks=sys.argv[2]
assert os.geteuid()==0
account,oldrev,newrev=map(str,(uuid4(),uuid4(),uuid4()))
stamp=datetime.now(timezone.utc).isoformat()
binding=b"aa"*32
fp=dict(credential_fingerprint="e"*64,company_fingerprint="d"*64,binding_sha256=n.sha(binding))
newfp="f"*64
common=dict(account=account,revision=oldrev)
with tempfile.TemporaryDirectory(dir="/dev/shm") as d,tempfile.TemporaryDirectory(dir="/dev/shm") as pd:
    p=Path(d)
    source=p/"vault_continuation_operator.py";vsource=p/"credential_vault_operator.py"
    for f in (source,vsource):
        f.write_bytes((HERE/f.name).read_bytes());f.chmod(0o444)
    o=n.module(source,n.OP_SHA)
    v=o.module(vsource,o.SOURCE_PINS["credential_vault_operator.py"])
    v.environment()
    proof=Path(pd);os.chown(proof,UID,UID);proof.chmod(0o700)
    def write(p,obj,owner=0,mode=0o400):return o.put(p,obj,owner,mode)
    def ref(name,obj):
        return dict(path="/qualification/"+name+".json",sha256=write(proof/(name+".json"),obj,UID))
    fppin=write(proof/"fingerprint.json",fp,UID)
    write(proof/"binding",binding,UID)
    refs={
        "cutover":ref("cutover",common),
        "authority":ref("authority",dict(common,company_owner=True,app_authorized=True,identity_scope_verified=True,**fp)),
        "provider":ref("provider",dict(common,exact_paths=[n.AUTH,n.TREE],max_calls=2,account_seconds=2,bucket_seconds=600,lease_seconds=60,ledger_limit=1000)),
        "gate":ref("gate",dict(common,database_oid=12345)),
    }
    refs["consent"]=ref("consent",dict(common,**{k+"_sha":x["sha256"] for k,x in refs.items()}))
    arm=dict(version=1,mode="single_point_identity_only",**common,card={},expires_at=stamp,**refs,
        binding=dict(path="/qualification/binding",sha256=fp["binding_sha256"]),state_dir="/qualification/stage")
    armpin=write(proof/"manifest.json",arm,UID)
    orig=vault/v.TARGET;orig.mkdir(mode=0o750);os.chown(orig,0,UID);orig.chmod(0o750)
    oldcred=orig/"credentials.json"
    write(oldcred,dict(binding=binding.decode(),credentials=dict(appId="synthetic",clientSecret="synthetic",apiKey="synthetic")),UID)
    origpin=write(orig/"receipt.json",dict(version=1,action="owner_one_time_encrypted_credential_storage_only",
        prior_arm_sha256=armpin,prior_fingerprint_sha256=fppin,explicit_owner_storage_consent=True,provider_calls=0,
        grants_created=0,prompt_sha256=n.sha(v.PROMPT.encode()),approved_at=stamp))
    post=vault/"iiko-auth400-evidence";post.mkdir(mode=0o700)
    prior,second,before,after="1"*64,"2"*64,"3"*64,"4"*64
    dp=write(post/"two-auth-diagnostic.json",dict(current_snapshot_sha256=before,old_prior_sha256=prior,new_attempt_sha256=second))
    postpin=write(post/"index.json",dict(files={"two-auth-diagnostic.json":dp}))
    alt=vault/"iiko-alternative-app-vault";alt.mkdir(mode=0o750);os.chown(alt,0,UID);alt.chmod(0o750)
    pair=alt/"alternate-app.json";write(pair,dict(appId="different-fixture",clientSecret="fixture-alt"),UID)
    altpin=write(alt/"receipt.json",dict(action="owner_one_time_alternative_app_pair_prepared_off",original_storage_receipt_sha256=origpin,
        account=account,original_revision=oldrev,original_credential_fingerprint=fp["credential_fingerprint"],
        alternative_credential_fingerprint=newfp,company_fingerprint=fp["company_fingerprint"],binding_sha256=fp["binding_sha256"],
        same_company_key=True,owner_storage_consent=True))
    evidence=vault/"iiko-alternative-authority-evidence";evidence.mkdir(mode=0o700)
    components=dict(stable_account_sha256="5"*64)
    ip=write(evidence/"intent.json",dict(account=account,old_revision=oldrev,new_revision=newrev,
        old_credential_fingerprint=fp["credential_fingerprint"],new_credential_fingerprint=newfp,same_company_fingerprint=fp["company_fingerprint"],
        binding_sha256=fp["binding_sha256"],before_snapshot_sha256=before,prior_attempt_sha256=prior,second_attempt_sha256=second,
        before_components=components,owner_consent=dict(owner_authority_change_only=True),post400_index_sha256=postpin,alternate_receipt_sha256=altpin))
    rp=write(evidence/"result.json",dict(classification="SAME_ACCOUNT_AUTHORITY_AMENDED_OFF_NO_PROVIDER",intent_sha256=ip,
        account=account,new_revision=newrev,new_credential_fingerprint=newfp,company_fingerprint=fp["company_fingerprint"],
        binding_sha256=fp["binding_sha256"],before_snapshot_sha256=before,after_snapshot_sha256=after,prior_attempt_sha256=prior,
        second_attempt_sha256=second,unchanged_components=components,provider_calls=0,new_accounts=0,complete_auth_count=2,tree_count=0,
        post400_index_sha256=postpin,alternate_receipt_sha256=altpin))
    pin=write(evidence/"index.json",dict(version=1,classification="AMENDED_EXISTING_ACCOUNT_OFF",intent_sha256=ip,result_sha256=rp))
    def run(luks_uuid):
        # The real exact pinned #994 storage call, not a mock, through the
        # actual #1000 preflight authority joins and actual LUKS2 mount guard.
        return n.authorities(o,v,dict(vault=str(vault)),proof,armpin,fppin,pin,luks_uuid)
    p0=oldcred.stat();p1=pair.stat()
    old,rec,origfp,a,ar,altraw,newarm,new_fp,original,oid,selected,pid=run(luks)
    assert old==arm and origfp==fp and newarm["revision"]==newrev and new_fp["credential_fingerprint"]==newfp
    assert a["prior_attempt_sha256"]==prior and a["second_attempt_sha256"]==second
    assert original==oldcred and selected==pair and (p0.st_dev,p0.st_ino,p0.st_size,p0.st_mtime_ns)==oid
    assert (p1.st_dev,p1.st_ino,p1.st_size,p1.st_mtime_ns)==pid
    try:run("0"*32)
    except ValueError:pass
    else:raise AssertionError("incorrect LUKS UUID allowed")
    assert oldcred.stat().st_mtime_ns==p0.st_mtime_ns and pair.stat().st_mtime_ns==p1.st_mtime_ns
    print("ALTERNATE_HOST_AUTHORITIES_REAL_PINNED_994_STORAGE_LUKS2_STABLE_PRIOR_TWO_OK")
