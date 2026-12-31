"""Fixture-only host materialization, exact native continuation loader.
No actual source, network, Docker action, DB query or credentials in this test.
"""
from pathlib import Path
from datetime import datetime,timezone,timedelta
import json
import os
import subprocess as sp
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vault_continuation_operator as o

stage=Path(sys.argv[1]);sock=Path(sys.argv[2])
assert os.geteuid()==0
uid=o.UID
t=datetime.now(timezone.utc);now=t.isoformat();end=(t+timedelta(minutes=4)).isoformat()
account,revision=str(uuid4()),str(uuid4())
binding=b"a"*64
fp=dict(credential_fingerprint="e"*64,company_fingerprint="d"*64,binding_sha256=o.sha(binding))
card=dict(key="fixture-key",name="Fixture Point",code="A1")
mapping=o.sha(json.dumps([card[k] for k in ("key","name","code")],separators=(",",":"),ensure_ascii=False).encode())
common=dict(account=account,revision=revision,checked_at=now,expires_at=end)
rec={
 "cutover":dict(common,legacy_deploy_sha="f"*40,replica_actual=0,replica_desired=0,integration_disconnected=True,
  all_known_callers_fenced=True,known_inflight_zero=True,owner_no_known_external_callers=True,unknown_external_callers_not_ruled_out=True,
  quiet_since=(t-timedelta(hours=2)).isoformat(),max_inflight_seconds=3600,fence_until=(t+timedelta(hours=1)).isoformat(),evidence_sha256="1"*64),
 "authority":dict(common,mapping=mapping,mapping_frozen=True,active_not_office=True,company_owner=True,app_authorized=True,
  identity_scope_verified=True,**fp,evidence_sha256="2"*64),
 "provider":dict(common,origin="https://api-ru.iiko.services",official_source_verified=True,exact_paths=[o.AUTH,o.TREE],max_calls=2,
  quota_policy_verified=True,remaining_capacity_unknown=True,account_seconds=2,bucket_seconds=600,lease_seconds=60,ledger_limit=1000,
  ca_path="/qualification/provider-ca.pem",ca_sha256="3"*64,evidence_sha256="4"*64),
 "gate":dict(common,dedicated_cluster=True,peer_only=True,no_tcp=True,database="wokker_iiko_qualification",
  socket_dir="/run/postgresql",port=5432,device=1,inode=1,owner_uid=999,database_oid=12345,evidence_sha256="5"*64),
 "consent":dict(common,cutover_sha="1"*64,authority_sha="2"*64,provider_sha="3"*64,gate_sha="4"*64,one_shot=True,
   approved=True,trusted_tty=True,no_screen_recording=True,two_call_residual_risk_accepted=True)}
oldarm=dict(version=1,mode="single_point_identity_only",account=account,revision=revision,card=dict(card,digest=mapping),
   expires_at=end,**{k:dict(path="/qualification/"+k+".json",sha256="6"*64) for k in rec},
   binding=dict(path="/qualification/binding",sha256=fp["binding_sha256"]),state_dir="/qualification/stage")
prior=dict(classification="AUTH_CLASSIFIED_COMPLETE_NO_TREE_CLAIM_HOLD",account_count=1,method_count=4,attempt_count=1,
 accounts=[dict(active=True,held=False,owner_reserved=False,request_reserved=False,lease_reserved=False,lease_elapsed=False,
  lease_until_utc=None,observed_at_utc=(t-timedelta(minutes=12)).isoformat(),not_before_utc=(t-timedelta(minutes=11)).isoformat())],
 attempts=[dict(method=o.AUTH,state="complete",limited_recorded=False,sales_lane=True,current_reservation=False)],
 buckets=[dict(bucket=b,not_before_utc=(t-timedelta(minutes=2)).isoformat() if b=="auth" else "-infinity")
 for b in ("auth","dictionary","metadata","olap")])
owner=dict(checked_at=now,prior_arm_sha256="6"*64,storage_receipt_sha256="7"*64,prompt_sha256="8"*64,
 owner_authorized_existing_scope_two_new_stored_use=True)
c=dict(vault="/fixture",port="55432",oid="5",system="1",name=card["name"],key=card["key"],local_helper="/fixture",bridge=str(stage),
 fence_until=rec["cutover"]["fence_until"])
q=None;eg=None
def command(*a):
    sp.run([str(x) for x in a],check=True,stdout=sp.PIPE,stderr=sp.PIPE)
try:
    command("mkdir","-p","/qualification","/run/postgresql")
    command("mount","--bind",sock,"/run/postgresql")
    sockst=Path("/run/postgresql/.s.PGSQL.5432").stat()
    assert sockst.st_uid==999
    with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
        old=Path(d);os.chown(old,uid,uid);old.chmod(0o700)
        o.put(old/"binding",binding,uid);o.put(old/"fingerprint.json",fp,uid)
        def local(*a,**kw):
            global q,eg
            q,eg=Path(a[-2]),Path(a[-1]);eg.mkdir(mode=0o700)
            raw=b"fixture-public-ca"
            csha=o.put(q/"provider-ca.pem",raw,0,0o444)
            s=q/"stage";s.mkdir(mode=0o700);os.chown(s,uid,uid)
            ch=o.put(eg/"card.json",card)
            o.put(eg/"card-proof.json",dict(checked_at=now,card_sha256=ch,readonly=True,unique_active_nonoffice=True))
            o.put(eg/"ca-proof.json",dict(checked_at=now,fingerprint_file_sha256=o.sha((q/"fingerprint.json").read_bytes()),
                 local_extra_roots=False,ca_sha256=csha))
            o.put(eg/"dns-proof.json",dict(checked_at=now,host="api-ru.iiko.services",port=443,dns_only=True,selected_ipv4="1.1.1.1"))
            return b"LOCAL_EVIDENCE_READY_NO_PROVIDER_NO_GRANT\n"
        def docker(*a):
            assert a[0]=="run" and a[-1]=="/run/postgresql/.s.PGSQL.5432"
            return f"{sockst.st_dev}|{sockst.st_ino}|999\n".encode()
        with patch.object(o,"output",local),patch.object(o,"snapshot",return_value=dict(prior="a"*64,snapshot="b"*64,same=True,cooldown=True)):
            proof,e,cp,up,op,expiry,result=o.new_proof(None,c,old,oldarm,rec,fp,None,prior,o.encoded(prior),"6"*64,"7"*64,
                now,"9"*64,now,"a"*64,owner,None,docker,SimpleNamespace(SOCKET="fixture"),{"collector":"fixture"})
        command("mount","--bind",proof,"/qualification")
        code=("import sys;sys.path.insert(0,sys.argv[1]);import identity_continuation_fixture as c, vault_continuation_client as v;"
              "a=c.load('/qualification/continuation.json',sys.argv[2]);v.stored_use(a,'/qualification/stored-use.json',sys.argv[3]);"
              "assert str(a.scope.account)==sys.argv[4] and str(a.scope.revision)==sys.argv[5] and a.prior_digest=='a'*64 and a.snapshot_digest=='b'*64;"
              "print('CONTINUATION_MATERIALIZED_NATIVE_LOADER_EXACT_OK')")
        p=sp.run(["setpriv","--reuid=10011","--regid=10011","--clear-groups",sys.executable,"-I","-B","-c",code,str(stage),cp,up,account,revision],
            stdout=sp.PIPE,stderr=sp.PIPE,env={"PATH":"/usr/bin:/bin","LC_ALL":"C"})
        if p.returncode:raise AssertionError(p.stderr.decode())
        assert p.stdout.strip()==b"CONTINUATION_MATERIALIZED_NATIVE_LOADER_EXACT_OK"
        assert not any((proof/"stage").iterdir()) and not (proof/"grant-review-only.sql").exists()
        print(p.stdout.decode().strip())
        # Actual read-only per-file bind mount guard with a synthetic blob.
        command("mkdir","-p","/vault")
        command("mount","-t","tmpfs","tmpfs","/vault")
        f=Path("/vault/credentials.json");f.touch()
        fixture=old/"fixture-file";o.put(fixture,b"fixture-only",uid,0o400)
        command("mount","--bind",fixture,f)
        command("mount","-o","remount,bind,ro",f)
        p=sp.run(["setpriv","--reuid=10011","--regid=10011","--clear-groups",sys.executable,"-I","-B","-c",
                 "import sys;sys.path.insert(0,sys.argv[1]);from pathlib import Path;import vault_continuation_client as v;v.mount_is_readonly_file(Path(v.VAULT));print('VAULT_FILE_READONLY_MOUNT_GUARD_OK')",str(stage)],
                 stdout=sp.PIPE,stderr=sp.PIPE,env={"PATH":"/usr/bin:/bin","LC_ALL":"C"})
        if p.returncode:raise AssertionError(p.stderr.decode())
        assert p.stdout.strip()==b"VAULT_FILE_READONLY_MOUNT_GUARD_OK"
        print(p.stdout.decode().strip())
        command("umount","/vault/credentials.json");command("umount","/vault");command("umount","/qualification")
finally:
    # Namespace is private, only explicitly created synthetic proof directories.
    import shutil
    for p in (q,eg):
        if p is not None:shutil.rmtree(p,ignore_errors=True)
