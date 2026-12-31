"""OFF exact read-only denied AUTH hold diagnosis and rollback-only review."""
from datetime import datetime,timezone,timedelta
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import socket
import stat
import sys
from uuid import UUID,uuid4

OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
AUTH="/api/v2/access_token"
DB="wokker_iiko_qualification"
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(v):need(str(UUID(v))==v and UUID(v).int!=0);return v
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def enc(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def canonical(p):p=Path(p);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def utc(v):t=datetime.fromisoformat(v);need(t.utcoffset()==timedelta(0));return t
def now():return datetime.now(timezone.utc)
def private(p,expected=None,maxsize=65536):
    p=canonical(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==m.st_gid==0 and m.st_nlink==1 and stat.S_IMODE(m.st_mode) in (0o400,0o600) and 0<m.st_size<=maxsize)
        b=f.read(maxsize+1)
    need(0<len(b)<=maxsize and (expected is None or sha(b)==pin(expected)));return b
def module(p,h):
    p=canonical(p);m=p.lstat()
    need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and not m.st_mode&0o022 and m.st_nlink==1 and sha(p.read_bytes())==pin(h))
    spec=importlib.util.spec_from_file_location(p.stem,p);x=importlib.util.module_from_spec(spec);spec.loader.exec_module(x);return x
def archive(vault,indexpin):
    root=canonical(vault);p=canonical(root/"iiko-alternative-request-evidence");s=p.stat()
    need(s.st_uid==s.st_gid==0 and stat.S_IMODE(s.st_mode)==0o700 and s.st_dev==root.stat().st_dev)
    idx=decode(private(p/"index.json",indexpin))
    need(idx["version"]==1 and idx["classification"]=="ALTERNATE_REQUEST_HOLD_NO_RETRY" and idx["contains_no_binding_or_credentials_or_raw_provider_body"] is True
         and type(idx["files"]) is dict and len(idx["files"])<=40 and {x.name for x in p.iterdir()}==set(idx["files"])|{"index.json"})
    raw={}
    for n,h in idx["files"].items():
        need(re.fullmatch("[a-z0-9.\-]+",n) and n not in ("binding","credentials.json","relay-order.json"))
        raw[n]=private(p/n,h)
    a=decode(raw["proof-manifest.json"]);fp=decode(raw["proof-fingerprint.json"]);gate=decode(raw["proof-gate.json"])
    prior=decode(raw["proof-prior-review.json"]);result=decode(raw["proof-authority-result.json"]);out=decode(raw["dedicated-ledger-outcome.json"])
    err=decode(raw["private-auth-error-metadata.json"]);phase=raw["client-fixed-phase.txt"].split()
    need(err["method"]=="AUTH" and err["http_status"]==401 and b"AUTH_CLAIM_COMMITTED" in phase and b"AUTH_HTTP_401" in phase
         and "private-tree-error-metadata.json" not in raw and "private-identity-alternative.json" not in raw)
    account,revision=uid(a["account"]),uid(a["revision"]);cred=pin(fp["credential_fingerprint"]);company=pin(fp["company_fingerprint"])
    need(result["account"]==account and result["new_revision"]==revision and result["new_credential_fingerprint"]==cred and result["company_fingerprint"]==company
         and prior["authority_index_sha"] and prior["prior_attempt_sha256"]==result["prior_attempt_sha256"]
         and prior["second_attempt_sha256"]==result["second_attempt_sha256"])
    old={pin(prior["prior_attempt_sha256"]),pin(prior["second_attempt_sha256"])}
    need(out["same"] is True and out["held"] is True and out["reserved"] is True and len(out["attempts"])==3
         and all(r["method"]==AUTH and r["limited_recorded"] is False and r["scope_ok"] is True for r in out["attempts"]))
    hashes={pin(r["digest"]) for r in out["attempts"]};need(len(old)==2 and len(hashes)==3 and old<hashes
         and all(r["state"]==("complete" if r["digest"] in old else "uncertain") for r in out["attempts"]))
    need(type(gate["database_oid"]) is int and gate["database_oid"]>0)
    correlation=err.get("correlation_id")
    return dict(account=account,revision=revision,old_credential_fingerprint=cred,old_company_fingerprint=company,
         binding_sha256=pin(fp["binding_sha256"]),prior_attempt_sha256s=sorted(hashes),uncertain_third_attempt_sha256=next(iter(hashes-old)),
         ledger_snapshot_sha256=pin(out["snapshot"]),database_oid=gate["database_oid"],request_index_sha256=pin(indexpin),
         authority_index_sha256=pin(prior["authority_index_sha"]),provider_correlation_sha256=sha(uid(correlation).encode()) if correlation else None,
         account_not_before_utc=out["account_not_before_utc"],auth_not_before_utc=out["auth_not_before_utc"])
def ledger_sql(meta):
    ac,rev=uid(meta["account"]),uid(meta["revision"]);fp=pin(meta["old_credential_fingerprint"]);third=pin(meta["uncertain_third_attempt_sha256"])
    return f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL search_path=pg_catalog;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL DateStyle='ISO, YMD';
SELECT current_database()='{DB}' AND current_user='postgres' AND inet_server_addr() IS NULL
 AND current_setting('listen_addresses')='' AND current_setting('server_version_num')='170012'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_oid'
 AND current_setting('transaction_read_only')='on' AS qualified \\gset
\\if :qualified
 SELECT jsonb_build_object(
 'same', (SELECT count(*)=1 AND bool_and(account='{ac}'::uuid AND revision='{rev}'::uuid
   AND credential_fingerprint='{fp}' AND active AND owner_verified AND shared_verified
   AND account_seconds=2 AND bucket_seconds=600 AND lease_seconds=60 AND ledger_limit=1000
   AND company_key_fingerprint IS NULL AND roster_credential_fingerprint IS NULL AND NOT company_key_verified)
   FROM wokker_iiko_admission.account),
 'held',(SELECT held FROM wokker_iiko_admission.account),
 'reserved',(SELECT owner IS NOT NULL AND request IS NOT NULL AND lease_until IS NOT NULL FROM wokker_iiko_admission.account),
 'lease_expired',(SELECT lease_until<clock_timestamp() AND observed_at<=clock_timestamp() FROM wokker_iiko_admission.account),
 'reservation_matches_uncertain',(SELECT count(*)=1 FROM wokker_iiko_admission.account a JOIN wokker_iiko_admission.attempt t
   ON (a.account,a.owner,a.request)=(t.account,t.owner,t.request) WHERE t.method='{AUTH}' AND t.lane='sales'
   AND t.state='uncertain' AND encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex')='{third}'),
 'reservation_sha256',(SELECT encode(sha256(convert_to(jsonb_build_array(owner,request,lease_until)::text,'UTF8')),'hex') FROM wokker_iiko_admission.account),
 'lease_until_utc',(SELECT lease_until::text FROM wokker_iiko_admission.account),
 'observed_at_utc',(SELECT observed_at::text FROM wokker_iiko_admission.account),
 'account_not_before_utc',(SELECT not_before::text FROM wokker_iiko_admission.account),
 'bucket_times',(SELECT jsonb_agg(jsonb_build_object('bucket',bucket,'not_before_utc',not_before::text) ORDER BY bucket) FROM wokker_iiko_admission.method),
 'attempts',(SELECT jsonb_agg(jsonb_build_object('digest',encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex'),
   'method',method,'state',state,'limited_recorded',limited_recorded,'scope_ok',account='{ac}'::uuid AND lane='sales') ORDER BY request)
   FROM wokker_iiko_admission.attempt t),
 'snapshot',encode(sha256(convert_to(jsonb_build_object(
   'account',(SELECT jsonb_agg(to_jsonb(a) ORDER BY account) FROM wokker_iiko_admission.account a),
   'methods',(SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m),
   'attempts',(SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t)
 )::text,'UTF8')),'hex'));
\\endif
ROLLBACK;
"""
def read_ledger(stack,meta):
    oid=meta["database_oid"];need(type(oid) is int and oid>0)
    row=decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",DB,
         "-v","expected_oid="+str(oid),inp=ledger_sql(meta).encode(),timeout=20))
    need(all(row[k] is True for k in ("same","held","reserved","lease_expired","reservation_matches_uncertain"))
         and row["snapshot"]==meta["ledger_snapshot_sha256"] and row["account_not_before_utc"]==meta["account_not_before_utc"])
    need([x["bucket"] for x in row["bucket_times"]]==["auth","dictionary","metadata","olap"]
         and row["bucket_times"][0]["not_before_utc"]==meta["auth_not_before_utc"])
    need(len(row["attempts"])==3 and sorted(pin(a["digest"]) for a in row["attempts"])==meta["prior_attempt_sha256s"]
         and all(a["method"]==AUTH and a["scope_ok"] is True and a["limited_recorded"] is False
                  and a["state"]==("uncertain" if a["digest"]==meta["uncertain_third_attempt_sha256"] else "complete") for a in row["attempts"]))
    pin(row["reservation_sha256"]);return row
def write_new(p,b):
    p=canonical(p);need(p.parent==Path("/dev/shm") and re.fullmatch("wokker-held-[a-z0-9.\-]+",p.name))
    fd=os.open(p,os.O_WRONLY|os.O_EXCL|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
def diagnose(operator,refresh,cfg,cfgpin,src,luks,requestpin,dest):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and len(Path("/proc/swaps").read_text().splitlines())==1 and {n for _,n in socket.if_nameindex()}=={"lo"})
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));os.umask(0o077)
    need(not canonical(dest).exists())
    op=module(operator,OP_SHA);src=op.sources(src);r=op.module(refresh,op.REFRESH_SHA);c=r.config(cfg,cfgpin)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"]);fd=v.vault_fd(c["vault"],luks);os.close(fd)
    meta=archive(c["vault"],pin(requestpin));m,ids,docker,eng,stack=op.installed(r,c)
    cid=None;started=False;row=None
    try:
        started=True;stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
        fresh=dict(c);fresh.pop("ledger_cid",None);_,_,cid,_,_=r.setup_gate(fresh)
        a=read_ledger(stack,meta);b=read_ledger(stack,meta);need(a==b);row=a
    finally:
        if started:
            cid=cid or stack("ps","-q","ledger").decode().strip()
            if cid:
                rr,=decode(docker("inspect",cid));need(rr["Image"]==ids["ledger"] and rr["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                stack("stop","--timeout","30","ledger");need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
            need(not eng("ps","-aq"));print("HELD401_DEDICATED_GATE_STOPPED_READ_ONLY_NO_PROVIDER",flush=True)
    need(row is not None)
    proof=dict(version=1,classification="LOCAL_HELD_RESERVATION_EXPIRED_PROVIDER_AUTHORITY_STILL_HOLD",checked_at=now().isoformat(),
         meta=meta,ledger=row,local_no_running_containers=True,readonly=True,
         provider_no_pending_verified=False,provider_license_verified=False,release_allowed=False)
    b=enc(proof);write_new(dest,b)
    print("HELD401_LOCAL_EXACT_THREE_RESERVED_UNCERTAIN_LEASE_EXPIRED_NO_RELEASE "+sha(b),flush=True)
# No execution of the rendered file outside a disposable fixture is
# authorized by this program. Its terminal ROLLBACK is unconditional.
def review_inputs(proof,candidate,provider,owner,proofpin,candidatepin,providerpin):
    t=now();need(proof["classification"]=="LOCAL_HELD_RESERVATION_EXPIRED_PROVIDER_AUTHORITY_STILL_HOLD"
         and proof["readonly"] is True and proof["local_no_running_containers"] is True
         and proof["release_allowed"] is False and proof["provider_no_pending_verified"] is False and proof["provider_license_verified"] is False
         and timedelta(0)<=t-utc(proof["checked_at"])<=timedelta(hours=1))
    meta=proof["meta"];row=proof["ledger"]
    need(all(row[k] is True for k in ("same","held","reserved","lease_expired","reservation_matches_uncertain"))
         and row["snapshot"]==meta["ledger_snapshot_sha256"])
    need(candidate["action"]=="owner_sealed_corrected_credential_candidate_off" and candidate["active"] is False
         and candidate["provider_calls"]==candidate["db_writes"]==candidate["grants_amended"]==candidate["new_accounts"]==0
         and candidate["same_logical_company_owner_attested"] is True and candidate["company_key_bytes_corrected"] is True
         and candidate["account"]==meta["account"] and candidate["revision"]==meta["revision"]
         and candidate["old_alternative_credential_fingerprint"]==meta["old_credential_fingerprint"]
         and candidate["old_company_fingerprint"]==meta["old_company_fingerprint"]
         and candidate["binding_sha256"]==meta["binding_sha256"] and candidate["prior_attempt_sha256s"]==meta["prior_attempt_sha256s"]
         and candidate["uncertain_third_attempt_sha256"]==meta["uncertain_third_attempt_sha256"]
         and candidate["ledger_snapshot_sha256"]==meta["ledger_snapshot_sha256"] and candidate["held"] is True and candidate["reserved"] is True
         and candidate["request_index_sha256"]==meta["request_index_sha256"] and candidate["amendment_index_sha256"]==meta["authority_index_sha256"]
         and candidate["account_not_before_utc"]==meta["account_not_before_utc"] and candidate["auth_not_before_utc"]==meta["auth_not_before_utc"])
    need(pin(candidate["new_company_fingerprint"])!=pin(meta["old_company_fingerprint"])
         and pin(candidate["new_credential_fingerprint"])!=pin(meta["old_credential_fingerprint"]))
    # These are independently verified facts, not inferred from HTTP 401,
    # active portal expiry, elapsed local lease, or closed local containers.
    need(set(provider)=={"version","classification","checked_at","request_index_sha256","uncertain_third_attempt_sha256",
          "provider_correlation_sha256","request_identity_verified","candidate_receipt_sha256","current_company_fingerprint",
          "provider_source_verified","provider_confirmed_denied_auth_no_token_or_pending","provider_verified_current_key_license_active",
          "provider_verified_current_key_not_blocked","evidence_sha256"}
         and provider["version"]==1 and provider["classification"]=="OFFICIAL_PROVIDER_DENIED_REQUALIFICATION_CONFIRMED"
         and timedelta(0)<=t-utc(provider["checked_at"])<=timedelta(hours=24)
         and provider["request_index_sha256"]==meta["request_index_sha256"] and provider["uncertain_third_attempt_sha256"]==meta["uncertain_third_attempt_sha256"]
         and provider["provider_correlation_sha256"]==meta["provider_correlation_sha256"] and provider["candidate_receipt_sha256"]==candidatepin
         and provider["current_company_fingerprint"]==candidate["new_company_fingerprint"]
         and all(provider[k] is True for k in ("request_identity_verified","provider_source_verified","provider_confirmed_denied_auth_no_token_or_pending",
                  "provider_verified_current_key_license_active","provider_verified_current_key_not_blocked")))
    pin(provider["evidence_sha256"])
    need(set(owner)=={"version","action","checked_at","qualification_sha256","candidate_receipt_sha256","provider_receipt_sha256",
        "owner_same_existing_account","owner_preserve_three_attempts_and_cooldowns","owner_rollback_only_review","no_provider_calls","evidence_sha256"}
         and owner["version"]==1 and owner["action"]=="owner_review_existing_held_account_correction_only"
         and timedelta(0)<=t-utc(owner["checked_at"])<=timedelta(hours=1)
         and owner["qualification_sha256"]==proofpin and owner["candidate_receipt_sha256"]==candidatepin and owner["provider_receipt_sha256"]==providerpin
         and all(owner[k] is True for k in ("owner_same_existing_account","owner_preserve_three_attempts_and_cooldowns",
                                            "owner_rollback_only_review","no_provider_calls")))
    pin(owner["evidence_sha256"]);return meta,row

def render(meta,row,candidate,newrevision):
    ac,oldrev,newrev=uid(meta["account"]),uid(meta["revision"]),uid(newrevision)
    oldfp,newfp=pin(meta["old_credential_fingerprint"]),pin(candidate["new_credential_fingerprint"])
    snap,third,reservation=pin(meta["ledger_snapshot_sha256"]),pin(meta["uncertain_third_attempt_sha256"]),pin(row["reservation_sha256"])
    hashes=meta["prior_attempt_sha256s"];need(len(hashes)==3 and sorted(set(map(pin,hashes)))==hashes and third in hashes and oldrev!=newrev and oldfp!=newfp)
    oid=meta["database_oid"];need(type(oid) is int and oid>0)
    arr=",".join("'"+k+"'" for k in hashes)
    return f"""BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL TIME ZONE 'UTC';
SET LOCAL DateStyle='ISO, YMD';
DO $body$
BEGIN
 IF current_database()<>'{DB}' OR current_user<>'postgres'
 OR inet_server_addr() IS NOT NULL OR current_setting('listen_addresses')<>''
 OR current_setting('server_version_num')<>'170012'
 OR (SELECT oid::int8 FROM pg_database WHERE datname=current_database())<>{oid}
 OR NOT pg_try_advisory_xact_lock(6144,977)
 THEN RAISE EXCEPTION 'held correction rehearsal HOLD'; END IF;
END $body$;
LOCK TABLE wokker_iiko_admission.account,wokker_iiko_admission.method,wokker_iiko_admission.attempt IN EXCLUSIVE MODE;
DO $body$
DECLARE before_account jsonb; after_account jsonb; before_method jsonb; before_attempt jsonb;
 before_snapshot text; affected int; actual_hashes text[];
BEGIN
 IF (SELECT count(*) FROM wokker_iiko_admission.account)<>1 OR NOT EXISTS(
  SELECT 1 FROM wokker_iiko_admission.account a JOIN wokker_iiko_admission.attempt t ON (a.account,a.owner,a.request)=(t.account,t.owner,t.request)
  WHERE a.account='{ac}'::uuid AND a.revision='{oldrev}'::uuid AND a.credential_fingerprint='{oldfp}'
  AND a.active AND a.owner_verified AND a.shared_verified AND a.held AND a.owner IS NOT NULL AND a.request IS NOT NULL
  AND a.lease_until<clock_timestamp() AND a.observed_at<=clock_timestamp()
  AND a.account_seconds=2 AND a.bucket_seconds=600 AND a.lease_seconds=60 AND a.ledger_limit=1000
  AND a.company_key_fingerprint IS NULL AND a.roster_credential_fingerprint IS NULL AND NOT a.company_key_verified
  AND t.lane='sales' AND t.method='{AUTH}' AND t.state='uncertain' AND NOT t.limited_recorded
  AND encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex')='{third}'
  AND encode(sha256(convert_to(jsonb_build_array(a.owner,a.request,a.lease_until)::text,'UTF8')),'hex')='{reservation}')
 OR (SELECT count(*) FROM wokker_iiko_admission.method)<>4
 OR EXISTS(SELECT 1 FROM wokker_iiko_admission.method WHERE account<>'{ac}'::uuid OR bucket NOT IN ('auth','dictionary','metadata','olap'))
 OR (SELECT count(DISTINCT bucket) FROM wokker_iiko_admission.method)<>4
 OR (SELECT count(*) FROM wokker_iiko_admission.attempt)<>3
 OR EXISTS(SELECT 1 FROM wokker_iiko_admission.attempt t WHERE account<>'{ac}'::uuid OR lane<>'sales' OR method<>'{AUTH}' OR limited_recorded
    OR state<>CASE WHEN encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex')='{third}' THEN 'uncertain' ELSE 'complete' END)
 THEN RAISE EXCEPTION 'held correction exact state HOLD'; END IF;
 SELECT array_agg(encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') ORDER BY encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex'))
 INTO actual_hashes FROM wokker_iiko_admission.attempt t;
 IF actual_hashes IS DISTINCT FROM ARRAY[{arr}] THEN RAISE EXCEPTION 'held correction prior hashes HOLD'; END IF;
 SELECT to_jsonb(a) INTO before_account FROM wokker_iiko_admission.account a;
 SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) INTO before_method FROM wokker_iiko_admission.method m;
 SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) INTO before_attempt FROM wokker_iiko_admission.attempt t;
 SELECT encode(sha256(convert_to(jsonb_build_object('account',jsonb_build_array(before_account),'methods',before_method,'attempts',before_attempt)::text,'UTF8')),'hex') INTO before_snapshot;
 IF before_snapshot IS DISTINCT FROM '{snap}' THEN RAISE EXCEPTION 'held correction snapshot HOLD'; END IF;
 UPDATE wokker_iiko_admission.account SET revision='{newrev}'::uuid,credential_fingerprint='{newfp}',held=FALSE,owner=NULL,request=NULL,lease_until=NULL
 WHERE account='{ac}'::uuid AND revision='{oldrev}'::uuid AND credential_fingerprint='{oldfp}' AND held AND lease_until<clock_timestamp();
 GET DIAGNOSTICS affected=ROW_COUNT;
 SELECT to_jsonb(a) INTO after_account FROM wokker_iiko_admission.account a;
 IF affected<>1
 OR (after_account-ARRAY['revision','credential_fingerprint','held','owner','request','lease_until']) IS DISTINCT FROM (before_account-ARRAY['revision','credential_fingerprint','held','owner','request','lease_until'])
 OR after_account->>'revision' IS DISTINCT FROM '{newrev}' OR after_account->>'credential_fingerprint' IS DISTINCT FROM '{newfp}'
 OR after_account->>'held' IS DISTINCT FROM 'false' OR after_account->>'owner' IS NOT NULL OR after_account->>'request' IS NOT NULL OR after_account->>'lease_until' IS NOT NULL
 OR before_method IS DISTINCT FROM (SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m)
 OR before_attempt IS DISTINCT FROM (SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t)
 THEN RAISE EXCEPTION 'held correction immutable attempts/cooldowns HOLD'; END IF;
END $body$;
SELECT 'HELD401_EXISTING_ACCOUNT_CORRECTION_THREE_UNCERTAIN_IMMUTABLE_ROLLBACK';
ROLLBACK;
"""
def review(proofpath,proofpin,candidatepath,candidatepin,providerpath,providerpin,ownerpath,ownerpin,dest):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and len(Path("/proc/swaps").read_text().splitlines())==1
         and {n for _,n in socket.if_nameindex()}=={"lo"})
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));os.umask(0o077)
    proof=decode(private(proofpath,proofpin));candidate=decode(private(candidatepath,candidatepin))
    provider=decode(private(providerpath,providerpin));owner=decode(private(ownerpath,ownerpin))
    meta,row=review_inputs(proof,candidate,provider,owner,pin(proofpin),pin(candidatepin),pin(providerpin))
    sql=render(meta,row,candidate,str(uuid4())).encode();write_new(dest,sql)
    print("HELD401_REVIEW_ONLY_ROLLBACK_SQL_NO_DATABASE_NO_PROVIDER "+sha(sql),flush=True)
def main(args):
    if not args:print("HELD401_OFF_NO_PROVIDER_NO_DATABASE");return 0
    try:
        if len(args)==9 and args[0]=="--diagnose":diagnose(*args[1:])
        elif len(args)==10 and args[0]=="--review":review(*args[1:])
        else:raise ValueError("HOLD")
        return 0
    except BaseException:print("HELD401_HOLD_NO_RELEASE_NO_PROVIDER",flush=True);return 78
if __name__=="__main__":sys.exit(main(sys.argv[1:]))
if __name__=="__main__":sys.exit(main(sys.argv[1:]))
