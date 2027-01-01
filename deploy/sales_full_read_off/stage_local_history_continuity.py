#!/usr/bin/env python3
"""Stage explicit lower-assurance restored-local history continuity attestation.

No DB/provider access, no business writes or source query. Current session
catalog evidence cannot prove absence of past writes. Owner approval and
operator continuity review are deliberate, distinct attestation flags.
"""
import argparse,hashlib,json,os,re,stat,sys,traceback
from datetime import datetime,timezone,timedelta
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from historical_boundary import read_protected,need,SHA
from local_history_authority import local,PRIOR_REPORT,strict
ANDROID_SHA="e12f952b35b7aeea1a6ef14533961424f666710762eb026fb2f4207ff588b1cf"
VIEW_DIGEST="a55557ee3ac8776009d6d486228ec34a75f565341cddd144c5cca513953d5f81"
EXPECTED_LOCAL="dcd265e9e4489217c3b6c236a9614ba9612dc4322aa65005e2ba7f2467221e28"
def digest(b):return hashlib.sha256(b).hexdigest()
def one_json(raw):
    lines=raw.decode("utf-8").splitlines()
    j=[strict(x) for x in lines if x.startswith("{")]
    need(len(j)==1);return j[0],lines
def core_closed(raw,pin):
    need(digest(raw)==pin)
    c=strict(raw);need(type(c)is dict and set(c)=={"version","held","ledger_stopped","publication_allowed","worker_exit"} and c["version"]==1 and c["held"] is c["ledger_stopped"] is True and c["publication_allowed"] is False and type(c["worker_exit"])is int and c["worker_exit"] in (0,78))
    return pin
def review(local_raw,writer_raw,post_raw,android_raw,approval,now=None,core_pin=None):
    need(digest(local_raw)==EXPECTED_LOCAL);facts,settings=local(local_raw)
    need({k:v[0] for k,v in settings.items()}=={"sales_daily_plans":465,"sales_hall_daily_plans":465,"sales_order_type_settings":1,"sales_rating_goal_versions":1,"sales_rating_product_settings":4})
    w,_=one_json(writer_raw);need(type(w)is dict and w.get("kind")=="SALES_LOCAL_HISTORY_CURRENT_WRITER_CATALOG_NO_ROWS")
    need(w.get("target_database")=="postgres" and ((type(w.get("target_database_oid"))is int and w["target_database_oid"]==5) or (type(w.get("target_database_oid"))is str and w["target_database_oid"]=="5")) and w.get("target_system_identifier")=="7725413652487463386" and w.get("target_server_version_num")=="170012" and w.get("unix_only") is True
       and w.get("expected_tables")==w.get("found_tables")==w.get("plain_tables")==12 and w.get("current_direct_sales_write_capable_sessions")==0 and w.get("proves_no_past_writes") is False
       and type(w.get("current_other_client_sessions"))is int and w["current_other_client_sessions"]>=0 and type(w.get("non_superuser_login_direct_sales_write_capable_roles"))is int and w["non_superuser_login_direct_sales_write_capable_roles"]>=0)
    n=now or datetime.now(timezone.utc);observed=datetime.fromisoformat(w["observed_at"])
    need(observed.tzinfo is not None and observed<=n+timedelta(seconds=30) and n-observed<=timedelta(minutes=10))
    p,lines=one_json(post_raw);need("SALES_FULL_READ_NOLOGIN_POSTVERIFY_OK" in lines and p=={"kind":"SALES_FULL_READ_NOLOGIN_POSTVERIFY_NO_ROWS","identity_ok":True,"roles_off":True,"views_ok":True,"data_acl_ok":True,"capabilities_ok":True,"hba_ident_off":True,"view_digest":VIEW_DIGEST,"source_columns":82,"views":14})
    a=strict(android_raw);plan=a.get("plan");need(a.get("format")=="WOKKER_EXISTING_ANDROID_OVERLAY_STATE_V1" and type(plan)is dict and type(a.get("plan_pin"))is str and SHA.fullmatch(a["plan_pin"]) and digest(json.dumps(plan,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode())==a["plan_pin"] and type(a.get("approval_pin"))is str and SHA.fullmatch(a["approval_pin"])
       and plan.get("operator_sha256")==ANDROID_SHA and plan.get("shadow_only") is False and plan.get("session_continuity") is True and plan.get("provider_calls") is plan.get("business_writes") is plan.get("db_role_writes") is False)
    need(type(approval)is str and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",approval))
    pins=[digest(writer_raw),digest(post_raw),digest(android_raw)]
    if core_pin is not None:need(SHA.fullmatch(core_pin) and core_pin!="0"*64);pins.append(core_pin)
    need(len(set(pins))==len(pins))
    return {"kind":"SALES_LOCAL_HISTORY_CONTINUITY_REVIEW_V1","prior_report_id":PRIOR_REPORT,"target_system_identifier":"7725413652487463386","local_target_sha256":EXPECTED_LOCAL,
       "reviewed_at":n.isoformat(),"supporting_receipt_sha256":pins,"approval_reference":approval,"raw_source_receipts_missing":True,
       "no_sales_business_writer_observed":True,"no_sales_business_write_since_transfer_attested":True,
       "owner_approved_restored_local_read_only":True,"source_target_machine_verified":False}
STAGE="arguments"
def main():
    global STAGE
    a=argparse.ArgumentParser()
    for x in ("local","writer-check","postverify","android-state"):
        a.add_argument("--"+x,required=True);a.add_argument("--"+x+"-sha",required=True)
    a.add_argument("--core-held",required=True);a.add_argument("--core-held-sha",required=True);a.add_argument("--approval-reference",required=True);a.add_argument("--output",required=True)
    a.add_argument("--owner-approved-restored-local-read-only",action="store_true");a.add_argument("--no-sales-business-write-since-transfer-attested",action="store_true")
    a.add_argument("--diagnose-only",action="store_true")
    x=a.parse_args();need(os.geteuid()==0 and x.owner_approved_restored_local_read_only and x.no_sales_business_write_since_transfer_attested)
    data=[]
    for k in ("local","writer_check","postverify","android_state"):
        STAGE="read_"+k;data.append(read_protected(getattr(x,k),getattr(x,k+"_sha")))
    STAGE="core_closed";cp=core_closed(read_protected(x.core_held,x.core_held_sha),x.core_held_sha)
    STAGE="review";out=review(*data,x.approval_reference,core_pin=cp)
    if x.diagnose_only:print("SALES_LOCAL_HISTORY_CONTINUITY_DIAG_OK_NO_WRITE");return
    STAGE="output";p=Path(x.output);need(p.is_absolute() and p.parent.resolve()==p.parent and p.parent.stat().st_uid==0 and p.parent.stat().st_mode&0o077==0)
    b=(json.dumps(out,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode()
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as f:f.write(b);f.flush();os.fsync(f.fileno())
    print("SALES_LOCAL_HISTORY_CONTINUITY_ATTESTATION_STAGED_OFF",digest(b),"SOURCE_TARGET_MACHINE_VERIFIED_FALSE")
if __name__=="__main__":
    try:main()
    except Exception as e:
        frames=">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__))
        print("HOLD_SALES_LOCAL_HISTORY_CONTINUITY",STAGE,type(e).__name__,frames,flush=True)
        raise SystemExit(78) from None
