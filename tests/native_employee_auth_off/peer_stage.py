#!/usr/bin/env python3
"""Actual isolated PG role/function read-only review and POSIX ACL xattr proof."""
import argparse,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"deploy/closed_portal_owner_off"))
import private_employee_peer_stage as m
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted"
a=argparse.ArgumentParser();a.add_argument("container");a.add_argument("stage_log");a.add_argument("stage_plan");v=a.parse_args()
def pg(sql,variables=None):
    cmd=["docker","exec","-i",v.container,"psql","-X","-qAt","-v","ON_ERROR_STOP=1","-h","/mnt/wokker-db-secure/socket","-p","55432","-U","postgres","-d","postgres"]
    for k,val in (variables or {}).items():cmd+=["-v",k+"="+str(val)]
    p=subprocess.run(cmd,input=sql.encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True)
    return p.stdout.decode().strip()
def save(q,data):
    q.write_bytes(data);q.chmod(0o600)
with tempfile.TemporaryDirectory() as d:
    p=Path(d);src=p/"stage.sql";log=p/"stage.log";sm=p/"smoke.json";cl=p/"closed.json"
    save(src,(ROOT/"scripts/final_freeze_native_employee_stage.sql").read_bytes());save(log,Path(v.stage_log).read_bytes())
    proof={"format":"WOKKER_OWNER_PUBLIC_BROWSER_SMOKE_V1","outcome":"PUBLIC_OWNER_NATIVE_LOGIN_WORKSPACE_OBSERVED_CLOSED","logout_status":"BROWSER_LOGOUT_OBSERVED",
           "current_sessions_zero":True,"public_listener_closed":True,"target_db_oid":int(pg("SELECT oid FROM pg_database WHERE datname=current_database();")),
           "target_system_id":pg("SELECT system_identifier::text FROM pg_control_system();")}
    save(sm,m.canonical(proof));save(cl,m.canonical({"format":"PUBLIC_OWNER_PEER_CLOSED_V1","smoke_sha256":m.sha(sm.read_bytes()),"result":"EXACT_OFF_FOUR_NOLOGIN_HBA_ACL_RESTORED"}))
    args=argparse.Namespace(stage=str(log),stage_sql=str(src),owner_smoke=str(sm),owner_closed=str(cl),approved_stage_plan=v.stage_plan)
    with patch.object(m,"pg",pg),patch.object(m.os.path,"lexists",return_value=False):
        assert m.stage(args)[1]["stage_plan_pin"]==v.stage_plan
        pg("GRANT EXECUTE ON FUNCTION central_employee.login_lookup(text) TO wokker_native_employee_session;")
        try:m.stage(args)
        except RuntimeError:pass
        except ValueError:pass
        else:raise AssertionError("role function drift was accepted")
        pg("REVOKE EXECUTE ON FUNCTION central_employee.login_lookup(text) FROM wokker_native_employee_session;")
        assert m.stage(args)[1]["stage_plan_pin"]==v.stage_plan
    acl=p/"acl";acl.mkdir(mode=0o700);fd=os.open(acl,os.O_RDONLY|os.O_DIRECTORY)
    try:
        assert m.read_acl_fd(fd)==m.ACL_BEFORE
        os.setxattr(fd,m.ACL_XATTR,m.ACL_EXTENDED_RAW);assert m.read_acl_fd(fd)==m.ACL_AFTER
        os.setxattr(fd,m.ACL_XATTR,m.ACL_BASE_RAW);assert m.read_acl_fd(fd)==m.ACL_BEFORE
    finally:os.close(fd)
print("EMPLOYEE_EXACT_ROLE_BODY_ACL_AND_DRIFT_DENIAL_FIXTURE_OK")
