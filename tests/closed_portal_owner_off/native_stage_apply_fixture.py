"""Synthetic exact approval and output checks only; never execute SQL."""
import importlib.util
import json
from pathlib import Path
from datetime import datetime,timezone,timedelta
root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("apply",root/"deploy/closed_portal_owner_off/apply_reviewed_native_stage.py")
q=importlib.util.module_from_spec(spec);spec.loader.exec_module(q)
p=q.p
now=datetime.now(timezone.utc);t=lambda minutes:(now+timedelta(minutes=minutes)).isoformat()
dump=lambda v:json.dumps(v,sort_keys=True).encode()
owner={"format":"HISTORICAL_OWNER_CHAIN_READONLY_V1","aggregate_target_outcome":"OWNER_AGGREGATE_MATCH_ONLY",
 "historical_manifest_expired":True,"authority_for_new_pilot":False,"activation":"HOLD","owner_uid":99,"owner_login_pin":"f"*64}
policy={"format":"WOKKER_NATIVE_OLD_EFFECTIVE_POLICY_V1","operator_attested":True,
 "deployment_revision":"65f2deff806eac5ce31913ce66597437baf08af8",
 "raw_presence":{v:"ABSENT_VERIFIED_ALL_PAGES" for v in p.FLAGS.values()},
 "normalized_effective":{k:0 for k in p.FLAGS},"raw_explicit_zero_claim":False,
 "actual_live_process_snapshot":False,"fresh_owner_authority":False,"activation":"HOLD",
 "dashboard_observed":{"old_replicas_zero":True,"git_disconnected":True,"env_pages_complete":True,
 "alternate_dotenv_or_startup_override_absent":True,"dockerfile":"Dockerfile.lean","persistence_mount":"/data"}}
fresh={"format":"WOKKER_OWNER_AUTHORITY_FOR_NATIVE_STAGE_V1","owner_uid":99,"owner_login_pin":"f"*64,
 "historical_owner_recovery_sha256":p.sha(dump(owner)),"fresh_owner_confirmation":True,
 "scope":"OWNER_ONLY_NATIVE_STAGE_REVIEW","approval_for_apply":False,
 "message_reference":"fixture authority","confirmed_at":t(-3)}
review={"format":"WOKKER_NATIVE_CATALOG_REVIEW_ONLY_V1","stage_review":True,"approval_for_apply":False,"activation":"HOLD",
 "gate_markers":sorted(p.GATE_MARKERS),"stage_markers":sorted(p.STAGE_MARKERS),"checked_at":t(-2),
 "owner_recovery_sha256":p.sha(dump(owner)),"policy_receipt_sha256":p.sha(dump(policy)),
 "owner_authority_receipt_sha256":p.sha(dump(fresh)),"stage_plan_pin":"a"*64,"stage_pre_metadata_pin":"b"*64,
 "pins":{"post_acl":"b"*64,"role_pin":"c"*64,"membership_pin":"d"*64,"users_trigger_pin":"e"*64,"public_routine_pin":p.ROUTINES},
 "identity":{"target_data_dir":p.DIR,"target_db_oid":"5","target_system_id":"1234567890"}}
approval={"format":"WOKKER_NATIVE_STAGE_EXACT_APPLY_APPROVAL_V1","scope":q.SCOPE,
 "explicit_apply_approval":True,"approved_plan_pin":review["stage_plan_pin"],
 "stage_review_receipt_sha256":p.sha(dump(review)),"owner_authority_receipt_sha256":p.sha(dump(fresh)),
 "writer_freeze_confirmed":True,"message_reference":"fixture exact plan approval","confirmed_at":t(-1)}
get=lambda a=approval:q.inputs(dump(review),dump(owner),dump(policy),dump(fresh),dump(a),now)
def hold(fn):
    try:fn()
    except p.Hold:return
    raise AssertionError("Expected HOLD")
var,r=get()
assert var["mode"]=="apply" and var["approved_plan_pin"]=="a"*64 and r["activation"]=="HOLD"
for a in (dict(approval,explicit_apply_approval=False),dict(approval,approved_plan_pin="d"*64),
          dict(approval,scope="PUBLIC_LOGIN"),dict(approval,writer_freeze_confirmed=False),
          dict(approval,confirmed_at=t(-4)),dict(approval,stage_review_receipt_sha256="d"*64)):
    hold(lambda:get(a))
raw=(q.APPLIED+"\nPLAN_SHA256|"+("a"*64)+"\nPRE_BASE_METADATA_SHA256|"+("b"*64)+"\nAPPLIED_MANIFEST_SHA256|"+("c"*64)+"\n").encode()
assert q.result(raw,r)["applied_manifest_sha256"]=="c"*64
hold(lambda:q.result(raw.replace(b"b"*64,b"d"*64),r))
hold(lambda:q.result(raw.replace(q.APPLIED.encode(),b"NOT_APPLIED"),r))
print("NATIVE_STAGE_EXACT_APPLY_APPROVAL_AND_OUTCOME_NEGATIVES_OK")
