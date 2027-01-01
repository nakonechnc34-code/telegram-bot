#!/usr/bin/env python3
"""Root-only public owner smoke evidence; offline after real browser pilot."""
import argparse
import importlib.util
import json
import os
from datetime import datetime,timezone
from pathlib import Path
import re
OP_SHA="1ee39f252fc6f6a8563951ac28d246a72c2eb924035ff00a78c250300b2ab9ed"
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def load(path):
    import hashlib,stat
    q=Path(path);s=q.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISREG(s.st_mode) and s.st_uid==0
        and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and hashlib.sha256(q.read_bytes()).hexdigest()==OP_SHA)
    spec=importlib.util.spec_from_file_location("public_reviewed_operator",q)
    p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p);return p
def verify(v,m):
    p=m.load_peer(v.peer_helper);d=m.rootdir(v.apply_dir)
    r0=m.raw(v.review_receipt);r=json.loads(r0);plan=r["plan"];pin=r["plan_pin"]
    need(pin==m.sha(m.canon(plan))==v.approved_plan and plan["scope"]=="OWNER_LOGIN_ONLY_PUBLIC_HTTPS_NO_SALES_NO_MODULE_WRITES")
    a0=m.raw(d/"applied.json");a=json.loads(a0)
    pe0=m.raw(v.peer_applied);pe=json.loads(pe0);pe_plan=pe["plan"]
    rt0=m.group_receipt(v.private_receipt);rt=json.loads(rt0)
    pub0=m.group_receipt(d/"public-receipt/public.json");pub=json.loads(pub0)
    pending=json.loads(m.raw(d/"pending.json"))
    need(m.sha(pe0)==plan["peer_receipt_sha256"] and pe["plan_pin"]==p.sha(p.canonical(pe_plan))==rt["hba_peer_review_pin"]
      and a["format"]=="WOKKER_OWNER_PUBLIC_BROWSER_APPLIED_V1" and a["public_scope"]=="OWNER_LOGIN_ONLY_NO_SALES"
      and a["plan_pin"]==pending["plan_pin"]==pin and a["approval_pin"]==pending["approval_pin"]==pub["public_approval_pin"]
      and a["image_id"]==pending["image_id"]==plan["image_id"]
      and m.sha(rt0)==a["private_runtime_receipt_sha256"]==plan["private_runtime_receipt_sha256"]==pub["private_runtime_receipt_sha256"]
      and m.sha(pub0)==a["public_receipt_sha256"]
      and pub["owner_uid"]==rt["owner_uid"] and type(rt["owner_uid"]) is int and rt["owner_uid"]>0
      and pub["format"]=="WOKKER_OWNER_PUBLIC_BROWSER_PILOT_V1"
      and pub["runtime_source_sha256"]==m.RUNTIME_SHA and pub["guard_source_sha256"]==m.GUARD_SHA
      and pub["caddy_config_sha256"]==m.CADDY_SHA and pub["sales_public"] is pub["module_writes"] is False
      and a["expires_at"]==pub["expires_at"])
    q="SELECT current_setting('port')='55432' AND current_setting('listen_addresses')='' AND current_setting('unix_socket_directories')='"+m.PG+"' AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL AND (SELECT system_identifier::text FROM pg_control_system())='"+rt["target_system_id"]+"' AND (SELECT oid::bigint FROM pg_database WHERE datname=current_database())="+str(rt["target_db_oid"])+";"
    need(re.fullmatch(r"[1-9][0-9]{0,19}",rt["target_system_id"]) and type(rt["target_db_oid"]) is int and p.pg(q)=="t")
    need(p.pg("SELECT count(*) FROM central_pilot.owner_binding WHERE active AND user_id="+str(rt["owner_uid"])+";")=="1")
    return p,d,plan,a0,pe0,rt
def prove(v):
    m=load(v.operator);p,d,plan,a0,pe0,rt=verify(v,m)
    out=m.rootdir(v.output,True)
    need(re.fullmatch(r"[A-Za-z0-9_:-]{10,120}",v.browser_ref) and v.observed_owner_session=="t|t"
       and v.logout_status in ("BROWSER_LOGOUT_OBSERVED","OPERATOR_REVOKE_ONLY")
       and re.fullmatch(r"[A-Za-z0-9_:-]{10,120}",v.logout_ref))
    seen=datetime.fromisoformat(v.observed_at);logged_out=datetime.fromisoformat(v.logout_at)
    need(seen.utcoffset() is not None and logged_out.utcoffset() is not None and seen<=logged_out<=datetime.now(timezone.utc)
         and logged_out<=datetime.fromisoformat(json.loads(a0)["expires_at"]))
    # Earlier t|t was operator-observed while logged in, not a new machine observation.
    # This current postflight proves only zero sessions and closed listener/static.
    need(m.inspect_container() is None and not os.path.lexists(m.HTTP.parent)
        and not os.path.lexists("/run/wokker-portal-owner-pilot/portal.sock")
        and p.pg("SELECT count(*) FROM central_pilot.web_sessions;")=="0"
        and p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename IN ('wokker_native_pilot_login','wokker_native_pilot_session');")=="0"
        and m.sha(m.config()[0])==m.STATIC_SHA)
    m.service(plan["caddy_binary_sha256"]);m.static_probe()
    proof={"format":"WOKKER_OWNER_PUBLIC_BROWSER_SMOKE_V1","outcome":"PUBLIC_OWNER_NATIVE_LOGIN_WORKSPACE_OBSERVED_CLOSED",
       "evidence_class":"OPERATOR_ATTESTED_BROWSER_SCREENSHOT_AND_PRIOR_SQL_AGGREGATE_WITH_MACHINE_POSTFLIGHT",
       "browser_message_ref":v.browser_ref,"observed_owner_session_aggregate":v.observed_owner_session,
       "observed_at":seen.isoformat(),"logout_ref":v.logout_ref,"logout_at":logged_out.isoformat(),"logout_status":v.logout_status,"current_sessions_zero":True,"static_https_503_restored":True,"public_listener_closed":True,
       "applied_sha256":m.sha(a0),"peer_sha256":m.sha(pe0),"public_plan_pin":v.approved_plan,
       "target_system_id":rt["target_system_id"],"target_db_oid":rt["target_db_oid"],
       "checked_at":datetime.now(timezone.utc).isoformat(),"activation":"HOLD"}
    raw=m.canon(proof);m.save(out/"public-owner-smoke.json",raw)
    print("PUBLIC_OWNER_BROWSER_SMOKE_RECORD_CLOSED",m.sha(raw))
def main():
    need(os.geteuid()==0);os.umask(0o077)
    a=argparse.ArgumentParser()
    for name in ("operator","peer-helper","peer-applied","private-receipt","review-receipt","apply-dir","approved-plan","output","browser-ref","observed-owner-session","observed-at","logout-status","logout-ref","logout-at"):
        a.add_argument("--"+name,required=True)
    v=a.parse_args();prove(v)
if __name__=="__main__":
    try:main()
    except Exception:print("HOLD_PUBLIC_OWNER_SMOKE_RECORD");raise SystemExit(78) from None
