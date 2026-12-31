"""Synthetic only; validates private evidence join, stale and false facts."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import os
import subprocess as sp
import sys
import tempfile

def write(p,v):
    b=v if isinstance(v,bytes) else json.dumps(v).encode()
    p.write_bytes(b);p.chmod(0o600);return sha256(b).hexdigest()
with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    e=Path(d);e.chmod(0o700)
    now=datetime.now(timezone.utc);t=now.isoformat()
    card=write(e/"card.json",dict(key="fixture_a",name="Fixture iiko",code="A1"))
    write(e/"card-proof.json",dict(checked_at=t,card_sha256=card,cluster_identity_verified=True,local_unix_no_tcp=True,readonly=True,
                                unique_active_nonoffice=True,exact_mapping_columns=True))
    write(e/"ca-proof.json",dict(checked_at=t,local_extra_roots=False,packaged_enabled_roots=1,ca_sha256="a"*64,fingerprint_file_sha256="b"*64))
    write(e/"dns-proof.json",dict(checked_at=t,host="api-ru.iiko.services",port=443,dns_only=True,selected_ipv4="8.8.8.8",public_ipv4=["8.8.8.8"]))
    write(e/"gate-state.txt",b"170012|t|t|5|0|0|0|0\n")
    write(e/"gate-socket.txt",b"1|2|999\n")
    f=dict(legacy_deploy_sha="1"*40,replica_actual=0,replica_desired=0,quiet_since=(now-timedelta(hours=2)).isoformat(),
      cutover_checked_at=t,fence_until=(now+timedelta(minutes=10)).isoformat(),cutover_evidence_sha256="1"*64,
      authority_checked_at=t,authority_evidence_sha256="2"*64,provider_checked_at=t,provider_evidence_sha256="3"*64,
      consent_checked_at=t,gate_install_evidence_sha256="4"*64)
    for k in ("all_known_callers_fenced","known_inflight_zero","integration_disconnected","owner_no_known_external_callers",
             "owner_app_and_identity_scope_confirmed","provider_policy_and_origin_verified","gate_install_peer_verified",
             "two_call_residual_risk_accepted","trusted_tty_no_recording","owner_approved_one_shot"):f[k]=True
    p=e/"facts.json"
    def run():
        pin=write(p,f)
        return sp.run([sys.executable,"-I","-B",str(Path(__file__).with_name("compose_local_review.py")),"--prepare",str(e),str(p),pin],check=False,capture_output=True,text=True)
    f["consent_checked_at"]=(now-timedelta(minutes=6)).isoformat()
    assert run().returncode==78 and not (e/"reviewed.json").exists()
    f["consent_checked_at"]=t;f["owner_app_and_identity_scope_confirmed"]=False
    assert run().returncode==78 and not (e/"reviewed.json").exists()
    f["owner_app_and_identity_scope_confirmed"]=True
    result=run();assert result.returncode==0,result.stdout
    b=(e/"reviewed.json").read_bytes()
    assert result.stdout.strip()=="REVIEW_INPUT_READY_OFF_NO_DB_NO_NETWORK "+sha256(b).hexdigest()
    o=json.loads(b);assert o["consent"]["checked_at"]==t and o["card"]["key"]=="fixture_a" and o["gate"]["database_oid"]==5
    assert run().returncode==78
    assert "8.8.8.8" not in result.stdout and "Fixture" not in result.stdout
print("PRIVATE_REVIEW_JOIN_STALE_FALSE_DENIED_NO_GRANT_OK")
