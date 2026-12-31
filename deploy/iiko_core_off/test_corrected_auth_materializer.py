"""Synthetic host single-auth manifest loading as actual UID10011."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import patch
import hashlib
import json
import os
import shutil
import stat
import subprocess as sp
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vault_continuation_operator as o
import corrected_auth_only_host as n
UID=10011
stage=Path(sys.argv[1]);sock=Path(sys.argv[2])
assert os.geteuid()==0
t=datetime.now(timezone.utc);now=t.isoformat();end=(t+timedelta(minutes=4)).isoformat()
account,oldrev,newrev=map(str,(uuid4(),uuid4(),uuid4()))
binding=b"de"*32
fp=dict(credential_fingerprint="e"*64,company_fingerprint="d"*64,binding_sha256=o.sha(binding))
newfp=dict(fp,credential_fingerprint="f"*64,company_fingerprint="c"*64)
card=dict(key="fixture-key",name="Fixture Point",code="A1")
mapping=o.sha(json.dumps([card[k] for k in ("key","name","code")],separators=(",",":"),ensure_ascii=False).encode())
common=dict(account=account,revision=oldrev,checked_at=now,expires_at=end)
rec={
 "cutover":dict(common,legacy_deploy_sha="f"*40,replica_actual=0,replica_desired=0,integration_disconnected=True,
  all_known_callers_fenced=True,known_inflight_zero=True,owner_no_known_external_callers=True,unknown_external_callers_not_ruled_out=True,
  quiet_since=(t-timedelta(hours=2)).isoformat(),max_inflight_seconds=3600,fence_until=(t+timedelta(hours=1)).isoformat(),evidence_sha256="1"*64),
 "provider":dict(common,origin="https://api-ru.iiko.services",official_source_verified=True,exact_paths=[n.AUTH,"/api/inventory/v2/organizations/tree"],max_calls=2,
  quota_policy_verified=True,remaining_capacity_unknown=True,account_seconds=2,bucket_seconds=600,lease_seconds=60,ledger_limit=1000,
  ca_path="/qualification/provider-ca.pem",ca_sha256="3"*64,evidence_sha256="4"*64),
 "gate":dict(common,dedicated_cluster=True,peer_only=True,no_tcp=True,database="wokker_iiko_qualification",
  socket_dir="/run/postgresql",port=5432,device=1,inode=1,owner_uid=999,database_oid=12345,evidence_sha256="5"*64)}
old=dict(account=account,revision=oldrev,card=dict(card,digest=mapping),binding=dict(path="/qualification/binding",sha256=fp["binding_sha256"]),state_dir="/qualification/stage")
new=dict(old,revision=newrev)
candidate=dict(action="owner_sealed_corrected_credential_candidate_off",active=False,account=account,revision=oldrev,new_credential_fingerprint=newfp["credential_fingerprint"],
 new_company_fingerprint=newfp["company_fingerprint"],binding_sha256=fp["binding_sha256"],provider_calls=0,db_writes=0,grants_amended=0,new_accounts=0,
 prior_attempt_sha256s=["1"*64,"2"*64,"3"*64],uncertain_third_attempt_sha256="3"*64,ledger_snapshot_sha256="4"*64,app_id_sha256="5"*64)
cr=o.encoded(candidate)
after=dict(same=True,held=False,reserved=False,lease_until_utc=None,snapshot="6"*64,
 attempts=[dict(digest=k*64,method=n.AUTH,state="uncertain" if k=="3" else "complete",limited_recorded=False,scope_ok=True) for k in ("1","2","3")],
 observed_at_utc=(t-timedelta(minutes=12)).isoformat(),account_not_before_utc=(t-timedelta(minutes=11)).isoformat(),
 bucket_times=[dict(bucket=b,not_before_utc=(t-timedelta(minutes=2)).isoformat() if b=="auth" else "-infinity") for b in ("auth","dictionary","metadata","olap")])
a=dict(classification="OWNER_ATTESTED_SAME_ACCOUNT_CORRECTED_OFF_NO_PROVIDER",account=account,old_revision=oldrev,new_revision=newrev,
 new_credential_fingerprint=newfp["credential_fingerprint"],new_company_fingerprint=newfp["company_fingerprint"],
 provider_license_unblock_independently_verified=False,owner_attested_current_license_unblocked=True,provider_calls=0,new_accounts=0,candidate_receipt_sha256=o.sha(cr),
 prior_attempt_sha256s=candidate["prior_attempt_sha256s"],uncertain_third_attempt_sha256=candidate["uncertain_third_attempt_sha256"],
 before_snapshot_sha256=candidate["ledger_snapshot_sha256"],after_snapshot_sha256=after["snapshot"],after=after)
ar=o.encoded(a)
owner=dict(checked_at=now,correction_index_sha256="a"*64,prompt_sha256="b"*64,owner_attested_current_license_unblocked=True,
 independent_provider_license_unblock_verified=False,owner_approved_one_auth_only=True)
c=dict(vault="/fixture",port="55432",oid="5",system="1",name=card["name"],key=card["key"],local_helper="/fixture",fence_until=rec["cutover"]["fence_until"])
proof=e=None
def command(*a):sp.run([str(x) for x in a],check=True,stdout=sp.PIPE,stderr=sp.PIPE)
try:
    command("mkdir","-p","/qualification","/run/postgresql")
    command("mount","--bind",sock,"/run/postgresql")
    sockst=Path("/run/postgresql/.s.PGSQL.5432").stat();assert sockst.st_uid==999
    with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
        oldproof=Path(d);os.chown(oldproof,UID,UID);oldproof.chmod(0o700)
        o.put(oldproof/"binding",binding,UID)
        with tempfile.TemporaryDirectory(dir="/dev/shm") as bd:
            bdir=Path(bd);bdir.chmod(0o755)
            shutil.copyfile(stage/"private_tls_bridge.py",bdir/"private_tls_bridge.py");(bdir/"private_tls_bridge.py").chmod(0o444)
            c["bridge"]=str(bdir)
            def local(*args,**kw):
                global proof,e
                proof,e=Path(args[-2]),Path(args[-1]);e.mkdir(mode=0o700)
                csha=o.put(proof/"provider-ca.pem",b"fixture-public-ca",0,0o444)
                s=proof/"stage";s.mkdir(mode=0o700);os.chown(s,UID,UID)
                ch=o.put(e/"card.json",card)
                o.put(e/"card-proof.json",dict(checked_at=now,card_sha256=ch,readonly=True,unique_active_nonoffice=True))
                o.put(e/"ca-proof.json",dict(checked_at=now,fingerprint_file_sha256=o.sha((proof/"fingerprint.json").read_bytes()),local_extra_roots=False,ca_sha256=csha))
                o.put(e/"dns-proof.json",dict(checked_at=now,host="api-ru.iiko.services",port=443,dns_only=True,selected_ipv4="1.1.1.1"))
                return b"LOCAL_EVIDENCE_READY_NO_PROVIDER_NO_GRANT\n"
            def docker(*a):
                assert a[0]=="run" and a[-1]=="/run/postgresql/.s.PGSQL.5432"
                return f"{sockst.st_dev}|{sockst.st_ino}|999\n".encode()
            with patch.object(o,"output",local),patch.object(n,"read_current",return_value=after):
                proof,e,mp,order,expiry,x=n.prepare(o,None,None,c,oldproof,old,rec,new,newfp,a,ar,candidate,cr,{}, "a"*64,
                    now,"9"*64,now,"a"*64,owner,None,docker,SimpleNamespace(SOCKET="fixture"),{"collector":"fixture"})
            command("mount","--bind",proof,"/qualification")
            code=("import sys;sys.path.insert(0,sys.argv[1]);import corrected_auth_only as c;"
                  "a=c.load('/qualification/manifest.json',sys.argv[2]);"
                  "assert str(a.scope.account)==sys.argv[3] and str(a.scope.revision)==sys.argv[4] and a.prior_hashes==('1'*64,'2'*64,'3'*64) and a.uncertain_hash=='3'*64 and a.snapshot_digest=='6'*64;"
                  "print('CORRECTED_NATIVE_SINGLE_AUTH_MATERIALIZER_EXACT_OK')")
            p=sp.run(["setpriv","--reuid=10011","--regid=10011","--clear-groups",sys.executable,"-I","-B","-c",code,str(stage),mp,account,newrev],
                stdout=sp.PIPE,stderr=sp.PIPE,env={"PATH":"/usr/bin:/bin","LC_ALL":"C"})
            if p.returncode:raise AssertionError(p.stderr.decode())
            assert p.stdout.strip()==b"CORRECTED_NATIVE_SINGLE_AUTH_MATERIALIZER_EXACT_OK"
            assert json.loads((proof/"provider.json").read_bytes())["exact_paths"]==[n.AUTH]
            assert json.loads((proof/"relay-order.json").read_bytes())["max_connections"]==1
            assert not any((proof/"stage").iterdir()) and not (proof/"grant-review-only.sql").exists()
            print(p.stdout.decode().strip())
            command("umount","/qualification")
finally:
    for x in (proof,e):
        if x is not None:shutil.rmtree(x,ignore_errors=True)
