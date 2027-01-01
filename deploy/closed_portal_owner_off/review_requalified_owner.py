"""Exact source requalification -> original owner gate -> optional stage REVIEW.

Uses NEW source-derived catalog pins after explicit prior TEMP evidence
attestation. Never labels them historic. No apply/LOGIN/HBA/provider/rows.
"""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import review_native_owner_catalog as p

REQUAL_NAME="final_freeze_native_catalog_source_requalification.sql"
REQUAL_SHA="6d9ab65214d1206b644bda5211060d4cec600b525fb7a22ddd3bbc45590fdf88"
REQUAL_OK="NATIVE_CATALOG_NEW_SOURCE_REQUALIFICATION_READ_ONLY_OK"
REQUAL_HOLD="HOLD_OPERATOR_NEW_BASELINE_REVIEW_HISTORIC_TEMP_CONSENT_POLICY_OWNER_AND_STAGE_APPROVAL"
MAP={"POST_ACL_SHA256":"post_acl","ROLE_CATALOG_SHA256":"role_pin",
 "MEMBERSHIP_CATALOG_SHA256":"membership_pin","USERS_TRIGGER_SET_SHA256":"users_trigger_pin",
 "PUBLIC_ROUTINES_SHA256":"public_routine_pin"}

def parse_new(raw):
    lines=raw.decode().splitlines()
    p.need(len(lines)==7 and lines[0]==REQUAL_OK and lines[-1]==REQUAL_HOLD,"HOLD_REQUAL_MARKER")
    vals={}
    for line in lines[1:-1]:
        k,sep,v=line.partition("|")
        p.need(sep=="|" and k in MAP and MAP[k] not in vals,"HOLD_REQUAL_PIN_FORMAT")
        vals[MAP[k]]=p.pin(v)
    p.need(set(vals)==set(MAP.values()) and vals["public_routine_pin"]==p.ROUTINES,"HOLD_REQUAL_SOURCE_PIN")
    return vals

def prior_attestation(approval,completion,attested):
    for x in (approval,completion):
        p.need(type(x) is str and 0<len(x)<=500 and x.isprintable(),"HOLD_PRIOR_TEMP_EVIDENCE")
    p.need(attested is True and approval!=completion,"HOLD_PRIOR_TEMP_EVIDENCE")
    return dict(prior_temp_scope_approval_reference=approval,prior_temp_completion_reference=completion,
       operator_attested_prior_temp_evidence=True,old_raw_inventory_not_claimed=True,
       old_raw_trigger_receipt_not_claimed=True,new_source_derived_review=True)

def main():
    a=argparse.ArgumentParser(description="Review-only independently requalified native owner")
    a.add_argument("--sql-dir",required=True)
    a.add_argument("--owner-receipt",required=True)
    a.add_argument("--policy-receipt",required=True)
    a.add_argument("--target-system-id",required=True)
    a.add_argument("--target-db-oid",required=True,type=int)
    a.add_argument("--receipt",required=True)
    a.add_argument("--prior-temp-approval-ref",required=True)
    a.add_argument("--prior-temp-completion-ref",required=True)
    a.add_argument("--attest-requalification",action="store_true")
    a.add_argument("--fresh-owner-receipt",default=None,help="optional stage REVIEW only, never apply")
    v=a.parse_args()
    p.need(os.getuid()==os.geteuid()==0)
    os.umask(0o077)
    evidence=prior_attestation(v.prior_temp_approval_ref,v.prior_temp_completion_ref,v.attest_requalification)
    p.need(re.fullmatch(r"[1-9][0-9]{0,19}",v.target_system_id) is not None and 0<v.target_db_oid<2**32)
    ident=dict(target_data_dir=p.DIR,target_db_oid=str(v.target_db_oid),target_system_id=v.target_system_id)
    owner_raw=p.private(v.owner_receipt);policy_raw=p.private(v.policy_receipt)
    private_vars=p.authority(owner_raw,policy_raw)
    requal=p.private(Path(v.sql_dir)/REQUAL_NAME)
    p.need(p.sha(requal)==REQUAL_SHA,"HOLD_EXACT_REQUAL_SQL_PIN")
    gate=p.read_sql(v.sql_dir,"gate")
    # First independent catalog proof in the original protected target and
    # exact old source semantics. Original #1005 recomputes pins after this,
    # checks old role shape/public ACL and actual unique stable owner identity.
    current=p.execute(requal,ident)
    pins=parse_new(current)
    vars={**ident,**pins,**private_vars}
    result=p.execute(gate,vars)
    p.need(set(result.decode().splitlines())==p.GATE_MARKERS,"HOLD_GATE_MARKER")
    r=dict(format="WOKKER_NATIVE_CATALOG_REVIEW_ONLY_V1",
      checked_at=datetime.now(timezone.utc).isoformat(),
      baseline_kind="NEW_INDEPENDENT_SOURCE_REQUALIFICATION_NOT_HISTORICAL",
      requalification_sql_sha256=REQUAL_SHA,requalification_result_sha256=p.sha(current),
      requalification_markers=[REQUAL_OK,REQUAL_HOLD],evidence=evidence,
      owner_recovery_sha256=p.sha(owner_raw),policy_receipt_sha256=p.sha(policy_raw),
      identity=ident,pins=pins,gate_markers=sorted(p.GATE_MARKERS),
      stage_review=False,approval_for_apply=False,activation="HOLD")
    if v.fresh_owner_receipt:
        fp=p.fresh_authority(p.private(v.fresh_owner_receipt),owner_raw,private_vars)
        lines=p.execute(p.read_sql(v.sql_dir,"stage"),{**vars,"owner_receipt_pin":fp,"mode":"review"}).decode().splitlines()
        p.need(p.STAGE_MARKERS<=set(lines),"HOLD_STAGE_REVIEW_MARKER")
        vals={}
        for line in lines:
            k,sep,value=line.partition("|")
            if k in ("PLAN_SHA256","PRE_BASE_METADATA_SHA256"):
                p.need(sep=="|" and k not in vals,"HOLD_STAGE_REVIEW_PIN")
                vals[k]=p.pin(value)
        p.need(set(vals)=={"PLAN_SHA256","PRE_BASE_METADATA_SHA256"},"HOLD_STAGE_REVIEW_PIN")
        r.update(stage_review=True,owner_authority_receipt_sha256=fp,
            stage_plan_pin=vals["PLAN_SHA256"],stage_pre_metadata_pin=vals["PRE_BASE_METADATA_SHA256"],
            stage_markers=sorted(p.STAGE_MARKERS))
    p.save(v.receipt,r)
    print(REQUAL_OK)
    print("NATIVE_OWNER_METADATA_AUTHORITY_REVIEW_OK NO_DDL NO_VERIFIER NO_AUTHENTICATION")
    if r["stage_review"]:print("NATIVE_OWNER_STAGE_REVIEW_OK NO_DDL FOUR_NOLOGIN_ROLES")
    print("HOLD_SEPARATE_EXACT_APPLY_APPROVAL_RUNTIME_ROLE_HBA_PRIVATE_INGRESS")
    return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except p.Hold as exc:print(str(exc));raise SystemExit(78)
    except (OSError,ValueError,TypeError,KeyError,p.sp.SubprocessError):print("HOLD_REQUALIFIED_OWNER_REVIEW_INPUT");raise SystemExit(78)
