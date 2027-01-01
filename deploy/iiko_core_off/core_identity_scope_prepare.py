"""Materialize CORE two-read scope from private applied/directory/owner/policy evidence.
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
RELEASE_SHA="b167191fbcd95f2596ca0886a0e354174a6cce53c192a837da230b8cb280f128"
IDENTITY_SHA="988e402e1d955e1cec172d4fb8e41dff83223a6eab69ad0f2481b590352d50c2"
PATHS=["/api/v2/access_token","/api/inventory/v2/organizations/tree"]
OFFICIAL_URLS=["https://api.iiko.help/docs/en/guides/restaurant-chains/","https://api.iiko.help/docs/en/concepts/api-overview/","https://api.iiko.help/docs/en/concepts/rate-limits/"]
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
    need(set(record)==set("version action owner_attested_at reviewed_at fence_until source_evidence_sha256 owner_attests_same_logical_company owner_attests_same_new_triplet_as_diagnostics owner_attests_current_known_callers_off owner_attests_known_inflight_zero fresh_remote_dashboard_verified".split()))
    need(record["version"]==1 and record["action"]=="CORE_OWNER_CURRENT_TWO_READ_IDENTITY_FENCE_REVIEW"
         and timedelta(0)<=t-r.utc(record["reviewed_at"])<=timedelta(minutes=5)
         and timedelta(0)<=t-r.utc(record["owner_attested_at"])<=timedelta(hours=1)
         and r.utc(record["owner_attested_at"])<=r.utc(record["reviewed_at"])
         and t+timedelta(minutes=4)<r.utc(record["fence_until"])<=t+timedelta(hours=24)
         and all(record[k] is True for k in ("owner_attests_same_logical_company","owner_attests_same_new_triplet_as_diagnostics",
             "owner_attests_current_known_callers_off","owner_attests_known_inflight_zero"))
         and record["fresh_remote_dashboard_verified"] is False)
    r.pin(record["source_evidence_sha256"]);return record
def policy(r,record,t):
    need(set(record)==set("version action checked_at official_urls exact_paths source_evidence_sha256 read_only_identity_only quota_policy_reviewed remaining_capacity_unknown fresh_provider_portal_verified provider_license_independently_verified".split()))
    need(record["version"]==1 and record["action"]=="CORE_OFFICIAL_TWO_READ_IDENTITY_POLICY_REVIEW"
         and timedelta(0)<=t-r.utc(record["checked_at"])<=timedelta(minutes=30)
         and record["official_urls"]==OFFICIAL_URLS and record["exact_paths"]==PATHS
         and all(record[k] is True for k in ("read_only_identity_only","quota_policy_reviewed","remaining_capacity_unknown"))
         and record["fresh_provider_portal_verified"] is record["provider_license_independently_verified"] is False)
    r.pin(record["source_evidence_sha256"]);return record
def assemble(r,i,commit,ix,intent,doc,doc_pin,attest,attest_pin,policy_pin,local_observed,legacy_sha,cap,dns,t):
    owner(r,attest,t)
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
         historical_remote_stop_verified=True,fresh_remote_dashboard_verified=False,unknown_external_callers_not_ruled_out=True)
    evidence_sha=sha(r.enc(evidence))
    expiry=min(t+timedelta(minutes=8),r.utc(attest["fence_until"]))
    s=dict(version=1,action="CORE_INDEPENDENT_ALL_ELIGIBLE_IDENTITY_TWO_READ_SCOPE_REVIEW",checked_at=t.isoformat(),expires_at=expiry.isoformat(),
       account=commit["account"],revision=commit["new_revision"],directory_evidence_sha256=doc_pin,active_count=doc["active_count"],
       eligible_count=doc["eligible_count"],provider_policy_sha256=policy_pin,old_callers_evidence_sha256=evidence_sha,
       legacy_deploy_sha=legacy_sha,quiet_since=fence["quiet_since"],fence_until=attest["fence_until"],
       provider_ca_path="/etc/ssl/certs/ca-certificates.crt",provider_ca_sha256=r.pin(cap["ca_sha256"]),provider_ipv4=dns["selected_ipv4"],
       exact_paths=list(i.PATHS),quota_policy_reviewed=True,remaining_capacity_unknown=True,independent_directory_verified=True,
       company_authorized=True,all_known_callers_fenced=True,known_inflight_zero=True,integration_disconnected=True,
       owner_attests_current_known_callers_off=True,historical_remote_stop_verified=True,current_local_container_absence_verified=True,
       fresh_remote_dashboard_verified=False,unknown_external_callers_not_ruled_out=True,residual_risk_requires_native_confirmation=True)
    i.scope_proof(s,commit,doc,doc_pin,t)
    return s,evidence

def make_receipts(owner_source_sha,attested_at,fence_until,policy_source_sha,t):
    import re
    need(all(type(v)is str and re.fullmatch("[a-f0-9]{64}",v) for v in (owner_source_sha,policy_source_sha)))
    a,z=datetime.fromisoformat(attested_at),datetime.fromisoformat(fence_until)
    need(a.utcoffset()==z.utcoffset()==timedelta(0) and timedelta(0)<=t-a<=timedelta(hours=1)
         and t+timedelta(minutes=4)<z<=t+timedelta(hours=24))
    # Operator supplies existing independently reviewed evidence hashes;
    # this constructor records those assertions, not a verification of remote
    # status or provider license, and never authorizes provider calls.
    attest=dict(version=1,action="CORE_OWNER_CURRENT_TWO_READ_IDENTITY_FENCE_REVIEW",owner_attested_at=a.isoformat(),
       reviewed_at=t.isoformat(),fence_until=z.isoformat(),source_evidence_sha256=owner_source_sha,
       owner_attests_same_logical_company=True,owner_attests_same_new_triplet_as_diagnostics=True,
       owner_attests_current_known_callers_off=True,owner_attests_known_inflight_zero=True,fresh_remote_dashboard_verified=False)
    pol=dict(version=1,action="CORE_OFFICIAL_TWO_READ_IDENTITY_POLICY_REVIEW",checked_at=t.isoformat(),
       official_urls=OFFICIAL_URLS,exact_paths=PATHS,source_evidence_sha256=policy_source_sha,
       read_only_identity_only=True,quota_policy_reviewed=True,remaining_capacity_unknown=True,
       fresh_provider_portal_verified=False,provider_license_independently_verified=False)
    return attest,pol

def receipts(owner_source_sha,attested_at,fence_until,policy_source_sha,owner_out,policy_out):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    paths=[Path(owner_out),Path(policy_out)]
    need(paths[0]!=paths[1] and all(p.parent==Path("/dev/shm") and p.resolve()==p and not p.exists() for p in paths))
    values=make_receipts(owner_source_sha,attested_at,fence_until,policy_source_sha,now());hashes=[]
    for p,value in zip(paths,values):
        raw=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
        fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
        with os.fdopen(fd,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
        hashes.append(sha(raw))
    print("CORE_IDENTITY_OWNER_POLICY_RECEIPTS_PREPARED_OFF",*hashes,flush=True)

def prepare(review_script,operator,refresh,cfg,cfg_pin,src,luks,index_pin,directory_file,directory_pin,owner_file,owner_pin,policy_file,policy_pin,helper,code,output):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    code=Path(code);st=code.lstat();need(code.is_absolute() and code.resolve()==code and stat.S_ISDIR(st.st_mode)
         and st.st_uid==0 and not st.st_mode&0o022)
    r=module(code/"core_revenue_release.py",RELEASE_SHA)
    sys.path.insert(0,str(code));i=module(code/"core_identity_map_contract.py",IDENTITY_SHA)
    b=module(review_script,REVIEW_SHA);op=module(operator,OP_SHA);rr=op.module(refresh,op.REFRESH_SHA)
    c=rr.config(cfg,r.pin(cfg_pin));src=op.sources(src);v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    h=module(helper,HELPER_SHA);root=Path(c["vault"]);fd=v.vault_fd(root,luks)
    try:
        # Validates all applied index receipts, except credential contents
        # (later real host preflight performs exact HMAC).
        chain=r.receipt_chain(b,root,index_pin);ix,commit,_,_=chain
        intent=r.decode(b.private(root/"iiko-core-reconciled-authority-evidence"/"intent.json",ix["intent_sha256"]))
        dp,ap,pp,output=map(Path,(directory_file,owner_file,policy_file,output))
        need(all(p.parent==Path("/dev/shm") and p.resolve()==p for p in (dp,ap,pp,output)))
        t=now();doc=i.directory(r.decode(b.private(dp,r.pin(directory_pin))),t)
        attest=owner(r,r.decode(b.private(ap,r.pin(owner_pin),modes=(0o400,0o600))),t)
        policy(r,r.decode(b.private(pp,r.pin(policy_pin),modes=(0o400,0o600))),t)
        m,ids,docker,eng,stack=op.installed(rr,c)
        need(not eng("ps","-aq"));local_observed=now()
        _,cap=h.ca_evidence();dns=h.resolve()
        t=now();need(not eng("ps","-aq") and r.receipt_chain(b,root,index_pin)==chain
            and i.directory(r.decode(b.private(dp,directory_pin)),t)==doc)
        scope,evidence=assemble(r,i,commit,ix,intent,doc,directory_pin,attest,owner_pin,policy_pin,local_observed,c["legacy_sha"],cap,dns,t)
        fenceout=output.with_name(output.name+".fence-evidence.json")
        tlsout=output.with_name(output.name+".ca-dns-evidence.json")
        need(not any(p.exists() for p in (output,fenceout,tlsout)))
        h.put(fenceout,r.enc(evidence),0,0o400);h.put(tlsout,r.enc(dict(ca=cap,dns=dns)),0,0o400)
        pin=h.put(output,r.enc(scope),0,0o400)
        print("CORE_IDENTITY_SCOPE_READY_OFF_NO_DATABASE_NO_PROVIDER",pin,flush=True)
    finally:os.close(fd)

if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_IDENTITY_SCOPE_MATERIALIZER_OFF")
    else:
        try:
            if len(sys.argv)==19 and sys.argv[1]=="--prepare":prepare(*sys.argv[2:])
            elif len(sys.argv)==8 and sys.argv[1]=="--receipts":receipts(*sys.argv[2:])
            else:raise ValueError("HOLD")
        except BaseException:print("CORE_IDENTITY_SCOPE_MATERIALIZER_HOLD_NO_IDENTIFIERS",flush=True);raise SystemExit(78) from None
