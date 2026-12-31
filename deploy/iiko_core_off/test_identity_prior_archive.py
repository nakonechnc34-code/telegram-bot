"""Fixture-only durable proof preservation with actual LUKS2 and RO bind."""
from pathlib import Path
import hashlib
import hmac
import json
import os
import shutil
import stat
import subprocess as sp
import sys
import tempfile
from uuid import uuid4

UID=10011
MOUNT=Path(sys.argv[1]);UUID=sys.argv[2]
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C"}
HERE=Path(__file__).parent
VALUES=dict(appId="fixture-app",clientSecret="fixture-client",apiKey="fixture-key")
BIND="2a"*32
NAMES=("manifest.json","fingerprint.json","cutover.json","authority.json","provider.json","gate.json","consent.json")
DIAG="prior-diagnostic.json"
def enc(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def put(p,b,owner,mode):
    if not isinstance(b,bytes):b=enc(b)
    p.write_bytes(b);os.chown(p,owner,owner);p.chmod(mode);return sha(b)
def run(*a,expect=0,user=False):
    cmd=[sys.executable,"-I","-B",str(script),*map(str,a)]
    if user:cmd=["setpriv","--reuid=10011","--regid=10011","--clear-groups",*cmd]
    p=sp.run(cmd,env=ENV,stdout=sp.PIPE,stderr=sp.PIPE,timeout=10)
    if p.returncode!=expect:raise AssertionError(p.stdout.decode()+p.stderr.decode())
    assert all(v.encode() not in p.stdout+p.stderr for v in VALUES.values()) and BIND.encode() not in p.stdout+p.stderr
    return p.stdout.decode().strip()
def command(*a):sp.run([str(x) for x in a],check=True,stdout=sp.PIPE,stderr=sp.PIPE)
assert os.geteuid()==0
with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    code=Path(d);code.chmod(0o755)
    script=code/"identity_prior_archive.py";v=code/"credential_vault_operator.py"
    for p in (script,v):shutil.copyfile(HERE/p.name,p);p.chmod(0o444)
    assert run()=="PRIOR_EVIDENCE_ARCHIVE_OFF_NO_PROVIDER_NO_DATABASE"
    old=Path(tempfile.mkdtemp(dir="/dev/shm"));os.chown(old,UID,UID);old.chmod(0o700)
    dg=code/"original-diagnostic.json"
    new=Path("/dev/shm")/("fixture-prior-"+uuid4().hex)
    newdiag=new.with_name(new.name+"-diag.json")
    try:
        account,revision=str(uuid4()),str(uuid4())
        put(old/"binding",BIND.encode(),UID,0o600)
        fp=dict(binding_sha256=sha(BIND.encode()),
            credential_fingerprint=hmac.new(BIND.encode(),enc(VALUES),hashlib.sha256).hexdigest(),
            company_fingerprint=hmac.new(BIND.encode(),b"iiko-company-key-v1\0"+VALUES["apiKey"].encode(),hashlib.sha256).hexdigest())
        fppin=put(old/"fingerprint.json",fp,UID,0o600)
        common=dict(account=account,revision=revision)
        refs={}
        for name in ("cutover","provider","gate","authority"):
            value=dict(common)
            if name=="authority":value.update(fp,app_authorized=True,company_owner=True,identity_scope_verified=True)
            refs[name]=dict(path="/qualification/"+name+".json",sha256=put(old/(name+".json"),value,UID,0o600))
        consent=dict(common,**{name+"_sha":ref["sha256"] for name,ref in refs.items()})
        refs["consent"]=dict(path="/qualification/consent.json",sha256=put(old/"consent.json",consent,UID,0o600))
        arm=dict(version=1,mode="single_point_identity_only",account=account,revision=revision,card={},expires_at="historical",
             **refs,binding=dict(path="/qualification/binding",sha256=fp["binding_sha256"]),state_dir="/qualification/stage")
        armpin=put(old/"manifest.json",arm,UID,0o600)
        prior=dict(classification="AUTH_CLASSIFIED_COMPLETE_NO_TREE_CLAIM_HOLD",account_count=1,attempt_count=1,method_count=4,
             accounts=[{"active":True}],attempts=[dict(method="/api/v2/access_token",state="complete",limited_recorded=False,sales_lane=True,current_reservation=False)],buckets=[])
        dgpin=put(dg,prior,0,0o600)
        vault=MOUNT/"iiko-credential-vault";vault.mkdir(mode=0o750);os.chown(vault,0,UID);vault.chmod(0o750)
        cred=vault/"credentials.json";put(cred,dict(binding=BIND,credentials=VALUES),UID,0o400)
        put(vault/"receipt.json",dict(version=1,action="owner_one_time_encrypted_credential_storage_only",
              prior_arm_sha256=armpin,prior_fingerprint_sha256=fppin,explicit_owner_storage_consent=True),0,0o600)
        args=["--retain",v,MOUNT,UUID,old,armpin,fppin,dg,dgpin]
        wrong=list(args);wrong[-1]="f"*64
        assert run(*wrong,expect=78)=="PRIOR_EVIDENCE_HOLD_NO_PROVIDER_NO_DATABASE"
        archive=MOUNT/"iiko-prior-evidence"
        assert not archive.exists()
        indexpin=run(*args).split()[-1]
        assert len(indexpin)==64 and indexpin==sha((archive/"index.json").read_bytes())
        assert sorted(x.name for x in archive.iterdir())==sorted((*NAMES,DIAG,"index.json"))
        assert archive.stat().st_uid==0 and stat.S_IMODE(archive.stat().st_mode)==0o700
        for p in archive.iterdir():
            assert p.stat().st_uid==p.stat().st_gid==0 and stat.S_IMODE(p.stat().st_mode)==0o400
            raw=p.read_bytes()
            assert BIND.encode() not in raw and not any(x.encode() in raw for x in VALUES.values())
        assert run(*args,expect=78)=="PRIOR_EVIDENCE_HOLD_NO_PROVIDER_NO_DATABASE"
        expected={n:(old/n).read_bytes() for n in NAMES}
        shutil.rmtree(old);dg.unlink() # only synthetic memory-loss/reboot fixture
        assert run("--restore-proof",v,MOUNT,UUID,"e"*64,new,newdiag,expect=78)=="PRIOR_EVIDENCE_HOLD_NO_PROVIDER_NO_DATABASE"
        assert not new.exists() and not newdiag.exists()
        assert run("--restore-proof",v,MOUNT,UUID,indexpin,new,newdiag)=="PRIOR_EVIDENCE_RESTORED_PENDING_ISOLATED_BINDING_NO_PROVIDER"
        assert set(p.name for p in new.iterdir())==set(NAMES)
        assert all((new/n).read_bytes()==b for n,b in expected.items()) and sha(newdiag.read_bytes())==dgpin
        command("mkdir","-p","/qualification","/vault")
        command("mount","--bind",new,"/qualification");command("mount","-t","tmpfs","tmpfs","/vault")
        f=Path("/vault/credentials.json");f.touch()
        command("mount","--bind",cred,f)
        # The production worker has no Docker socket or host PGDATA mount.
        # Mask these host-only paths inside the disposable private namespace.
        command("mount","-t","tmpfs","tmpfs","/run")
        if Path("/var/lib/postgresql/data").exists():command("mount","-t","tmpfs","tmpfs","/var/lib/postgresql")
        assert run("--extract-binding",armpin,fppin,expect=78,user=True)=="PRIOR_EVIDENCE_HOLD_NO_PROVIDER_NO_DATABASE"
        assert not (new/"binding").exists()
        command("mount","-o","remount,bind,ro",f)
        assert run("--extract-binding",armpin,fppin,user=True)=="ORIGINAL_BINDING_RECOVERED_IN_PRIVATE_TMPFS_NO_PROVIDER"
        assert (new/"binding").read_bytes()==BIND.encode() and stat.S_IMODE((new/"binding").stat().st_mode)==0o600
        assert run("--extract-binding",armpin,fppin,user=True,expect=78)=="PRIOR_EVIDENCE_HOLD_NO_PROVIDER_NO_DATABASE"
        assert all(not any(v.encode() in p.read_bytes() for v in VALUES.values()) for p in new.iterdir())
        command("umount","/vault/credentials.json");command("umount","/vault");command("umount","/qualification")
        print("LUKS2_PRIOR_ARCHIVE_NO_DUPLICATE_BINDING_REBOOT_RECONSTRUCTION_RO_UID_OK")
    finally:
        shutil.rmtree(old,ignore_errors=True);shutil.rmtree(new,ignore_errors=True)
        if newdiag.exists():newdiag.unlink()
