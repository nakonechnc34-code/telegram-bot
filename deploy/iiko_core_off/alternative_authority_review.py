"""Review-only same-account authority amendment. Never connects to PG.
Generated SQL ends ROLLBACK; no real amendment or provider call authorized.
"""
import json
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import stat
import sys
from uuid import UUID,uuid4
AUTH="/api/v2/access_token"
def need(ok):
    if not ok:raise ValueError("HOLD")
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(s):u=UUID(s);need(str(u)==s and u.int!=0);return s
def sha(b):return hashlib.sha256(b).hexdigest()
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def render(account,oldrevision,newrevision,oldfp,newfp,snapshot,prior,second,oid):
    account,oldrevision,newrevision=map(uid,(account,oldrevision,newrevision))
    oldfp,newfp,snapshot,prior,second=map(pin,(oldfp,newfp,snapshot,prior,second))
    need(oldrevision!=newrevision and oldfp!=newfp and prior!=second and type(oid) is int and oid>0)
    # One same account; never INSERT/truncate/reset. Stable canonical digest
    # identical to #992/#996. Explicit rollback makes accidental physical
    # invocation a rehearsal only.
    return f"""BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL TIME ZONE 'UTC';
SET LOCAL DateStyle='ISO, YMD';
DO $body$
BEGIN
 IF current_database()<>'wokker_iiko_qualification' OR current_user<>'postgres'
 OR inet_server_addr() IS NOT NULL OR current_setting('listen_addresses')<>''
 OR current_setting('server_version_num')<>'170012'
 OR (SELECT oid::int8 FROM pg_database WHERE datname=current_database())<>{oid}
 OR NOT pg_try_advisory_xact_lock(6144,977)
 THEN RAISE EXCEPTION 'authority rehearsal HOLD'; END IF;
END $body$;
LOCK TABLE wokker_iiko_admission.account,wokker_iiko_admission.method,wokker_iiko_admission.attempt IN EXCLUSIVE MODE;
DO $body$
DECLARE before_account jsonb; after_account jsonb;
 before_method jsonb; before_attempt jsonb;
 before_snapshot text; affected int; actual_hashes text[];
BEGIN
 IF (SELECT count(*) FROM wokker_iiko_admission.account)<>1 OR NOT EXISTS(
  SELECT 1 FROM wokker_iiko_admission.account WHERE account='{account}'::uuid AND revision='{oldrevision}'::uuid
   AND credential_fingerprint='{oldfp}' AND active AND owner_verified AND shared_verified
   AND owner IS NULL AND request IS NULL AND lease_until IS NULL AND NOT held
   AND account_seconds=2 AND bucket_seconds=600 AND lease_seconds=60 AND ledger_limit=1000)
 OR (SELECT count(*) FROM wokker_iiko_admission.method)<>4 OR (SELECT count(DISTINCT bucket) FROM wokker_iiko_admission.method)<>4
 OR EXISTS(SELECT 1 FROM wokker_iiko_admission.method WHERE account<>'{account}'::uuid OR bucket NOT IN ('auth','dictionary','metadata','olap'))
 OR (SELECT count(*) FROM wokker_iiko_admission.attempt)<>2
 OR EXISTS(SELECT 1 FROM wokker_iiko_admission.attempt WHERE account<>'{account}'::uuid OR lane<>'sales'
   OR method<>'{AUTH}' OR state<>'complete' OR limited_recorded)
 THEN RAISE EXCEPTION 'authority rehearsal state HOLD'; END IF;
 SELECT array_agg(encode(sha256(convert_to(to_jsonb(a)::text,'UTF8')),'hex') ORDER BY encode(sha256(convert_to(to_jsonb(a)::text,'UTF8')),'hex'))
 INTO actual_hashes FROM wokker_iiko_admission.attempt a;
 IF actual_hashes IS DISTINCT FROM ARRAY(SELECT unnest(ARRAY['{prior}','{second}']) ORDER BY 1)
 THEN RAISE EXCEPTION 'authority rehearsal prior hashes HOLD'; END IF;
 SELECT to_jsonb(a) INTO before_account FROM wokker_iiko_admission.account a;
 SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) INTO before_method FROM wokker_iiko_admission.method m;
 SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) INTO before_attempt FROM wokker_iiko_admission.attempt t;
 SELECT encode(sha256(convert_to(jsonb_build_object(
   'account',jsonb_build_array(before_account),'methods',before_method,'attempts',before_attempt
 )::text,'UTF8')),'hex') INTO before_snapshot;
 IF before_snapshot IS DISTINCT FROM '{snapshot}' THEN RAISE EXCEPTION 'authority rehearsal snapshot HOLD'; END IF;
 UPDATE wokker_iiko_admission.account SET revision='{newrevision}'::uuid,credential_fingerprint='{newfp}'
 WHERE account='{account}'::uuid AND revision='{oldrevision}'::uuid AND credential_fingerprint='{oldfp}';
 GET DIAGNOSTICS affected=ROW_COUNT;
 SELECT to_jsonb(a) INTO after_account FROM wokker_iiko_admission.account a;
 IF affected<>1 OR (after_account-'revision'-'credential_fingerprint') IS DISTINCT FROM (before_account-'revision'-'credential_fingerprint')
 OR after_account->>'revision' IS DISTINCT FROM '{newrevision}' OR after_account->>'credential_fingerprint' IS DISTINCT FROM '{newfp}'
 OR before_method IS DISTINCT FROM (SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m)
 OR before_attempt IS DISTINCT FROM (SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t)
 THEN RAISE EXCEPTION 'authority rehearsal immutable gate HOLD'; END IF;
END $body$;
SELECT 'ALTERNATIVE_SAME_ACCOUNT_PRIOR_TWO_BUCKETS_COOLDOWN_UNCHANGED_ROLLBACK';
ROLLBACK;
"""

def private(path,expected=None,maxsize=65536):
    p=Path(path);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==m.st_gid==0 and m.st_nlink==1 and stat.S_IMODE(m.st_mode) in (0o400,0o600) and 0<m.st_size<=maxsize)
        raw=f.read(maxsize+1)
    need(len(raw)<=maxsize and (expected is None or sha(raw)==pin(expected)));return raw

def prepare(vscript,vault,luks,archive_pin,alt_receipt_pin,dest):
    p=Path(vscript);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022
         and sha(p.read_bytes())=="06d8bfe9502229ef3bb8d1e67afaaee4f6679b9c1be14dee2c58cc6d166168d0")
    spec=importlib.util.spec_from_file_location("verified_original_vault",p);v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v)
    v.environment();fd=v.vault_fd(vault,luks);os.close(fd);v.mount_record(Path("/dev/shm"),"tmpfs")
    root=Path(vault);need(root.is_absolute() and root.resolve()==root)
    ar=root/"iiko-auth400-evidence";idx=decode(private(ar/"index.json",archive_pin))
    need(idx["classification"]=="HOLD_AUTH_HTTP_400_NO_TREE" and idx["contains_no_binding_or_credentials"] is True)
    def ref(n):return decode(private(ar/n,idx["files"][n]))
    diag=ref("two-auth-diagnostic.json");arm=ref("proof-manifest.json");fp=ref("proof-fingerprint.json");gate=ref("proof-gate.json")
    r=decode(private(root/"iiko-alternative-app-vault/receipt.json",alt_receipt_pin))
    need(r["action"]=="owner_one_time_alternative_app_pair_prepared_off" and r["post400_index_sha256"]==archive_pin
         and r["account"]==arm["account"] and r["original_revision"]==arm["revision"]
         and r["original_credential_fingerprint"]==fp["credential_fingerprint"]
         and r["company_fingerprint"]==fp["company_fingerprint"] and r["binding_sha256"]==fp["binding_sha256"]
         and r["prior_attempt_sha256"]==diag["old_prior_sha256"] and r["second_attempt_sha256"]==diag["new_attempt_sha256"]
         and r["current_snapshot_sha256"]==diag["current_snapshot_sha256"] and r["same_company_key"] is True and r["owner_storage_consent"] is True
         and r["provider_calls"]==r["grants_created"]==r["grants_amended"]==0 and diag["complete_auth_count"]==2 and diag["tree_count"]==0)
    revision=str(uuid4())
    sql=render(r["account"],r["original_revision"],revision,r["original_credential_fingerprint"],r["alternative_credential_fingerprint"],
               r["current_snapshot_sha256"],r["prior_attempt_sha256"],r["second_attempt_sha256"],gate["database_oid"]).encode()
    dest=Path(dest);need(dest.is_absolute() and dest.resolve()==dest and dest.parent==Path("/dev/shm"))
    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as w:w.write(sql);w.flush();os.fsync(w.fileno())
    print("ALTERNATIVE_SAME_ACCOUNT_REVIEW_SQL_ROLLBACK_ONLY "+sha(sql),flush=True)

if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("ALTERNATIVE_AUTHORITY_REPORT_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:
            need(len(sys.argv)==8 and sys.argv[1]=="--prepare")
            prepare(*sys.argv[2:])
        except BaseException:print("ALTERNATIVE_AUTHORITY_REVIEW_HOLD_NO_DATABASE",flush=True);raise SystemExit(78) from None
