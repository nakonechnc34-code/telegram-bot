"""Owner-confirmed exact same-account authority amendment. OFF default.
Only dedicated ledger; immutable two prior attempts/method cooldowns.
No provider, no new account/grant, no secret value read.
"""
import ctypes
from datetime import datetime,timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import stat
import sys
from uuid import UUID,uuid4

OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
DIAG_SHA="7c50faa9b40faf5dbc6f41de8c62eb06273de2293f5c2564f0464c41eb4018dd"
REVIEW_SHA="fe1627d16e14040dcc5e3bf3f42b1063ed14bda7216379b061ddc88431d8e136"
TARGET="iiko-alternative-authority-evidence"
STAGE=".iiko-authority-stage-"
ANSWER="AMEND SAME ACCOUNT ONLY"
PROMPT=("Owner: authorize only the already reviewed replacement of the credential authority "
        "revision/fingerprint on the SAME admission account for the separately stored existing "
        "alternative app, same company API key, preserving both AUTH rows, all bucket/account "
        "cooldowns and original evidence. No new account, grant allowance, provider request or "
        "deployment. Type AMEND SAME ACCOUNT ONLY: ")
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(s):u=UUID(s);need(str(u)==s and u.int!=0);return s
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def encoded(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def canonical(p):p=Path(p);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def module(p,h):
    p=canonical(p);s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==pin(h))
    spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def meta_dir(p,uidval,gidval,permissions):
    p=canonical(p);s=p.stat()
    need(stat.S_ISDIR(s.st_mode) and s.st_uid==uidval and s.st_gid==gidval and stat.S_IMODE(s.st_mode)==permissions)
    return p

def inputs(op,v,c,archive_pin,receipt_pin,review_module,review_sql,review_pin):
    vault=canonical(c["vault"])
    archive=meta_dir(vault/"iiko-auth400-evidence",0,0,0o700)
    idx=decode(op.private(archive/"index.json",0,archive_pin))
    need(idx["classification"]=="HOLD_AUTH_HTTP_400_NO_TREE" and idx["contains_no_binding_or_credentials"] is True)
    def ref(n):return decode(op.private(archive/n,0,idx["files"][n]))
    diag=ref("two-auth-diagnostic.json");arm=ref("proof-manifest.json");fp=ref("proof-fingerprint.json");gate=ref("proof-gate.json")
    prior_meta=ref("evidence-private-prior-proof.json")
    need(diag["classification"]=="AUTH_HTTP_400_OBSERVED_TWO_COMPLETE_AUTH_NO_TREE_HOLD" and diag["complete_auth_count"]==2
         and diag["tree_count"]==0 and diag["readonly"] is True and diag["prior_unchanged"] is True
         and diag["held"] is False and diag["reserved"] is False and diag["old_prior_sha256"]==prior_meta["prior_attempt_sha256"])
    oldstore=meta_dir(vault/v.TARGET,0,10011,0o750)
    oldreceipt=op.private(oldstore/"receipt.json",0)
    oldmeta=decode(oldreceipt)
    need(oldmeta["prior_arm_sha256"]==prior_meta["prior_arm_sha256"] and oldmeta["prior_fingerprint_sha256"]==idx["files"]["proof-fingerprint.json"])
    alt=meta_dir(vault/"iiko-alternative-app-vault",0,10011,0o750)
    need({x.name for x in alt.iterdir()}=={"alternate-app.json","receipt.json"})
    f=(alt/"alternate-app.json").lstat()
    need(stat.S_ISREG(f.st_mode) and f.st_uid==f.st_gid==10011 and stat.S_IMODE(f.st_mode)==0o400 and f.st_nlink==1)
    r=decode(op.private(alt/"receipt.json",0,receipt_pin))
    need(r["action"]=="owner_one_time_alternative_app_pair_prepared_off" and r["post400_index_sha256"]==archive_pin
         and r["original_storage_receipt_sha256"]==sha(oldreceipt)
         and r["account"]==arm["account"] and r["original_revision"]==arm["revision"]
         and r["original_credential_fingerprint"]==fp["credential_fingerprint"]
         and r["company_fingerprint"]==fp["company_fingerprint"] and r["binding_sha256"]==fp["binding_sha256"]
         and r["prior_attempt_sha256"]==diag["old_prior_sha256"] and r["second_attempt_sha256"]==diag["new_attempt_sha256"]
         and r["current_snapshot_sha256"]==diag["current_snapshot_sha256"] and r["same_company_key"] is True and r["owner_storage_consent"] is True
         and r["provider_calls"]==r["grants_created"]==r["grants_amended"]==0
         and pin(r["original_app_id_sha256"])!=pin(r["alternative_app_id_sha256"]))
    sql=op.private(review_sql,0,review_pin,maxsize=65536)
    newrev,commit=canonical_commit(review_module,sql,r,diag,gate["database_oid"])
    return arm,fp,diag,gate,r,newrev,commit

def canonical_commit(review,sql,r,diag,oid):
    """Only exact reconstructed #997 rehearsal SQL may be activated by
    independent owner consent. No generic SQL or regex-only conversion."""
    matches=re.findall(rb"UPDATE wokker_iiko_admission\.account SET revision='([a-f0-9-]{36})'::uuid,credential_fingerprint='([a-f0-9]{64})'",sql)
    need(len(matches)==1)
    newrev,newfp=(v.decode() for v in matches[0]);uid(newrev);pin(newfp);need(newfp==r["alternative_credential_fingerprint"])
    exact=review.render(r["account"],r["original_revision"],newrev,r["original_credential_fingerprint"],newfp,
       diag["current_snapshot_sha256"],diag["old_prior_sha256"],diag["new_attempt_sha256"],oid).encode()
    need(sql==exact)
    tail=b"SELECT 'ALTERNATIVE_SAME_ACCOUNT_PRIOR_TWO_BUCKETS_COOLDOWN_UNCHANGED_ROLLBACK';\nROLLBACK;\n"
    need(sql.endswith(tail) and sql.count(tail)==1)
    return newrev,sql[:-len(tail)]+b"SELECT 'ALTERNATIVE_SAME_ACCOUNT_PRIOR_TWO_BUCKETS_COOLDOWN_UNCHANGED_COMMIT';\nCOMMIT;\n"

def components(stack,oid):
    sql=r"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL search_path=pg_catalog;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL DateStyle='ISO, YMD';
SELECT current_database()='wokker_iiko_qualification' AND current_user='postgres'
 AND inet_server_addr() IS NULL AND current_setting('listen_addresses')=''
 AND current_setting('server_version_num')='170012'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_oid'
 AND current_setting('transaction_read_only')='on' AS qualified \gset
\if :qualified
 SELECT jsonb_build_object(
 'stable_account_sha256',(SELECT encode(sha256(convert_to((to_jsonb(a)-'revision'-'credential_fingerprint')::text,'UTF8')),'hex') FROM wokker_iiko_admission.account a),
 'methods_sha256',(SELECT encode(sha256(convert_to(jsonb_agg(to_jsonb(m) ORDER BY account,bucket)::text,'UTF8')),'hex') FROM wokker_iiko_admission.method m),
 'attempts_sha256',(SELECT encode(sha256(convert_to(jsonb_agg(to_jsonb(t) ORDER BY account,request)::text,'UTF8')),'hex') FROM wokker_iiko_admission.attempt t),
 'bucket_times',(SELECT jsonb_agg(jsonb_build_object('bucket',bucket,'not_before_utc',not_before::text) ORDER BY bucket) FROM wokker_iiko_admission.method),
 'account_times',(SELECT jsonb_build_object('observed_at_utc',observed_at::text,'not_before_utc',not_before::text) FROM wokker_iiko_admission.account)
 );
\endif
ROLLBACK;
"""
    value=decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql",
                     "-d","wokker_iiko_qualification","-v","expected_oid="+str(oid),inp=sql.encode(),timeout=20))
    need(set(value)=={"stable_account_sha256","methods_sha256","attempts_sha256","bucket_times","account_times"})
    for k in ("stable_account_sha256","methods_sha256","attempts_sha256"):pin(value[k])
    need([b["bucket"] for b in value["bucket_times"]]==["auth","dictionary","metadata","olap"])
    return value

def owner():
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
        out.write(PROMPT);out.flush();need(tty.readline(128).strip()==ANSWER)
    return dict(checked_at=datetime.now(timezone.utc).isoformat(),prompt_sha256=sha(PROMPT.encode()),owner_authority_change_only=True)

def intent_publish(op,parent,vault,intent):
    need(TARGET not in os.listdir(parent) and not any(x.startswith(STAGE) for x in os.listdir(parent)))
    stage=STAGE+uuid4().hex;os.mkdir(stage,0o700,dir_fd=parent)
    s=Path(vault)/stage
    try:
        h=op.put(s/"intent.json",intent,0,0o400)
        fd=os.open(s,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
        lib=ctypes.CDLL(None,use_errno=True);f=lib.renameat2
        f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];f.restype=ctypes.c_int
        need(f(parent,stage.encode(),parent,TARGET.encode(),1)==0);os.fsync(parent)
    finally:
        if s.exists():
            (s/"intent.json").unlink(missing_ok=True);s.rmdir()
    return Path(vault)/TARGET,h

def execute(mode,operator,refresh,cfg,cfgpin,src,diag_script,review_script,review_sql,review_pin,archive_pin,receipt_pin,luks):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    op=module(operator,OP_SHA);diag=module(diag_script,DIAG_SHA);review=module(review_script,REVIEW_SHA)
    src=op.sources(src);r=op.module(refresh,op.REFRESH_SHA);c=r.config(cfg,cfgpin)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    parent=v.vault_fd(c["vault"],luks)
    try:
        need(TARGET not in os.listdir(parent) and not any(x.startswith(STAGE) for x in os.listdir(parent)))
        arm,fp,earlier,gate,alt,newrev,commit=inputs(op,v,c,pin(archive_pin),pin(receipt_pin),review,review_sql,pin(review_pin))
        m,ids,docker,eng,stack=op.installed(r,c)
        if mode=="--check":
            print("AMENDMENT_EXACT_REVIEW_SAME_ACCOUNT_OFF_NO_PROVIDER_NO_DATABASE",flush=True);return
        need(mode=="--amend")
        consent=owner()
        # Actual independently pinned files must be unchanged after owner confirmation.
        need(inputs(op,v,c,archive_pin,receipt_pin,review,review_sql,review_pin)==(arm,fp,earlier,gate,alt,newrev,commit))
        started=False;cid=None;indexpin=None
        try:
            started=True
            stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
            fresh=dict(c);fresh.pop("ledger_cid",None)
            _,_,cid,_,_=r.setup_gate(fresh)
            oid=gate["database_oid"];prior=earlier["old_prior_sha256"]
            before=diag.read_two_auth(stack,oid,arm,fp,prior)
            need(before["snapshot"]==earlier["current_snapshot_sha256"] and before["new"]==earlier["new_attempt_sha256"]
                 and all(before[k]==earlier[k] for k in ("account_not_before_utc","auth_not_before_utc","observed_at_utc")))
            facts=components(stack,oid)
            need(diag.read_two_auth(stack,oid,arm,fp,prior)==before and components(stack,oid)==facts)
            intent=dict(version=1,action="owner_exact_same_account_authority_amendment",account=arm["account"],
                old_revision=arm["revision"],new_revision=newrev,old_credential_fingerprint=fp["credential_fingerprint"],
                new_credential_fingerprint=alt["alternative_credential_fingerprint"],same_company_fingerprint=fp["company_fingerprint"],
                binding_sha256=fp["binding_sha256"],post400_index_sha256=archive_pin,alternate_receipt_sha256=receipt_pin,
                review_sql_sha256=review_pin,commit_sql_sha256=sha(commit),prior_attempt_sha256=prior,
                second_attempt_sha256=before["new"],before_snapshot_sha256=before["snapshot"],before_components=facts,
                owner_consent=consent,provider_calls=0,new_accounts=0)
            target,intentpin=intent_publish(op,parent,c["vault"],intent)
            print("AMENDMENT_DURABLE_INTENT_PINNED_SAME_ACCOUNT_NO_PROVIDER",flush=True)
            result=stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql",
                         "-d","wokker_iiko_qualification",inp=commit,timeout=30)
            need(result.strip()==b"ALTERNATIVE_SAME_ACCOUNT_PRIOR_TWO_BUCKETS_COOLDOWN_UNCHANGED_COMMIT")
            newarm=dict(arm,revision=newrev);newfp=dict(fp,credential_fingerprint=alt["alternative_credential_fingerprint"])
            after=diag.read_two_auth(stack,oid,newarm,newfp,prior);afterfacts=components(stack,oid)
            need(after["snapshot"]!=before["snapshot"] and after["new"]==before["new"]
                 and all(after[k]==before[k] for k in ("account_not_before_utc","auth_not_before_utc","observed_at_utc"))
                 and afterfacts==facts)
            rp=op.put(target/"result.json",dict(version=1,classification="SAME_ACCOUNT_AUTHORITY_AMENDED_OFF_NO_PROVIDER",
                intent_sha256=intentpin,account=arm["account"],new_revision=newrev,new_credential_fingerprint=newfp["credential_fingerprint"],
                company_fingerprint=fp["company_fingerprint"],binding_sha256=fp["binding_sha256"],
                post400_index_sha256=archive_pin,alternate_receipt_sha256=receipt_pin,prior_attempt_sha256=prior,
                second_attempt_sha256=after["new"],before_snapshot_sha256=before["snapshot"],after_snapshot_sha256=after["snapshot"],
                unchanged_components=afterfacts,complete_auth_count=2,tree_count=0,provider_calls=0,new_accounts=0,
                committed_at=datetime.now(timezone.utc).isoformat()),0,0o400)
            indexpin=op.put(target/"index.json",dict(version=1,classification="AMENDED_EXISTING_ACCOUNT_OFF",intent_sha256=intentpin,result_sha256=rp),0,0o400)
            fd=os.open(target,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
            os.fsync(parent)
        finally:
            if started:
                cid=cid or stack("ps","-q","ledger").decode().strip()
                if cid:
                    row,=decode(docker("inspect",cid))
                    need(row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                    stack("stop","--timeout","30","ledger")
                    need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
                need(not eng("ps","-aq"))
                print("AMENDMENT_DEDICATED_GATE_STOPPED_NO_PROVIDER",flush=True)
        need(indexpin is not None)
        print("AMENDMENT_SAME_ACCOUNT_COMMITTED_PRIOR_TWO_COOLDOWNS_UNCHANGED_OFF "+indexpin,flush=True)
    finally:os.close(parent)

if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("ACTUAL_AUTHORITY_AMENDMENT_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:
            need(len(sys.argv)==14 and sys.argv[1] in ("--check","--amend"))
            execute(*sys.argv[1:])
        except BaseException:print("AMENDMENT_HOLD_RETAIN_INTENT_AND_LEDGER_NO_RETRY_NO_PROVIDER",flush=True);raise SystemExit(78) from None
