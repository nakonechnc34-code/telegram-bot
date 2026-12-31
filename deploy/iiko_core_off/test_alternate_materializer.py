"""Fixture-only host materialization and native two-prior loader/metadata archive."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import redirect_stdout
import io
import json
import os
import shutil
import stat
import subprocess as sp
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vault_continuation_operator as o
import alternate_request_operator as n
UID=10011
stage=Path(sys.argv[1]);sock=Path(sys.argv[2])
assert os.geteuid()==0
t=datetime.now(timezone.utc);now=t.isoformat();end=(t+timedelta(minutes=4)).isoformat()
account,oldrev,newrev=map(str,(uuid4(),uuid4(),uuid4()))
binding=b"de"*32
fp=dict(credential_fingerprint="e"*64,company_fingerprint="d"*64,binding_sha256=o.sha(binding))
newfp=dict(fp,credential_fingerprint="f"*64)
card=dict(key="fixture-key",name="Fixture Point",code="A1")
mapping=o.sha(json.dumps([card[k] for k in ("key","name","code")],separators=(",",":"),ensure_ascii=False).encode())
common=dict(account=account,revision=oldrev,checked_at=now,expires_at=end)
rec={
 "cutover":dict(common,legacy_deploy_sha="f"*40,replica_actual=0,replica_desired=0,integration_disconnected=True,
  all_known_callers_fenced=True,known_inflight_zero=True,owner_no_known_external_callers=True,unknown_external_callers_not_ruled_out=True,
  quiet_since=(t-timedelta(hours=2)).isoformat(),max_inflight_seconds=3600,fence_until=(t+timedelta(hours=1)).isoformat(),evidence_sha256="1"*64),
 "authority":dict(common,mapping=mapping,mapping_frozen=True,active_not_office=True,company_owner=True,app_authorized=True,
  identity_scope_verified=True,**fp,evidence_sha256="2"*64),
 "provider":dict(common,origin="https://api-ru.iiko.services",official_source_verified=True,exact_paths=[n.AUTH,n.TREE],max_calls=2,
  quota_policy_verified=True,remaining_capacity_unknown=True,account_seconds=2,bucket_seconds=600,lease_seconds=60,ledger_limit=1000,
  ca_path="/qualification/provider-ca.pem",ca_sha256="3"*64,evidence_sha256="4"*64),
 "gate":dict(common,dedicated_cluster=True,peer_only=True,no_tcp=True,database="wokker_iiko_qualification",
  socket_dir="/run/postgresql",port=5432,device=1,inode=1,owner_uid=999,database_oid=12345,evidence_sha256="5"*64),
 "consent":dict(common,cutover_sha="1"*64,authority_sha="2"*64,provider_sha="3"*64,gate_sha="4"*64,one_shot=True,
   approved=True,trusted_tty=True,no_screen_recording=True,two_call_residual_risk_accepted=True)}
old=dict(version=1,mode="single_point_identity_only",account=account,revision=oldrev,card=dict(card,digest=mapping),expires_at=end,
 **{k:dict(path="/qualification/"+k+".json",sha256="6"*64) for k in rec},binding=dict(path="/qualification/binding",sha256=fp["binding_sha256"]),state_dir="/qualification/stage")
newarm=dict(old,revision=newrev)
alt=dict(action="owner_one_time_alternative_app_pair_prepared_off",account=account,original_revision=oldrev,
 alternative_credential_fingerprint=newfp["credential_fingerprint"],original_credential_fingerprint=fp["credential_fingerprint"],
 company_fingerprint=fp["company_fingerprint"],binding_sha256=fp["binding_sha256"],same_company_key=True,owner_storage_consent=True,
 provider_calls=0,grants_created=0,grants_amended=0,post400_index_sha256="0"*64,prior_attempt_sha256="1"*64,
 second_attempt_sha256="2"*64,current_snapshot_sha256="3"*64,original_app_id_sha256="4"*64,alternative_app_id_sha256="5"*64)
alt_raw=o.encoded(alt)
a=dict(version=1,classification="SAME_ACCOUNT_AUTHORITY_AMENDED_OFF_NO_PROVIDER",account=account,new_revision=newrev,
 new_credential_fingerprint=newfp["credential_fingerprint"],company_fingerprint=fp["company_fingerprint"],binding_sha256=fp["binding_sha256"],
 provider_calls=0,new_accounts=0,complete_auth_count=2,tree_count=0,alternate_receipt_sha256=o.sha(alt_raw),
 post400_index_sha256=alt["post400_index_sha256"],prior_attempt_sha256=alt["prior_attempt_sha256"],
 second_attempt_sha256=alt["second_attempt_sha256"],before_snapshot_sha256=alt["current_snapshot_sha256"],after_snapshot_sha256="6"*64,
 unchanged_components=dict(stable_account_sha256="7"*64,methods_sha256="8"*64,attempts_sha256="9"*64,
 bucket_times=[dict(bucket=b,not_before_utc=(t-timedelta(minutes=2)).isoformat() if b=="auth" else "-infinity") for b in ("auth","dictionary","metadata","olap")],
 account_times=dict(observed_at_utc=(t-timedelta(minutes=12)).isoformat(),not_before_utc=(t-timedelta(minutes=11)).isoformat())))
ar=o.encoded(a)
owner=dict(checked_at=now,authority_index_sha256="a"*64,prompt_sha256="b"*64,owner_alternative_two_metadata_calls_once=True)
c=dict(vault="/fixture",port="55432",oid="5",system="1",name=card["name"],key=card["key"],local_helper="/fixture",bridge=str(stage),
 fence_until=rec["cutover"]["fence_until"])
q=None;eg=None
def command(*a):sp.run([str(x) for x in a],check=True,stdout=sp.PIPE,stderr=sp.PIPE)
try:
    command("mkdir","-p","/qualification","/run/postgresql")
    command("mount","--bind",sock,"/run/postgresql")
    sockst=Path("/run/postgresql/.s.PGSQL.5432").stat();assert sockst.st_uid==999
    with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
        oldproof=Path(d);os.chown(oldproof,UID,UID);oldproof.chmod(0o700)
        o.put(oldproof/"binding",binding,UID);o.put(oldproof/"fingerprint.json",fp,UID)
        def local(*args,**kw):
            global q,eg
            q,eg=Path(args[-2]),Path(args[-1]);eg.mkdir(mode=0o700)
            csha=o.put(q/"provider-ca.pem",b"fixture-public-ca",0,0o444)
            s=q/"stage";s.mkdir(mode=0o700);os.chown(s,UID,UID)
            ch=o.put(eg/"card.json",card)
            o.put(eg/"card-proof.json",dict(checked_at=now,card_sha256=ch,readonly=True,unique_active_nonoffice=True))
            o.put(eg/"ca-proof.json",dict(checked_at=now,fingerprint_file_sha256=o.sha((q/"fingerprint.json").read_bytes()),
                 local_extra_roots=False,ca_sha256=csha))
            o.put(eg/"dns-proof.json",dict(checked_at=now,host="api-ru.iiko.services",port=443,dns_only=True,selected_ipv4="1.1.1.1"))
            return b"LOCAL_EVIDENCE_READY_NO_PROVIDER_NO_GRANT\n"
        def docker(*a):
            assert a[0]=="run" and a[-1]=="/run/postgresql/.s.PGSQL.5432"
            return f"{sockst.st_dev}|{sockst.st_ino}|999\n".encode()
        with patch.object(o,"output",local),patch.object(n,"current",return_value=dict(snapshot=a["after_snapshot_sha256"])):
            proof,e,rp,order,expiry,x=n.prepare(o,None,None,c,oldproof,old,rec,a,ar,alt_raw,newarm,newfp,"a"*64,
                now,"9"*64,now,"a"*64,owner,None,docker,SimpleNamespace(SOCKET="fixture"),{"collector":"fixture"})
        command("mount","--bind",proof,"/qualification")
        code=("import sys;sys.path.insert(0,sys.argv[1]);import alternate_two_prior as c;"
              "a=c.load('/qualification/alternative-run.json',sys.argv[2]);"
              "assert str(a.scope.account)==sys.argv[3] and str(a.scope.revision)==sys.argv[4] and a.prior_hashes==('1'*64,'2'*64) and a.snapshot_digest=='6'*64;"
              "print('ALTERNATE_NATIVE_TWO_PRIOR_MATERIALIZER_EXACT_OK')")
        p=sp.run(["setpriv","--reuid=10011","--regid=10011","--clear-groups",sys.executable,"-I","-B","-c",code,str(stage),rp,account,newrev],
            stdout=sp.PIPE,stderr=sp.PIPE,env={"PATH":"/usr/bin:/bin","LC_ALL":"C"})
        if p.returncode:raise AssertionError(p.stderr.decode())
        assert p.stdout.strip()==b"ALTERNATE_NATIVE_TWO_PRIOR_MATERIALIZER_EXACT_OK"
        assert not any((proof/"stage").iterdir()) and not (proof/"grant-review-only.sql").exists()
        print(p.stdout.decode().strip())
        # Private metadata archive persists allowlisted code+UUID only, no binding.
        corr="01234567-89ab-4cde-8f01-23456789abcd"
        o.put(proof/"stage/auth-error-metadata.json",dict(version=1,method="AUTH",http_status=400,machine_code="INVALID_BODY_JSON_FORMAT",
              correlation_id=corr,capture="PARSED_ALLOWLIST_ONLY"),UID)
        with tempfile.TemporaryDirectory(dir="/dev/shm") as d2:
            fd=os.open(d2,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:
                printed=io.StringIO()
                with redirect_stdout(printed):
                    n.archive(o,fd,d2,proof,e,b"ALTERNATE_PHASE AUTH_HTTP_400\n",dict(verification="fixture"),False)
                assert corr not in printed.getvalue() and "INVALID_BODY_JSON_FORMAT" in printed.getvalue()
                target=Path(d2)/n.TARGET
                raw=(target/"private-auth-error-metadata.json").read_bytes()
                assert json.loads(raw)["correlation_id"]==corr and target.stat().st_uid==0 and stat.S_IMODE(target.stat().st_mode)==0o700
                assert all(binding not in f.read_bytes() for f in target.iterdir())
                assert all(stat.S_IMODE(f.stat().st_mode)==0o400 for f in target.iterdir())
                print("ALTERNATE_ERROR_CORRELATION_PRIVATE_ARCHIVE_FIXED_CODE_ONLY_OK")
            finally:os.close(fd)
        command("umount","/qualification")
finally:
    for x in (q,eg):
        if x is not None:shutil.rmtree(x,ignore_errors=True)
