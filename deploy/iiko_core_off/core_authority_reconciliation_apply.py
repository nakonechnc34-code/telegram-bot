"""CORE OFF apply and staged collector-read publication; never starts collector."""
from datetime import datetime, timezone, timedelta
import ctypes
import os
from pathlib import Path
import re
import stat
import sys
from uuid import uuid4

REVIEW_SHA="2e162df3e8fef3d4f3a7b45717759c66562a8c0ac4ab0bfe06f490bd08512f7d"
OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
UID=10011
TARGET="iiko-core-reconciled-authority-evidence"
COLLECTOR="iiko-wokker-core-reconciled-collector"
APPROVAL="APPLY SAME CORE ACCOUNT KEEP HELD AND PUBLISH READ ONLY"
ROLLBACK_MARK=b"CORE_SAME_ACCOUNT_SIX_ATTEMPTS_REVIEW_HELD_ROLLBACK"
COMMIT_MARK=b"CORE_SAME_ACCOUNT_SIX_ATTEMPTS_APPLIED_HELD_COMMIT"

def need(ok):
    if not ok: raise ValueError("HOLD")
def now():return datetime.now(timezone.utc)
def source(path,sha):
    import hashlib,importlib.util
    p=Path(path);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0
         and not s.st_mode&0o022 and s.st_nlink==1 and hashlib.sha256(p.read_bytes()).hexdigest()==sha)
    spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def current_review(b,v,root,review_dir,proof_pin):
    d=Path(review_dir)
    s=d.lstat();need(d.resolve()==d and d.parent==Path("/dev/shm") and stat.S_ISDIR(s.st_mode)
         and s.st_uid==s.st_gid==0 and stat.S_IMODE(s.st_mode)==0o700
         and re.fullmatch("wokker-core-reconcile-[a-z0-9-]+",d.name) and {x.name for x in d.iterdir()}=={"review.sql","proof.json"})
    v.mount_record(d.parent,"tmpfs")
    proof=b.decode(b.private(d/"proof.json",proof_pin))
    need(set(proof)=={"version","action","active","separate_owner_apply_approval_required","provider_calls","db_writes","grants_changed",
         "new_accounts","prior_index_sha256","candidate_receipt_sha256","connectivity_files","old","new","revision","diagnostic_attempts",
         "sql_sha256","checked_at","collector_read_allowed","company_mode_verified"})
    need(proof["version"]==1 and proof["action"]=="CORE_RECONCILIATION_ROLLBACK_REVIEW_ONLY"
         and proof["separate_owner_apply_approval_required"] is True and proof["active"] is False
         and proof["collector_read_allowed"] is False and proof["company_mode_verified"] is False
         and proof["provider_calls"]==proof["db_writes"]==proof["grants_changed"]==proof["new_accounts"]==0
         and timedelta(0)<=now()-b.utc(proof["checked_at"])<=timedelta(hours=1))
    ip=b.pin(proof["prior_index_sha256"]);cp=b.pin(proof["candidate_receipt_sha256"])
    old=b.old_evidence(root,ip);new=b.fingerprints(v,root,old,cp,ip)
    ev=b.folder(root/"iiko-wokker-core-connectivity-evidence",root)
    need({x.name for x in ev.iterdir()}==b.NAMES)
    raw={n:b.private(ev/n) for n in b.NAMES};steps=b.diagnostics(raw,cp,ip,now())
    need(old==proof["old"] and new==proof["new"] and steps==proof["diagnostic_attempts"]
         and {n:b.sha(x) for n,x in raw.items()}==proof["connectivity_files"])
    sql=b.private(d/"review.sql",proof["sql_sha256"])
    need(sql==b.render(old,new,steps,b.uid(proof["revision"])).encode())
    return proof,sql

def verify_fence(b,c,path,pin):
    p=Path(path);need(p.parent==Path("/dev/shm") and p.resolve()==p)
    r=b.decode(b.private(p,pin,modes=(0o400,0o600)))
    need(set(r)=={"version","action","checked_at","quiet_since","fence_until","legacy_deploy_sha","evidence_sha256",
        "owner_attests_same_logical_company","owner_attests_same_new_triplet_as_diagnostics","all_known_callers_fenced",
        "known_inflight_zero","integration_disconnected","no_new_provider_call","no_activation","independent_fence_reviewed"})
    t=now()
    need(r["version"]==1 and r["action"]=="owner_reviewed_existing_core_account_off_apply_fence"
         and r["legacy_deploy_sha"]==c["legacy_sha"] and re.fullmatch("[a-f0-9]{40}",r["legacy_deploy_sha"])
         and timedelta(0)<=t-b.utc(r["checked_at"])<=timedelta(minutes=15)
         and b.utc(r["quiet_since"])+timedelta(hours=1)<=t
         and t+timedelta(minutes=3)<=b.utc(r["fence_until"])<=t+timedelta(hours=24)
         and all(r[k] is True for k in ("owner_attests_same_logical_company","owner_attests_same_new_triplet_as_diagnostics",
            "all_known_callers_fenced","known_inflight_zero","integration_disconnected","no_new_provider_call","no_activation","independent_fence_reviewed")))
    b.pin(r["evidence_sha256"]);return r

def approve(proof_pin,fence_pin):
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.tcgetpgrp(tty.fileno())==os.getpgrp() and os.isatty(tty.fileno()))
        out.write("Exact review "+proof_pin+"; current old-client fence "+fence_pin+"\n"
            "Commit only on SAME logical account; preserve four old attempts and both diagnostics; keep gate HELD. "
            "Publish new credentials read-only only to UID 10011. No iiko calls, no scheduler, no new account. "
            "Type "+APPROVAL+": ");out.flush()
        need(tty.readline(128).strip()==APPROVAL)
    return dict(owner_tty_apply_and_read_only_publication_approved=True,checked_at=now().isoformat(),
                review_sha256=proof_pin,fence_sha256=fence_pin,activation_approved=False)

def commit_sql(b,proof,sql):
    expected=b.render(proof["old"],proof["new"],proof["diagnostic_attempts"],proof["revision"]).encode()
    need(sql==expected and sql.endswith(b"ROLLBACK;\n") and sql.count(ROLLBACK_MARK)==1)
    return sql[:-len(b"ROLLBACK;\n")].replace(ROLLBACK_MARK,COMMIT_MARK)+b"COMMIT;\n"

def readback_sql(b,proof):
    ac=b.uid(proof["old"]["account"]);rev=b.uid(proof["revision"]);fp=b.pin(proof["new"]["credential_fingerprint"])
    oid=proof["old"]["database_oid"];need(type(oid) is int and oid>0)
    steps=proof["diagnostic_attempts"];a,z=[b.uid(x["request"]) for x in steps]
    u,w=[b.uid(x["owner"]) for x in steps]
    aa,zz=[b.stamp(b.utc(x["result_at"])) for x in steps]
    return f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL TIME ZONE 'UTC';
SET LOCAL DateStyle='ISO, YMD';
SELECT jsonb_build_object(
 'same',current_database()='{b.DB}' AND current_user='postgres' AND inet_server_addr() IS NULL
   AND current_setting('listen_addresses')='' AND current_setting('server_version_num')='170012'
   AND (SELECT oid::int8 FROM pg_database WHERE datname=current_database())={oid}
   AND current_setting('transaction_read_only')='on'
   AND (SELECT count(*)=1 AND bool_and(account='{ac}'::uuid AND revision='{rev}'::uuid
   AND credential_fingerprint='{fp}' AND active AND owner_verified AND shared_verified AND held
   AND owner IS NULL AND request IS NULL AND lease_until IS NULL AND account_seconds=2 AND bucket_seconds=600
   AND lease_seconds=60 AND ledger_limit=1000 AND company_key_fingerprint IS NULL AND roster_credential_fingerprint IS NULL AND NOT company_key_verified
   AND observed_at>='{zz}'::timestamptz AND not_before>='{zz}'::timestamptz+interval '2 seconds')
   FROM wokker_iiko_admission.account),
 'prior_hashes',(SELECT jsonb_agg(encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') ORDER BY encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex')) FROM wokker_iiko_admission.attempt t WHERE request NOT IN ('{a}','{z}')),
 'attempts',(SELECT jsonb_agg(jsonb_build_object('digest',encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex'),
     'method',method,'lane',lane,'state',state,'limited_recorded',limited_recorded) ORDER BY encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex')) FROM wokker_iiko_admission.attempt t),
 'account_not_before_utc',(SELECT not_before::text FROM wokker_iiko_admission.account),
 'observed_at_utc',(SELECT observed_at::text FROM wokker_iiko_admission.account),
 'bucket_times',(SELECT jsonb_agg(jsonb_build_object('bucket',bucket,'not_before_utc',not_before::text) ORDER BY bucket) FROM wokker_iiko_admission.method),
 'six_total',(SELECT count(*)=6 FROM wokker_iiko_admission.attempt),
 'two_completed',(SELECT count(*)=2 FROM wokker_iiko_admission.attempt WHERE account='{ac}' AND lane='sales'
    AND state='complete' AND NOT limited_recorded AND ((request='{a}' AND owner='{u}' AND method='{b.AUTH}') OR (request='{z}' AND owner='{w}' AND method='{b.ORGS}'))),
 'buckets',(SELECT count(*)=4 AND count(DISTINCT bucket)=4 AND bool_and(account='{ac}' AND bucket IN ('auth','dictionary','metadata','olap'))
    AND bool_and(CASE bucket WHEN 'auth' THEN not_before>='{aa}'::timestamptz+interval '600 seconds'
    WHEN 'dictionary' THEN not_before>='{zz}'::timestamptz+interval '600 seconds' ELSE true END)
    FROM wokker_iiko_admission.method),
 'snapshot',encode(sha256(convert_to(jsonb_build_object(
   'account',(SELECT jsonb_agg(to_jsonb(a) ORDER BY account) FROM wokker_iiko_admission.account a),
   'methods',(SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m),
   'attempts',(SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t))::text,'UTF8')),'hex'));
ROLLBACK;
"""

def verify_readback(b,row,proof):
    need(set(row)=={"same","prior_hashes","six_total","two_completed","buckets","snapshot","attempts","account_not_before_utc","observed_at_utc","bucket_times"}
         and all(row[x] is True for x in ("same","six_total","two_completed","buckets"))
         and row["prior_hashes"]==proof["old"]["prior_hashes"] and b.pin(row["snapshot"])!=proof["old"]["snapshot"])
    need(len(row["attempts"])==6 and len({b.pin(a["digest"]) for a in row["attempts"]})==6 and
         all(a["lane"]=="sales" and a["state"] in ("complete","uncertain") and a["limited_recorded"] is False for a in row["attempts"]))
    added=[a for a in row["attempts"] if a["digest"] not in proof["old"]["prior_hashes"]]
    need(len(added)==2 and {a["method"] for a in added}=={b.AUTH,b.ORGS} and all(a["state"]=="complete" for a in added))
    need([x["bucket"] for x in row["bucket_times"]]==["auth","dictionary","metadata","olap"])
    return row

def no_replace(parent,old,new,destination=None):
    f=ctypes.CDLL(None,use_errno=True).renameat2
    f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];f.restype=ctypes.c_int
    dest=parent if destination is None else destination
    need(f(parent,old.encode(),dest,new.encode(),1)==0);os.fsync(dest)
    if dest!=parent:os.fsync(parent)

def clean_targets(parent):
    need(TARGET not in os.listdir(parent) and COLLECTOR not in os.listdir(parent) and
         not any(n.startswith((".core-reconcile-intent-", ".core-reconcile-publish-")) for n in os.listdir(parent)))

def intent_publish(b,v,parent,intent):
    stage=".core-reconcile-intent-"+uuid4().hex;os.mkdir(stage,0o700,dir_fd=parent)
    s=os.open(stage,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent)
    try:
        # Atomic durable intent publication. On any failure never auto-retry.
        raw=b.enc(intent);v.write(s,"intent.json",raw,0,0o400);os.fsync(s)
        no_replace(parent,stage,TARGET);return b.sha(raw)
    finally:os.close(s)

def publication(b,v,parent,root,proof,commit_pin,intent_pin,review_pin):
    old=proof["old"];new=proof["new"]
    need(COLLECTOR not in os.listdir(parent) and not any(n.startswith(".core-reconcile-publish-") for n in os.listdir(parent)))
    # Re-check all bytes against original HMAC just before exposing UID read.
    need(b.fingerprints(v,root,old,proof["candidate_receipt_sha256"],proof["prior_index_sha256"])==new)
    cand=b.folder(root/"iiko-wokker-core-candidate-off",root)
    origin=b.folder(root/"iiko-credential-vault",root,group=UID,mode=0o750)
    from_value=b.decode(b.private(origin/"credentials.json",owner=UID,limit=16384))
    values=b.decode(b.private(cand/"credentials.json",limit=16384))
    stage=".core-reconcile-publish-"+uuid4().hex
    try:
        binding=from_value["binding"];need(b.sha(binding.encode())==old["binding_sha256"]);v.verify(values,new,binding)
        raw=b.enc(dict(binding=binding,credentials=values))
        receipt=dict(version=1,action="CORE_RECONCILED_COLLECTOR_READ_ONLY_HELD_OFF",account=old["account"],
          revision=proof["revision"],credential_fingerprint=new["credential_fingerprint"],company_fingerprint=new["company_fingerprint"],
          binding_sha256=old["binding_sha256"],candidate_receipt_sha256=proof["candidate_receipt_sha256"],
          review_sha256=review_pin,intent_sha256=intent_pin,commit_result_sha256=commit_pin,
          uid=UID,read_only_mount_required=True,active=False,held=True,provider_calls=0,new_accounts=0)
        rr=b.enc(receipt)
        # Entire protected root-only stage stays unlistable while credential is written.
        os.mkdir(stage,0o700,dir_fd=parent);s=os.open(stage,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent)
        pub=None
        try:
            os.mkdir("publish",0o700,dir_fd=s)
            pub=os.open("publish",os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=s)
            v.write(pub,"credentials.json",raw,UID,0o400)
            v.write(pub,"receipt.json",rr,0,0o400);os.fsync(pub)
            os.fchown(pub,0,UID);os.fchmod(pub,0o750);os.fsync(pub);os.fsync(s)
            # Inner directory is inaccessible through the root-only outer stage until rename.
            no_replace(s,"publish",COLLECTOR,parent)
            os.rmdir(stage,dir_fd=parent);os.fsync(parent)
        finally:
            if pub is not None:os.close(pub)
            os.close(s)
        # Verify exact published file and least privilege; no raw credential hashes exposed.
        out=b.folder(root/COLLECTOR,root,group=UID,mode=0o750)
        need({x.name for x in out.iterdir()}=={"credentials.json","receipt.json"})
        checked=b.decode(b.private(out/"credentials.json",owner=UID,limit=16384))
        try:
            need(checked["binding"]==binding)
            v.verify(checked["credentials"],new,binding)
        finally:checked.clear()
        need(b.private(out/"receipt.json",b.sha(rr))==rr)
        return b.sha(rr)
    finally:from_value.clear();values.clear()

def execute(mode,review_script,operator,refresh,cfg,cfg_pin,src,luks,review_path,review_pin,fence_path,fence_pin):
    need(mode in ("--check","--apply"))
    b=source(review_script,REVIEW_SHA);op=source(operator,OP_SHA);rr=op.module(refresh,op.REFRESH_SHA)
    c=rr.config(cfg,b.pin(cfg_pin));src=op.sources(src)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    v.environment()
    root=Path(c["vault"]);fd=v.vault_fd(root,luks)
    target_fd=None;cid=None;started=False
    try:
        clean_targets(fd)
        proof,sql=current_review(b,v,root,review_path,b.pin(review_pin))
        fence=verify_fence(b,c,fence_path,b.pin(fence_pin))
        commit=commit_sql(b,proof,sql)
        m,ids,docker,eng,stack=op.installed(rr,c)
        if mode=="--check":
            print("CORE_RECONCILE_APPLY_HOST_REVIEW_FENCE_READY_OFF_NO_DATABASE",flush=True);return
        approval=approve(review_pin,fence_pin)
        need(current_review(b,v,root,review_path,review_pin)==(proof,sql) and verify_fence(b,c,fence_path,fence_pin)==fence)
        clean_targets(fd);need(not eng("ps","-aq"))
        try:
            started=True
            stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never","ledger",timeout=100)
            fresh=dict(c);fresh.pop("ledger_cid",None);_,_,cid,_,_=rr.setup_gate(fresh)
            def psql(raw):return stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1",
                "-h","/var/run/postgresql","-d",b.DB,inp=raw,timeout=30)
            need(psql(sql).strip()==ROLLBACK_MARK)
            need(current_review(b,v,root,review_path,review_pin)==(proof,sql) and verify_fence(b,c,fence_path,fence_pin)==fence)
            intent=dict(version=1,action="CORE_SAME_ACCOUNT_OFF_REVIEWED_COMMIT_AND_READ_ONLY_PUBLICATION",
                        proof_sha256=review_pin,fence_sha256=fence_pin,owner_approval=approval,
                        proof=proof,commit_sql_sha256=b.sha(commit),fence=fence,
                        provider_calls=0,new_accounts=0,activation_allowed=False)
            ip=intent_publish(b,v,fd,intent)
            target_fd=os.open(TARGET,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            print("CORE_DURABLE_SAME_ACCOUNT_APPLY_INTENT_NO_PROVIDER",flush=True)
            need(psql(commit).strip()==COMMIT_MARK)
            rb=readback_sql(b,proof).encode();row=verify_readback(b,b.decode(psql(rb)),proof)
            need(verify_readback(b,b.decode(psql(rb)),proof)==row)
            result=dict(version=1,action="CORE_SAME_ACCOUNT_SIX_ATTEMPTS_COMMITTED_HELD_OFF",
                        intent_sha256=ip,review_sha256=review_pin,
                        account=proof["old"]["account"],old_revision=proof["old"]["revision"],new_revision=proof["revision"],
                        credential_fingerprint=proof["new"]["credential_fingerprint"],company_fingerprint=proof["new"]["company_fingerprint"],
                        binding_sha256=proof["old"]["binding_sha256"],prior_hashes=proof["old"]["prior_hashes"],
                        diagnostic_attempts=proof["diagnostic_attempts"],after_snapshot_sha256=row["snapshot"],after=row,database_oid=proof["old"]["database_oid"],held=True,
                        provider_calls=0,new_accounts=0,activation_allowed=False,committed_at=now().isoformat())
            raw=b.enc(result);cr=b.sha(raw);v.write(target_fd,"commit-result.json",raw,0,0o400);os.fsync(target_fd)
            # Gate remains held after commit; no worker can claim calls.
            need(verify_fence(b,c,fence_path,fence_pin)==fence)
            need(current_review(b,v,root,review_path,review_pin)==(proof,sql))
            pp=publication(b,v,fd,root,proof,cr,ip,review_pin)
            pres=dict(version=1,action="CORE_COLLECTOR_CREDENTIAL_READ_ONLY_HELD_OFF",intent_sha256=ip,
                      commit_result_sha256=cr,collector_receipt_sha256=pp,collector_uid=UID,
                      collector_directory=COLLECTOR,activation_allowed=False,held=True,provider_calls=0)
            raw=b.enc(pres);pr=b.sha(raw);v.write(target_fd,"publication-result.json",raw,0,0o400);os.fsync(target_fd)
        finally:
            if started:
                cid=cid or stack("ps","-q","ledger").decode().strip()
                if cid:
                    row,=b.decode(docker("inspect",cid));need(row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                    stack("stop","--timeout","30","ledger");need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
                need(not eng("ps","-aq"))
        idx=dict(version=1,classification="CORE_SAME_ACCOUNT_SIX_ATTEMPTS_RECONCILED_COLLECTOR_READ_ONLY_HELD_OFF",
                intent_sha256=ip,commit_result_sha256=cr,publication_result_sha256=pr,collector_receipt_sha256=pp,
                ledger_stopped=True,held=True,activation_allowed=False,provider_calls=0)
        raw=b.enc(idx);v.write(target_fd,"index.json",raw,0,0o400);os.fsync(target_fd);os.fsync(fd)
        print("CORE_SIX_ATTEMPTS_RECONCILED_COLLECTOR_READ_ONLY_HELD_OFF "+b.sha(raw),flush=True)
    finally:
        if target_fd is not None:os.close(target_fd)
        os.close(fd)

if __name__=="__main__":
    try:
        need(len(sys.argv)==13)
        execute(*sys.argv[1:])
    except BaseException:
        print("CORE_RECONCILE_APPLY_HOLD_NO_RETRY_RETAIN_INTENT",flush=True);raise SystemExit(78) from None
