"""Root synthetic no-DB/no-network materializer check."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess as sp
import sys
import tempfile

root=Path(__file__).resolve().parents[1]
def write(path,value,uid,mode=0o600):
    raw=value if isinstance(value,bytes) else json.dumps(value).encode()
    path.write_bytes(raw); path.chmod(mode); os.chown(path,uid,uid)
    return sha256(raw).hexdigest()

with tempfile.TemporaryDirectory(dir="/dev/shm") as d, tempfile.TemporaryDirectory() as op:
    proof=Path(d); os.chown(proof,10011,10011); proof.chmod(0o700)
    stage=proof/"stage"; stage.mkdir(mode=0o700); os.chown(stage,10011,10011)
    binding=write(proof/"binding",b"a"*64,10011)
    fingerprint=write(proof/"fingerprint.json",dict(credential_fingerprint="b"*64,company_fingerprint="c"*64,binding_sha256=binding),10011)
    ca=write(proof/"provider-ca.pem",b"fixture PEM bytes, no actual TLS",0,0o444)
    now=datetime.now(timezone.utc); expiry=(now+timedelta(minutes=4)).isoformat()
    common=dict(checked_at=now.isoformat(),expires_at=expiry)
    reviewed=dict(version=1,expires_at=expiry,card=dict(key="fixture_a",name="Fixture Point",code="A1"),
        fingerprint_sha256=fingerprint,relay_ipv4="8.8.8.8",
        cutover=dict(common,legacy_deploy_sha="1"*40,replica_actual=0,replica_desired=0,integration_disconnected=True,
          all_known_callers_fenced=True,known_inflight_zero=True,owner_no_known_external_callers=True,unknown_external_callers_not_ruled_out=True,
          quiet_since=(now-timedelta(hours=2)).isoformat(),max_inflight_seconds=3600,fence_until=expiry,evidence_sha256="1"*64),
        authority=dict(common,mapping_frozen=True,active_not_office=True,company_owner=True,app_authorized=True,identity_scope_verified=True,evidence_sha256="2"*64),
        provider=dict(common,official_source_verified=True,quota_policy_verified=True,remaining_capacity_unknown=True,ca_sha256=ca,evidence_sha256="3"*64),
        gate=dict(common,dedicated_cluster=True,peer_only=True,no_tcp=True,database="wokker_iiko_qualification",socket_dir="/run/postgresql",
                  port=5432,device=1,inode=2,owner_uid=999,database_oid=3,evidence_sha256="4"*64),
        consent=dict(common,one_shot=True,approved=True,trusted_tty=True,no_screen_recording=True,two_call_residual_risk_accepted=True))
    inp=Path(op)/"reviewed.json"
    def run(pin):
        return sp.run([sys.executable,"-I","-B",str(root/"assemble_identity.py"),"--assemble",str(proof),str(inp),pin],capture_output=True,text=True)
    reviewed["consent"]["two_call_residual_risk_accepted"]=False
    pin=write(inp,reviewed,0)
    assert run(pin).returncode==78 and not (proof/"manifest.json").exists()
    reviewed["consent"]["two_call_residual_risk_accepted"]=True
    pin=write(inp,reviewed,0)
    result=run(pin)
    assert result.returncode==0,result.stdout
    lines=result.stdout.splitlines(); assert lines[0]=="IDENTITY_MATERIALIZED_OFF_NO_DB_NO_NETWORK"
    pins=dict(line.split("=") for line in lines[1:])
    for name,file,owner in (("ARM_SHA","manifest.json",10011),("ORDER_SHA","relay-order.json",0),("GRANT_SHA","grant-review-only.sql",0)):
        path=proof/file
        assert path.stat().st_uid==owner and sha256(path.read_bytes()).hexdigest()==pins[name]
    manifest=json.loads((proof/"manifest.json").read_bytes())
    for name in ("cutover","authority","provider","gate","consent"):
        ref=manifest[name]; assert sha256((proof/Path(ref["path"]).name).read_bytes()).hexdigest()==ref["sha256"]
    assert manifest["mode"]=="single_point_identity_only" and "department" not in manifest
    assert "fixture" not in result.stdout
    assert len(lines)==4 and "b"*64 not in result.stdout
    assert run(pin).returncode==78
    print("MATERIALIZER_PINS_PERMISSIONS_NO_GRANT_EXECUTION_OK")
