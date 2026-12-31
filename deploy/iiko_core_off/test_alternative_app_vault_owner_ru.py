"""Fixture-only actual LUKS2, single new app secret owner prompt."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib
import hmac
import json
import os
import pty
import select
import stat
import subprocess as sp
import sys
import tempfile
from uuid import uuid4

UID=10011
MOUNT=Path(sys.argv[1]);LUKS=sys.argv[2];HERE=Path(__file__).parent
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C"}
OLD=dict(appId=str(uuid4()),clientSecret="fixture-old-client",apiKey="fixture-company-api-key")
NEWAPP=str(uuid4());NEWSECRET="fixture-alternate-client";BIND="2a"*32
ACCOUNT,REV=str(uuid4()),str(uuid4())
def enc(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def put(p,b,owner,mode):
    if not isinstance(b,bytes):b=enc(b)
    p.write_bytes(b);os.chown(p,owner,owner);p.chmod(mode);return sha(b)
def run(args,expect):
    p=sp.run(args,env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.STDOUT,timeout=10)
    if p.returncode!=expect:raise AssertionError(p.stdout.decode())
    assert all(v.encode() not in p.stdout for v in (OLD["apiKey"],OLD["clientSecret"],NEWSECRET,BIND))
    return p.stdout.decode()
def native(args,secret=None,consent=True,expect=0):
    pid,fd=pty.fork()
    if pid==0:os.execve(args[0],args,ENV)
    data=b""
    def until(m):
        nonlocal data
        for _ in range(100):
            if m in data:return
            if select.select([fd],[],[],.1)[0]:
                try:data+=os.read(fd,65536)
                except OSError:break
        assert m in data,"missing fixed marker"
    try:
        until(b"Client Secret (hidden, Enter = save; Ctrl+C = cancel):")
        assert "означает моё согласие".encode() in data
        assert "Ctrl+C".encode() in data
        import termios
        assert not termios.tcgetattr(fd)[3]&termios.ECHO
        os.write(fd,secret.encode()+b"\n" if consent else b"\x03")
        until(b"ALTERNATIVE_OWNER_PAIR_ATOMIC_SAME_COMPANY_OFF_NO_GRANT_NO_PROVIDER" if expect==0 else b"ALTERNATIVE_APP_VAULT_HOLD_NO_PROVIDER_NO_DATABASE")
        assert all(v.encode() not in data for v in (OLD["apiKey"],OLD["clientSecret"],NEWSECRET,BIND,NEWAPP,OLD["appId"]))
        assert not b"SAVE ALTERNATIVE APP SECRET:" in data and not b"Existing alternative clientSecret (hidden; no reset):" in data
    finally:
        _,status=os.waitpid(pid,0);os.close(fd)
    assert os.waitstatus_to_exitcode(status)==expect

assert os.geteuid()==0
with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    p=Path(d);script=p/"alternative_app_vault.py";v=p/"credential_vault_operator.py";amend=p/"alternative_authority_review.py"
    ru=p/"alternative_app_vault_owner_ru.py"
    for x in (script,v,amend,ru):x.write_bytes((HERE/x.name).read_bytes());x.chmod(0o444)
    assert run([sys.executable,"-I","-B",str(ru)],0)=="ALTERNATIVE_OWNER_RU_OFF_NO_PROVIDER_NO_DATABASE\n"
    old=MOUNT/"iiko-credential-vault";old.mkdir(mode=0o750);os.chown(old,0,UID);old.chmod(0o750)
    credential=old/"credentials.json";put(credential,dict(binding=BIND,credentials=OLD),UID,0o400)
    fp=dict(binding_sha256=sha(BIND.encode()),
            credential_fingerprint=hmac.new(BIND.encode(),enc(OLD),hashlib.sha256).hexdigest(),
            company_fingerprint=hmac.new(BIND.encode(),b"iiko-company-key-v1\0"+OLD["apiKey"].encode(),hashlib.sha256).hexdigest())
    fpraw=enc(fp);oldarm="e"*64
    put(old/"receipt.json",dict(prior_arm_sha256=oldarm,prior_fingerprint_sha256=sha(fpraw),
         action="owner_one_time_encrypted_credential_storage_only",explicit_owner_storage_consent=True),0,0o600)
    archive=MOUNT/"iiko-auth400-evidence";archive.mkdir(mode=0o700)
    phase=enc(dict(fixture=True))
    diag=dict(classification="AUTH_HTTP_400_OBSERVED_TWO_COMPLETE_AUTH_NO_TREE_HOLD",complete_auth_count=2,tree_count=0,prior_unchanged=True,
         held=False,reserved=False,readonly=True,phase_receipt_sha256=sha(phase),old_prior_sha256="1"*64,new_attempt_sha256="2"*64,
         initial_snapshot_sha256="3"*64,current_snapshot_sha256="4"*64)
    files={"two-auth-diagnostic.json":enc(diag),"evidence-private-prior-proof.json":enc(dict(prior_attempt_sha256="1"*64,prior_arm_sha256=oldarm)),
           "proof-fingerprint.json":fpraw,"proof-manifest.json":enc(dict(account=ACCOUNT,revision=REV)),"proof-gate.json":enc(dict(database_oid=12345)),"observed-phase.json":phase}
    for n,b in files.items():put(archive/n,b,0,0o400)
    ap=put(archive/"index.json",dict(version=1,classification="HOLD_AUTH_HTTP_400_NO_TREE",files={n:sha(b) for n,b in files.items()},
          contains_no_binding_or_credentials=True),0,0o400)
    portal=p/"portal.json"
    r=dict(version=1,checked_at=datetime.now(timezone.utc).isoformat(),app_id=NEWAPP,app_type="server-to-server",observed_status="draft",
      portal_identity_verified=True,owner_sales_scope_attested=True,owner_same_company_key_attested=True,owner_prior_app_working_attested=True,
      post400_index_sha256=ap,evidence_sha256="5"*64)
    rp=put(portal,r,0,0o600)
    def args(mode,rp=rp,ap=ap):return [sys.executable,"-I","-B",str(ru),mode,str(script),str(v),str(MOUNT),LUKS,ap,str(portal),rp]
    assert run(args("--check"),0)=="ALTERNATIVE_DISTINCT_APP_SAME_COMPANY_ARCHIVE_OFF_NO_PROVIDER_NO_DATABASE\n"
    assert run(args("--check",ap="f"*64),78)=="ALTERNATIVE_APP_VAULT_HOLD_NO_PROVIDER_NO_DATABASE\n"
    wrong=put(portal,dict(r,app_id=OLD["appId"]),0,0o600)
    assert run(args("--check",wrong),78)=="ALTERNATIVE_APP_VAULT_HOLD_NO_PROVIDER_NO_DATABASE\n"
    rp=put(portal,r,0,0o600)
    initial=credential.read_bytes(),(old/"receipt.json").read_bytes()
    target=MOUNT/"iiko-alternative-app-vault"
    assert run(args("--provision"),78)=="ALTERNATIVE_APP_VAULT_HOLD_NO_PROVIDER_NO_DATABASE\n";assert not target.exists()
    native(args("--provision"),consent=False,expect=78);assert not target.exists()
    native(args("--provision"),"",expect=78);assert not target.exists()
    native(args("--provision"),NEWAPP,expect=78);assert not target.exists()
    native(args("--provision"),OLD["apiKey"],expect=78);assert not target.exists()
    native(args("--provision"),OLD["appId"],expect=78);assert not target.exists()
    script.chmod(0o644);original_script=script.read_bytes();script.write_bytes(original_script+b"\n");script.chmod(0o444)
    assert run(args("--check"),78)=="ALTERNATIVE_APP_VAULT_HOLD_NO_PROVIDER_NO_DATABASE\n"
    script.chmod(0o644);script.write_bytes(original_script);script.chmod(0o444)
    native(args("--provision"),OLD["clientSecret"],expect=78);assert not target.exists()
    target.symlink_to(old)
    assert run(args("--check"),78)=="ALTERNATIVE_APP_VAULT_HOLD_NO_PROVIDER_NO_DATABASE\n";target.unlink()
    native(args("--provision"),"  "+NEWSECRET+"  ")
    pair=target/"alternate-app.json";rec=json.loads((target/"receipt.json").read_bytes())
    assert json.loads(pair.read_bytes())==dict(appId=NEWAPP,clientSecret=NEWSECRET)
    assert pair.stat().st_uid==pair.stat().st_gid==UID and stat.S_IMODE(pair.stat().st_mode)==0o400
    assert target.stat().st_uid==0 and target.stat().st_gid==UID and stat.S_IMODE(target.stat().st_mode)==0o750
    assert (target/"receipt.json").stat().st_uid==0 and stat.S_IMODE((target/"receipt.json").stat().st_mode)==0o600
    for x in target.iterdir():assert all(val.encode() not in x.read_bytes() for val in (BIND,OLD["apiKey"],OLD["clientSecret"]))
    assert rec["company_fingerprint"]==fp["company_fingerprint"] and rec["binding_sha256"]==fp["binding_sha256"]
    assert rec["alternative_credential_fingerprint"]==hmac.new(BIND.encode(),enc(dict(appId=NEWAPP,clientSecret=NEWSECRET,apiKey=OLD["apiKey"])),hashlib.sha256).hexdigest()
    assert rec["original_credential_fingerprint"]==fp["credential_fingerprint"] and rec["account"]==ACCOUNT and rec["original_revision"]==REV
    assert rec["provider_calls"]==rec["grants_created"]==rec["grants_amended"]==0 and rec["current_snapshot_sha256"]==diag["current_snapshot_sha256"]
    assert (credential.read_bytes(),(old/"receipt.json").read_bytes())==initial
    assert run(args("--provision"),78)=="ALTERNATIVE_APP_VAULT_HOLD_NO_PROVIDER_NO_DATABASE\n"
    review=Path("/dev/shm")/("alternative-review-"+uuid4().hex+".sql")
    try:
        out=run([sys.executable,"-I","-B",str(amend),"--prepare",str(v),str(MOUNT),LUKS,ap,sha((target/"receipt.json").read_bytes()),str(review)],0)
        assert out.startswith("ALTERNATIVE_SAME_ACCOUNT_REVIEW_SQL_ROLLBACK_ONLY ") and review.read_text().endswith("ROLLBACK;\n")
        assert stat.S_IMODE(review.stat().st_mode)==0o600 and not any(x.encode() in review.read_bytes() for x in (OLD["apiKey"],OLD["clientSecret"],NEWSECRET,BIND))
    finally:review.unlink(missing_ok=True)
    print("ALTERNATIVE_OWNER_RU_ONE_HIDDEN_INPUT_CANCEL_WRONG_ID_SAME_COMPANY_LUKS2_OK")
