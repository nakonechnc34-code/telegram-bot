#!/usr/bin/env python3
"""Close successful public owner browser smoke, return only owner peer activation to OFF."""
import argparse
import json
import os
from pathlib import Path
import importlib.util
import hashlib
import stat
PEER_HELPER_SHA="b2052b8d663815f049cc42abf14d9c5674ae861477ad37dbb863d8c11f24297a"
def load_peer(path):
    q=Path(path); st=q.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISREG(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o600)
    need(hashlib.sha256(q.read_bytes()).hexdigest()==PEER_HELPER_SHA)
    spec=importlib.util.spec_from_file_location("reviewed_peer",q)
    p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p);return p

def need(ok):
    if not ok:raise ValueError("HOLD")
OP_SHA="1ee39f252fc6f6a8563951ac28d246a72c2eb924035ff00a78c250300b2ab9ed"
def load_public(path):
    q=Path(path);s=q.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1)
    need(hashlib.sha256(q.read_bytes()).hexdigest()==OP_SHA)
    spec=importlib.util.spec_from_file_location("public_reviewed_operator",q)
    op=importlib.util.module_from_spec(spec);spec.loader.exec_module(op);return op
def main():
    need(os.geteuid()==0)
    a=argparse.ArgumentParser()
    for name in ("peer-helper","peer-applied","peer-apply-dir","smoke-receipt","stage","unstage","output","approved-peer-plan","public-operator","public-apply-dir","public-review-receipt"):
        a.add_argument("--"+name,required=True)
    a.add_argument("--approved-close",action="store_true");v=a.parse_args();need(v.approved_close)
    p=load_peer(v.peer_helper)
    peer_raw=p.protected(v.peer_applied);peer=json.loads(peer_raw);plan=peer["plan"]
    need(peer["format"]=="PRIVATE_OWNER_PEER_APPLIED_V1" and peer["result"]=="TWO_PEER_ROLES_VERIFIED_NO_PUBLIC"
         and peer["plan_pin"]==p.sha(p.canonical(plan))==v.approved_peer_plan and plan["format"]=="PRIVATE_OWNER_PEER_REVIEW_V2")
    smoke_raw=p.protected(v.smoke_receipt);smoke=json.loads(smoke_raw)
    need(smoke["format"]=="WOKKER_OWNER_PUBLIC_BROWSER_SMOKE_V1"
         and smoke["outcome"]=="PUBLIC_OWNER_NATIVE_LOGIN_WORKSPACE_OBSERVED_CLOSED"
         and smoke["evidence_class"]=="OPERATOR_ATTESTED_BROWSER_SCREENSHOT_AND_PRIOR_SQL_AGGREGATE_WITH_MACHINE_POSTFLIGHT"
         and smoke["observed_owner_session_aggregate"]=="t|t" and smoke["logout_status"]=="BROWSER_LOGOUT_OBSERVED"
         and smoke["current_sessions_zero"] is smoke["public_listener_closed"] is smoke["static_https_503_restored"] is True
         and smoke["peer_sha256"]==p.sha(peer_raw) and smoke["activation"]=="HOLD")
    op=load_public(v.public_operator);r=json.loads(op.raw(v.public_review_receipt));rp=r["plan"]
    public_dir=op.rootdir(v.public_apply_dir);ar=op.raw(public_dir/"applied.json");arj=json.loads(ar)
    need(r["plan_pin"]==op.sha(op.canon(rp))==smoke["public_plan_pin"]==arj["plan_pin"]
         and op.sha(ar)==smoke["applied_sha256"] and rp["peer_receipt_sha256"]==smoke["peer_sha256"]
         and rp["scope"]=="OWNER_LOGIN_ONLY_PUBLIC_HTTPS_NO_SALES_NO_MODULE_WRITES"
         and op.inspect_container() is None and not os.path.lexists(op.HTTP.parent)
         and op.sha(op.config()[0])==op.STATIC_SHA)
    op.service(rp["caddy_binary_sha256"]);op.static_probe()
    need(smoke["target_system_id"]==p.pg("SELECT system_identifier::text FROM pg_control_system();")
         and str(smoke["target_db_oid"])==p.pg("SELECT oid::text FROM pg_database WHERE datname=current_database();"))
    need(p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename IN ('wokker_native_pilot_login','wokker_native_pilot_session');")=="0")
    # App must be stopped before changing access. Never unlink the socket here.
    need(not os.path.lexists("/run/wokker-portal-owner-pilot/portal.sock"))
    p.verify_roles(True);p.verify_map()
    need(p.pg("SELECT count(*) FROM central_pilot.web_sessions;")=="0")
    need(p.socket_acl()==(p.ACL_AFTER,plan["socket_identity"]))
    need(p.pg("SELECT current_setting('hba_file')||'|'||current_setting('ident_file');")==str(p.HBA)+"|"+str(p.IDENT))
    hb,hs=p.config(p.HBA);ib,its=p.config(p.IDENT)
    directory=p.rootdir(v.peer_apply_dir)
    hb0=p.protected(directory/"hba.before");ib0=p.protected(directory/"ident.before")
    need(Path(v.peer_applied)==directory/"peer-applied.json")
    need(p.sha(hb)==plan["hba_after"] and p.sha(ib)==plan["ident_after"] and p.sha(hb0)==plan["hba_before"] and p.sha(ib0)==plan["ident_before"])
    need(p.protected(directory/"socket-dir.acl.before")== (p.ACL_BEFORE+"\n").encode())
    need(hb==p.HBA_PREFIX+hb0 and ib==ib0+p.IDENT_SUFFIX)
    out=p.rootdir(v.output);need(not list(out.iterdir()))
    p.save(out/"pending-close.json",p.canonical({"peer":p.sha(peer_raw),"smoke":p.sha(smoke_raw),"scope":"CLOSE_PEER_ONLY"}))
    phase="disable_login"
    try:
        p.alter(False)
        phase="hba_restore"
        p.atomic(p.HBA,hb,hb0,hs);p.atomic(p.IDENT,ib,ib0,its)
        phase="reload"
        p.reload()
        phase="acl_restore"
        p.restore_acl(plan["socket_identity"])
        phase="exact_off_stage_recheck"
        p.stage(v)
        need(p.sha(p.config(p.HBA)[0])==plan["hba_before"] and p.sha(p.config(p.IDENT)[0])==plan["ident_before"]
             and p.socket_acl()==(p.ACL_BEFORE,plan["socket_identity"]))
        p.save(out/"closed.json",p.canonical({"format":"PUBLIC_OWNER_PEER_CLOSED_V1","peer_sha256":p.sha(peer_raw),
            "smoke_sha256":p.sha(smoke_raw),"plan_pin":peer["plan_pin"],"result":"EXACT_OFF_FOUR_NOLOGIN_HBA_ACL_RESTORED"}))
    except BaseException:
        # Never reopen LOGIN automatically. Preserve all receipts for operator.
        print("HOLD_OWNER_PEER_CLOSE_REVIEW",phase);return 78
    print("PUBLIC_OWNER_PEER_CLOSED_EXACT_OFF_FOUR_NOLOGIN_HBA_ACL_RESTORED")
    return 0
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception:print("HOLD_OWNER_PEER_CLOSE_PRECHECK");raise SystemExit(78) from None
