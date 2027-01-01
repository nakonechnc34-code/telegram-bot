"""Exact historical baseline -> current protected owner catalog review.

Only the original #998/#991/#1005 and optional #1009 REVIEW SQL contracts.
No apply, role/HBA/password change, provider or actual portal launch.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp

DIR="/mnt/wokker-db-secure/pgdata"
SOCKET="/mnt/wokker-db-secure/socket"
SCRIPTS={
 "inventory":("final_freeze_auth_temp_inventory.sql","3059c64c2be5d28189d8c84f0b808e083e1187d02f4fe456df96315df8c24c78"),
 "detail":("final_freeze_auth_catalog_detail.sql","56192f7146213ec2d613e37e05e70482c2994d7d597b5c964d53f86cd149f174"),
 "gate":("final_freeze_native_owner_gate.sql","db1dc7cf6bc5261b620120e6a65f30ca6a76a84d0768fa62260dcf0aa549de86"),
 "stage":("final_freeze_native_owner_stage.sql","f0b6e87a04b3afa5b21f9e7f974ebbc135d0e9039fa479d6b3a6899323e8338b"),
}
ROUTINES="18af773485986b42e5a8d09ef1a3e20a50a17b9453797537850ff9a84cb3b267"
FLAGS={"campaign":"WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN","auth_pool":"WOKKER_EMPLOYEE_AUTH_POOL_ENABLED",
 "auth_direct":"WOKKER_EMPLOYEE_AUTH_DIRECT_ENABLED","first_login":"WOKKER_EMPLOYEE_FIRST_LOGIN",
 "delegated_resets":"WOKKER_EMPLOYEE_DELEGATED_RESETS","browser_challenge":"WOKKER_EMPLOYEE_BROWSER_CHALLENGE"}
GATE_MARKERS={"NATIVE_OWNER_METADATA_AUTHORITY_REVIEW_OK NO_DDL NO_VERIFIER NO_AUTHENTICATION",
 "HOLD_OPERATOR_POLICY_PROVENANCE_WRITER_FREEZE_ROLE_HBA_AND_EXPLICIT_APPROVAL"}
STAGE_MARKERS={"NATIVE_OWNER_STAGE_REVIEW_OK NO_DDL FOUR_NOLOGIN_ROLES",
 "HOLD_SEPARATE_EXACT_APPLY_APPROVAL_OWNER_POLICY_AND_WRITER_FREEZE"}
HEX=re.compile(r"[a-f0-9]{64}")

class Hold(Exception):pass
def need(ok,marker="HOLD_REVIEW_INPUT"):
    if not ok:raise Hold(marker)
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(x):
    need(type(x) is str and HEX.fullmatch(x) and x!="0"*64)
    return x
def pairs(items):
    d={}
    for k,v in items:
        need(k not in d)
        d[k]=v
    return d

def private(path,limit=262144):
    p=Path(path);need(p.is_absolute() and p.resolve(strict=True)==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o600 and 0<st.st_size<=limit)
        raw=f.read(limit+1);after=os.fstat(f.fileno())
        need(len(raw)==st.st_size and (st.st_size,st.st_mtime_ns,st.st_ctime_ns)==
             (after.st_size,after.st_mtime_ns,after.st_ctime_ns))
    return raw

def read_sql(directory,name):
    f,d=SCRIPTS[name]
    b=private(Path(directory)/f)
    need(sha(b)==d,"HOLD_EXACT_SQL_PIN")
    return b

def inventory(raw):
    wanted={"IDENTITY","DB_OWNER_IS_EXECUTOR","PUBLIC_TEMP_GRANTS","REACHABLE_EXISTING_NON_SUPER_ROLES",
       "PRE_ACL_SHA256","CANDIDATE_POST_ACL_SHA256","ROLE_CATALOG_SHA256","MEMBERSHIP_CATALOG_SHA256"}
    d={}
    for line in raw.decode().splitlines():
        obj=json.loads(line,object_pairs_hook=pairs)
        need(type(obj) is list and len(obj)>=2 and type(obj[0]) is str,"HOLD_INVENTORY_FORMAT")
        k=obj[0]
        if k in wanted:
            need(len(obj)==2 and k not in d,"HOLD_INVENTORY_FORMAT");d[k]=obj[1]
    need(set(d)==wanted,"HOLD_INVENTORY_FORMAT")
    need(d["IDENTITY"]=="PROTECTED_LOCAL_PG17_READ_ONLY_OK" and d["DB_OWNER_IS_EXECUTOR"] is True,
         "HOLD_INVENTORY_IDENTITY")
    for k in ("PRE_ACL_SHA256","CANDIDATE_POST_ACL_SHA256","ROLE_CATALOG_SHA256","MEMBERSHIP_CATALOG_SHA256"):pin(d[k])
    return d

def detail(raw):
    wanted={"IDENTITY","USERS_TRIGGER_SET_SHA256","PUBLIC_EFFECTIVE_RELATION_READ","PUBLIC_EFFECTIVE_COLUMN_READ",
            "PUBLIC_EFFECTIVE_RELATION_WRITE","PUBLIC_EFFECTIVE_COLUMN_WRITE","PUBLIC_EFFECTIVE_SEQUENCE_ACCESS",
            "PUBLIC_EFFECTIVE_FUNCTION_EXECUTE","PUBLIC_EFFECTIVE_SECURITY_DEFINER_EXECUTE"}
    d={}
    for line in raw.decode().splitlines():
        parts=line.split("|")
        if parts[0] in wanted:
            need(len(parts)==2 and parts[0] not in d,"HOLD_DETAIL_FORMAT");d[parts[0]]=parts[1]
    need(set(d)==wanted,"HOLD_DETAIL_FORMAT")
    need(d["IDENTITY"]=="PROTECTED_LOCAL_PG17_READ_ONLY_OK","HOLD_DETAIL_IDENTITY")
    pin(d["USERS_TRIGGER_SET_SHA256"])
    for k in wanted-{"IDENTITY","USERS_TRIGGER_SET_SHA256","PUBLIC_EFFECTIVE_FUNCTION_EXECUTE"}:
        need(d[k]=="0","HOLD_DETAIL_PUBLIC_PRIVILEGE")
    need(d["PUBLIC_EFFECTIVE_FUNCTION_EXECUTE"]=="16","HOLD_DETAIL_ROUTINE_COUNT")
    return d

def compare(oldinv,newinv,olddetail,newdetail):
    need(oldinv["PUBLIC_TEMP_GRANTS"]==1 and newinv["PUBLIC_TEMP_GRANTS"]==0,"HOLD_TEMP_BASELINE")
    need(oldinv["REACHABLE_EXISTING_NON_SUPER_ROLES"]==0 and newinv["REACHABLE_EXISTING_NON_SUPER_ROLES"]==0,
         "HOLD_REACHABLE_ROLE_DRIFT")
    need(newinv["PRE_ACL_SHA256"]==oldinv["CANDIDATE_POST_ACL_SHA256"]==newinv["CANDIDATE_POST_ACL_SHA256"],
         "HOLD_POST_TEMP_ACL_DRIFT")
    for k in ("ROLE_CATALOG_SHA256","MEMBERSHIP_CATALOG_SHA256"):
        need(newinv[k]==oldinv[k],"HOLD_ROLE_CATALOG_DRIFT")
    need(olddetail["USERS_TRIGGER_SET_SHA256"]==newdetail["USERS_TRIGGER_SET_SHA256"],"HOLD_TRIGGER_DRIFT")
    return dict(post_acl=newinv["PRE_ACL_SHA256"],role_pin=newinv["ROLE_CATALOG_SHA256"],
         membership_pin=newinv["MEMBERSHIP_CATALOG_SHA256"],users_trigger_pin=newdetail["USERS_TRIGGER_SET_SHA256"],
         public_routine_pin=ROUTINES)

def authority(owner_raw,policy_raw):
    o=json.loads(owner_raw,object_pairs_hook=pairs)
    p=json.loads(policy_raw,object_pairs_hook=pairs)
    need(o.get("format")=="HISTORICAL_OWNER_CHAIN_READONLY_V1" and o.get("aggregate_target_outcome")=="OWNER_AGGREGATE_MATCH_ONLY"
         and o.get("historical_manifest_expired") is True and o.get("authority_for_new_pilot") is False
         and o.get("activation")=="HOLD","HOLD_HISTORICAL_OWNER")
    uid=o.get("owner_uid");need(type(uid) is int and 0<uid<10**18,"HOLD_HISTORICAL_OWNER")
    lp=pin(o.get("owner_login_pin"))
    need(p.get("format")=="WOKKER_NATIVE_OLD_EFFECTIVE_POLICY_V1" and p.get("operator_attested") is True
         and p.get("deployment_revision")=="65f2deff806eac5ce31913ce66597437baf08af8"
         and p.get("raw_presence")=={v:"ABSENT_VERIFIED_ALL_PAGES" for v in FLAGS.values()}
         and p.get("normalized_effective")=={k:0 for k in FLAGS}
         and p.get("raw_explicit_zero_claim") is False and p.get("actual_live_process_snapshot") is False
         and p.get("fresh_owner_authority") is False and p.get("activation")=="HOLD"
         and isinstance(p.get("dashboard_observed"),dict)
         and all(p["dashboard_observed"].get(k) is True for k in ("old_replicas_zero","git_disconnected","env_pages_complete","alternate_dotenv_or_startup_override_absent"))
         and p["dashboard_observed"].get("dockerfile")=="Dockerfile.lean"
         and p["dashboard_observed"].get("persistence_mount")=="/data","HOLD_POLICY_PROVENANCE")
    return dict(owner_uid=str(uid),owner_login_pin=lp,policy_receipt_pin=sha(policy_raw),**{k:"0" for k in FLAGS})

def vars_stdin(values,sql):
    # Private variables transmitted in stdin, never process arguments.
    pre=[]
    for k,v in values.items():
        v=str(v);need(re.fullmatch(r"[a-z_]+",k) is not None and re.fullmatch(r"[/a-zA-Z0-9_-]+",v) is not None)
        pre.append("\\set "+k+" '"+v+"'")
    return ("\n".join(pre)+"\n").encode()+sql

def execute(sql,variables):
    cmd=["/usr/sbin/runuser","-u","postgres","--","/usr/bin/psql","-XqAtw","-v","ON_ERROR_STOP=1",
         "-h",SOCKET,"-p","55432","-U","postgres","-d","postgres"]
    env={"PATH":"/usr/bin:/usr/sbin:/bin","LC_ALL":"C","PGPASSFILE":"/dev/null","PGCONNECT_TIMEOUT":"3",
         "PGOPTIONS":"-c default_transaction_read_only=on"}
    r=sp.run(cmd,input=vars_stdin(variables,sql),stdout=sp.PIPE,stderr=sp.PIPE,timeout=25,env=env)
    if r.returncode!=0:
        # Never output database errors/values, only recognized fixed enum.
        m=re.search(rb"\b(?:REQUAL_HOLD_[A-Z_]+|AUTH_CATALOG_HOLD_[A-Z_]+|NATIVE_OWNER_(?:STAGE|GATE)_HOLD_[A-Z_]+)\b",r.stderr)
        raise Hold(m.group().decode() if m else "HOLD_SQL_REVIEW_FAILED")
    need(len(r.stdout)<=262144,"HOLD_SQL_OUTPUT")
    return r.stdout

def save(path,receipt):
    p=Path(path);need(p.is_absolute() and p.parent.resolve(strict=True)==p.parent)
    d=os.open(p.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        st=os.fstat(d);need(st.st_uid==0 and stat.S_IMODE(st.st_mode)&0o077==0)
        fd=os.open(p.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=d)
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(receipt,f,sort_keys=True,separators=(",",":"));f.write("\n");f.flush();os.fsync(f.fileno())
    finally:os.close(d)

def fresh_authority(raw,owner_raw,private_vars):
    x=json.loads(raw,object_pairs_hook=pairs)
    need(type(x) is dict and x.get("format")=="WOKKER_OWNER_AUTHORITY_FOR_NATIVE_STAGE_V1"
         and x.get("owner_uid")==int(private_vars["owner_uid"]) and x.get("owner_login_pin")==private_vars["owner_login_pin"]
         and x.get("historical_owner_recovery_sha256")==sha(owner_raw)
         and x.get("fresh_owner_confirmation") is True and x.get("scope")=="OWNER_ONLY_NATIVE_STAGE_REVIEW"
         and x.get("approval_for_apply") is False and type(x.get("message_reference")) is str
         and bool(x["message_reference"].strip()),"HOLD_FRESH_OWNER_AUTHORITY")
    t=datetime.fromisoformat(x["confirmed_at"]);need(t.utcoffset() is not None,"HOLD_FRESH_OWNER_AUTHORITY")
    now=datetime.now(timezone.utc);need(now-timedelta(minutes=30)<=t<=now,"HOLD_FRESH_OWNER_AUTHORITY")
    return sha(raw)

def main():
    p=argparse.ArgumentParser(description="Review-only protected native owner catalog")
    p.add_argument("--sql-dir",required=True)
    p.add_argument("--prior-temp-inventory",required=True)
    p.add_argument("--prior-catalog-detail",required=True)
    p.add_argument("--owner-receipt",required=True)
    p.add_argument("--policy-receipt",required=True)
    p.add_argument("--target-system-id",required=True)
    p.add_argument("--target-db-oid",required=True,type=int)
    p.add_argument("--receipt",required=True)
    p.add_argument("--fresh-owner-receipt",default=None,help="optional exact stage REVIEW only; no apply")
    a=p.parse_args()
    need(os.getuid()==os.geteuid()==0)
    os.umask(0o077)
    need(re.fullmatch(r"[1-9][0-9]{0,19}",a.target_system_id) is not None and 0<a.target_db_oid<2**32)
    ident=dict(target_data_dir=DIR,target_db_oid=str(a.target_db_oid),target_system_id=a.target_system_id)
    oi=private(a.prior_temp_inventory);od=private(a.prior_catalog_detail)
    owner_raw=private(a.owner_receipt);policy_raw=private(a.policy_receipt)
    oldinv=inventory(oi);olddetail=detail(od);private_vars=authority(owner_raw,policy_raw)
    inv_sql=read_sql(a.sql_dir,"inventory");detail_sql=read_sql(a.sql_dir,"detail");gate_sql=read_sql(a.sql_dir,"gate")
    # Fresh independent catalog queries are strictly read-only; compare with
    # historical #998 candidatepost/#991 baselines instead of self-pinning.
    ni=execute(inv_sql,ident)
    nd=execute(detail_sql,ident)
    pins=compare(oldinv,inventory(ni),olddetail,detail(nd))
    allvars={**ident,**pins,**private_vars}
    result=execute(gate_sql,allvars)
    need(set(result.decode().splitlines())==GATE_MARKERS,"HOLD_GATE_MARKER")
    receipt=dict(format="WOKKER_NATIVE_CATALOG_REVIEW_ONLY_V1",checked_at=datetime.now(timezone.utc).isoformat(),
       prior_temp_inventory_sha256=sha(oi),prior_catalog_detail_sha256=sha(od),
       current_inventory_sha256=sha(ni),current_catalog_detail_sha256=sha(nd),
       owner_recovery_sha256=sha(owner_raw),policy_receipt_sha256=sha(policy_raw),identity=ident,pins=pins,
       gate_markers=sorted(GATE_MARKERS),stage_review=False,approval_for_apply=False,activation="HOLD")
    if a.fresh_owner_receipt:
        fp=fresh_authority(private(a.fresh_owner_receipt),owner_raw,private_vars)
        out=execute(read_sql(a.sql_dir,"stage"),{**allvars,"owner_receipt_pin":fp,"mode":"review"}).decode().splitlines()
        need(STAGE_MARKERS<=set(out),"HOLD_STAGE_REVIEW_MARKER")
        vals={l.split("|",1)[0]:l.split("|",1)[1] for l in out if l.startswith(("PLAN_SHA256|","PRE_BASE_METADATA_SHA256|"))}
        need(set(vals)=={"PLAN_SHA256","PRE_BASE_METADATA_SHA256"},"HOLD_STAGE_REVIEW_PIN")
        receipt.update(stage_review=True,owner_authority_receipt_sha256=fp,stage_plan_pin=pin(vals["PLAN_SHA256"]),
                       stage_pre_metadata_pin=pin(vals["PRE_BASE_METADATA_SHA256"]),stage_markers=sorted(STAGE_MARKERS))
    save(a.receipt,receipt)
    print("NATIVE_OWNER_CATALOG_HISTORICAL_BASELINE_MATCH_READ_ONLY")
    print("NATIVE_OWNER_METADATA_AUTHORITY_REVIEW_OK NO_DDL NO_VERIFIER NO_AUTHENTICATION")
    if receipt["stage_review"]:print("NATIVE_OWNER_STAGE_REVIEW_OK NO_DDL FOUR_NOLOGIN_ROLES")
    print("HOLD_SEPARATE_EXACT_APPLY_APPROVAL_RUNTIME_ROLE_HBA_PRIVATE_INGRESS")
    return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Hold as exc:print(str(exc));raise SystemExit(78)
    except (OSError,ValueError,TypeError,KeyError,sp.SubprocessError):print("HOLD_NATIVE_CATALOG_REVIEW_INPUT");raise SystemExit(78)
