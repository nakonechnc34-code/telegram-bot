"""Filesystem-only CORE -> Sales private rehearsal receipt. No DB/provider/client route."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import resource
from datetime import datetime,timedelta,timezone

ROOT=Path("/mnt/wokker-db-secure")
NETWORK="iiko-core-network-revenue-evidence"
DIAGNOSTIC="iiko-core-diagnostic-fallback-evidence"
CODE_PINS={"core_network_revenue_release.py":"f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba","core_network_sales_projection.py":"cc44d401dab53df56d6f0027c741298bbe8cd62e958a668a48e1b87a5783b6e7"}
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def private(path,pin,maximum=8000000):
    p=Path(path);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode) in (0o400,0o600) and 0<s.st_size<=maximum)
        data=f.read(maximum+1);need(len(data)==s.st_size and sha(data)==pin)
    return data
def folder(path):
    p=Path(path);s=p.lstat()
    need(p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700)
    return p
def verify(read,network_pin,scope_pin,now):
    import core_network_revenue_release as r
    import core_network_sales_projection as p
    def ixread(group,name,digest,maximum=65536):return read(group,name,r.pin(digest),maximum)
    ixraw=ixread(NETWORK,"index.json",network_pin)
    ix=r.decode(ixraw);candidate_pin=r.pin(ix["result_sha256"])
    craw=ixread(NETWORK,candidate_pin+".json",candidate_pin,8000000);doc=r.decode(craw)
    intent=r.decode(ixread(NETWORK,"intent.json",ix["intent_sha256"]))
    scope=r.decode(ixread("scope","scope.json",scope_pin))
    diag=r.decode(ixread(DIAGNOSTIC,"index.json",ix["diagnostic_index_sha256"]))
    prior=r.decode(ixread(DIAGNOSTIC,"reheld-result.json",diag["reheld_result_sha256"]))
    rel=r.decode(ixread(NETWORK,"release-result.json",ix["release_result_sha256"]))
    complete=r.decode(ixread(NETWORK,"complete-result.json",ix["complete_result_sha256"]))
    reheld=r.decode(ixread(NETWORK,"reheld-result.json",ix["reheld_result_sha256"]))
    approval=intent["approval"]
    need(ix["version"]==1 and ix["classification"]=="CORE_NETWORK_GROUPED_REVENUE_PRIVATE_HELD_OFF" and ix["held"] is ix["ledger_stopped"] is True)
    need(diag["classification"]=="CORE_IDENTITY_DIAGNOSTIC_FALLBACK_STAGED_HELD_OFF" and diag["held"] is diag["ledger_stopped"] is True and diag["report_scope_qualified"] is True and diag["kind"]=="SCOPED_REVENUE_ONLY" and diag["provider_calls"]==4)
    need(prior["held"] is True and prior["reserved"] is False and rel["held"] is rel["reserved"] is complete["held"] is complete["reserved"] is False and reheld["held"] is True and reheld["reserved"] is False)
    need(rel["attempts"]==prior["attempts"] and reheld["attempts"]==complete["attempts"] and r.complete_prefix(complete["attempts"],prior["attempts"])==4)
    need(intent["action"]=="CORE_NETWORK_GROUPED_AFTER_DIAGNOSTIC_RELEASE_NO_RETRY" and intent["scope"]==scope_pin==doc["scope_receipt_sha256"] and intent["index"]==ix["diagnostic_index_sha256"]==scope["diagnostic_index_sha256"]
         and intent["manifest_sha256"]==doc["arm_sha256"] and intent["held_snapshot"]==prior["snapshot"] and intent["released_snapshot"]==rel["snapshot"]==doc["release_snapshot_sha256"]
         and complete["snapshot"]==doc["complete_ledger_sha256"] and intent["activation_allowed_only_this_batch"] is True)
    need(all(r.pin(z["snapshot"]) for z in (prior,rel,complete,reheld)))
    checked=r.utc(approval["checked_at"]);observed=r.utc(doc["observed_at"])
    # Scope is historical source proof, never current authorization.
    need(scope["version"]==1 and scope["action"]=="CORE_INDEPENDENT_ALL_ACTIVE_GROUPED_REVENUE_REVIEW" and r.utc(scope["checked_at"])<=checked<=observed<=r.utc(scope["expires_at"]) and observed<=now
        and scope["account"]==doc["account"] and scope["revision"]==doc["revision"]
        and scope["company_authorized"] is scope["independent_directory_verified"] is scope["active_not_office"] is True)
    need(approval["scope_sha256"]==scope_pin and approval["diagnostic_index_sha256"]==ix["diagnostic_index_sha256"] and approval["phrase"]=="1" and approval["max_calls"]==4 and approval["paths"]==scope["exact_paths"]==list(r.FOUR)
         and approval["no_retry"] is approval["no_publication"] is approval["residual_unknown_external_callers_accepted"] is True)
    for k in ("identity_index_sha256","diagnostic_evidence_sha256","identity_evidence_sha256"):
        need(doc[k]==scope[k])
    need(doc["diagnostic_evidence_sha256"]==diag["result_sha256"] and scope["active_count"]==ix["active_count"]==len(scope["cards"]) and diag["identity_index_sha256"]==ix["identity_index_sha256"] and diag["reconciliation_index_sha256"]==ix["reconciliation_index_sha256"])
    directory_pin=r.pin(scope["current_directory_evidence_sha256"])
    # Root's explicit invocation is a new bounded private review scope;
    # neither prior provider consent nor this command grants runtime access.
    cards=scope["cards"];keys=[c["key"] for c in cards]
    sales_scope=dict(version=1,action="ROOT_EXPLICIT_PRIVATE_COMPANY_SALES_READ_REHEARSAL",network_index_sha256=network_pin,source_scope_sha256=scope_pin,current_directory_evidence_sha256=directory_pin,
        canonical_keys=keys,publication_allowed=False,current_route_allowed=False,last_good_write_allowed=False,provider_calls_allowed=0,database_access_allowed=False)
    preview=p.map_private(craw,candidate_pin,ixraw,network_pin,approved_cards=cards,authorized_keys=keys,requested_keys=keys,channel_mapping={},now=now)
    # No channel mapping from unqualified current provider payment labels.
    # Transfer only through private in-memory Sales adapter; output contains
    # hashes and counts, not restaurant/day values or names.
    need(preview["publication_allowed"] is preview["public_route_allowed"] is preview["current_reader_compatible"] is False)
    present=0;unknown=0
    for d in preview["days"]:
        for point in d["restaurants"]:
            need(point["live"] is point["last_good"] is None)
            if point["coverage"]=="UNKNOWN_NO_ROWS":
                need(point["preview"] is None);unknown+=1
            else:
                need(point["coverage"]=="PRESENT" and point["preview"]["checks"] is point["preview"]["discounts"] is None);present+=1
        if not d["all_requested_complete"]:need(d["preview_total"] is None)
        need(d["live"] is d["last_good"] is None)
    need(present==ix["present_point_days"] and unknown==ix["unknown_point_days"])
    receipt=dict(version=1,classification="PRIVATE_CORE_TO_SALES_TRANSFER_READ_ONLY_NO_PUBLICATION",source_index_sha256=network_pin,source_candidate_sha256=candidate_pin,source_scope_sha256=scope_pin,
       sales_scope_sha256=sha(r.enc(sales_scope)),private_sales_projection_sha256=sha(r.enc(preview)),directory_evidence_sha256=directory_pin,ledger_attempts=16,
       active_count=len(keys),present_point_days=present,unknown_point_days=unknown,provider_calls=0,database_access=False,current_route_allowed=False,last_good_unchanged=True,publication_allowed=False,metrics_qualified=False)
    return receipt
def main(argv):
    need(len(argv)==5 and argv[0]=="--private-company-transfer" and os.geteuid()==0)
    _,network_pin,scope_name,scope_pin,code_name=argv
    code=Path(code_name);need(code.is_absolute() and code.resolve()==code)
    s=code.lstat();need(s.st_uid==0 and stat.S_ISDIR(s.st_mode) and not s.st_mode&0o022 and {x.name for x in code.iterdir()}==set(CODE_PINS))
    for name,pin in CODE_PINS.items():
        path=code/name;s=path.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and sha(path.read_bytes())==pin)
    sys.path.insert(0,str(code))
    import core_network_revenue_release as r
    scope=Path(scope_name);need(scope.parent==Path("/dev/shm"))
    root=ROOT;st=root.lstat();need(root.resolve()==root and st.st_uid==0 and stat.S_ISDIR(st.st_mode) and not st.st_mode&0o022)
    groups={g:folder(root/g) for g in (NETWORK,DIAGNOSTIC)}
    def read(group,name,pin,maximum):
        if group=="scope":return private(scope,pin,maximum)
        need(name==Path(name).name)
        return private(groups[group]/name,pin,maximum)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    result=verify(read,r.pin(network_pin),r.pin(scope_pin),datetime.now(timezone.utc))
    print("CORE_SALES_PRIVATE_TRANSFER_PASS",sha(r.enc(result)),result["active_count"],result["present_point_days"],result["unknown_point_days"],"LEDGER16_NO_DB_NO_PROVIDER_NO_PUBLICATION_LAST_GOOD_UNCHANGED")
if __name__=="__main__":
    try:main(sys.argv[1:])
    except Exception:
        print("CORE_SALES_PRIVATE_TRANSFER_HOLD");sys.exit(1)
