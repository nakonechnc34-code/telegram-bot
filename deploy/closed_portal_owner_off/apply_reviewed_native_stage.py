"""Explicitly approved exact #1009 apply driver; OFF unless newly approved.

Only the original SHA-pinned four-NOLOGIN stage SQL. Never role LOGIN, HBA,
provider, old password, public route or general app startup. No automatic retry.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import stat
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import review_native_owner_catalog as p

APPLIED="NATIVE_OWNER_STAGE_APPLIED_OFF FOUR_NOLOGIN_ROLES NO_HBA NO_LOGIN"
SCOPE="FOUR_NOLOGIN_NATIVE_OWNER_STAGE_ONLY"

def utc(x):
    t=datetime.fromisoformat(x)
    p.need(t.utcoffset() is not None,"HOLD_EXACT_APPROVAL_TIME")
    return t.astimezone(timezone.utc)

def inputs(review_raw,owner_raw,policy_raw,fresh_raw,approval_raw,now=None):
    now=now or datetime.now(timezone.utc)
    r=json.loads(review_raw,object_pairs_hook=p.pairs)
    a=json.loads(approval_raw,object_pairs_hook=p.pairs)
    p.need(r.get("format")=="WOKKER_NATIVE_CATALOG_REVIEW_ONLY_V1" and r.get("stage_review") is True
      and r.get("approval_for_apply") is False and r.get("activation")=="HOLD"
      and set(r.get("gate_markers",[]))==p.GATE_MARKERS and set(r.get("stage_markers",[]))==p.STAGE_MARKERS,
      "HOLD_EXACT_STAGE_REVIEW_RECEIPT")
    checked=utc(r["checked_at"])
    p.need(now-timedelta(minutes=30)<=checked<=now,"HOLD_EXACT_STAGE_REVIEW_RECENCY")
    p.need(r.get("owner_recovery_sha256")==p.sha(owner_raw) and r.get("policy_receipt_sha256")==p.sha(policy_raw),
      "HOLD_EXACT_REVIEW_RECEIPT_CHAIN")
    private_vars=p.authority(owner_raw,policy_raw)
    fresh=p.fresh_authority(fresh_raw,owner_raw,private_vars)
    p.need(r.get("owner_authority_receipt_sha256")==fresh,"HOLD_EXACT_OWNER_RECEIPT_CHAIN")
    plan=p.pin(r["stage_plan_pin"]);pre=p.pin(r["stage_pre_metadata_pin"])
    p.need(a.get("format")=="WOKKER_NATIVE_STAGE_EXACT_APPLY_APPROVAL_V1"
      and a.get("scope")==SCOPE and a.get("explicit_apply_approval") is True
      and a.get("approved_plan_pin")==plan and a.get("stage_review_receipt_sha256")==p.sha(review_raw)
      and a.get("owner_authority_receipt_sha256")==fresh and a.get("writer_freeze_confirmed") is True
      and type(a.get("message_reference")) is str and bool(a["message_reference"].strip()),
      "HOLD_EXACT_USER_APPLY_APPROVAL")
    confirmed=utc(a["confirmed_at"])
    p.need(checked<=confirmed<=now and now-timedelta(minutes=30)<=confirmed,"HOLD_EXACT_APPROVAL_TIME")
    pins=r["pins"];ident=r["identity"]
    p.need(type(pins) is dict and set(pins)=={"post_acl","role_pin","membership_pin","users_trigger_pin","public_routine_pin"}
      and pins["public_routine_pin"]==p.ROUTINES,"HOLD_EXACT_REVIEW_CATALOG_PIN")
    for x in pins.values():p.pin(x)
    p.need(type(ident) is dict and set(ident)=={"target_data_dir","target_db_oid","target_system_id"}
      and ident["target_data_dir"]==p.DIR,"HOLD_EXACT_REVIEW_IDENTITY")
    for q in ("target_db_oid","target_system_id"):
        p.need(type(ident[q]) is str and ident[q].isdigit() and 0<int(ident[q])<10**20,"HOLD_EXACT_REVIEW_IDENTITY")
    variables={**ident,**pins,**private_vars,"owner_receipt_pin":fresh,
       "mode":"apply","approved_plan_pin":plan,"approval_receipt_pin":p.sha(approval_raw)}
    receipt=dict(format="WOKKER_NATIVE_STAGE_APPLY_OUTCOME_V1",review_receipt_sha256=p.sha(review_raw),
      owner_authority_receipt_sha256=fresh,approval_receipt_sha256=p.sha(approval_raw),
      stage_plan_pin=plan,stage_pre_metadata_pin=pre,identity=ident,pins=pins,
      activation="HOLD",apply_outcome="PENDING_NO_RETRY_WITHOUT_TARGET_VERIFICATION")
    return variables,receipt

def result(raw,receipt):
    lines=raw.decode().splitlines()
    p.need(APPLIED in lines,"HOLD_APPLY_MARKER")
    vals={}
    for line in lines:
        k,sep,v=line.partition("|")
        if k in ("APPLIED_MANIFEST_SHA256","PLAN_SHA256","PRE_BASE_METADATA_SHA256"):
            p.need(sep=="|" and k not in vals,"HOLD_APPLY_RECORD")
            vals[k]=p.pin(v)
    p.need(set(vals)=={"APPLIED_MANIFEST_SHA256","PLAN_SHA256","PRE_BASE_METADATA_SHA256"}
      and vals["PLAN_SHA256"]==receipt["stage_plan_pin"]
      and vals["PRE_BASE_METADATA_SHA256"]==receipt["stage_pre_metadata_pin"],"HOLD_APPLY_RECORD")
    return dict(receipt,applied_manifest_sha256=vals["APPLIED_MANIFEST_SHA256"],
       apply_outcome="EXACT_STAGE_APPLIED_OFF_FOUR_NOLOGIN_NO_HBA",activation="HOLD")

def open_new_receipt(path):
    q=Path(path);p.need(q.is_absolute() and q.parent.resolve(strict=True)==q.parent)
    d=os.open(q.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        s=os.fstat(d);p.need(s.st_uid==0 and stat.S_IMODE(s.st_mode)&0o077==0)
        fd=os.open(q.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=d)
        return os.fdopen(fd,"w",encoding="utf-8")
    finally:os.close(d)

def durable(f,r):
    f.seek(0);f.truncate()
    json.dump(r,f,sort_keys=True,separators=(",",":"));f.write("\n");f.flush();os.fsync(f.fileno())

def main():
    a=argparse.ArgumentParser(description="Exact reviewed four-NOLOGIN-only stage apply")
    for name in ("review","owner-receipt","policy-receipt","fresh-owner-receipt","approval-receipt","sql-dir","receipt"):
        a.add_argument("--"+name,required=True)
    a.add_argument("--apply-exact-reviewed-plan",action="store_true")
    v=a.parse_args()
    p.need(os.getuid()==os.geteuid()==0 and v.apply_exact_reviewed_plan,"HOLD_EXPLICIT_APPLY_SWITCH")
    os.umask(0o077)
    data=[p.private(x) for x in (v.review,v.owner_receipt,v.policy_receipt,v.fresh_owner_receipt,v.approval_receipt)]
    variables,receipt=inputs(*data)
    sql=p.read_sql(v.sql_dir,"stage")
    # Reserve durable private receipt before the one approved transaction.
    # A timeout/interrupted output requires read-only verification, NOT retry.
    with open_new_receipt(v.receipt) as f:
        durable(f,receipt)
        try:
            raw=p.execute(sql,variables)
            durable(f,result(raw,receipt))
        except Exception:
            print("HOLD_STAGE_APPLY_OUTCOME_UNKNOWN_VERIFY_TARGET_NO_RETRY")
            return 78
    print(APPLIED)
    print("HOLD_SEPARATE_RUNTIME_ROLE_HBA_PEER_PRIVATE_SMOKE")
    return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except p.Hold as exc:print(str(exc));raise SystemExit(78)
    except (OSError,ValueError,TypeError,KeyError,p.sp.SubprocessError):print("HOLD_STAGE_APPLY_INPUT");raise SystemExit(78)
