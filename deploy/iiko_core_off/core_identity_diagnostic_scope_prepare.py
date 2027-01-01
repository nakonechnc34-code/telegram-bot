"""Materialize CORE one-card diagnostic scope from private identity/directory/owner/policy evidence.
No database, no provider HTTP, no credential file read, no activation.
Only existing installed Docker metadata/current local absence, packaged CA and DNS.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
from datetime import datetime,timedelta,timezone

REVIEW_SHA="2e162df3e8fef3d4f3a7b45717759c66562a8c0ac4ab0bfe06f490bd08512f7d"
OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
HELPER_SHA="4c8e0f17896b2aaed045cd4103e8d0d989778d28834281071b743ff4925a309f"
RELEASE_SHA="0c5a391b36e81b3cf2d4e629298b1102186fa808d41f9db1119870100d5fe327"
BASE_RELEASE_SHA="b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128"
SCOPE_CHECK_SHA="0b6de22a1aed52ed47697d558c476a7f37f5b5172c051f36dc2f4cb5533b4285"
IDENTITY_SHA="988e402e1d955e1cec172d4fb8e41dff83223a6eab69ad0f2481b590352d50c2"
PATHS=["/api/v2/access_token","/api/inventory/v2/organizations/tree","/api/reporting/v1/olap/columns/get","/api/reporting/v1/olap/get"]
OFFICIAL_URLS=["https://api.iiko.help/docs/en/guides/restaurant-chains/","https://api.iiko.help/docs/en/concepts/api-overview/","https://api.iiko.help/docs/en/concepts/rate-limits/","https://api.iiko.help/docs/en/guides/olap-reports/"]
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def now():return datetime.now(timezone.utc)
def module(path,pin):
    p=Path(path);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0
        and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==pin)
    spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def owner(r,record,t):
    need(set(record)==set("version action owner_attested_at reviewed_at fence_until source_evidence_sha256 owner_attests_same_logical_company owner_attests_same_new_triplet_as_diagnostics owner_attests_current_known_callers_off owner_attests_known_inflight_zero fresh_remote_dashboard_verified fresh_remote_dashboard_evidence_sha256 fresh_remote_dashboard_checked_at".split()))
    need(record["version"]==1 and record["action"]=="CORE_OWNER_CURRENT_ONE_CARD_DIAGNOSTIC_FENCE_REVIEW"
         and timedelta(0)<=t-r.utc(record["reviewed_at"])<=timedelta(minutes=5)
         and timedelta(0)<=t-r.utc(record["owner_attested_at"])<=timedelta(hours=1)
         and r.utc(record["owner_attested_at"])<=r.utc(record["reviewed_at"])
         and t+timedelta(minutes=4)<r.utc(record["fence_until"])<=t+timedelta(hours=24)
         and all(record[k] is True for k in ("owner_attests_same_logical_company","owner_attests_same_new_triplet_as_diagnostics",
             "owner_attests_current_known_callers_off","owner_attests_known_inflight_zero"))
         and type(record["fresh_remote_dashboard_verified"])is bool)
    if record["fresh_remote_dashboard_verified"]:
        r.pin(record["fresh_remote_dashboard_evidence_sha256"])
        remote=r.utc(record["fresh_remote_dashboard_checked_at"])
        need(timedelta(0)<=t-remote<=timedelta(minutes=15) and t+timedelta(minutes=4)<remote+timedelta(minutes=15))
    else:
        need(record["fresh_remote_dashboard_evidence_sha256"] is record["fresh_remote_dashboard_checked_at"] is None)
    r.pin(record["source_evidence_sha256"]);return record
def policy(r,record,t):
    need(set(record)==set("version action checked_at official_urls exact_paths source_evidence_sha256 read_only_diagnostic_or_one_scoped_revenue_only max_calls max_olap no_retry no_publication quota_policy_reviewed remaining_capacity_unknown fresh_provider_portal_verified provider_license_independently_verified".split()))
    need(record["version"]==1 and record["action"]=="CORE_OFFICIAL_ONE_CARD_DIAGNOSTIC_FALLBACK_POLICY_REVIEW"
         and timedelta(0)<=t-r.utc(record["checked_at"])<=timedelta(minutes=30)
         and record["official_urls"]==OFFICIAL_URLS and record["exact_paths"]==PATHS
         and type(record["max_calls"])is int and record["max_calls"]==4 and type(record["max_olap"])is int and record["max_olap"]==1
         and record["no_retry"] is record["no_publication"] is True
         and all(record[k] is True for k in ("read_only_diagnostic_or_one_scoped_revenue_only","quota_policy_reviewed","remaining_capacity_unknown"))
         and record["fresh_provider_portal_verified"] is record["provider_license_independently_verified"] is False)
    r.pin(record["source_evidence_sha256"]);return record
def select_exact(r,commit,doc,prior_card):
    previous=commit["identity_map"]
    need(doc["active_count"]==previous["active_count"] and doc["eligible_count"]==previous["eligible_count"])
    current={x["key"]:x for x in doc["cards"]}
    prior={x["key"]:{k:x[k] for k in ("key","name","code","digest")} for x in previous["cards"]}
    need(len(current)==len(doc["cards"]) and len(prior)==len(previous["cards"]) and current==prior)
    r.mapping_digest(prior_card)
    need(current.get(prior_card["key"])==prior_card)
    selected=[x for x in previous["cards"] if all(x[k]==prior_card[k] for k in ("key","name","code","digest"))]
    need(len(selected)==1)
    return selected[0]

def historical_card(b,scopecheck,r,root,intent):
    prior_pin=r.pin(intent["proof"]["prior_index_sha256"])
    b.old_evidence(root,prior_pin)
    archive=b.folder(root/"iiko-corrected-auth-only-evidence",root)
    idx=r.decode(b.private(archive/"index.json",prior_pin))
    need(all(name in idx["files"] for name in scopecheck.NAMES))
    values={name:b.private(archive/name,idx["files"][name]) for name in scopecheck.NAMES}
    need(scopecheck.inspect_records(values)=="CORE_PRIOR_ARCHIVE_LOCAL_CARD_OK_DEPARTMENT_ORGANIZATION_UNPROVEN")
    card=r.decode(values["proof-manifest.json"])["card"]
    r.mapping_digest(card)
    return card

def assemble(r,commit,ix,intent,doc,doc_pin,prior_card,attest,attest_pin,policy_pin,local_observed,legacy_sha,cap,dns,t):
    owner(r,attest,t)
    chosen=select_exact(r,commit,doc,prior_card)
    fence=intent["fence"];need(fence["legacy_deploy_sha"]==legacy_sha
         and all(fence[k] is True for k in ("independent_fence_reviewed","all_known_callers_fenced","known_inflight_zero","integration_disconnected",
             "owner_attests_same_logical_company","owner_attests_same_new_triplet_as_diagnostics"))
         and r.utc(fence["quiet_since"])+timedelta(hours=1)<=t)
    need(t-timedelta(minutes=2)<=local_observed<=t and cap["local_extra_roots"] is False and dns["dns_only"] is True
         and dns["host"]=="api-ru.iiko.services" and dns["port"]==443 and dns["selected_ipv4"] in dns["public_ipv4"])
    need(t-timedelta(minutes=2)<=r.utc(cap["checked_at"])<=t and t-timedelta(minutes=2)<=r.utc(dns["checked_at"])<=t)
    evidence=dict(version=1,action="CORE_CURRENT_LOCAL_AND_OWNER_FENCE_HISTORICAL_REMOTE_STOP",
         historical_applied_intent_sha256=ix["intent_sha256"],historical_fence_sha256=intent["fence_sha256"],
         historical_remote_evidence_sha256=fence["evidence_sha256"],current_owner_attestation_sha256=attest_pin,
         current_local_zero_containers_checked_at=local_observed.isoformat(),current_local_container_absence_verified=True,
         historical_remote_stop_verified=True,fresh_remote_dashboard_verified=attest["fresh_remote_dashboard_verified"],
         fresh_remote_dashboard_evidence_sha256=attest["fresh_remote_dashboard_evidence_sha256"],
         fresh_remote_dashboard_checked_at=attest["fresh_remote_dashboard_checked_at"],unknown_external_callers_not_ruled_out=True,
         current_directory_evidence_sha256=doc_pin,prior_identity_index_sha256=commit["identity_index_sha256"],
         preselected_card_digest=prior_card["digest"])
    evidence_sha=sha(r.enc(evidence))
    expiry=min(t+timedelta(minutes=8),r.utc(attest["fence_until"]))
    if attest["fresh_remote_dashboard_verified"]:expiry=min(expiry,r.utc(attest["fresh_remote_dashboard_checked_at"])+timedelta(minutes=15))
    s=dict(version=1,action="CORE_INDEPENDENT_ONE_CARD_DIAGNOSTIC_FALLBACK_REVIEW",checked_at=t.isoformat(),expires_at=expiry.isoformat(),
       account=commit["account"],revision=commit["new_revision"],card=prior_card,department=chosen["department"],
       identity_index_sha256=commit["identity_index_sha256"],identity_evidence_sha256=commit["identity_result_sha256"],
       directory_evidence_sha256=commit["identity_map"]["directory_evidence_sha256"],
       provider_policy_sha256=policy_pin,old_callers_evidence_sha256=evidence_sha,
       legacy_deploy_sha=legacy_sha,quiet_since=fence["quiet_since"],fence_until=attest["fence_until"],
       provider_ca_path="/etc/ssl/certs/ca-certificates.crt",provider_ca_sha256=r.pin(cap["ca_sha256"]),provider_ipv4=dns["selected_ipv4"],
       exact_paths=list(r.FOUR),quota_policy_reviewed=True,remaining_capacity_unknown=True,independent_directory_verified=True,
       independent_department_verified=chosen["state"]=="EXACT_DEPARTMENT",active_not_office=True,
       company_authorized=True,all_known_callers_fenced=True,known_inflight_zero=True,integration_disconnected=True,
       owner_attests_current_known_callers_off=True,historical_remote_stop_verified=True,current_local_container_absence_verified=True,
       fresh_remote_dashboard_verified=attest["fresh_remote_dashboard_verified"],
       fresh_remote_dashboard_evidence_sha256=attest["fresh_remote_dashboard_evidence_sha256"],
       fresh_remote_dashboard_checked_at=attest["fresh_remote_dashboard_checked_at"],
       unknown_external_callers_not_ruled_out=True,residual_risk_requires_native_confirmation=True)
    r.scope_proof(s,commit,t)
    return s,evidence

def make_receipts(owner_source_sha,attested_at,fence_until,policy_source_sha,remote_source_sha,remote_checked_at,t):
    import re
    need(all(type(v)is str and re.fullmatch("[a-f0-9]{64}",v) for v in (owner_source_sha,policy_source_sha)))
    a,z=datetime.fromisoformat(attested_at),datetime.fromisoformat(fence_until)
    need(a.utcoffset()==z.utcoffset()==timedelta(0) and timedelta(0)<=t-a<=timedelta(hours=1)
         and t+timedelta(minutes=4)<z<=t+timedelta(hours=24))
    remote_verified=remote_source_sha!="-" or remote_checked_at!="-"
    if remote_verified:
        need(re.fullmatch("[a-f0-9]{64}",remote_source_sha) is not None)
        remote=datetime.fromisoformat(remote_checked_at)
        need(remote.utcoffset()==timedelta(0) and timedelta(0)<=t-remote<=timedelta(minutes=15)
             and t+timedelta(minutes=4)<remote+timedelta(minutes=15))
    else:need(remote_source_sha==remote_checked_at=="-")
    # Operator supplies existing independently reviewed evidence hashes;
    # this constructor records those assertions, not a verification of remote
    # status or provider license, and never authorizes provider calls.
    attest=dict(version=1,action="CORE_OWNER_CURRENT_ONE_CARD_DIAGNOSTIC_FENCE_REVIEW",owner_attested_at=a.isoformat(),
       reviewed_at=t.isoformat(),fence_until=z.isoformat(),source_evidence_sha256=owner_source_sha,
       owner_attests_same_logical_company=True,owner_attests_same_new_triplet_as_diagnostics=True,
       owner_attests_current_known_callers_off=True,owner_attests_known_inflight_zero=True,fresh_remote_dashboard_verified=remote_verified,
       fresh_remote_dashboard_evidence_sha256=remote_source_sha if remote_verified else None,
       fresh_remote_dashboard_checked_at=remote.isoformat() if remote_verified else None)
    pol=dict(version=1,action="CORE_OFFICIAL_ONE_CARD_DIAGNOSTIC_FALLBACK_POLICY_REVIEW",checked_at=t.isoformat(),
       official_urls=OFFICIAL_URLS,exact_paths=PATHS,source_evidence_sha256=policy_source_sha,
       read_only_diagnostic_or_one_scoped_revenue_only=True,max_calls=4,max_olap=1,no_retry=True,no_publication=True,quota_policy_reviewed=True,remaining_capacity_unknown=True,
       fresh_provider_portal_verified=False,provider_license_independently_verified=False)
    return attest,pol

def receipts(owner_source_sha,attested_at,fence_until,policy_source_sha,remote_source_sha,remote_checked_at,owner_out,policy_out):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    paths=[Path(owner_out),Path(policy_out)]
    need(paths[0]!=paths[1] and all(p.parent==Path("/dev/shm") and p.resolve()==p and not p.exists() for p in paths))
    values=make_receipts(owner_source_sha,attested_at,fence_until,policy_source_sha,remote_source_sha,remote_checked_at,now());hashes=[]
    for p,value in zip(paths,values):
        raw=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
        fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
        with os.fdopen(fd,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
        hashes.append(sha(raw))
    print("CORE_DIAGNOSTIC_OWNER_POLICY_RECEIPTS_PREPARED_OFF",*hashes,flush=True)

def prepare(review_script,operator,refresh,cfg,cfg_pin,src,luks,index_pin,directory_file,directory_pin,owner_file,owner_pin,policy_file,policy_pin,helper,code,output):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    code=Path(code);st=code.lstat();need(code.is_absolute() and code.resolve()==code and stat.S_ISDIR(st.st_mode)
         and st.st_uid==0 and not st.st_mode&0o022)
    r=module(code/"core_identity_diagnostic_release.py",RELEASE_SHA)
    module(code/"core_revenue_release.py",BASE_RELEASE_SHA)
    sys.path.insert(0,str(code));i=module(code/"core_identity_map_contract.py",IDENTITY_SHA)
    scopecheck=module(code/"core_scope_evidence_check.py",SCOPE_CHECK_SHA)
    b=module(review_script,REVIEW_SHA);op=module(operator,OP_SHA);rr=op.module(refresh,op.REFRESH_SHA)
    c=rr.config(cfg,r.pin(cfg_pin));src=op.sources(src);v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    h=module(helper,HELPER_SHA);root=Path(c["vault"]);fd=v.vault_fd(root,luks)
    try:
        # Validates all applied index receipts, except credential contents
        # (later real host preflight performs exact HMAC).
        chain=r.receipt_chain(b,root,index_pin);identity_ix,commit,_,_=chain
        d=root/"iiko-core-reconciled-authority-evidence"
        ix=r.decode(b.private(d/"index.json",identity_ix["reconciliation_index_sha256"]))
        intent=r.decode(b.private(d/"intent.json",ix["intent_sha256"]))
        prior_card=historical_card(b,scopecheck,r,root,intent)
        dp,ap,pp,output=map(Path,(directory_file,owner_file,policy_file,output))
        need(all(p.parent==Path("/dev/shm") and p.resolve()==p for p in (dp,ap,pp,output)))
        t=now();doc=i.directory(r.decode(b.private(dp,r.pin(directory_pin))),t)
        attest=owner(r,r.decode(b.private(ap,r.pin(owner_pin),modes=(0o400,0o600))),t)
        pol=policy(r,r.decode(b.private(pp,r.pin(policy_pin),modes=(0o400,0o600))),t)
        m,ids,docker,eng,stack=op.installed(rr,c)
        need(not eng("ps","-aq"));local_observed=now()
        _,cap=h.ca_evidence();dns=h.resolve()
        t=now();need(not eng("ps","-aq") and r.receipt_chain(b,root,index_pin)==chain
            and i.directory(r.decode(b.private(dp,directory_pin)),t)==doc
            and owner(r,r.decode(b.private(ap,owner_pin,modes=(0o400,0o600))),t)==attest
            and policy(r,r.decode(b.private(pp,policy_pin,modes=(0o400,0o600))),t)==pol)
        need(historical_card(b,scopecheck,r,root,intent)==prior_card)
        scope,evidence=assemble(r,commit,ix,intent,doc,directory_pin,prior_card,attest,owner_pin,policy_pin,local_observed,c["legacy_sha"],cap,dns,t)
        fenceout=output.with_name(output.name+".fence-evidence.json")
        tlsout=output.with_name(output.name+".ca-dns-evidence.json")
        need(not any(p.exists() for p in (output,fenceout,tlsout)))
        h.put(fenceout,r.enc(evidence),0,0o400);h.put(tlsout,r.enc(dict(ca=cap,dns=dns)),0,0o400)
        pin=h.put(output,r.enc(scope),0,0o400)
        print("CORE_DIAGNOSTIC_SCOPE_READY_OFF_NO_DATABASE_NO_PROVIDER",pin,flush=True)
    finally:os.close(fd)

if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_DIAGNOSTIC_SCOPE_MATERIALIZER_OFF")
    else:
        try:
            if len(sys.argv)==19 and sys.argv[1]=="--prepare":prepare(*sys.argv[2:])
            elif len(sys.argv)==10 and sys.argv[1]=="--receipts":receipts(*sys.argv[2:])
            else:raise ValueError("HOLD")
        except BaseException:print("CORE_DIAGNOSTIC_SCOPE_MATERIALIZER_HOLD_NO_IDENTIFIERS",flush=True);raise SystemExit(78) from None
