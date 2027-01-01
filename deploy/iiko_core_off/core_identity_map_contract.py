"""CORE identity-only two-call mapping contract. No provider/SQL execution here."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import re
import core_revenue_release as r

PATHS=r.FOUR[:2]
FORMAT="CORE_IDENTITY_MAP_PRIVATE_V1_NOT_REPORT_AUTHORITY"
PHRASE="1"
# Department iikoUid from TREE is not /api/1/organizations organizationId.
# Future exact Sales Department.Id needs fresh columns canFilter/canGroup
# and echoed Department.Id; membership alone is not report authorization.

def directory(doc,now):
    r.need(set(doc)==set("version action checked_at cluster_identity_verified local_unix_no_tcp readonly exact_mapping_columns office_closed_excluded active_count eligible_count unmapped_count cards".split()))
    r.need(doc["version"]==1 and doc["action"]=="CORE_PRIVATE_ACTIVE_NONOFFICE_DIRECTORY_CARDS_READ_ONLY"
          and timedelta(0)<=now-r.utc(doc["checked_at"])<=timedelta(minutes=30)
          and all(doc[k] is True for k in ("cluster_identity_verified","local_unix_no_tcp","readonly","exact_mapping_columns","office_closed_excluded"))
          and all(type(doc[k])is int for k in ("active_count","eligible_count","unmapped_count"))
          and 1<=doc["eligible_count"]<=doc["active_count"]<=50
          and doc["unmapped_count"]==doc["active_count"]-doc["eligible_count"]
          and type(doc["cards"])is list and len(doc["cards"])==doc["eligible_count"])
    for c in doc["cards"]:r.mapping_digest(c)
    r.need(len({c["key"] for c in doc["cards"]})==len(doc["cards"])==len({(c["name"],c["code"]) for c in doc["cards"]}))
    return doc

def scope_proof(s,commit,doc,doc_pin,now):
    r.need(set(s)==set("version action checked_at expires_at account revision directory_evidence_sha256 active_count eligible_count provider_policy_sha256 old_callers_evidence_sha256 legacy_deploy_sha quiet_since fence_until provider_ca_path provider_ca_sha256 provider_ipv4 quota_policy_reviewed remaining_capacity_unknown exact_paths independent_directory_verified company_authorized all_known_callers_fenced known_inflight_zero integration_disconnected owner_attests_current_known_callers_off historical_remote_stop_verified current_local_container_absence_verified fresh_remote_dashboard_verified unknown_external_callers_not_ruled_out residual_risk_requires_native_confirmation".split()))
    r.need(s["version"]==1 and s["action"]=="CORE_INDEPENDENT_ALL_ELIGIBLE_IDENTITY_TWO_READ_SCOPE_REVIEW"
         and s["account"]==commit["account"] and s["revision"]==commit["new_revision"]
         and s["directory_evidence_sha256"]==r.pin(doc_pin)
         and s["active_count"]==doc["active_count"] and s["eligible_count"]==doc["eligible_count"]
         and timedelta(0)<=now-r.utc(s["checked_at"])<=timedelta(minutes=5)
         and now+timedelta(seconds=150)<r.utc(s["expires_at"])<=now+timedelta(minutes=10)
         and r.utc(s["quiet_since"])+timedelta(hours=1)<=now
         and r.utc(s["fence_until"])>=r.utc(s["expires_at"])
         and re.fullmatch("[a-f0-9]{40}",s["legacy_deploy_sha"]) and s["exact_paths"]==list(PATHS)
         and s["fresh_remote_dashboard_verified"] is False
         and all(s[k] is True for k in ("owner_attests_current_known_callers_off","historical_remote_stop_verified","current_local_container_absence_verified",
             "unknown_external_callers_not_ruled_out","residual_risk_requires_native_confirmation","quota_policy_reviewed","remaining_capacity_unknown",
             "independent_directory_verified","company_authorized","all_known_callers_fenced","known_inflight_zero","integration_disconnected")))
    for k in ("provider_policy_sha256","old_callers_evidence_sha256","provider_ca_sha256"):r.pin(s[k])
    r.need(Path(s["provider_ca_path"]).is_absolute())
    return s

def department_map(tree,cards):
    # Parse one bounded TREE. Exact case-sensitive name + code, no fallback.
    # Duplicated provider UUID or pair => only affected card HOLD. No raw
    # provider organization identifier or hierarchy is retained.
    r.need(type(tree)is list and len(tree)<=1000 and all(type(x)is dict for x in tree))
    pending=[]
    for root in tree:
        children=root.get("children") or []
        r.need(type(children)is list)
        pending.extend(children)
    from collections import Counter,defaultdict
    by_pair=defaultdict(list);uids=Counter();visited=0
    while pending:
        n=pending.pop();visited+=1
        r.need(type(n)is dict and visited<=10000)
        children=n.get("children") or []
        r.need(type(children)is list)
        pending.extend(children);r.need(len(pending)<=10000)
        if n.get("type")!="DEPARTMENT":continue
        from uuid import UUID
        raw=n.get("iikoUid")
        try:
            u=UUID(raw);department=str(u) if u.int else None
        except (ValueError,TypeError,AttributeError):department=None
        if department:uids[department]+=1
        name,code=n.get("name"),n.get("code")
        if type(name)is str and type(code)is str:by_pair[(name,code)].append(department)
    output=[]
    for c in cards:
        r.mapping_digest(c)
        hits=by_pair[(c["name"],c["code"])]
        department=hits[0] if len(hits)==1 and hits[0] and uids[hits[0]]==1 else None
        output.append(dict(c,department=department,state="EXACT_DEPARTMENT" if department else "HOLD_NO_EXACT_DEPARTMENT"))
    r.need(len({v["department"] for v in output if v["department"]})==sum(v["department"] is not None for v in output))
    return output

if __name__=="__main__":print("CORE_IDENTITY_MAP_CONTRACT_OFF")
