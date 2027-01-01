"""Exact same-account one-shot release/re-hold SQL generation and root receipt validation.

This module never executes SQL or contacts iiko. Host orchestrator owns the
transaction, durable single-use intent, native consent and isolated relay.
"""
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from uuid import UUID

AUTH="/api/v2/access_token"
ORG="/api/1/organizations"
FOUR=(AUTH,"/api/inventory/v2/organizations/tree","/api/reporting/v1/olap/columns/get","/api/reporting/v1/olap/get")
LIMITS=(2,600,60,1000)
DB="wokker_iiko_qualification"
FORMAT="CORE_DIAGNOSTIC_FALLBACK_PRIVATE_V1_NOT_PUBLISHABLE"
INDEX="CORE_SAME_ACCOUNT_SIX_ATTEMPTS_RECONCILED_COLLECTOR_READ_ONLY_HELD_OFF"
PHRASE="1"  # Exact native answer, only to the scoped one-shot prompt.
SNAPSHOT="""encode(sha256(convert_to(jsonb_build_object(
 'account',(SELECT jsonb_agg(to_jsonb(a) ORDER BY account) FROM wokker_iiko_admission.account a),
 'methods',(SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m),
 'attempts',(SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t)
 )::text,'UTF8')),'hex')"""
ROWS="""(SELECT jsonb_agg(jsonb_build_object(
 'digest',encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex'),
 'lane',lane,'method',method,'state',state,'limited_recorded',limited_recorded)
 ORDER BY encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex')) FROM wokker_iiko_admission.attempt t)"""

def need(v):
    if not v:raise ValueError("CORE_REVENUE_HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def decode(raw):
    def pairs(xs):d=dict(xs);need(len(d)==len(xs));return d
    return json.loads(raw,object_pairs_hook=pairs)
def pin(v):need(type(v)is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(s):need(type(s)is str and str(UUID(s))==s and UUID(s).int);return s
def utc(v):
    d=datetime.fromisoformat(v);need(type(v)is str and d.utcoffset()==timedelta(0) and 2026<=d.year<=2100);return d
def valid_key(v):return type(v)is str and re.fullmatch(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}",v) is not None
def mapping_digest(card):
    # #1002 exact alphabet (no transliteration/case fold); original #920
    # mapping digest encoding and field limits remain unchanged.
    need(set(card)=={"key","name","code","digest"} and valid_key(card["key"]))
    need(all(type(card[k])is str and 0<len(card[k])<=limit and card[k]==card[k].strip() and card[k].isprintable()
             for k,limit in (("name",150),("code",40))))
    value=sha(json.dumps([card["key"],card["name"],card["code"]],separators=(",",":"),ensure_ascii=False).encode())
    need(hmac.compare_digest(value,pin(card["digest"])))
    return value

def six_rows(rows,prior=None):
    need(type(rows)is list and 6<=len(rows)<=10 and len({pin(x["digest"]) for x in rows})==len(rows))
    need(all(set(x)=={"digest","method","lane","state","limited_recorded"} and x["lane"]=="sales"
             and type(x["limited_recorded"])is bool and x["state"] in ("claimed","complete","limited","uncertain") for x in rows))
    if prior is None:
        need(len(rows)==6 and all(x["limited_recorded"] is False and x["state"] in ("complete","uncertain") for x in rows)
             and sum(x["method"]==AUTH for x in rows)==5 and sum(x["method"]==ORG and x["state"]=="complete" for x in rows)==1)
        return []
    by={x["digest"]:x for x in rows};need(all(by.get(x["digest"])==x for x in prior))
    new=[x for x in rows if x["digest"] not in {y["digest"] for y in prior}]
    need(len({x["method"] for x in new})==len(new) and {x["method"] for x in new}==set(FOUR[:len(new)]))
    for p in FOUR[:max(0,len(new)-1)]:
        row=next(x for x in new if x["method"]==p)
        need(row["state"]=="complete" and row["limited_recorded"] is False)
    return new

def reconciliation_chain(b,root,index_pin):
    d=b.folder(root/"iiko-core-reconciled-authority-evidence",root)
    need({x.name for x in d.iterdir()}=={"intent.json","commit-result.json","publication-result.json","index.json"})
    ix=decode(b.private(d/"index.json",pin(index_pin)))
    need(ix["version"]==1 and ix["classification"]==INDEX and ix["ledger_stopped"] is ix["held"] is True
         and ix["activation_allowed"] is False and ix["provider_calls"]==0)
    intent=decode(b.private(d/"intent.json",pin(ix["intent_sha256"])))
    commit=decode(b.private(d/"commit-result.json",pin(ix["commit_result_sha256"])))
    pub=decode(b.private(d/"publication-result.json",pin(ix["publication_result_sha256"])))
    collector=b.folder(root/"iiko-wokker-core-reconciled-collector",root,group=10011,mode=0o750)
    need({x.name for x in collector.iterdir()}=={"credentials.json","receipt.json"})
    cr=decode(b.private(collector/"receipt.json",pin(ix["collector_receipt_sha256"])))
    need(intent["action"]=="CORE_SAME_ACCOUNT_OFF_REVIEWED_COMMIT_AND_READ_ONLY_PUBLICATION" and
         intent["activation_allowed"] is False and intent["owner_approval"]["activation_approved"] is False
         and commit["action"]=="CORE_SAME_ACCOUNT_SIX_ATTEMPTS_COMMITTED_HELD_OFF" and commit["held"] is True
         and commit["activation_allowed"] is False and commit["provider_calls"]==commit["new_accounts"]==0
         and commit["intent_sha256"]==ix["intent_sha256"] and commit["review_sha256"]==intent["proof_sha256"]
         and commit["new_revision"]==intent["proof"]["revision"] and commit["account"]==intent["proof"]["old"]["account"]
         and commit["old_revision"]==intent["proof"]["old"]["revision"]
         and commit["credential_fingerprint"]==intent["proof"]["new"]["credential_fingerprint"]
         and commit["company_fingerprint"]==intent["proof"]["new"]["company_fingerprint"]
         and commit["binding_sha256"]==intent["proof"]["old"]["binding_sha256"]
         and pub["action"]=="CORE_COLLECTOR_CREDENTIAL_READ_ONLY_HELD_OFF" and pub["activation_allowed"] is False and pub["held"] is True
         and pub["provider_calls"]==0 and pub["collector_uid"]==10011 and pub["intent_sha256"]==ix["intent_sha256"]
         and pub["commit_result_sha256"]==ix["commit_result_sha256"]
         and pub["collector_receipt_sha256"]==ix["collector_receipt_sha256"]
         and pub["collector_directory"]=="iiko-wokker-core-reconciled-collector"
         and cr["action"]=="CORE_RECONCILED_COLLECTOR_READ_ONLY_HELD_OFF" and cr["held"] is True and cr["active"] is False
         and cr["uid"]==10011 and cr["read_only_mount_required"] is True and cr["provider_calls"]==cr["new_accounts"]==0
         and cr["intent_sha256"]==ix["intent_sha256"] and cr["commit_result_sha256"]==ix["commit_result_sha256"]
         and cr["review_sha256"]==commit["review_sha256"]
         and cr["account"]==commit["account"] and cr["revision"]==commit["new_revision"]
         and all(cr[k]==commit[k] for k in ("credential_fingerprint","company_fingerprint","binding_sha256")))
    need(uid(commit["account"]) and uid(commit["old_revision"])!=uid(commit["new_revision"])
         and type(commit["database_oid"])is int and commit["database_oid"]>0)
    after=commit["after"];need(all(after[k] is True for k in ("same","six_total","two_completed","buckets"))
         and pin(commit["after_snapshot_sha256"])==after["snapshot"] and after["prior_hashes"]==commit["prior_hashes"])
    six_rows(after["attempts"]);old=set(commit["prior_hashes"])
    need(len(old)==4 and old.issubset({x["digest"] for x in after["attempts"]})
         and all(x["method"]==AUTH for x in after["attempts"] if x["digest"] in old))
    new=[x for x in after["attempts"] if x["digest"] not in old]
    need({x["method"] for x in new}=={AUTH,ORG} and all(x["state"]=="complete" for x in new))
    need([x["bucket"] for x in after["bucket_times"]]==["auth","dictionary","metadata","olap"])
    return ix,commit,cr,collector/"credentials.json"

def scope_proof(r,commit,now):
    need(set(r)==set("version action checked_at expires_at account revision card department identity_index_sha256 directory_evidence_sha256 identity_evidence_sha256 provider_policy_sha256 old_callers_evidence_sha256 legacy_deploy_sha quiet_since fence_until provider_ca_path provider_ca_sha256 provider_ipv4 quota_policy_reviewed remaining_capacity_unknown exact_paths independent_directory_verified independent_department_verified active_not_office company_authorized all_known_callers_fenced known_inflight_zero integration_disconnected owner_attests_current_known_callers_off historical_remote_stop_verified current_local_container_absence_verified fresh_remote_dashboard_verified fresh_remote_dashboard_evidence_sha256 fresh_remote_dashboard_checked_at unknown_external_callers_not_ruled_out residual_risk_requires_native_confirmation".split()))
    need(r["version"]==1 and r["action"]=="CORE_INDEPENDENT_ONE_CARD_DIAGNOSTIC_FALLBACK_REVIEW"
         and r["account"]==commit["account"] and r["revision"]==commit["new_revision"]
         and timedelta(0)<=now-utc(r["checked_at"])<=timedelta(minutes=5)
         and now+timedelta(seconds=150)<utc(r["expires_at"])<=now+timedelta(minutes=10)
         and utc(r["quiet_since"])+timedelta(hours=1)<=now
         and utc(r["fence_until"])>=utc(r["expires_at"])
         and re.fullmatch("[a-f0-9]{40}",r["legacy_deploy_sha"])
         and r["exact_paths"]==list(FOUR)
         and all(r[k] is True for k in ("quota_policy_reviewed","remaining_capacity_unknown",
             "independent_directory_verified","active_not_office","company_authorized",
             "all_known_callers_fenced","known_inflight_zero","integration_disconnected","owner_attests_current_known_callers_off",
             "historical_remote_stop_verified","current_local_container_absence_verified","unknown_external_callers_not_ruled_out","residual_risk_requires_native_confirmation"))
         and type(r["fresh_remote_dashboard_verified"])is bool)
    if r["fresh_remote_dashboard_verified"]:
        pin(r["fresh_remote_dashboard_evidence_sha256"]);remote=utc(r["fresh_remote_dashboard_checked_at"])
        need(timedelta(0)<=now-remote<=timedelta(minutes=15) and utc(r["expires_at"])<=remote+timedelta(minutes=15))
    else:
        need(r["fresh_remote_dashboard_evidence_sha256"] is r["fresh_remote_dashboard_checked_at"] is None)
    card=r["card"];mapping_digest(card)
    pin(card["digest"])
    need(r["identity_index_sha256"]==commit["identity_index_sha256"]
         and r["identity_evidence_sha256"]==commit["identity_result_sha256"]
         and r["directory_evidence_sha256"]==commit["identity_map"]["directory_evidence_sha256"])
    selected=[x for x in commit["identity_map"]["cards"] if x["key"]==card["key"]]
    need(len(selected)==1 and all(selected[0][k]==card[k] for k in ("key","name","code","digest")))
    prior=selected[0]
    # The earlier map may have zero strict UUID matches. This authorizes only
    # a bounded diagnostic for one exact local card, NOT a report identity.
    if prior["state"]=="HOLD_NO_EXACT_DEPARTMENT":
        need(prior["department"] is r["department"] is None and r["independent_department_verified"] is False)
    else:
        need(prior["state"]=="EXACT_DEPARTMENT" and uid(r["department"])==prior["department"]
             and r["independent_department_verified"] is True)
    for k in ("directory_evidence_sha256","identity_evidence_sha256","provider_policy_sha256","old_callers_evidence_sha256","provider_ca_sha256"):pin(r[k])
    need(Path(r["provider_ca_path"]).is_absolute())
    return r

def identity(commit,held):
    ac=uid(commit["account"]);rev=uid(commit["new_revision"]);fp=pin(commit["credential_fingerprint"]);oid=commit["database_oid"]
    need(type(oid)is int and oid>0)
    common=f"""current_database()='{DB}' AND current_user='postgres' AND inet_server_addr() IS NULL
 AND current_setting('listen_addresses')='' AND current_setting('server_version_num')='170012'
 AND (SELECT oid::int8 FROM pg_database WHERE datname=current_database())={oid}
 AND (SELECT count(*)=1 AND bool_and(account='{ac}'::uuid AND revision='{rev}'::uuid
 AND credential_fingerprint='{fp}' AND active AND owner_verified AND shared_verified
 AND account_seconds=2 AND bucket_seconds=600 AND lease_seconds=60 AND ledger_limit=1000
 AND company_key_fingerprint IS NULL AND roster_credential_fingerprint IS NULL AND NOT company_key_verified
 """
    if held:
        common+=" AND held AND owner IS NULL AND request IS NULL AND lease_until IS NULL"
    return common+" ) FROM wokker_iiko_admission.account)"

def header():
    return """BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL TIME ZONE 'UTC';
SET LOCAL DateStyle='ISO, YMD';
"""
def release_sql(commit,*,review):
    # No time, owner, lease, bucket or prior attempt reset. Exact existing
    # row snapshot, all four cooldowns elapsed, advisory fence.
    held=pin(commit["after_snapshot_sha256"]);ac=uid(commit["account"]);rev=uid(commit["new_revision"])
    return header()+f"""DO $guard$
BEGIN
 IF NOT pg_try_advisory_xact_lock(6144,977) THEN RAISE EXCEPTION 'batch busy'; END IF;
 PERFORM 1 FROM wokker_iiko_admission.account FOR UPDATE;
 PERFORM 1 FROM wokker_iiko_admission.method FOR UPDATE;
 IF NOT (({identity(commit,True)}) AND {SNAPSHOT}='{held}'
  AND (SELECT count(*)=8 FROM wokker_iiko_admission.attempt)
  AND (SELECT not_before<=clock_timestamp() AND observed_at<=clock_timestamp() FROM wokker_iiko_admission.account)
  AND (SELECT count(*)=4 AND bool_and(not_before<=clock_timestamp()) FROM wokker_iiko_admission.method))
 THEN RAISE EXCEPTION 'hold'; END IF;
 UPDATE wokker_iiko_admission.account SET held=FALSE WHERE account='{ac}'::uuid AND revision='{rev}'::uuid AND held;
 IF NOT FOUND THEN RAISE EXCEPTION 'hold'; END IF;
END $guard$;
SELECT jsonb_build_object('snapshot',{SNAPSHOT},'attempts',{ROWS},
 'held',(SELECT held FROM wokker_iiko_admission.account),'reserved',(SELECT owner IS NOT NULL OR request IS NOT NULL OR lease_until IS NOT NULL FROM wokker_iiko_admission.account));
"""+("ROLLBACK;\n" if review else "COMMIT;\n")

def inspect_sql(commit):
    return header()+f"""SELECT jsonb_build_object('same',({identity(commit,False)}),
 'snapshot',{SNAPSHOT},'attempts',{ROWS}, 'held',(SELECT held FROM wokker_iiko_admission.account),
 'reserved',(SELECT owner IS NOT NULL OR request IS NOT NULL OR lease_until IS NOT NULL FROM wokker_iiko_admission.account));
ROLLBACK;
"""

def rehold_sql(commit):
    # Preserve pending/uncertain reservations, all timestamps and attempts.
    ac=uid(commit["account"]);rev=uid(commit["new_revision"])
    return header()+f"""DO $guard$
BEGIN
 IF NOT pg_try_advisory_xact_lock(6144,977) THEN RAISE EXCEPTION 'batch busy'; END IF;
 PERFORM 1 FROM wokker_iiko_admission.account FOR UPDATE;
 IF NOT ({identity(commit,False)}) THEN RAISE EXCEPTION 'identity'; END IF;
 UPDATE wokker_iiko_admission.account SET held=TRUE WHERE account='{ac}'::uuid AND revision='{rev}'::uuid;
 IF NOT FOUND THEN RAISE EXCEPTION 'hold'; END IF;
END $guard$;
SELECT jsonb_build_object('snapshot',{SNAPSHOT},'attempts',{ROWS},
 'held',(SELECT held FROM wokker_iiko_admission.account),'reserved',(SELECT owner IS NOT NULL OR request IS NOT NULL OR lease_until IS NOT NULL FROM wokker_iiko_admission.account));
COMMIT;
"""

def check_rows(rows,prior=None):
    need(type(rows)is list and 8<=len(rows)<=12 and len({pin(x["digest"]) for x in rows})==len(rows))
    need(all(set(x)=={"digest","method","lane","state","limited_recorded"} and x["lane"]=="sales"
             and type(x["limited_recorded"])is bool and x["state"] in ("claimed","complete","limited","uncertain") for x in rows))
    if prior is None:
        need(len(rows)==8 and all(x["limited_recorded"] is False and x["state"] in ("complete","uncertain") for x in rows)
             and sum(x["method"]==AUTH for x in rows)==6
             and sum(x["method"]==ORG and x["state"]=="complete" for x in rows)==1
             and sum(x["method"]==FOUR[1] and x["state"]=="complete" for x in rows)==1)
        return []
    check_rows(prior)
    by={x["digest"]:x for x in rows};need(all(by.get(x["digest"])==x for x in prior))
    new=[x for x in rows if x["digest"] not in {y["digest"] for y in prior}]
    need(len({x["method"] for x in new})==len(new) and {x["method"] for x in new}==set(FOUR[:len(new)]))
    for p in FOUR[:max(0,len(new)-1)]:
        row=next(x for x in new if x["method"]==p)
        need(row["state"]=="complete" and row["limited_recorded"] is False)
    return new

def identity_candidate(doc,commit,ix):
    # Independent identity artifact is not report permission or org mapping.
    need(set(doc)==set("format account revision reconciliation_index_sha256 arm_sha256 commit_receipt_sha256 scope_receipt_sha256 release_snapshot_sha256 complete_ledger_sha256 directory_evidence_sha256 observed_at publication_allowed organization_mapping_qualified report_access_qualified cards matched_count eligible_count active_count".split()))
    need(doc["format"]=="CORE_IDENTITY_MAP_PRIVATE_V1_NOT_REPORT_AUTHORITY"
         and doc["account"]==commit["account"] and doc["revision"]==commit["new_revision"]
         and doc["reconciliation_index_sha256"]==ix["reconciliation_index_sha256"]
         and all(doc[x] is False for x in ("publication_allowed","organization_mapping_qualified","report_access_qualified"))
         and type(doc["active_count"])is int and type(doc["eligible_count"])is int
         and 1<=doc["eligible_count"]<=doc["active_count"]<=50
         and type(doc["cards"])is list and len(doc["cards"])==doc["eligible_count"])
    for k in ("arm_sha256","commit_receipt_sha256","scope_receipt_sha256","release_snapshot_sha256","complete_ledger_sha256","directory_evidence_sha256"):pin(doc[k])
    need(timedelta(0)<=datetime.now(timezone.utc)-utc(doc["observed_at"])<=timedelta(minutes=30))
    keys=set();ids=set()
    for c in doc["cards"]:
        need(set(c)=={"key","name","code","digest","department","state"}
             and c["key"] not in keys and c["key"].casefold()!="office" and c["name"].casefold()!="офис")
        mapping_digest({k:c[k] for k in ("key","name","code","digest")});keys.add(c["key"])
        if c["state"]=="EXACT_DEPARTMENT":
            u=uid(c["department"]);need(u not in ids);ids.add(u)
        else:need(c["state"]=="HOLD_NO_EXACT_DEPARTMENT" and c["department"] is None)
    need(type(doc["matched_count"])is int and doc["matched_count"]==len(ids) and 0<=len(ids)<=doc["eligible_count"])
    return doc

def receipt_chain(b,root,index_pin):
    # Chain the already applied six-attempt immutable reconciliation to the
    # separate successful two-call identity completion and re-hold.
    d=b.folder(root/"iiko-core-identity-map-evidence",root)
    ix=decode(b.private(d/"index.json",pin(index_pin)))
    need(set(ix)==set("version classification intent_sha256 result_sha256 release_result_sha256 reheld_result_sha256 complete_result_sha256 reconciliation_index_sha256 scope_receipt_sha256 directory_evidence_sha256 manifest_sha256 held ledger_stopped provider_calls publication_allowed organization_mapping_qualified report_access_qualified matched_count eligible_count active_count".split())
         and ix["version"]==1 and ix["classification"]=="CORE_PRIVATE_IDENTITY_MAP_STAGED_HELD_OFF"
         and ix["held"] is ix["ledger_stopped"] is True and type(ix["provider_calls"])is int and ix["provider_calls"]==2
         and ix["publication_allowed"] is ix["organization_mapping_qualified"] is ix["report_access_qualified"] is False)
    original,commit,cred_receipt,credential=reconciliation_chain(b,root,pin(ix["reconciliation_index_sha256"]))
    intent=decode(b.private(d/"intent.json",pin(ix["intent_sha256"])))
    release=decode(b.private(d/"release-result.json",pin(ix["release_result_sha256"])))
    complete=decode(b.private(d/"complete-result.json",pin(ix["complete_result_sha256"])))
    reheld=decode(b.private(d/"reheld-result.json",pin(ix["reheld_result_sha256"])))
    version=pin(ix["result_sha256"])
    doc=identity_candidate(decode(b.private(d/(version+".json"),version,limit=150000)),commit,ix)
    need(set(intent)==set("version action scope index directory_evidence_sha256 manifest_sha256 approval held_snapshot released_snapshot release_sql_sha256 activation_allowed_only_this_batch".split())
         and intent["version"]==1 and intent["action"]=="CORE_ONE_TWO_READ_IDENTITY_RELEASE_NO_RETRY"
         and intent["scope"]==ix["scope_receipt_sha256"] and intent["index"]==ix["reconciliation_index_sha256"]
         and intent["manifest_sha256"]==ix["manifest_sha256"]==doc["arm_sha256"]
         and intent["directory_evidence_sha256"]==ix["directory_evidence_sha256"]==doc["directory_evidence_sha256"]
         and intent["held_snapshot"]==commit["after_snapshot_sha256"]
         and intent["released_snapshot"]==release["snapshot"]==doc["release_snapshot_sha256"]
         and intent["activation_allowed_only_this_batch"] is True
         and doc["commit_receipt_sha256"]==original["commit_result_sha256"]
         and doc["scope_receipt_sha256"]==ix["scope_receipt_sha256"]
         and doc["complete_ledger_sha256"]==complete["snapshot"]
         and all(ix[k]==doc[k] for k in ("matched_count","eligible_count","active_count")))
    approval=intent["approval"]
    need(set(approval)=={"checked_at","scope_sha256","reconciliation_index_sha256","phrase","max_calls","paths","no_retry","no_publication","residual_unknown_external_callers_accepted"}
         and approval["scope_sha256"]==ix["scope_receipt_sha256"]
         and approval["reconciliation_index_sha256"]==ix["reconciliation_index_sha256"]
         and approval["phrase"]=="1" and type(approval["max_calls"])is int and approval["max_calls"]==2
         and approval["paths"]==list(FOUR[:2]) and approval["no_retry"] is approval["no_publication"] is True
         and approval["residual_unknown_external_callers_accepted"] is True
         and timedelta(0)<=utc(doc["observed_at"])-utc(approval["checked_at"])<=timedelta(minutes=10))
    pin(intent["release_sql_sha256"]);pin(release["snapshot"]);pin(complete["snapshot"]);pin(reheld["snapshot"])
    need(set(release)==set(reheld)=={"snapshot","attempts","held","reserved"}
         and set(complete)=={"same","snapshot","attempts","held","reserved"}
         and release["held"] is release["reserved"] is False
         and complete["same"] is True and complete["held"] is complete["reserved"] is False
         and reheld["held"] is True and reheld["reserved"] is False
         and release["attempts"]==commit["after"]["attempts"]
         and complete["attempts"]==reheld["attempts"]
         and reheld["snapshot"]!=complete["snapshot"])
    added=six_rows(complete["attempts"],release["attempts"])
    need(len(added)==2 and {x["method"] for x in added}==set(FOUR[:2])
         and all(x["state"]=="complete" and x["limited_recorded"] is False for x in added))
    check_rows(reheld["attempts"])
    # The current held snapshot and all eight prior row bytes are now the
    # release pin. Keep original reconciled receipt/revision/HMAC identities.
    from copy import deepcopy
    commit=deepcopy(commit);commit["after_snapshot_sha256"]=reheld["snapshot"]
    commit["after"]["attempts"]=reheld["attempts"]
    commit["identity_index_sha256"]=index_pin
    commit["identity_result_sha256"]=version
    commit["identity_map"]=doc
    # Preserve the upstream original commit receipt, not a fabricated one.
    ix=dict(ix,commit_result_sha256=original["commit_result_sha256"])
    return ix,commit,cred_receipt,credential

def complete_prefix(rows,prior):
    """Only transport-complete physical prefix, without rewriting the eight.
    A semantic rejection is an explicitly private diagnostic, never report proof.
    """
    new=check_rows(rows,prior)
    need(len(new) in (2,3,4) and all(x["state"]=="complete" and x["limited_recorded"] is False for x in new))
    return len(new)

def completion_kind(rows,prior,report_access_qualified,days,dates):
    """Return exact completion class, no publication or actual qualification.
    The host separately validates candidate content and semantic scope/echo.
    """
    count=complete_prefix(rows,prior)
    need(type(report_access_qualified)is bool and type(days)is dict)
    if report_access_qualified:
        need(count==4 and type(dates)is list and len(dates)==2 and len(set(dates))==2
             and set(days)==set(dates))
        for value in days.values():
            need(type(value)is dict and set(value)=={"rows","content_sha256"}
                 and type(value["rows"])is list and 0<len(value["rows"])<=500
                 and sha(enc(value["rows"]))==pin(value["content_sha256"]) and len(enc(value["rows"]))<=256000
                 and all(type(row)is dict and set(row)=={"hour","payment","amount","hour_checks","hour_discount","payment_checks"}
                         and row["hour_checks"] is row["hour_discount"] is row["payment_checks"] is None
                         and type(row["hour"])is int and 0<=row["hour"]<=23
                         and type(row["payment"])is str and 0<len(row["payment"])<=150 and row["payment"]==row["payment"].strip() and row["payment"].isprintable()
                         and type(row["amount"])is str and re.fullmatch(r"-?[0-9]{1,15}\.[0-9]{2}",row["amount"]) for row in value["rows"]))
            keys=[(row["hour"],row["payment"]) for row in value["rows"]]
            need(keys==sorted(keys) and len(keys)==len(set(keys)))
        return "SCOPED_REVENUE_ONLY"
    need(not days)
    return {2:"TREE_DIAGNOSTIC_ONLY",3:"METADATA_DIAGNOSTIC_ONLY",4:"REPORT_DIAGNOSTIC_ONLY"}[count]

if __name__=="__main__":
    print("CORE_DIAGNOSTIC_FALLBACK_RELEASE_CONTRACT_OFF_NO_DATABASE_NO_PROVIDER")
