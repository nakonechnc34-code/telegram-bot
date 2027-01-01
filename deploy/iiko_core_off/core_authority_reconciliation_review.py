"""Private CORE authority reconciliation REVIEW ONLY; no database or provider calls."""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

DB = "wokker_iiko_qualification"
AUTH = "/api/v2/access_token"
ORGS = "/api/1/organizations"
VAULT_SHA = "06d8bfe9502229ef3bb8d1e67afaaee4f6679b9c1be14dee2c58cc6d166168d0"
NAMES = {"manifest.json", "auth_intent.json", "auth_result.json",
         "organizations_intent.json", "organizations_result.json", "summary.json"}

def need(ok):
    if not ok: raise ValueError("HOLD")
def sha(raw): return hashlib.sha256(raw).hexdigest()
def pin(s):
    need(type(s) is str and re.fullmatch("[a-f0-9]{64}", s))
    return s
def uid(s):
    need(type(s) is str and str(UUID(s)) == s and UUID(s).int)
    return s
def enc(x): return json.dumps(x, sort_keys=True, separators=(",",":")).encode()
def decode(raw):
    def pairs(xs):
        d=dict(xs);need(len(d)==len(xs));return d
    return json.loads(raw, object_pairs_hook=pairs)
def utc(s):
    d=datetime.fromisoformat(s)
    need(type(s) is str and d.utcoffset()==timedelta(0) and d.year>=2026 and d.year<=2100)
    return d
def stamp(d): return d.astimezone(timezone.utc).isoformat()
def folder(path, root, owner=0, group=0, mode=0o700):
    path=Path(path);s=path.lstat()
    need(path.resolve()==path and path.is_absolute() and path.parent==root and
         stat.S_ISDIR(s.st_mode) and s.st_uid==owner and s.st_gid==group and
         stat.S_IMODE(s.st_mode)==mode and s.st_dev==root.stat().st_dev)
    return path
def private(path, expected=None, owner=0, modes=(0o400,), limit=65536):
    path=Path(path);need(path.resolve()==path and path.is_absolute())
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==owner and
             stat.S_IMODE(s.st_mode) in modes and s.st_nlink==1 and
             s.st_dev==path.parent.stat().st_dev and 0<s.st_size<=limit)
        raw=f.read(limit+1)
    need(0<len(raw)<=limit and (expected is None or hmac.compare_digest(sha(raw),pin(expected))))
    return raw

def diagnostics(raw, candidate_pin, prior_pin, checked_at):
    need(set(raw)==NAMES)
    m=decode(raw["manifest.json"]);s=decode(raw["summary.json"])
    need(set(m)=={"utc","owner_confirmed_two_diagnostics","candidate_receipt_sha","prior_index_sha",
                  "provider_paths","max_calls","auto_retry","activation_allowed"} and
         m["owner_confirmed_two_diagnostics"] is True and m["candidate_receipt_sha"]==pin(candidate_pin) and
         m["prior_index_sha"]==pin(prior_pin) and m["provider_paths"]==[AUTH,ORGS] and
         type(m["max_calls"]) is int and m["max_calls"]==2 and m["auto_retry"] is False and
         m["activation_allowed"] is False)
    need(set(s)=={"utc","matches_18","prior_intact","runtime_off","ledger_reconciliation_required"} and
         all(s[k] is True for k in ("matches_18","prior_intact","runtime_off","ledger_reconciliation_required")))
    last=utc(m["utc"]);result=[]
    for name,path,bucket,fields in (("auth",AUTH,"auth",{"token_received"}),
                                    ("organizations",ORGS,"dictionary",{"organizations_count","unique_ids"})):
        ir=raw[name+"_intent.json"];rr=raw[name+"_result.json"]
        i=decode(ir);r=decode(rr)
        need(set(i)=={"utc","path","operation","state"} and i["path"]==path and
             i["operation"]=="one_shot" and i["state"]=="possible_request")
        need(set(r)=={"utc","path","http_status","correlation_id"}|fields and r["path"]==path and
             type(r["http_status"]) is int and r["http_status"]==200)
        if r["correlation_id"] is not None: uid(r["correlation_id"])
        if name=="auth":need(r["token_received"] is True)
        else:need(type(r["organizations_count"]) is int and r["organizations_count"]==18 and r["unique_ids"] is True)
        a,b=utc(i["utc"]),utc(r["utc"])
        need(last<=a<=b and b-a<=timedelta(minutes=2))
        last=b
        # Deterministic identity of the complete pair; no provider repeat/replay.
        digest=sha(enc({"intent":sha(ir),"result":sha(rr),"candidate_receipt":candidate_pin,"prior":prior_pin}))
        result.append(dict(method=path,bucket=bucket,intent_sha256=sha(ir),result_sha256=sha(rr),
                           evidence_sha256=digest,request=str(uuid5(NAMESPACE_URL,"wokker-core-diagnostic-request:"+digest)),
                           owner=str(uuid5(NAMESPACE_URL,"wokker-core-diagnostic-owner:"+digest)),result_at=stamp(b)))
    need(last<=utc(s["utc"])<=checked_at and checked_at-utc(s["utc"])<=timedelta(days=7))
    return result

def old_evidence(root, prior_pin):
    p=folder(root/"iiko-corrected-auth-only-evidence", root)
    ix=decode(private(p/"index.json",prior_pin))
    need(ix["version"]==1 and ix["classification"]=="CORRECTED_AUTH_HOLD_NO_RETRY" and
         ix["contains_no_binding_credentials_token_or_raw_provider_body"] is True and
         type(ix["files"]) is dict and len(ix["files"])<=40 and
         {x.name for x in p.iterdir()}==set(ix["files"])|{"index.json","intent.json"})
    intent=decode(private(p/"intent.json",ix["intent_sha256"]))
    need(intent["action"]=="owner_one_corrected_auth_only" and intent["max_calls"]==1 and
         intent["no_retry"] is True and intent["no_tree"] is True and intent["no_token_retention"] is True)
    files={}
    for n,h in ix["files"].items():
        need(re.fullmatch("[a-z0-9.\\-]+",n) and n not in ("binding","credentials.json","relay-order.json"))
        files[n]=private(p/n,h)
    arm=decode(files["proof-manifest.json"]);fp=decode(files["proof-fingerprint.json"])
    gate=decode(files["proof-gate.json"]);cor=decode(files["proof-correction-result.json"])
    old_candidate=decode(files["proof-corrected-candidate-receipt.json"])
    row=decode(files["dedicated-ledger-outcome.json"])
    err=decode(files["private-auth-error-metadata.json"])
    need(err["method"]=="AUTH" and err["http_status"]==401 and
         cor["classification"]=="OWNER_ATTESTED_SAME_ACCOUNT_CORRECTED_OFF_NO_PROVIDER" and
         cor["account"]==uid(arm["account"]) and cor["new_revision"]==uid(arm["revision"]) and
         cor["new_credential_fingerprint"]==pin(fp["credential_fingerprint"]) and
         cor["new_company_fingerprint"]==pin(fp["company_fingerprint"]) and
         sha(files["proof-corrected-candidate-receipt.json"])==intent["candidate_receipt_sha256"] and
         cor["candidate_receipt_sha256"]==intent["candidate_receipt_sha256"] and
         old_candidate["account"]==arm["account"] and old_candidate["new_credential_fingerprint"]==fp["credential_fingerprint"] and
         old_candidate["new_company_fingerprint"]==fp["company_fingerprint"] and
         old_candidate["binding_sha256"]==pin(fp["binding_sha256"]) and
         cor["after"]["snapshot"]==intent["before_snapshot_sha256"] and
         cor["prior_attempt_sha256s"]==intent["prior_attempt_sha256s"])
    old={x["digest"]:x for x in cor["after"]["attempts"]}
    need(len(old)==3 and set(old)==set(intent["prior_attempt_sha256s"]))
    hashes={x["digest"]:x for x in row["attempts"]}
    need(row["same"] is True and row["held"] is True and row["reserved"] is True and
         len(row["attempts"])==len(hashes)==4 and
         all(hashes.get(k)==v for k,v in old.items()) and
         all(pin(a["digest"]) and a["scope_ok"] is True and a["method"]==AUTH and
             a["limited_recorded"] is False and a["state"] in ("complete","uncertain") for a in hashes.values()))
    fourth,=set(hashes)-set(old);need(hashes[fourth]["state"]=="uncertain")
    need(row["reservation_matches_uncertain"] is False and row["lease_until_utc"] is not None)
    # #1015 gate record is the real DB identity (not app DB OID).
    oid=gate["database_oid"];need(type(oid) is int and oid>0)
    return dict(account=arm["account"],revision=arm["revision"],old_credential_fingerprint=fp["credential_fingerprint"],
                old_company_fingerprint=fp["company_fingerprint"],binding_sha256=fp["binding_sha256"],
                snapshot=pin(row["snapshot"]),prior_hashes=sorted(hashes),fourth=fourth,
                reservation_sha=pin(row["reservation_sha256"]),database_oid=oid)

def fingerprint_values(values,binding):
    # Exact domain separator from the trusted vault helper: one NUL byte.
    return dict(credential_fingerprint=hmac.new(binding.encode(),enc(values),hashlib.sha256).hexdigest(),
                company_fingerprint=hmac.new(binding.encode(),b"iiko-company-key-v1"+bytes([0])+values["apiKey"].encode(),hashlib.sha256).hexdigest())

def fingerprints(v, root, old, candidate_pin, prior_pin):
    c=folder(root/"iiko-wokker-core-candidate-off",root)
    need({x.name for x in c.iterdir()}=={"credentials.json","receipt.json"})
    raw=private(c/"receipt.json",candidate_pin);r=decode(raw)
    need(r["action"]=="owner_new_core_triplet_candidate_off" and r["prior_auth_index_sha"]==prior_pin and
         r["owner_reported_windows_auth_and_18_organizations"] is True and
         r["all_three_different"] is True and r["active"] is False and
         r["provider_calls"]==r["db_writes"]==r["grants_changed"]==0)
    path=folder(root/"iiko-credential-vault",root,group=10011,mode=0o750)
    prev=folder(root/"iiko-corrected-credential-candidate",root,group=10011,mode=0o750)
    origin=decode(private(path/"credentials.json",owner=10011,limit=16384))
    values=decode(private(c/"credentials.json",limit=16384))
    prior=decode(private(prev/"credentials.json",owner=10011,limit=16384))
    try:
        binding=origin["binding"]
        need(re.fullmatch("[a-f0-9]{64}",binding) and sha(binding.encode())==old["binding_sha256"] and
             v.valid(values) and v.valid(prior) and uid(values["appId"]) and
             len(values["apiKey"])==32 and all(values[k]!=prior[k] for k in values))
        bef=fingerprint_values(prior,binding);new=fingerprint_values(values,binding)
        v.verify(prior,bef,binding);v.verify(values,new,binding)
        need(bef=={"credential_fingerprint":old["old_credential_fingerprint"],"company_fingerprint":old["old_company_fingerprint"]})
        need(all(new[k]!=bef[k] for k in new))
        return new
    finally:
        origin.clear();values.clear();prior.clear()

def render(old, new, diagnostics, revision):
    account=uid(old["account"]);prev=uid(old["revision"]);rev=uid(revision)
    oldfp=pin(old["old_credential_fingerprint"]);newfp=pin(new["credential_fingerprint"])
    need(prev!=rev and oldfp!=newfp and pin(old["old_company_fingerprint"])!=pin(new["company_fingerprint"]))
    snap=pin(old["snapshot"]);reservation=pin(old["reservation_sha"]);fourth=pin(old["fourth"])
    hashes=old["prior_hashes"];need(len(hashes)==4 and sorted(set(map(pin,hashes)))==hashes and fourth in hashes)
    oid=old["database_oid"];need(type(oid) is int and oid>0)
    need(len(diagnostics)==2 and [(d["method"],d["bucket"]) for d in diagnostics]==[(AUTH,"auth"),(ORGS,"dictionary")])
    ids=[uid(d["request"]) for d in diagnostics];owners=[uid(d["owner"]) for d in diagnostics]
    need(len(set(ids+owners))==4)
    a,b=[stamp(utc(d["result_at"])) for d in diagnostics];need(utc(a)<=utc(b))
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
 THEN RAISE EXCEPTION 'core reconciliation identity HOLD'; END IF;
END $body$;
LOCK TABLE wokker_iiko_admission.account,wokker_iiko_admission.method,wokker_iiko_admission.attempt IN EXCLUSIVE MODE;
DO $body$
DECLARE before_account jsonb; after_account jsonb; before_method jsonb; before_attempt jsonb;
 before_snapshot text; affected int; actual_hashes text[];
BEGIN
 IF (SELECT count(*) FROM wokker_iiko_admission.account)<>1 OR NOT EXISTS(
 SELECT 1 FROM wokker_iiko_admission.account a JOIN wokker_iiko_admission.attempt t ON (a.account,a.owner,a.request)=(t.account,t.owner,t.request)
 WHERE a.account='{account}'::uuid AND a.revision='{prev}'::uuid AND a.credential_fingerprint='{oldfp}'
 AND a.active AND a.owner_verified AND a.shared_verified AND a.held
 AND a.lease_until<clock_timestamp() AND a.observed_at<=clock_timestamp()
 AND a.account_seconds=2 AND a.bucket_seconds=600 AND a.lease_seconds=60 AND a.ledger_limit=1000
 AND a.company_key_fingerprint IS NULL AND a.roster_credential_fingerprint IS NULL AND NOT a.company_key_verified
 AND t.method='{AUTH}' AND t.lane='sales' AND t.state='uncertain' AND NOT t.limited_recorded
 AND encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex')='{fourth}'
 AND encode(sha256(convert_to(jsonb_build_array(a.owner,a.request,a.lease_until)::text,'UTF8')),'hex')='{reservation}')
 OR (SELECT count(*) FROM wokker_iiko_admission.method)<>4
 OR EXISTS(SELECT 1 FROM wokker_iiko_admission.method WHERE account<>'{account}'::uuid OR bucket NOT IN ('auth','dictionary','metadata','olap'))
 OR (SELECT count(DISTINCT bucket) FROM wokker_iiko_admission.method)<>4
 OR (SELECT count(*) FROM wokker_iiko_admission.attempt)<>4
 OR EXISTS(SELECT 1 FROM wokker_iiko_admission.attempt t WHERE account<>'{account}'::uuid OR lane<>'sales' OR method<>'{AUTH}' OR limited_recorded)
 OR clock_timestamp()<'{b}'::timestamptz
 THEN RAISE EXCEPTION 'core reconciliation exact state HOLD'; END IF;
 SELECT array_agg(encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') ORDER BY encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex'))
 INTO actual_hashes FROM wokker_iiko_admission.attempt t;
 IF actual_hashes IS DISTINCT FROM ARRAY[{arr}] THEN RAISE EXCEPTION 'core reconciliation prior hashes HOLD'; END IF;
 SELECT to_jsonb(a) INTO before_account FROM wokker_iiko_admission.account a;
 SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) INTO before_method FROM wokker_iiko_admission.method m;
 SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) INTO before_attempt FROM wokker_iiko_admission.attempt t;
 SELECT encode(sha256(convert_to(jsonb_build_object('account',jsonb_build_array(before_account),'methods',before_method,'attempts',before_attempt)::text,'UTF8')),'hex') INTO before_snapshot;
 IF before_snapshot IS DISTINCT FROM '{snap}' THEN RAISE EXCEPTION 'core reconciliation snapshot HOLD'; END IF;
 INSERT INTO wokker_iiko_admission.attempt(account,request,owner,lane,method,state)
 VALUES ('{account}','{ids[0]}','{owners[0]}','sales','{AUTH}','complete'),
        ('{account}','{ids[1]}','{owners[1]}','sales','{ORGS}','complete');
 UPDATE wokker_iiko_admission.method SET not_before=greatest(not_before,'{a}'::timestamptz+interval '600 seconds')
 WHERE account='{account}' AND bucket='auth';
 UPDATE wokker_iiko_admission.method SET not_before=greatest(not_before,'{b}'::timestamptz+interval '600 seconds')
 WHERE account='{account}' AND bucket='dictionary';
 -- Keep held YES: no startup/release authorization; expire only local stale reservation.
 UPDATE wokker_iiko_admission.account SET revision='{rev}',credential_fingerprint='{newfp}',held=true,
 owner=NULL,request=NULL,lease_until=NULL,observed_at=greatest(observed_at,'{b}'::timestamptz),
 not_before=greatest(not_before,'{b}'::timestamptz+interval '2 seconds')
 WHERE account='{account}' AND revision='{prev}' AND credential_fingerprint='{oldfp}' AND held AND lease_until<clock_timestamp();
 GET DIAGNOSTICS affected=ROW_COUNT;
 SELECT to_jsonb(a) INTO after_account FROM wokker_iiko_admission.account a;
 IF affected<>1
 OR (after_account-ARRAY['revision','credential_fingerprint','owner','request','lease_until','observed_at','not_before']) IS DISTINCT FROM (before_account-ARRAY['revision','credential_fingerprint','owner','request','lease_until','observed_at','not_before'])
 OR after_account->>'revision' IS DISTINCT FROM '{rev}' OR after_account->>'credential_fingerprint' IS DISTINCT FROM '{newfp}'
 OR after_account->>'held' IS DISTINCT FROM 'true' OR after_account->>'owner' IS NOT NULL OR after_account->>'request' IS NOT NULL OR after_account->>'lease_until' IS NOT NULL
 OR (after_account->>'not_before')::timestamptz < (before_account->>'not_before')::timestamptz
 OR (after_account->>'observed_at')::timestamptz < (before_account->>'observed_at')::timestamptz
 OR before_attempt IS DISTINCT FROM (SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t WHERE request NOT IN ('{ids[0]}','{ids[1]}'))
 OR (SELECT count(*) FROM wokker_iiko_admission.attempt)<>6
 OR (SELECT count(*) FROM wokker_iiko_admission.attempt WHERE request IN ('{ids[0]}','{ids[1]}') AND state='complete' AND NOT limited_recorded)<>2
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(before_method) AS m JOIN wokker_iiko_admission.method n ON n.bucket=m->>'bucket'
 WHERE n.not_before<(m->>'not_before')::timestamptz OR (to_jsonb(n)-'not_before') IS DISTINCT FROM (m-'not_before')
 OR (n.bucket NOT IN ('auth','dictionary') AND to_jsonb(n) IS DISTINCT FROM m))
 THEN RAISE EXCEPTION 'core reconciliation immutable history HOLD'; END IF;
END $body$;
SELECT 'CORE_SAME_ACCOUNT_SIX_ATTEMPTS_REVIEW_HELD_ROLLBACK';
ROLLBACK;
"""

def review(helper, root, luks, prior_pin, candidate_pin, dest):
    helper=Path(helper);s=helper.lstat()
    need(helper.resolve()==helper and helper.is_absolute() and stat.S_ISREG(s.st_mode) and s.st_uid==0
         and not s.st_mode&0o022 and sha(helper.read_bytes())==VAULT_SHA)
    spec=importlib.util.spec_from_file_location("vault_guard",helper);v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v)
    v.environment();root=Path(root);fd=v.vault_fd(root,luks)
    try:
        old=old_evidence(root,pin(prior_pin))
        new=fingerprints(v,root,old,pin(candidate_pin),prior_pin)
        d=folder(root/"iiko-wokker-core-connectivity-evidence",root)
        need({x.name for x in d.iterdir()}==NAMES)
        raw={n:private(d/n) for n in NAMES}
        steps=diagnostics(raw,candidate_pin,prior_pin,datetime.now(timezone.utc))
        rev=str(uuid4());sql=render(old,new,steps,rev).encode()
        out=Path(dest);need(out.is_absolute() and out.resolve()==out and out.parent==Path("/dev/shm") and
                             re.fullmatch("wokker-core-reconcile-[a-z0-9-]+",out.name))
        v.mount_record(out.parent,"tmpfs");out.mkdir(mode=0o700)
        ofd=os.open(out,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            proof=dict(version=1,action="CORE_RECONCILIATION_ROLLBACK_REVIEW_ONLY",active=False,
                       separate_owner_apply_approval_required=True,provider_calls=0,db_writes=0,grants_changed=0,
                       new_accounts=0,prior_index_sha256=prior_pin,candidate_receipt_sha256=candidate_pin,
                       connectivity_files={n:sha(b) for n,b in raw.items()},old=old,new=new,revision=rev,
                       diagnostic_attempts=steps,sql_sha256=sha(sql),checked_at=stamp(datetime.now(timezone.utc)),
                       collector_read_allowed=False,company_mode_verified=False)
            v.write(ofd,"review.sql",sql,0,0o400)
            v.write(ofd,"proof.json",enc(proof),0,0o400);os.fsync(ofd)
            print("CORE_RECONCILIATION_REVIEW_ONLY_NO_PROVIDER_NO_DATABASE "+sha(enc(proof)),flush=True)
        finally:os.close(ofd)
    finally:os.close(fd)

if __name__=="__main__":
    try:
        need(len(sys.argv)==8 and sys.argv[1]=="--review")
        review(*sys.argv[2:])
    except BaseException:
        print("CORE_RECONCILIATION_HOLD_NO_PROVIDER_NO_DATABASE",flush=True);raise SystemExit(78) from None
