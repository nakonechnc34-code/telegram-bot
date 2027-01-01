"""Synthetic exact receipt parsing and invalid scope tests; no DB/provider."""
import importlib.util
import json
from pathlib import Path
import tempfile
from datetime import datetime, timezone

root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("review",root/"deploy/closed_portal_owner_off/review_native_owner_catalog.py")
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
def hold(f):
    try:f()
    except p.Hold:return
    raise AssertionError("Expected HOLD")
base={"IDENTITY":"PROTECTED_LOCAL_PG17_READ_ONLY_OK","DB_OWNER_IS_EXECUTOR":True,
 "PUBLIC_TEMP_GRANTS":1,"REACHABLE_EXISTING_NON_SUPER_ROLES":0,"PRE_ACL_SHA256":"a"*64,
 "CANDIDATE_POST_ACL_SHA256":"b"*64,"ROLE_CATALOG_SHA256":"c"*64,"MEMBERSHIP_CATALOG_SHA256":"d"*64}
def inv(x):return ("\n".join(json.dumps([k,v]) for k,v in x.items())+"\n").encode()
def dt(trigger="e"*64,write="0"):
    x={"IDENTITY":"PROTECTED_LOCAL_PG17_READ_ONLY_OK","USERS_TRIGGER_SET_SHA256":trigger,
       "PUBLIC_EFFECTIVE_RELATION_READ":"0","PUBLIC_EFFECTIVE_COLUMN_READ":"0","PUBLIC_EFFECTIVE_RELATION_WRITE":write,
       "PUBLIC_EFFECTIVE_COLUMN_WRITE":"0","PUBLIC_EFFECTIVE_SEQUENCE_ACCESS":"0",
       "PUBLIC_EFFECTIVE_FUNCTION_EXECUTE":"16","PUBLIC_EFFECTIVE_SECURITY_DEFINER_EXECUTE":"0"}
    return ("\n".join(k+"|"+v for k,v in x.items())+"\n").encode()
old=p.inventory(inv(base));new=p.inventory(inv(dict(base,PUBLIC_TEMP_GRANTS=0,PRE_ACL_SHA256="b"*64)))
detail=p.detail(dt());pins=p.compare(old,new,detail,detail)
assert pins["post_acl"]=="b"*64 and pins["public_routine_pin"]==p.ROUTINES
hold(lambda:p.compare(old,dict(new,REACHABLE_EXISTING_NON_SUPER_ROLES=1),detail,detail))
hold(lambda:p.compare(old,dict(new,PRE_ACL_SHA256="a"*64),detail,detail))
hold(lambda:p.compare(old,dict(new,ROLE_CATALOG_SHA256="f"*64),detail,detail))
hold(lambda:p.compare(old,new,detail,p.detail(dt(trigger="f"*64))))
hold(lambda:p.detail(dt(write="1")))
hold(lambda:p.inventory(inv(base)+b'["PUBLIC_TEMP_GRANTS",1]\n'))
o={"format":"HISTORICAL_OWNER_CHAIN_READONLY_V1","aggregate_target_outcome":"OWNER_AGGREGATE_MATCH_ONLY",
 "historical_manifest_expired":True,"authority_for_new_pilot":False,"activation":"HOLD","owner_uid":99,"owner_login_pin":"f"*64}
r={"format":"WOKKER_NATIVE_OLD_EFFECTIVE_POLICY_V1","operator_attested":True,
 "deployment_revision":"65f2deff806eac5ce31913ce66597437baf08af8",
 "raw_presence":{v:"ABSENT_VERIFIED_ALL_PAGES" for v in p.FLAGS.values()},
 "normalized_effective":{k:0 for k in p.FLAGS},"raw_explicit_zero_claim":False,
 "actual_live_process_snapshot":False,"fresh_owner_authority":False,"activation":"HOLD",
 "dashboard_observed":{"old_replicas_zero":True,"git_disconnected":True,"env_pages_complete":True,
 "alternate_dotenv_or_startup_override_absent":True,"dockerfile":"Dockerfile.lean","persistence_mount":"/data"}}
dump=lambda v:json.dumps(v).encode()
auth=p.authority(dump(o),dump(r))
assert auth["owner_uid"]=="99" and all(auth[k]=="0" for k in p.FLAGS)
hold(lambda:p.authority(dump(o),dump(dict(r,normalized_effective=dict(r["normalized_effective"],campaign=1)))))
text=p.vars_stdin(auth,b"SELECT 1;")
assert b"\\set owner_uid '99'" in text and text.endswith(b"SELECT 1;")
hold(lambda:p.vars_stdin({"owner_uid":"x\n\\! anything"},b"SELECT 1"))
f={"format":"WOKKER_OWNER_AUTHORITY_FOR_NATIVE_STAGE_V1","owner_uid":99,"owner_login_pin":"f"*64,
 "historical_owner_recovery_sha256":p.sha(dump(o)),"fresh_owner_confirmation":True,
 "scope":"OWNER_ONLY_NATIVE_STAGE_REVIEW","approval_for_apply":False,
 "message_reference":"fixture reference","confirmed_at":datetime.now(timezone.utc).isoformat()}
assert p.fresh_authority(dump(f),dump(o),auth)==p.sha(dump(f))
hold(lambda:p.fresh_authority(dump(dict(f,approval_for_apply=True)),dump(o),auth))
hold(lambda:p.fresh_authority(dump(dict(f,confirmed_at="2020-01-01T00:00:00+00:00")),dump(o),auth))
with tempfile.TemporaryDirectory() as d:
    f=Path(d)/"receipt.json";p.save(f,{"activation":"HOLD"})
    assert f.stat().st_mode&0o777==0o600
print("NATIVE_CATALOG_PRIOR_BASELINE_HOLD_NEGATIVES_OK")
